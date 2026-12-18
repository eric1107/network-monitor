#!/usr/bin/env python3
"""DC–Branch 網路效能監控工具（Linux 版）主程式。

用法：
  python3 monitor.py              # 常駐：量測迴圈 + Dashboard 8080
  python3 monitor.py --once       # 只跑一輪量測（測試用）
  python3 monitor.py --import-csv 檔案.csv   # 匯入 NetBox CSV 後結束
  python3 monitor.py --sync       # 立即同步一次 NetBox 後結束
  python3 monitor.py --stats      # 顯示資料庫統計後結束

部署（無 root）：
  cd ~/network-monitor
  cp config.example.json config.json   # 修改帳密與 NetBox token
  nohup python3 monitor.py > monitor.log 2>&1 &
  crontab -e 加入：@reboot cd ~/network-monitor && nohup python3 monitor.py >> monitor.log 2>&1 &
"""

import argparse
from collections import Counter
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import dashboard
import engine
import storage as storage_mod
import sync as sync_mod

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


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


def do_netbox_sync(store, cfg):
    if not cfg["netbox"].get("enabled"):
        return False
    try:
        targets = sync_mod.fetch_netbox_targets(
            cfg["netbox"], roles=cfg.get("import", {}).get("roles"))
    except Exception as e:  # 網路/認證錯誤不讓主程式掛掉
        log(f"NetBox 同步失敗：{e}")
        return False
    store.upsert_targets(targets, source="netbox")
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
    down = sum(1 for r in results
               if all(x is None for x in r["latencies"]))
    log(f"量測完成 {len(targets)} 台（無回應 {down} 台），"
        f"耗時 {time.time() - start:.1f}s，寫入 ts={ts}")


def main():
    parser = argparse.ArgumentParser(description="DC–Branch 網路監控")
    parser.add_argument("--config", default=os.path.join(BASE_DIR, "config.json"))
    parser.add_argument("--once", action="store_true", help="只跑一輪量測")
    parser.add_argument("--import-csv", metavar="FILE", help="匯入 NetBox CSV")
    parser.add_argument("--sync", action="store_true", help="立即同步 NetBox")
    parser.add_argument("--stats", action="store_true", help="顯示資料庫統計")
    args = parser.parse_args()

    if not os.path.exists(args.config):
        example = os.path.join(BASE_DIR, "config.example.json")
        print(f"找不到設定檔 {args.config}\n"
              f"請先複製範例：cp {example} {args.config}，再修改帳密。")
        return 1
    cfg = load_config(args.config)

    db_path = cfg["storage"]["db_path"]
    if not os.path.isabs(db_path):
        db_path = os.path.join(BASE_DIR, db_path)
    store = storage_mod.Storage(db_path)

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
        cfg["netbox"]["enabled"] = True
        return 0 if do_netbox_sync(store, cfg) else 1
    if args.stats:
        print(json.dumps(store.stats(), ensure_ascii=False, indent=2))
        return 0

    apply_manual_targets(store, cfg)
    do_netbox_sync(store, cfg)

    if args.once:
        run_round(store, cfg)
        store.run_aggregation()
        return 0

    if cfg["dashboard"].get("password") in ("", "請改成你的密碼"):
        log("警告：Dashboard 密碼還是範例值，請改 config.json 的 dashboard.password")
    server = dashboard.serve(store, cfg)
    log(f"Dashboard 啟動：http://{cfg['dashboard'].get('bind', '0.0.0.0')}"
        f":{cfg['dashboard'].get('port', 8080)}/")

    interval = cfg["measure"]["interval_seconds"]
    sync_every = cfg["netbox"].get("sync_interval_minutes", 360) * 60
    last_sync = time.time()
    last_maintenance = 0
    try:
        while True:
            round_start = time.time()
            run_round(store, cfg)
            # 每 5 分鐘做彙總與保留清理
            if round_start - last_maintenance >= 300:
                store.run_aggregation()
                store.run_retention(cfg["storage"]["retention"])
                last_maintenance = round_start
            if cfg["netbox"].get("enabled") and round_start - last_sync >= sync_every:
                do_netbox_sync(store, cfg)
                last_sync = round_start
            elapsed = time.time() - round_start
            time.sleep(max(1.0, interval - elapsed))
    except KeyboardInterrupt:
        log("收到中斷，結束")
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
