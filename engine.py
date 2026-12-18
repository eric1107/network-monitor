"""量測引擎：ICMP ping（datagram socket，不需 root）+ TCP connect 計時。

設計：
- 每輪對每個 target 發 pings_per_round 包，間隔 ping_interval_seconds。
- 平行處理：ThreadPoolExecutor，每個 target 一個工作。
- ICMP 用 SOCK_DGRAM + IPPROTO_ICMP（ping_group_range 放行即可），
  若環境不允許，自動退回呼叫系統 ping 指令解析輸出。
- 回傳每 target 的延遲清單（ms，掉包記 None）與 TCP 結果。
"""

import os
import re
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor


def _checksum(data):
    if len(data) % 2:
        data += b"\x00"
    total = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    total = (total >> 16) + (total & 0xFFFF)
    total += total >> 16
    return (~total) & 0xFFFF


class IcmpPinger:
    """單一 target 的 ICMP 量測。優先 datagram socket，失敗退回系統 ping。
    多執行緒共用同一個實例，狀態旗標跨 target 共享。"""

    def __init__(self):
        self._use_socket = None  # None=未測, True/False
        self._warned_system_ping = False

    def _socket_ping_once(self, ip, timeout, seq):
        ident = os.getpid() & 0xFFFF
        payload = struct.pack("!d", time.time()) + b"network-monitor"
        header = struct.pack("!BBHHH", 8, 0, 0, ident, seq)
        checksum = _checksum(header + payload)
        packet = struct.pack("!BBHHH", 8, 0, checksum, ident, seq) + payload
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP)
        try:
            sock.settimeout(timeout)
            start = time.time()
            sock.sendto(packet, (ip, 0))
            while True:
                data, _ = sock.recvfrom(1024)
                elapsed = (time.time() - start) * 1000.0
                # datagram ICMP 回覆不含 IP header，type 0 = echo reply
                if len(data) >= 8 and data[0] == 0:
                    r_seq = struct.unpack("!H", data[6:8])[0]
                    if r_seq == seq:
                        return elapsed
                if time.time() - start > timeout:
                    return None
        except socket.timeout:
            return None
        finally:
            sock.close()

    def _system_ping(self, ip, count, timeout):
        """退回方案：呼叫系統 ping，解析 time=xxx ms。
        ping 指令本身失敗（權限等）時印警告，避免把環境問題誤判為全部掉包。"""
        deadline = max(1, int(timeout * count + count))
        try:
            proc = subprocess.run(
                ["ping", "-c", str(count), "-W", str(max(1, int(timeout))),
                 "-w", str(deadline), "-i", "0.2", ip],
                capture_output=True, text=True, timeout=deadline + 5,
            )
        except (subprocess.TimeoutExpired, OSError) as e:
            print(f"[engine] 系統 ping 執行失敗：{e}", flush=True)
            return [None] * count
        if (proc.returncode not in (0, 1) or "not permitted" in proc.stderr) \
                and not self._warned_system_ping:
            self._warned_system_ping = True
            print(f"[engine] 系統 ping 異常（rc={proc.returncode}）："
                  f"{proc.stderr.strip()[:200]}", flush=True)
        times = [float(m) for m in re.findall(r"time[=<]([\d.]+)\s*ms", proc.stdout)]
        result = times[:count]
        result += [None] * (count - len(result))
        return result

    def ping(self, ip, count, timeout, interval):
        """回傳長度 count 的延遲清單（ms float 或 None）。"""
        if self._use_socket is False:
            return self._system_ping(ip, count, timeout)
        results = []
        try:
            for seq in range(1, count + 1):
                results.append(self._socket_ping_once(ip, timeout, seq))
                if seq < count:
                    time.sleep(interval)
            self._use_socket = True
            return results
        except (PermissionError, OSError) as e:
            # socket 不可用（權限或協定不支援）→ 之後都用系統 ping
            if self._use_socket is None:
                print(f"[engine] ICMP socket 不可用（{e}），改用系統 ping 指令",
                      flush=True)
            self._use_socket = False
            return self._system_ping(ip, count, timeout)


def tcp_connect_time(ip, port, timeout):
    """TCP connect 計時（ms），失敗回 None。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    start = time.time()
    try:
        sock.connect((ip, port))
        return (time.time() - start) * 1000.0
    except OSError:
        return None
    finally:
        sock.close()


def measure_target(pinger, target, cfg):
    """量測單一 target，回傳結果 dict。"""
    latencies = pinger.ping(
        target["ip"],
        cfg["pings_per_round"],
        cfg["ping_timeout_seconds"],
        cfg["ping_interval_seconds"],
    )
    tcp = {}
    for port in cfg.get("tcp_ports", []):
        tcp[port] = tcp_connect_time(target["ip"], port, cfg["tcp_timeout_seconds"])
    return {"target_id": target["id"], "latencies": latencies, "tcp": tcp}


def measure_all(targets, cfg):
    """平行量測全部 target，回傳結果清單。"""
    pinger = IcmpPinger()
    workers = min(cfg.get("max_workers", 64), max(1, len(targets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda t: measure_target(pinger, t, cfg), targets))
