#!/usr/bin/env python3
"""DC–Branch 網路效能監控工具（Linux 版）主程式。

用法：
  python3 monitor.py              # 常駐：量測迴圈 + Dashboard 8080
  python3 monitor.py --once       # 只跑一輪量測（測試用）
  python3 monitor.py --import-csv 檔案.csv   # 匯入 NetBox CSV 後結束
  python3 monitor.py --sync       # 立即同步一次 NetBox 後結束
  python3 monitor.py --stats      # 顯示資料庫統計後結束
  python3 monitor.py --backfill-availability  # 回填 Availability 後結束

部署（無 root）：
  cd ~/network-monitor
  cp config.example.json config.json   # 修改帳密與 NetBox token
  nohup python3 monitor.py > monitor.log 2>&1 &
  無 crontab 權限時，用 README 的 ~/.bashrc 登入自動啟動段落。
"""

import argparse
from collections import Counter
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dashboard
import engine
import settings as settings_mod
import storage as storage_mod
import sync as sync_mod

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def rotate_log_if_needed(path=None, max_bytes=10*1024*1024, keep_bytes=2*1024*1024):
    """copytruncate：nohup append 的 FD 不變，log 超過上限只留尾端。"""
    path = path or os.path.join(BASE_DIR, "monitor.log")
    try:
        if os.path.getsize(path) <= max_bytes:
            return False
        with open(path, "rb+") as f:
            f.seek(-keep_bytes, os.SEEK_END)
            tail = f.read()
            f.seek(0); f.truncate(0); f.write(tail); f.flush()
        return True
    except (OSError, ValueError):
        return False


def log(msg):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def apply_manual_targets(store, cfg):
    targets = sync_mod.manual_targets(cfg)
    if targets:
        # config 有列才對帳；清單為空時不動 manual（保留後台新增的自訂設備）
        store.upsert_targets(targets, source="manual")
    log(f"config 手動 target：{len(targets)} 台")


def effective_cfg(store, base_cfg):
    cfg = settings_mod.effective_config(
        base_cfg, store.get_setting_overrides())
    store.update_config(cfg)
    return cfg


def do_netbox_sync(store, cfg, force=False):
    if not force and not cfg["netbox"].get("enabled"):
        return False
    try:
        targets = sync_mod.fetch_netbox_targets(
            cfg["netbox"], roles=cfg.get("import", {}).get("roles"))
    except Exception as e:  # 網路/認證錯誤不讓主程式掛掉
        log(f"NetBox 同步失敗：{e}")
        return False
    store.upsert_targets(targets, source="netbox")
    store.set_setting_overrides(
        {"_runtime.last_netbox_sync_ts": int(time.time())})
    by_role = Counter(t.get("role") or "未標示 Role" for t in targets)
    detail = "、".join(f"{role} {n} 台" for role, n in sorted(by_role.items()))
    log(f"NetBox 同步完成：共 {len(targets)} 台（{detail}）")
    return True


def run_round(store, cfg):
    targets = store.list_targets(enabled_only=True)
    if not targets:
        log("沒有啟用的 target，跳過本輪（先匯入 CSV 或啟用 NetBox 同步）")
        return
    start = time.time()
    results = engine.measure_all(targets, cfg["measure"])
    ts = store.save_round(results)
    counts = store.classify_round(ts)
    down = sum(1 for r in results
               if all(x is None for x in r["latencies"]))
    state_text = "、".join(
        f"{state} {counts.get(state, 0)}"
        for state in ("up", "warning", "critical", "down"))
    log(f"量測完成 {len(targets)} 台（無回應 {down} 台；{state_text}），"
        f"耗時 {time.time() - start:.1f}s，寫入 ts={ts}")


def main():
    parser = argparse.ArgumentParser(description="DC–Branch 網路監控")
    parser.add_argument("--config", default=os.path.join(BASE_DIR, "config.json"))
    parser.add_argument("--once", action="store_true", help="只跑一輪量測")
    parser.add_argument("--import-csv", metavar="FILE", help="匯入 NetBox CSV")
    parser.add_argument("--sync", action="store_true", help="立即同步 NetBox")
    parser.add_argument("--stats", action="store_true", help="顯示資料庫統計")
    parser.add_argument("--backfill-availability", action="store_true",
                        help="回填 Availability／Performance 狀態")
    args = parser.parse_args()

    if not os.path.exists(args.config):
        example = os.path.join(BASE_DIR, "config.example.json")
        print(f"找不到設定檔 {args.config}\n"
              f"請先複製範例：cp {example} {args.config}，再修改帳密。")
        return 1
    base_cfg = load_config(args.config)

    db_path = base_cfg["storage"]["db_path"]
    if not os.path.isabs(db_path):
        db_path = os.path.join(BASE_DIR, db_path)
    store = storage_mod.Storage(db_path, base_cfg)
    cfg = effective_cfg(store, base_cfg)

    if args.import_csv:
        with open(args.import_csv, encoding="utf-8-sig") as f:
            targets = sync_mod.parse_netbox_csv(
                f.read(), roles=cfg.get("import", {}).get("roles"))
        store.upsert_targets(targets, source="csv")
        by_role = Counter(t.get("role") or "未標示 Role" for t in targets)
        detail = "、".join(f"{role} {n} 台" for role, n in sorted(by_role.items()))
        log(f"CSV 匯入完成：共 {len(targets)} 台（{detail}）")
        return 0
    if args.sync:
        return 0 if do_netbox_sync(store, cfg, force=True) else 1
    if args.backfill_availability:
        result = store.backfill_availability()
        log(f"Availability 回填完成：{result}")
        return 0
    if args.stats:
        print(json.dumps(store.stats(), ensure_ascii=False, indent=2))
        return 0

    apply_manual_targets(store, cfg)
    if args.once:
        backfill = store.backfill_availability()
        if backfill["exact_rounds"] or backfill["approx_daily_rows"]:
            log(f"Availability 回填完成：{backfill}")
        do_netbox_sync(store, cfg)
        run_round(store, cfg)
        store.run_aggregation()
        return 0

    if cfg["dashboard"].get("password") in ("", "請改成你的密碼"):
        log("警告：Dashboard 密碼還是範例值，請改 config.json 的 dashboard.password")
    # Dashboard 先 listen；回填與 NetBox 同步移到背景，避免啟動時連不上。
    server = dashboard.serve(store, base_cfg)
    log(f"Dashboard 啟動：http://{cfg['dashboard'].get('bind', '0.0.0.0')}"
        f":{cfg['dashboard'].get('port', 8080)}/")

    def startup_tasks():
        started = time.time()
        try:
            backfill = store.backfill_availability()
            if backfill["exact_rounds"] or backfill["approx_daily_rows"]:
                log(f"Availability 回填完成：{backfill}，"
                    f"耗時 {time.time() - started:.1f}s")
            sync_started = time.time()
            if do_netbox_sync(store, cfg):
                log(f"啟動 NetBox 同步耗時 {time.time() - sync_started:.1f}s")
        except Exception as e:
            log(f"啟動背景工作失敗：{e}")
    threading.Thread(target=startup_tasks, daemon=True,
                     name="startup-tasks").start()

    last_sync = store.get_setting_overrides().get(
        "_runtime.last_netbox_sync_ts") or time.time()
    last_maintenance = time.time()  # 啟動先讓第一屏/第一輪跑完，維護延後
    was_netbox_enabled = bool(cfg["netbox"].get("enabled"))
    try:
        while True:
            round_start = time.time()
            # 後台覆寫值每輪重新讀取；同步間隔、門檻等不需重啟。
            cfg = effective_cfg(store, base_cfg)
            run_round(store, cfg)
            # 每 5 分鐘做彙總與保留清理
            if round_start - last_maintenance >= 300:
                store.run_aggregation()
                store.run_retention(cfg["storage"]["retention"])
                rotate_log_if_needed()
                last_maintenance = round_start
            overrides = store.get_setting_overrides()
            runtime_last_sync = overrides.get("_runtime.last_netbox_sync_ts")
            if runtime_last_sync and runtime_last_sync > last_sync:
                last_sync = runtime_last_sync
            netbox_enabled = bool(cfg["netbox"].get("enabled"))
            if netbox_enabled and not was_netbox_enabled:
                last_sync = 0  # 後台剛啟用同步，下一輪立即同步
            was_netbox_enabled = netbox_enabled
            sync_every = cfg["netbox"].get(
                "sync_interval_minutes", 360) * 60
            if netbox_enabled and round_start - last_sync >= sync_every:
                if do_netbox_sync(store, cfg):
                    last_sync = time.time()
                else:
                    # 失敗後 5 分鐘再試，避免每分鐘打 NetBox。
                    last_sync = round_start - sync_every + 300
            interval = cfg["measure"]["interval_seconds"]
            elapsed = time.time() - round_start
            time.sleep(max(1.0, interval - elapsed))
    except KeyboardInterrupt:
        log("收到中斷，結束")
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
