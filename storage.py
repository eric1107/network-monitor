"""SQLite 儲存層：target 表 + 分層彙總（1 分鐘 / 5 分鐘 / 1 小時）。

- samples_1min：每輪量測一筆（中位數、min、max、平均、掉包率、樣本數）
- agg_5min / agg_1hour：由上一層彙總產生，保留期較長
- 彙總用「中位數的中位數」近似，掉包率用樣本數加權平均
- WAL 模式，Dashboard 讀取不擋量測寫入
"""

import sqlite3
import statistics
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS targets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    ip TEXT NOT NULL,
    group_region_tag TEXT DEFAULT '',
    group_region TEXT DEFAULT '',
    group_site TEXT DEFAULT '',
    region_path TEXT DEFAULT '',    -- NetBox Region 完整路徑，如 APAC / Taiwan
    site_group TEXT DEFAULT '',     -- NetBox Site Group
    location TEXT DEFAULT '',       -- NetBox Location 名稱（機房名，如 NTC.MER.02F）
    location_path TEXT DEFAULT '',  -- Location 完整路徑（父 / 子），溫控整合的房間 key
    rack TEXT DEFAULT '',
    role TEXT DEFAULT '',
    manufacturer TEXT DEFAULT '',
    serial TEXT DEFAULT '',
    asset_tag TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    netbox_status TEXT DEFAULT '',
    netbox_updated TEXT DEFAULT '',
    comments TEXT DEFAULT '',
    primary_ip6 TEXT DEFAULT '',
    device_model TEXT DEFAULT '',
    platform TEXT DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',   -- netbox / csv / manual
    source_id TEXT DEFAULT '',               -- NetBox ID，對帳鍵
    enabled INTEGER NOT NULL DEFAULT 1,
    throughput_mode TEXT NOT NULL DEFAULT 'none',  -- none / snmp / iperf（預留）
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    UNIQUE(source, source_id, name)
);
CREATE TABLE IF NOT EXISTS samples_1min (
    target_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,              -- 對齊到分鐘的 epoch 秒
    median_ms REAL,
    min_ms REAL,
    max_ms REAL,
    avg_ms REAL,
    loss_pct REAL NOT NULL,
    sent INTEGER NOT NULL,
    received INTEGER NOT NULL,
    tcp_ms REAL,                      -- 第一個 TCP port 的 connect 時間（預留多 port）
    PRIMARY KEY (target_id, ts)
);
CREATE TABLE IF NOT EXISTS agg_5min (
    target_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,              -- 對齊到 5 分鐘
    median_ms REAL,
    min_ms REAL,
    max_ms REAL,
    avg_ms REAL,
    loss_pct REAL NOT NULL,
    rounds INTEGER NOT NULL,
    PRIMARY KEY (target_id, ts)
);
CREATE TABLE IF NOT EXISTS agg_1hour (
    target_id INTEGER NOT NULL,
    ts INTEGER NOT NULL,              -- 對齊到小時
    median_ms REAL,
    min_ms REAL,
    max_ms REAL,
    avg_ms REAL,
    loss_pct REAL NOT NULL,
    rounds INTEGER NOT NULL,
    PRIMARY KEY (target_id, ts)
);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples_1min(ts);
CREATE INDEX IF NOT EXISTS idx_agg5_ts ON agg_5min(ts);
CREATE INDEX IF NOT EXISTS idx_agg1h_ts ON agg_1hour(ts);
"""


class Storage:
    def __init__(self, db_path):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)
        # 舊資料庫補新欄位（v1.6 Site/Location 階層）
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(targets)")}
        for col in ("region_path", "site_group", "location", "location_path", "rack",
                    "role", "manufacturer", "serial", "asset_tag", "tags",
                    "netbox_status", "netbox_updated", "comments", "primary_ip6"):
            if col not in cols:
                self._conn.execute(
                    f"ALTER TABLE targets ADD COLUMN {col} TEXT DEFAULT ''")
        self._conn.commit()

    # ---------- targets ----------

    def upsert_targets(self, targets, source):
        """匯入/同步 target。source 相同的以 (source_id, name) 對帳更新；
        不存在的舊 target（同 source）標記停用（enabled=0），不刪除歷史數據。
        其他 source 的 target 不受影響（手動項目不被同步覆蓋）。"""
        now = int(time.time())
        seen_keys = set()
        with self._lock:
            for t in targets:
                key = (str(t.get("source_id", "")), t["name"])
                seen_keys.add(key)
                row = self._conn.execute(
                    "SELECT id FROM targets WHERE source=? AND source_id=? AND name=?",
                    (source, key[0], key[1]),
                ).fetchone()
                values = (
                    t["name"], t["ip"], t.get("group_region_tag", ""),
                    t.get("group_region", ""), t.get("group_site", ""),
                    t.get("region_path", ""), t.get("site_group", ""),
                    t.get("location", ""), t.get("location_path", ""),
                    t.get("rack", ""), t.get("role", ""),
                    t.get("manufacturer", ""), t.get("serial", ""),
                    t.get("asset_tag", ""), t.get("tags", ""),
                    t.get("netbox_status", ""), t.get("netbox_updated", ""),
                    t.get("comments", ""), t.get("primary_ip6", ""),
                    t.get("device_model", ""), t.get("platform", ""),
                )
                if row:
                    self._conn.execute(
                        """UPDATE targets SET name=?, ip=?, group_region_tag=?,
                           group_region=?, group_site=?, region_path=?,
                           site_group=?, location=?, location_path=?, rack=?,
                           role=?, manufacturer=?, serial=?, asset_tag=?, tags=?,
                           netbox_status=?, netbox_updated=?, comments=?, primary_ip6=?,
                           device_model=?, platform=?,
                           enabled=1, updated_at=? WHERE id=?""",
                        values + (now, row["id"]),
                    )
                else:
                    self._conn.execute(
                        """INSERT INTO targets (name, ip, group_region_tag, group_region,
                           group_site, region_path, site_group, location,
                           location_path, rack, role, manufacturer, serial,
                           asset_tag, tags, netbox_status, netbox_updated, comments, primary_ip6,
                           device_model, platform, source,
                           source_id, enabled, created_at, updated_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                        values + (source, key[0], now, now),
                    )
            # 同 source 但這次清單沒有的 → 停用
            rows = self._conn.execute(
                "SELECT id, source_id, name FROM targets WHERE source=? AND enabled=1",
                (source,),
            ).fetchall()
            for r in rows:
                if (r["source_id"], r["name"]) not in seen_keys:
                    self._conn.execute(
                        "UPDATE targets SET enabled=0, updated_at=? WHERE id=?",
                        (now, r["id"]),
                    )
            # 去重：netbox 同步後，停用同名同 IP 的 csv 舊 target
            # （CSV 匯入與 API 同步是同一批設備，避免重複監控）
            if source == "netbox":
                self._conn.execute(
                    """UPDATE targets SET enabled=0, updated_at=?
                       WHERE source='csv' AND enabled=1 AND EXISTS (
                         SELECT 1 FROM targets n
                         WHERE n.source='netbox' AND n.enabled=1
                           AND n.name=targets.name AND n.ip=targets.ip)""",
                    (now,),
                )
            self._conn.commit()

    # ---------- 後台管理 ----------

    def add_manual_target(self, t):
        """新增自訂設備（source='manual'）。同名同 IP 已存在則更新並啟用。"""
        now = int(time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM targets WHERE source='manual' AND name=? AND ip=?",
                (t["name"], t["ip"]),
            ).fetchone()
            values = (
                t["name"], t["ip"], t.get("group_region_tag", ""),
                t.get("group_region", ""), t.get("group_site", ""),
                t.get("region_path", ""), t.get("site_group", ""),
                t.get("location", ""), t.get("location_path", ""),
                t.get("rack", ""), t.get("role", ""),
                t.get("manufacturer", ""), t.get("serial", ""),
                t.get("asset_tag", ""), t.get("tags", ""),
                t.get("netbox_status", ""), t.get("netbox_updated", ""),
                t.get("comments", ""), t.get("primary_ip6", ""),
                t.get("device_model", ""), t.get("platform", ""),
            )
            if row:
                self._conn.execute(
                    """UPDATE targets SET name=?, ip=?, group_region_tag=?,
                       group_region=?, group_site=?, region_path=?,
                       site_group=?, location=?, location_path=?, rack=?,
                       role=?, manufacturer=?, serial=?, asset_tag=?, tags=?,
                       netbox_status=?, netbox_updated=?, comments=?, primary_ip6=?,
                       device_model=?, platform=?,
                       enabled=1, updated_at=? WHERE id=?""",
                    values + (now, row["id"]),
                )
                tid = row["id"]
            else:
                cur = self._conn.execute(
                    """INSERT INTO targets (name, ip, group_region_tag, group_region,
                       group_site, region_path, site_group, location,
                       location_path, rack, role, manufacturer, serial,
                       asset_tag, tags, netbox_status, netbox_updated, comments, primary_ip6,
                       device_model, platform, source,
                       source_id, enabled, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'manual','',1,?,?)""",
                    values + (now, now),
                )
                tid = cur.lastrowid
            self._conn.commit()
            return tid

    def set_target_enabled(self, target_id, enabled):
        with self._lock:
            self._conn.execute(
                "UPDATE targets SET enabled=?, updated_at=? WHERE id=?",
                (1 if enabled else 0, int(time.time()), target_id),
            )
            self._conn.commit()

    def delete_target(self, target_id):
        """刪除 target 與其量測歷史（僅供後台手動刪除）。"""
        with self._lock:
            for table in ("samples_1min", "agg_5min", "agg_1hour"):
                self._conn.execute(
                    f"DELETE FROM {table} WHERE target_id=?", (target_id,))
            self._conn.execute("DELETE FROM targets WHERE id=?", (target_id,))
            self._conn.commit()

    def list_targets(self, enabled_only=True):
        sql = "SELECT * FROM targets"
        if enabled_only:
            sql += " WHERE enabled=1"
        sql += " ORDER BY group_region_tag, group_region, group_site, location_path, name"
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql).fetchall()]

    # ---------- samples ----------

    def save_round(self, results, ts=None):
        """寫入一輪量測結果。ts 對齊到分鐘。"""
        ts = int(ts or time.time())
        ts -= ts % 60
        rows = []
        for r in results:
            lat = [x for x in r["latencies"] if x is not None]
            sent = len(r["latencies"])
            received = len(lat)
            loss = 100.0 * (sent - received) / sent if sent else 100.0
            tcp_values = [v for v in r.get("tcp", {}).values() if v is not None]
            rows.append((
                r["target_id"], ts,
                statistics.median(lat) if lat else None,
                min(lat) if lat else None,
                max(lat) if lat else None,
                sum(lat) / len(lat) if lat else None,
                loss, sent, received,
                tcp_values[0] if tcp_values else None,
            ))
        with self._lock:
            self._conn.executemany(
                """INSERT OR REPLACE INTO samples_1min
                   (target_id, ts, median_ms, min_ms, max_ms, avg_ms,
                    loss_pct, sent, received, tcp_ms)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                rows,
            )
            self._conn.commit()
        return ts

    def _aggregate(self, src_table, dst_table, bucket_seconds, since_ts):
        """把 src 彙總進 dst（bucket 對齊）。只處理已結束的 bucket。"""
        now_bucket = int(time.time()) // bucket_seconds * bucket_seconds
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT target_id, ts, median_ms, min_ms, max_ms, avg_ms, loss_pct
                    FROM {src_table} WHERE ts >= ? AND ts < ?""",
                (since_ts, now_bucket),
            ).fetchall()
            buckets = {}
            for r in rows:
                b = r["ts"] // bucket_seconds * bucket_seconds
                buckets.setdefault((r["target_id"], b), []).append(r)
            out = []
            for (tid, b), items in buckets.items():
                medians = [i["median_ms"] for i in items if i["median_ms"] is not None]
                mins = [i["min_ms"] for i in items if i["min_ms"] is not None]
                maxs = [i["max_ms"] for i in items if i["max_ms"] is not None]
                avgs = [i["avg_ms"] for i in items if i["avg_ms"] is not None]
                out.append((
                    tid, b,
                    statistics.median(medians) if medians else None,
                    min(mins) if mins else None,
                    max(maxs) if maxs else None,
                    sum(avgs) / len(avgs) if avgs else None,
                    sum(i["loss_pct"] for i in items) / len(items),
                    len(items),
                ))
            self._conn.executemany(
                f"""INSERT OR REPLACE INTO {dst_table}
                    (target_id, ts, median_ms, min_ms, max_ms, avg_ms, loss_pct, rounds)
                    VALUES (?,?,?,?,?,?,?,?)""",
                out,
            )
            self._conn.commit()
            return len(out)

    def run_aggregation(self):
        """彙總最近 2 小時的 5 分鐘層、最近 2 天的 1 小時層（重跑安全）。"""
        now = int(time.time())
        n5 = self._aggregate("samples_1min", "agg_5min", 300, now - 2 * 3600)
        n1 = self._aggregate("agg_5min", "agg_1hour", 3600, now - 2 * 86400)
        return n5, n1

    def run_retention(self, retention):
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                "DELETE FROM samples_1min WHERE ts < ?",
                (now - retention["raw_1min_days"] * 86400,),
            )
            self._conn.execute(
                "DELETE FROM agg_5min WHERE ts < ?",
                (now - retention["agg_5min_days"] * 86400,),
            )
            self._conn.execute(
                "DELETE FROM agg_1hour WHERE ts < ?",
                (now - retention["agg_1hour_days"] * 86400,),
            )
            self._conn.commit()

    # ---------- queries for dashboard ----------

    def latest_status(self):
        """每個啟用 target 的最新一筆 1 分鐘樣本。"""
        with self._lock:
            rows = self._conn.execute(
                """SELECT t.*, s.ts AS sample_ts, s.median_ms, s.min_ms, s.max_ms,
                          s.avg_ms, s.loss_pct, s.tcp_ms
                   FROM targets t
                   LEFT JOIN samples_1min s ON s.target_id = t.id
                     AND s.ts = (SELECT MAX(ts) FROM samples_1min WHERE target_id = t.id)
                   WHERE t.enabled = 1
                   ORDER BY t.group_region_tag, t.group_region, t.group_site, t.location_path, t.name"""
            ).fetchall()
            return [dict(r) for r in rows]

    def series(self, target_id, range_seconds):
        """依時間範圍自動選粒度，回傳趨勢資料。"""
        now = int(time.time())
        if range_seconds <= 6 * 3600:
            table = "samples_1min"
        elif range_seconds <= 14 * 86400:
            table = "agg_5min"
        else:
            table = "agg_1hour"
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT ts, median_ms, min_ms, max_ms, loss_pct
                    FROM {table} WHERE target_id=? AND ts >= ? ORDER BY ts""",
                (target_id, now - range_seconds),
            ).fetchall()
            return [dict(r) for r in rows]

    def mini_series(self, range_seconds=3 * 3600, bucket_seconds=300):
        """總覽迷你圖用：所有啟用 target 最近 N 小時、每 bucket 一點的中位數/掉包。

        回傳 {target_id: [[ts, median_ms, loss_pct], ...]}，median 可為 None（全掉包）。
        """
        now = int(time.time())
        with self._lock:
            rows = self._conn.execute(
                """SELECT s.target_id, (s.ts / ?) * ? AS bucket,
                          AVG(s.median_ms) AS median_ms, AVG(s.loss_pct) AS loss_pct
                   FROM samples_1min s
                   JOIN targets t ON t.id = s.target_id AND t.enabled = 1
                   WHERE s.ts >= ?
                   GROUP BY s.target_id, bucket
                   ORDER BY s.target_id, bucket""",
                (bucket_seconds, bucket_seconds, now - range_seconds),
            ).fetchall()
        out = {}
        for r in rows:
            out.setdefault(r["target_id"], []).append(
                [r["bucket"], r["median_ms"], r["loss_pct"]])
        return out

    def stats(self):
        with self._lock:
            out = {}
            for table in ("targets", "samples_1min", "agg_5min", "agg_1hour"):
                out[table] = self._conn.execute(
                    f"SELECT COUNT(*) AS c FROM {table}"
                ).fetchone()["c"]
            return out
