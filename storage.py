"""SQLite 儲存層：target、效能樣本、Availability 與事件。

- samples_1min：每輪量測一筆（latency、loss、jitter、狀態與原因）
- agg_5min / agg_1hour：由上一層彙總產生，保留期較長
- availability_hourly / availability_daily：長期可用率計數
- performance_events：Warning／Critical／Down 連續事件
- WAL 模式，Dashboard 讀取不擋量測寫入
"""

from datetime import datetime, timedelta, timezone
import sqlite3
import hashlib
import secrets
import statistics
import threading
import time

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python 3.9+ 內建
    ZoneInfo = None

DEFAULT_PERFORMANCE = {
    "timezone": "Asia/Taipei",
    "rolling_minutes": 5,
    "down_confirm_rounds": 2,
    "loss_warn_pct": 5,
    "loss_crit_pct": 20,
    "latency_warn_ms": 300,
    "latency_crit_ms": 600,
    "jitter_warn_ms": 30,
    "jitter_crit_ms": 75,
    "baseline_days": 28,
    "baseline_warn_ratio": 1.5,
    "baseline_warn_delta_ms": 30,
    "baseline_crit_ratio": 2.0,
    "baseline_crit_delta_ms": 100,
}

DEFAULT_SLA = {
    "profile": "ntt_gin_ip_transit_reference",
    "source_region": "APAC",
    "reference_warn_ratio": 1.10,
    "reference_warn_delta_ms": 20,
    "reference_crit_ratio": 1.25,
    "reference_crit_delta_ms": 50,
    "packet_loss_pct": 0.1,
    "average_jitter_ms": 0.25,
    "maximum_jitter_ms": 10,
    "maximum_jitter_exceed_pct": 0.1,
    "outage_minutes": 15,
    "latency_by_region_ms": {
        "APAC": 95,
        "CHINA": 95,
        "EMEA": 285,
        "AMER": 130,
    },
}

STATE_ORDER = {"nodata": 0, "up": 1, "warning": 2, "critical": 3, "down": 4}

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
    p95_ms REAL,
    jitter_ms REAL,
    max_jitter_ms REAL,
    state TEXT,
    state_reason TEXT DEFAULT '',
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
    jitter_ms REAL,
    max_jitter_ms REAL,
    warning_minutes INTEGER NOT NULL DEFAULT 0,
    critical_minutes INTEGER NOT NULL DEFAULT 0,
    down_minutes INTEGER NOT NULL DEFAULT 0,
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
    jitter_ms REAL,
    max_jitter_ms REAL,
    warning_minutes INTEGER NOT NULL DEFAULT 0,
    critical_minutes INTEGER NOT NULL DEFAULT 0,
    down_minutes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (target_id, ts)
);
CREATE TABLE IF NOT EXISTS availability_hourly (
    target_id INTEGER NOT NULL,
    hour_ts INTEGER NOT NULL,
    measured_minutes INTEGER NOT NULL DEFAULT 0,
    up_minutes INTEGER NOT NULL DEFAULT 0,
    warning_minutes INTEGER NOT NULL DEFAULT 0,
    critical_minutes INTEGER NOT NULL DEFAULT 0,
    down_minutes INTEGER NOT NULL DEFAULT 0,
    nodata_minutes INTEGER NOT NULL DEFAULT 0,
    sent_packets INTEGER NOT NULL DEFAULT 0,
    received_packets INTEGER NOT NULL DEFAULT 0,
    latency_sum_ms REAL NOT NULL DEFAULT 0,
    latency_samples INTEGER NOT NULL DEFAULT 0,
    jitter_sum_ms REAL NOT NULL DEFAULT 0,
    jitter_samples INTEGER NOT NULL DEFAULT 0,
    jitter_over_10ms_minutes INTEGER NOT NULL DEFAULT 0,
    incident_count INTEGER NOT NULL DEFAULT 0,
    longest_down_minutes INTEGER NOT NULL DEFAULT 0,
    quality TEXT NOT NULL DEFAULT 'exact',
    PRIMARY KEY (target_id, hour_ts)
);
CREATE TABLE IF NOT EXISTS availability_daily (
    target_id INTEGER NOT NULL,
    day TEXT NOT NULL,
    measured_minutes INTEGER NOT NULL DEFAULT 0,
    up_minutes INTEGER NOT NULL DEFAULT 0,
    warning_minutes INTEGER NOT NULL DEFAULT 0,
    critical_minutes INTEGER NOT NULL DEFAULT 0,
    down_minutes INTEGER NOT NULL DEFAULT 0,
    nodata_minutes INTEGER NOT NULL DEFAULT 0,
    sent_packets INTEGER NOT NULL DEFAULT 0,
    received_packets INTEGER NOT NULL DEFAULT 0,
    latency_sum_ms REAL NOT NULL DEFAULT 0,
    latency_samples INTEGER NOT NULL DEFAULT 0,
    jitter_sum_ms REAL NOT NULL DEFAULT 0,
    jitter_samples INTEGER NOT NULL DEFAULT 0,
    jitter_over_10ms_minutes INTEGER NOT NULL DEFAULT 0,
    incident_count INTEGER NOT NULL DEFAULT 0,
    longest_down_minutes INTEGER NOT NULL DEFAULT 0,
    quality TEXT NOT NULL DEFAULT 'exact',
    PRIMARY KEY (target_id, day)
);
CREATE TABLE IF NOT EXISTS site_availability_daily (
    site_key TEXT NOT NULL,
    region_tag TEXT DEFAULT '',
    site TEXT DEFAULT '',
    day TEXT NOT NULL,
    measured_minutes INTEGER NOT NULL DEFAULT 0,
    up_minutes INTEGER NOT NULL DEFAULT 0,
    degraded_minutes INTEGER NOT NULL DEFAULT 0,
    down_minutes INTEGER NOT NULL DEFAULT 0,
    quality TEXT NOT NULL DEFAULT 'exact',
    PRIMARY KEY (site_key, day)
);
CREATE TABLE IF NOT EXISTS performance_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id INTEGER NOT NULL,
    start_ts INTEGER NOT NULL,
    end_ts INTEGER,
    peak_state TEXT NOT NULL,
    reason TEXT DEFAULT '',
    peak_latency_ms REAL,
    peak_loss_pct REAL,
    peak_jitter_ms REAL,
    baseline_median_ms REAL,
    baseline_p95_ms REAL,
    message TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS processed_rounds (
    ts INTEGER PRIMARY KEY,
    processed_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT, target_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', severity TEXT NOT NULL DEFAULT 'critical',
    start_ts INTEGER NOT NULL, closed_ts INTEGER, last_down_ts INTEGER,
    recovered_since INTEGER, flap_count INTEGER NOT NULL DEFAULT 1,
    down_minutes INTEGER NOT NULL DEFAULT 0, cause TEXT DEFAULT '未知',
    ticket_number TEXT DEFAULT '', count_sla INTEGER NOT NULL DEFAULT 1,
    note TEXT DEFAULT '', updated_by TEXT DEFAULT '', updated_at INTEGER);
CREATE INDEX IF NOT EXISTS idx_incidents_target_status ON incidents(target_id,status);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'viewer',
    enabled INTEGER NOT NULL DEFAULT 1, last_login INTEGER,
    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, role TEXT NOT NULL,
    expires_at INTEGER NOT NULL, created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples_1min(ts);
CREATE INDEX IF NOT EXISTS idx_agg5_ts ON agg_5min(ts);
CREATE INDEX IF NOT EXISTS idx_agg1h_ts ON agg_1hour(ts);
CREATE INDEX IF NOT EXISTS idx_avail_hourly_ts ON availability_hourly(hour_ts);
CREATE INDEX IF NOT EXISTS idx_avail_daily_day ON availability_daily(day);
CREATE INDEX IF NOT EXISTS idx_events_target_start
    ON performance_events(target_id, start_ts);
"""


def _percentile(values, pct):
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * pct / 100.0
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


class Storage:
    def __init__(self, db_path, cfg=None):
        self.db_path = db_path
        cfg = cfg or {}
        self.performance_cfg = dict(DEFAULT_PERFORMANCE)
        # 相容舊 threshold：新 performance 未設定時沿用舊 latency 門檻。
        old_threshold = cfg.get("threshold") or {}
        if "latency_warn_ms" in old_threshold:
            self.performance_cfg["latency_warn_ms"] = old_threshold["latency_warn_ms"]
        if "latency_crit_ms" in old_threshold:
            self.performance_cfg["latency_crit_ms"] = old_threshold["latency_crit_ms"]
        self.performance_cfg.update(cfg.get("performance") or {})
        self.sla_cfg = dict(DEFAULT_SLA)
        self.sla_cfg.update(cfg.get("sla") or {})
        if isinstance(self.sla_cfg.get("latency_by_region_ms"), dict):
            merged = dict(DEFAULT_SLA["latency_by_region_ms"])
            merged.update(self.sla_cfg["latency_by_region_ms"])
            self.sla_cfg["latency_by_region_ms"] = merged
        self._baseline_cache = {}
        self._baseline_cache_day = None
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
        # v1.8：舊樣本與彙總表補效能欄位。
        sample_cols = {r[1] for r in self._conn.execute(
            "PRAGMA table_info(samples_1min)")}
        for col, ddl in (
                ("p95_ms", "REAL"), ("jitter_ms", "REAL"),
                ("max_jitter_ms", "REAL"), ("state", "TEXT"),
                ("state_reason", "TEXT DEFAULT ''")):
            if col not in sample_cols:
                self._conn.execute(
                    f"ALTER TABLE samples_1min ADD COLUMN {col} {ddl}")
        for table in ("agg_5min", "agg_1hour"):
            agg_cols = {r[1] for r in self._conn.execute(
                f"PRAGMA table_info({table})")}
            for col, ddl in (
                    ("jitter_ms", "REAL"), ("max_jitter_ms", "REAL"),
                    ("warning_minutes", "INTEGER NOT NULL DEFAULT 0"),
                    ("critical_minutes", "INTEGER NOT NULL DEFAULT 0"),
                    ("down_minutes", "INTEGER NOT NULL DEFAULT 0")):
                if col not in agg_cols:
                    self._conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        if "performance_monitored" not in cols:
            self._conn.execute("ALTER TABLE targets ADD COLUMN performance_monitored INTEGER NOT NULL DEFAULT 0")
            self._conn.execute("""UPDATE targets SET performance_monitored=1
                WHERE role IN ('SD-WAN Router','Core Router','Collapsed Core Router')""")
        if "performance_override" not in cols:
            self._conn.execute("ALTER TABLE targets ADD COLUMN performance_override INTEGER NOT NULL DEFAULT 0")
        self._conn.commit()

    def _tz(self):
        name = self.performance_cfg.get("timezone") or "Asia/Taipei"
        if ZoneInfo is not None:
            try:
                return ZoneInfo(name)
            except Exception:
                pass
        return timezone(timedelta(hours=8), name)

    def _local_dt(self, ts):
        return datetime.fromtimestamp(ts, self._tz())

    def _day_str(self, ts):
        return self._local_dt(ts).strftime("%Y-%m-%d")

    def update_config(self, cfg):
        """套用後台覆寫後的即時設定；不保存 token／密碼。"""
        cfg = cfg or {}
        performance = dict(DEFAULT_PERFORMANCE)
        old_threshold = cfg.get("threshold") or {}
        if "latency_warn_ms" in old_threshold:
            performance["latency_warn_ms"] = old_threshold["latency_warn_ms"]
        if "latency_crit_ms" in old_threshold:
            performance["latency_crit_ms"] = old_threshold["latency_crit_ms"]
        performance.update(cfg.get("performance") or {})
        sla = dict(DEFAULT_SLA)
        sla.update(cfg.get("sla") or {})
        if isinstance(sla.get("latency_by_region_ms"), dict):
            merged = dict(DEFAULT_SLA["latency_by_region_ms"])
            merged.update(sla["latency_by_region_ms"])
            sla["latency_by_region_ms"] = merged
        with self._lock:
            if performance != self.performance_cfg:
                self._baseline_cache.clear()
                self._baseline_cache_day = None
            self.performance_cfg = performance
            self.sla_cfg = sla

    # ---------- 後台設定覆寫（敏感值不進 DB） ----------

    def get_setting_overrides(self):
        import json
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value_json FROM app_settings").fetchall()
        out = {}
        for row in rows:
            try:
                out[row["key"]] = json.loads(row["value_json"])
            except (TypeError, ValueError):
                continue
        return out

    def set_setting_overrides(self, values):
        import json
        now = int(time.time())
        with self._lock:
            for key, value in values.items():
                self._conn.execute(
                    """INSERT INTO app_settings(key, value_json, updated_at)
                       VALUES(?,?,?)
                       ON CONFLICT(key) DO UPDATE SET
                         value_json=excluded.value_json,
                         updated_at=excluded.updated_at""",
                    (key, json.dumps(value, ensure_ascii=False), now))
            self._conn.commit()

    def clear_setting_overrides(self, keys=None):
        with self._lock:
            if keys:
                self._conn.executemany(
                    "DELETE FROM app_settings WHERE key=?",
                    [(key,) for key in keys])
            else:
                self._conn.execute(
                    "DELETE FROM app_settings WHERE key NOT LIKE '\\_%' ESCAPE '\\'")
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
            for t in targets:
                perf = 1 if t.get("role") in ("SD-WAN Router", "Core Router", "Collapsed Core Router") else 0
                self._conn.execute("""UPDATE targets SET performance_monitored=?
                    WHERE source=? AND source_id=? AND name=? AND performance_override=0""",
                    (perf, source, str(t.get("source_id", "")), t["name"]))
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

    def set_target_performance(self, target_id, enabled):
        with self._lock:
            self._conn.execute("""UPDATE targets SET performance_monitored=?,
                performance_override=1, updated_at=? WHERE id=?""",
                (1 if enabled else 0, int(time.time()), target_id));self._conn.commit()

    @staticmethod
    def _hash_password(password, salt=None):
        salt = salt or secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200000).hex()
        return f"pbkdf2_sha256$200000${salt}${digest}"

    def list_users(self):
        with self._lock:
            return [dict(r) for r in self._conn.execute(
                "SELECT id,username,role,enabled,last_login,created_at,updated_at FROM users ORDER BY username")]
    def create_user(self, username, password, role):
        if role not in ("admin", "viewer"): raise ValueError("role 必須是 admin/viewer")
        if len(password) < 8: raise ValueError("密碼至少 8 碼")
        now=int(time.time())
        with self._lock:
            cur=self._conn.execute("""INSERT INTO users(username,password_hash,role,enabled,created_at,updated_at)
                VALUES(?,?,?,1,?,?)""",(username,self._hash_password(password),role,now,now));self._conn.commit();return cur.lastrowid
    def update_user(self, user_id, role=None, enabled=None, password=None):
        with self._lock:
            row=self._conn.execute("SELECT username FROM users WHERE id=?",(user_id,)).fetchone()
            if not row: raise ValueError("找不到 user")
            if role is not None:
                if role not in ("admin","viewer"): raise ValueError("role 必須是 admin/viewer")
                self._conn.execute("UPDATE users SET role=? WHERE id=?",(role,user_id))
            if enabled is not None:
                self._conn.execute("UPDATE users SET enabled=? WHERE id=?",(1 if enabled else 0,user_id))
                if not enabled: self._conn.execute("DELETE FROM sessions WHERE username=?",(row["username"],))
            if password:
                if len(password)<8: raise ValueError("密碼至少 8 碼")
                self._conn.execute("UPDATE users SET password_hash=? WHERE id=?",(self._hash_password(password),user_id))
                self._conn.execute("DELETE FROM sessions WHERE username=?",(row["username"],))
            self._conn.execute("UPDATE users SET updated_at=? WHERE id=?",(int(time.time()),user_id));self._conn.commit()
    def delete_user(self, user_id):
        with self._lock:
            row=self._conn.execute("SELECT username FROM users WHERE id=?",(user_id,)).fetchone()
            if row: self._conn.execute("DELETE FROM sessions WHERE username=?",(row["username"],))
            self._conn.execute("DELETE FROM users WHERE id=?",(user_id,));self._conn.commit()
    def authenticate_user(self, username, password):
        with self._lock:
            row=self._conn.execute("SELECT * FROM users WHERE username=? AND enabled=1",(username,)).fetchone()
            if not row: return None
            try:
                _a,_i,salt,_d=row["password_hash"].split("$",3)
                ok=secrets.compare_digest(self._hash_password(password,salt),row["password_hash"])
            except Exception: ok=False
            if not ok: return None
            self._conn.execute("UPDATE users SET last_login=? WHERE id=?",(int(time.time()),row["id"]));self._conn.commit()
            return {"username":row["username"],"role":row["role"]}
    def create_session(self, username, role):
        token=secrets.token_urlsafe(32);now=int(time.time())
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE expires_at<?",(now,))
            self._conn.execute("INSERT INTO sessions VALUES(?,?,?,?,?)",
                (hashlib.sha256(token.encode()).hexdigest(),username,role,now+7*86400,now));self._conn.commit()
        return token
    def get_session(self, token):
        if not token: return None
        with self._lock:
            row=self._conn.execute("SELECT username,role,expires_at FROM sessions WHERE token_hash=?",
                (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            if not row or row["expires_at"]<int(time.time()): return None
            return dict(row)
    def delete_session(self, token):
        if token:
            with self._lock:
                self._conn.execute("DELETE FROM sessions WHERE token_hash=?",
                    (hashlib.sha256(token.encode()).hexdigest(),));self._conn.commit()

    def delete_target(self, target_id):
        """刪除 target 與其量測歷史（僅供後台手動刪除）。"""
        with self._lock:
            for table in ("samples_1min", "agg_5min", "agg_1hour",
                          "availability_hourly", "availability_daily",
                          "performance_events"):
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
            diffs = [abs(b - a) for a, b in zip(lat, lat[1:])]
            rows.append((
                r["target_id"], ts,
                statistics.median(lat) if lat else None,
                min(lat) if lat else None,
                max(lat) if lat else None,
                sum(lat) / len(lat) if lat else None,
                loss, sent, received,
                tcp_values[0] if tcp_values else None,
                _percentile(lat, 95),
                sum(diffs) / len(diffs) if diffs else None,
                max(diffs) if diffs else None,
            ))
        with self._lock:
            self._conn.executemany(
                """INSERT OR REPLACE INTO samples_1min
                   (target_id, ts, median_ms, min_ms, max_ms, avg_ms,
                    loss_pct, sent, received, tcp_ms, p95_ms,
                    jitter_ms, max_jitter_ms, state, state_reason)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,'')""",
                rows,
            )
            self._conn.commit()
        return ts

    # ---------- v1.8 Performance 判定 / Availability ----------

    def _sla_path_locked(self, target):
        """依來源區域與設備區域回傳 NTT-GIN IP Transit 路徑參考。"""
        if not target:
            return None
        source = str(self.sla_cfg.get("source_region") or "APAC").upper()
        region = self._region_group(dict(target))
        ceilings = self.sla_cfg.get("latency_by_region_ms") or {}
        cap = ceilings.get(region)
        if cap is None:
            return None
        path_names = {
            "APAC": "Intra Asia", "CHINA": "Intra Asia",
            "EMEA": "Asia to Europe", "AMER": "Trans-Pacific",
        }
        warn = max(cap * float(self.sla_cfg.get("reference_warn_ratio") or 1.10),
                   cap + float(self.sla_cfg.get("reference_warn_delta_ms") or 20))
        crit = max(cap * float(self.sla_cfg.get("reference_crit_ratio") or 1.25),
                   cap + float(self.sla_cfg.get("reference_crit_delta_ms") or 50))
        return {
            "source_region": source,
            "target_region": region,
            "path": path_names.get(region, region),
            "reference_ms": float(cap),
            "warn_ms": warn,
            "crit_ms": crit,
        }

    def _preload_baselines_locked(self, ts):
        """一次批次計算全部設備 baseline，避免回填時逐台逐小時掃 DB。"""
        cfg = self.performance_cfg
        days = int(cfg.get("baseline_days") or 28)
        grouped = {}
        rows = self._conn.execute(
            """SELECT target_id, ts, median_ms FROM agg_5min
               WHERE ts>=? AND ts<? AND median_ms IS NOT NULL""",
            (ts - days * 86400, ts - 86400)).fetchall()
        for row in rows:
            local = self._local_dt(row["ts"])
            day_type = "weekend" if local.weekday() >= 5 else "weekday"
            # 同時間 baseline 使用目標小時 ±1，因此每筆資料貢獻三個小時桶。
            for hour in ((local.hour - 1) % 24, local.hour,
                         (local.hour + 1) % 24):
                grouped.setdefault(
                    (row["target_id"], day_type, hour), []).append(
                        row["median_ms"])
        self._baseline_cache = {}
        for (target_id, day_type, hour), values in grouped.items():
            if len(values) >= 30:
                self._baseline_cache[(target_id, day_type, hour)] = {
                    "median_ms": statistics.median(values),
                    "p95_ms": _percentile(values, 95),
                    "samples": len(values),
                    "day_type": day_type,
                    "hour": hour,
                }
        self._baseline_cache_day = self._local_dt(ts).strftime("%Y-%m-%d")

    def _baseline_locked(self, target_id, ts):
        local = self._local_dt(ts)
        day = local.strftime("%Y-%m-%d")
        if self._baseline_cache_day != day:
            self._preload_baselines_locked(int(time.time()))
        day_type = "weekend" if local.weekday() >= 5 else "weekday"
        return self._baseline_cache.get((target_id, day_type, local.hour))

    def baseline(self, target_id, ts=None):
        with self._lock:
            return self._baseline_locked(target_id, int(ts or time.time()))

    def _classify_sample_locked(self, sample):
        cfg = self.performance_cfg
        target_id = sample["target_id"]
        ts = sample["ts"]
        rolling = max(1, int(cfg.get("rolling_minutes") or 5))
        recent = self._conn.execute(
            """SELECT * FROM samples_1min
               WHERE target_id=? AND ts<=? AND ts>?
               ORDER BY ts DESC LIMIT ?""",
            (target_id, ts, ts - rolling * 60, rolling),
        ).fetchall()
        recent = list(reversed(recent))
        baseline = self._baseline_locked(target_id, ts)
        target = self._conn.execute(
            "SELECT * FROM targets WHERE id=?", (target_id,)).fetchone()
        sla_path = self._sla_path_locked(target)
        notes = []
        reasons = []
        state = "up"

        def raise_state(new_state, reason):
            nonlocal state
            if STATE_ORDER[new_state] > STATE_ORDER[state]:
                state = new_state
            reasons.append(reason)

        if sample["received"] == 0:
            confirm = max(1, int(cfg.get("down_confirm_rounds") or 2))
            previous = self._conn.execute(
                """SELECT received FROM samples_1min
                   WHERE target_id=? AND ts<=?
                   ORDER BY ts DESC LIMIT ?""",
                (target_id, ts, confirm),
            ).fetchall()
            consecutive = 0
            for row in previous:
                if row["received"] == 0:
                    consecutive += 1
                else:
                    break
            if consecutive >= confirm:
                raise_state("down", f"連續 {consecutive} 輪 100% 掉包")
            else:
                raise_state("critical", "本輪 100% 掉包，等待下一輪確認")
            return state, "；".join(reasons), baseline

        sent = sum(r["sent"] for r in recent)
        received = sum(r["received"] for r in recent)
        rolling_loss = 100.0 * (sent - received) / sent if sent else 0
        medians = [r["median_ms"] for r in recent if r["median_ms"] is not None]
        rolling_median = statistics.median(medians) if medians else None
        jitters = [r["jitter_ms"] for r in recent if r["jitter_ms"] is not None]
        rolling_jitter = statistics.median(jitters) if jitters else None

        if rolling_loss >= float(cfg["loss_crit_pct"]):
            raise_state(
                "critical",
                f"最近 {rolling} 分鐘掉包 {rolling_loss:.1f}% ≥ {cfg['loss_crit_pct']}%")
        elif rolling_loss >= float(cfg["loss_warn_pct"]):
            raise_state(
                "warning",
                f"最近 {rolling} 分鐘掉包 {rolling_loss:.1f}% ≥ {cfg['loss_warn_pct']}%")

        if rolling_median is not None:
            needed = min(3, len(medians))
            # 軌道 A：NTT-GIN IP Transit 同區／跨區路徑參考。
            # 端到端量測包含 access/Branch overhead，因此以 cap+headroom 判定；
            # 例如 Asia→Europe cap 285ms，Warning 約 314ms、Critical 約 356ms。
            if sla_path:
                warn_hits = sum(1 for v in medians if v > sla_path["warn_ms"])
                crit_hits = sum(1 for v in medians if v > sla_path["crit_ms"])
                if rolling_median > sla_path["crit_ms"] and crit_hits >= needed:
                    raise_state(
                        "critical",
                        f"[路徑門檻] 延遲 {rolling_median:.1f} ms，"
                        f"超過 Critical 門檻 {sla_path['crit_ms']:.0f} ms")
                elif rolling_median > sla_path["warn_ms"] and warn_hits >= needed and (
                        not baseline or rolling_median > baseline["p95_ms"]):
                    raise_state(
                        "warning",
                        f"[路徑門檻] 延遲 {rolling_median:.1f} ms，"
                        f"超過 Warning 門檻 {sla_path['warn_ms']:.0f} ms")
                elif rolling_median > sla_path["reference_ms"]:
                    notes.append(
                        f"[路徑門檻] 延遲 {rolling_median:.1f} ms "
                        "偏高，但未達營運告警門檻")
            else:
                # 無路徑對照（Cloud/Others）才退回全域延遲門檻。
                if rolling_median >= float(cfg["latency_crit_ms"]):
                    raise_state(
                        "critical",
                        f"[絕對門檻] 最近 {rolling} 分鐘延遲中位數 "
                        f"{rolling_median:.1f} ms ≥ {cfg['latency_crit_ms']} ms")
                elif rolling_median >= float(cfg["latency_warn_ms"]):
                    raise_state(
                        "warning",
                        f"[絕對門檻] 最近 {rolling} 分鐘延遲中位數 "
                        f"{rolling_median:.1f} ms ≥ {cfg['latency_warn_ms']} ms")
            if sla_path and rolling_median >= float(cfg["latency_crit_ms"]):
                raise_state(
                    "critical",
                    f"[絕對門檻] 延遲 {rolling_median:.1f} ms ≥ "
                    f"{cfg['latency_crit_ms']} ms")

        # 軌道 B：每台設備自己的同時間觀測 baseline（P95）。
        if baseline and rolling_median is not None:
            warn_threshold = max(
                baseline["p95_ms"] * float(cfg["baseline_warn_ratio"]),
                baseline["median_ms"] + float(cfg["baseline_warn_delta_ms"]))
            crit_threshold = max(
                baseline["p95_ms"] * float(cfg["baseline_crit_ratio"]),
                baseline["median_ms"] + float(cfg["baseline_crit_delta_ms"]))
            warn_hits = sum(1 for value in medians if value > warn_threshold)
            crit_hits = sum(1 for value in medians if value > crit_threshold)
            needed = min(3, len(medians))
            if rolling_median > crit_threshold and crit_hits >= needed:
                raise_state(
                    "critical",
                    f"[觀測Baseline] 延遲 {rolling_median:.1f} ms，嚴重高於"
                    f"同時間 baseline P95 {baseline['p95_ms']:.1f} ms")
            elif rolling_median > warn_threshold and warn_hits >= needed:
                raise_state(
                    "warning",
                    f"[觀測Baseline] 延遲 {rolling_median:.1f} ms，高於"
                    f"同時間 baseline P95 {baseline['p95_ms']:.1f} ms")

        if state == "up" and not notes:
            reasons.append("路徑門檻與觀測 baseline 均在正常範圍內")
        return state, "；".join(reasons + notes), baseline

    def _increment_availability_locked(self, sample, state):
        ts = sample["ts"]
        day = self._day_str(ts)
        hour_ts = ts - ts % 3600
        previous = self._conn.execute(
            """SELECT state FROM samples_1min
               WHERE target_id=? AND ts<? ORDER BY ts DESC LIMIT 1""",
            (sample["target_id"], ts),
        ).fetchone()
        incident = 1 if state == "down" and (
            not previous or previous["state"] != "down") else 0
        streak = 0
        if state == "down":
            rows = self._conn.execute(
                """SELECT state FROM samples_1min
                   WHERE target_id=? AND ts<=? ORDER BY ts DESC LIMIT 10080""",
                (sample["target_id"], ts),
            ).fetchall()
            for row in rows:
                if row["state"] == "down":
                    streak += 1
                else:
                    break
        latency_sum = (sample["avg_ms"] or 0) * sample["received"]
        jitter_observations = max(sample["received"] - 1, 0)
        jitter_sum = (sample["jitter_ms"] or 0) * jitter_observations
        jitter_over = 1 if (sample["max_jitter_ms"] or 0) > float(
            self.sla_cfg.get("maximum_jitter_ms") or 10) else 0
        values = {
            "measured_minutes": 1,
            "up_minutes": 1 if state == "up" else 0,
            "warning_minutes": 1 if state == "warning" else 0,
            "critical_minutes": 1 if state == "critical" else 0,
            "down_minutes": 1 if state == "down" else 0,
            "nodata_minutes": 0,
            "sent_packets": sample["sent"],
            "received_packets": sample["received"],
            "latency_sum_ms": latency_sum,
            "latency_samples": sample["received"],
            "jitter_sum_ms": jitter_sum,
            "jitter_samples": jitter_observations,
            "jitter_over_10ms_minutes": jitter_over,
            "incident_count": incident,
            "longest_down_minutes": streak,
        }
        columns = list(values)
        for table, key_column, key_value in (
                ("availability_hourly", "hour_ts", hour_ts),
                ("availability_daily", "day", day)):
            insert_columns = ["target_id", key_column] + columns + ["quality"]
            placeholders = ",".join("?" for _ in insert_columns)
            updates = []
            for column in columns:
                if column == "longest_down_minutes":
                    updates.append(
                        f"{column}=MAX({column}, excluded.{column})")
                else:
                    updates.append(f"{column}={column}+excluded.{column}")
            self._conn.execute(
                f"""INSERT INTO {table}({','.join(insert_columns)})
                    VALUES({placeholders})
                    ON CONFLICT(target_id,{key_column}) DO UPDATE SET
                    {','.join(updates)}, quality='exact'""",
                [sample["target_id"], key_value]
                + [values[column] for column in columns] + ["exact"])

    def _update_event_locked(self, sample, state, reason, baseline):
        target_id = sample["target_id"]
        ts = sample["ts"]
        open_event = self._conn.execute(
            """SELECT * FROM performance_events
               WHERE target_id=? AND end_ts IS NULL
               ORDER BY start_ts DESC LIMIT 1""",
            (target_id,),
        ).fetchone()
        if state == "up":
            if open_event:
                self._conn.execute(
                    "UPDATE performance_events SET end_ts=? WHERE id=?",
                    (ts, open_event["id"]))
            return
        peak_latency = sample["median_ms"]
        peak_loss = sample["loss_pct"]
        peak_jitter = sample["jitter_ms"]
        if open_event:
            peak_state = max(
                (open_event["peak_state"], state),
                key=lambda value: STATE_ORDER.get(value, 0))
            self._conn.execute(
                """UPDATE performance_events SET peak_state=?, reason=?,
                   peak_latency_ms=MAX(COALESCE(peak_latency_ms,0), COALESCE(?,0)),
                   peak_loss_pct=MAX(COALESCE(peak_loss_pct,0), COALESCE(?,0)),
                   peak_jitter_ms=MAX(COALESCE(peak_jitter_ms,0), COALESCE(?,0)),
                   baseline_median_ms=COALESCE(baseline_median_ms, ?),
                   baseline_p95_ms=COALESCE(baseline_p95_ms, ?),
                   message=? WHERE id=?""",
                (peak_state, reason, peak_latency, peak_loss, peak_jitter,
                 baseline["median_ms"] if baseline else None,
                 baseline["p95_ms"] if baseline else None,
                 reason, open_event["id"]))
        else:
            self._conn.execute(
                """INSERT INTO performance_events
                   (target_id,start_ts,end_ts,peak_state,reason,
                    peak_latency_ms,peak_loss_pct,peak_jitter_ms,
                    baseline_median_ms,baseline_p95_ms,message)
                   VALUES(?,?,NULL,?,?,?,?,?,?,?,?)""",
                (target_id, ts, state, reason, peak_latency, peak_loss,
                 peak_jitter,
                 baseline["median_ms"] if baseline else None,
                 baseline["p95_ms"] if baseline else None,
                 reason))

    def classify_round(self, ts):
        """判定一輪狀態並累計 Availability；同一輪重跑不重複計數。"""
        ts = int(ts)
        ts -= ts % 60
        with self._lock:
            already = self._conn.execute(
                "SELECT ts FROM processed_rounds WHERE ts=?", (ts,)).fetchone()
            samples = self._conn.execute(
                "SELECT * FROM samples_1min WHERE ts=? ORDER BY target_id",
                (ts,)).fetchall()
            counts = {}
            classified = []
            for sample in samples:
                state, reason, baseline = self._classify_sample_locked(sample)
                self._conn.execute(
                    "UPDATE samples_1min SET state=?, state_reason=? "
                    "WHERE target_id=? AND ts=?",
                    (state, reason, sample["target_id"], ts))
                counts[state] = counts.get(state, 0) + 1
                classified.append((sample, state, reason, baseline))
            if not already:
                for sample, state, reason, baseline in classified:
                    self._increment_availability_locked(sample, state)
                    self._update_event_locked(sample, state, reason, baseline)
                    self._update_incident_locked(sample, state)
                # Site Service Availability：任一設備連得到，Site 不算 Down。
                targets = {
                    row["id"]: row for row in self._conn.execute(
                        "SELECT * FROM targets WHERE enabled=1").fetchall()}
                sites = {}
                for sample, state, _reason, _baseline in classified:
                    target = targets.get(sample["target_id"])
                    if not target:
                        continue
                    region = target["group_region_tag"] or "未分組"
                    site = target["group_site"] or "（未命名 Site）"
                    sites.setdefault((region, site), []).append(state)
                day = self._day_str(ts)
                for (region, site), states in sites.items():
                    if all(state == "down" for state in states):
                        site_state = "down"
                    elif any(state in ("warning", "critical", "down")
                             for state in states):
                        site_state = "degraded"
                    else:
                        site_state = "up"
                    self._conn.execute(
                        """INSERT INTO site_availability_daily
                           (site_key,region_tag,site,day,measured_minutes,
                            up_minutes,degraded_minutes,down_minutes,quality)
                           VALUES(?,?,?,?,1,?,?,?,'exact')
                           ON CONFLICT(site_key,day) DO UPDATE SET
                             measured_minutes=measured_minutes+1,
                             up_minutes=up_minutes+excluded.up_minutes,
                             degraded_minutes=degraded_minutes+excluded.degraded_minutes,
                             down_minutes=down_minutes+excluded.down_minutes,
                             quality='exact'""",
                        (f"{region}|{site}", region, site, day,
                         1 if site_state == "up" else 0,
                         1 if site_state == "degraded" else 0,
                         1 if site_state == "down" else 0))
                self._conn.execute(
                    "INSERT INTO processed_rounds(ts,processed_at) VALUES(?,?)",
                    (ts, int(time.time())))
            self._conn.commit()
            return counts

    def _update_incident_locked(self, sample, state):
        ts = sample["ts"]; tid = sample["target_id"]
        row = self._conn.execute("""SELECT * FROM incidents WHERE target_id=?
            AND status IN ('open','recovering') ORDER BY id DESC LIMIT 1""", (tid,)).fetchone()
        if state == "down":
            if row:
                flap = row["flap_count"] + (1 if row["status"] == "recovering" else 0)
                self._conn.execute("""UPDATE incidents SET status='open',last_down_ts=?,
                    recovered_since=NULL,flap_count=?,down_minutes=down_minutes+1 WHERE id=?""",
                    (ts, flap, row["id"]))
            else:
                self._conn.execute("""INSERT INTO incidents(target_id,status,start_ts,last_down_ts,down_minutes)
                    VALUES(?,'open',?,?,1)""", (tid, ts, ts))
        elif row:
            if row["status"] == "open":
                self._conn.execute("""UPDATE incidents SET status='recovering',recovered_since=? WHERE id=?""", (ts, row["id"]))
            elif row["recovered_since"] and ts - row["recovered_since"] >= 1800:
                self._conn.execute("""UPDATE incidents SET status='closed',closed_ts=? WHERE id=?""",
                    (row["recovered_since"] + 1800, row["id"]))
    def _seed_open_incidents_locked(self):
        rows = self._conn.execute("""SELECT t.id,s.ts FROM targets t
            JOIN samples_1min s ON s.target_id=t.id AND s.ts=(
              SELECT MAX(ts) FROM samples_1min WHERE target_id=t.id)
            WHERE t.enabled=1 AND s.state='down' AND NOT EXISTS(
              SELECT 1 FROM incidents i WHERE i.target_id=t.id
              AND i.status IN ('open','recovering'))""").fetchall()
        for row in rows:
            ev = self._conn.execute("""SELECT start_ts FROM performance_events
                WHERE target_id=? AND peak_state='down' AND end_ts IS NULL
                ORDER BY start_ts DESC LIMIT 1""", (row["id"],)).fetchone()
            start = ev["start_ts"] if ev else row["ts"]
            self._conn.execute("""INSERT INTO incidents(target_id,status,start_ts,last_down_ts,down_minutes)
                VALUES(?,'open',?,?,?)""", (row["id"], start, row["ts"], max(1,(row["ts"]-start)//60)))
        if rows: self._conn.commit()
    def list_incidents(self, status="all", limit=500):
        sql = """SELECT i.*,t.name,t.group_site,t.group_region_tag,t.role
                 FROM incidents i JOIN targets t ON t.id=i.target_id"""
        args=[]
        if status != "all": sql += " WHERE i.status=?"; args.append(status)
        sql += " ORDER BY i.start_ts DESC LIMIT ?"; args.append(limit)
        with self._lock:
            self._seed_open_incidents_locked()
            return [dict(r) for r in self._conn.execute(sql,args)]
    def update_incident(self, incident_id, cause, ticket_number, count_sla, note, updated_by):
        with self._lock:
            self._conn.execute("""UPDATE incidents SET cause=?,ticket_number=?,count_sla=?,note=?,
                updated_by=?,updated_at=? WHERE id=?""",
                (cause,ticket_number,1 if count_sla else 0,note,updated_by,int(time.time()),incident_id));self._conn.commit()
    def backfill_availability(self):
        """回填尚在 1 分鐘保留期內的狀態；更舊彙總以 approx 補每日計數。"""
        with self._lock:
            timestamps = [row["ts"] for row in self._conn.execute(
                """SELECT DISTINCT s.ts FROM samples_1min s
                   LEFT JOIN processed_rounds p ON p.ts=s.ts
                   WHERE p.ts IS NULL ORDER BY s.ts""").fetchall()]
        for ts in timestamps:
            self.classify_round(ts)

        cfg = self.performance_cfg
        approx_rows = 0
        with self._lock:
            earliest_sample = self._conn.execute(
                "SELECT MIN(ts) AS ts FROM samples_1min").fetchone()["ts"]
            sources = []
            if earliest_sample is not None:
                sources.append(("agg_5min", earliest_sample))
                earliest_agg5 = self._conn.execute(
                    "SELECT MIN(ts) AS ts FROM agg_5min").fetchone()["ts"]
                if earliest_agg5 is not None:
                    sources.append(("agg_1hour", earliest_agg5))
            for table, before_ts in sources:
                rows = self._conn.execute(
                    f"SELECT * FROM {table} WHERE ts<? ORDER BY target_id,ts",
                    (before_ts,)).fetchall()
                grouped = {}
                for row in rows:
                    key = (row["target_id"], self._day_str(row["ts"]))
                    item = grouped.setdefault(key, {
                        "measured_minutes": 0, "up_minutes": 0,
                        "warning_minutes": 0, "critical_minutes": 0,
                        "down_minutes": 0, "sent_packets": 0,
                        "received_packets": 0, "latency_sum_ms": 0,
                        "latency_samples": 0, "jitter_sum_ms": 0,
                        "jitter_samples": 0, "jitter_over_10ms_minutes": 0,
                    })
                    minutes = max(int(row["rounds"] or 0), 0)
                    if not minutes:
                        continue
                    if row["median_ms"] is None:
                        state = "down"
                    elif (row["loss_pct"] >= float(cfg["loss_crit_pct"]) or
                          row["median_ms"] >= float(cfg["latency_crit_ms"])):
                        state = "critical"
                    elif (row["loss_pct"] >= float(cfg["loss_warn_pct"]) or
                          row["median_ms"] >= float(cfg["latency_warn_ms"])):
                        state = "warning"
                    else:
                        state = "up"
                    item["measured_minutes"] += minutes
                    item[f"{state}_minutes"] += minutes
                    # 舊彙總沒有封包數；以每分鐘 5 包近似，quality 會標 approx。
                    sent = minutes * 5
                    received = round(sent * (100 - row["loss_pct"]) / 100)
                    item["sent_packets"] += sent
                    item["received_packets"] += received
                    if row["avg_ms"] is not None and received:
                        item["latency_sum_ms"] += row["avg_ms"] * received
                        item["latency_samples"] += received
                    if row["jitter_ms"] is not None:
                        item["jitter_sum_ms"] += row["jitter_ms"] * minutes
                        item["jitter_samples"] += minutes
                    if (row["max_jitter_ms"] or 0) > 10:
                        item["jitter_over_10ms_minutes"] += minutes
                for (target_id, day), item in grouped.items():
                    existing = self._conn.execute(
                        """SELECT quality FROM availability_daily
                           WHERE target_id=? AND day=?""",
                        (target_id, day)).fetchone()
                    if existing and existing["quality"] == "exact":
                        continue
                    columns = list(item)
                    self._conn.execute(
                        f"""INSERT INTO availability_daily
                            (target_id,day,{','.join(columns)},quality)
                            VALUES(?,?{''.join(',?' for _ in columns)},'approx')
                            ON CONFLICT(target_id,day) DO UPDATE SET
                            {','.join(f'{c}=excluded.{c}' for c in columns)},
                            quality='approx'""",
                        [target_id, day] + [item[c] for c in columns])
                    approx_rows += 1
            self._conn.commit()
        return {"exact_rounds": len(timestamps), "approx_daily_rows": approx_rows}

    def _aggregate(self, src_table, dst_table, bucket_seconds, since_ts):
        """把 src 彙總進 dst（bucket 對齊）。只處理已結束的 bucket。"""
        now_bucket = int(time.time()) // bucket_seconds * bucket_seconds
        with self._lock:
            extra = ("jitter_ms, max_jitter_ms, state"
                     if src_table == "samples_1min" else
                     "rounds, jitter_ms, max_jitter_ms, warning_minutes, "
                     "critical_minutes, down_minutes")
            rows = self._conn.execute(
                f"""SELECT target_id, ts, median_ms, min_ms, max_ms, avg_ms,
                           loss_pct, {extra}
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
                jitters = [i["jitter_ms"] for i in items
                           if i["jitter_ms"] is not None]
                max_jitters = [i["max_jitter_ms"] for i in items
                               if i["max_jitter_ms"] is not None]
                if src_table == "samples_1min":
                    warning_minutes = sum(
                        1 for i in items if i["state"] == "warning")
                    critical_minutes = sum(
                        1 for i in items if i["state"] == "critical")
                    down_minutes = sum(
                        1 for i in items if i["state"] == "down")
                    rounds = len(items)
                else:
                    warning_minutes = sum(i["warning_minutes"] or 0 for i in items)
                    critical_minutes = sum(i["critical_minutes"] or 0 for i in items)
                    down_minutes = sum(i["down_minutes"] or 0 for i in items)
                    # agg_5min 的 rounds 是實際量測分鐘數，不等於 bucket 數。
                    rounds = sum(i["rounds"] or 0 for i in items) \
                        if "rounds" in items[0].keys() else len(items)
                out.append((
                    tid, b,
                    statistics.median(medians) if medians else None,
                    min(mins) if mins else None,
                    max(maxs) if maxs else None,
                    sum(avgs) / len(avgs) if avgs else None,
                    sum(i["loss_pct"] for i in items) / len(items),
                    rounds,
                    sum(jitters) / len(jitters) if jitters else None,
                    max(max_jitters) if max_jitters else None,
                    warning_minutes, critical_minutes, down_minutes,
                ))
            self._conn.executemany(
                f"""INSERT OR REPLACE INTO {dst_table}
                    (target_id, ts, median_ms, min_ms, max_ms, avg_ms,
                     loss_pct, rounds, jitter_ms, max_jitter_ms,
                     warning_minutes, critical_minutes, down_minutes)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
            self._conn.execute(
                "DELETE FROM availability_hourly WHERE hour_ts < ?",
                (now - max(retention["agg_1hour_days"], 730) * 86400,),
            )
            self._conn.execute(
                "DELETE FROM processed_rounds WHERE ts < ?",
                (now - 90 * 86400,),
            )
            self._conn.commit()

    # ---------- queries for dashboard ----------

    @staticmethod
    def _empty_counters():
        return {
            "measured_minutes": 0, "up_minutes": 0, "warning_minutes": 0,
            "critical_minutes": 0, "down_minutes": 0, "nodata_minutes": 0,
            "sent_packets": 0, "received_packets": 0,
            "latency_sum_ms": 0.0, "latency_samples": 0,
            "jitter_sum_ms": 0.0, "jitter_samples": 0,
            "jitter_over_10ms_minutes": 0, "incident_count": 0,
            "longest_down_minutes": 0, "quality": "exact",
        }

    @classmethod
    def _add_counters(cls, dst, src):
        for key, value in src.items():
            if key == "quality":
                if value == "approx":
                    dst["quality"] = "approx"
            elif key == "longest_down_minutes":
                dst[key] = max(dst[key], value or 0)
            elif key in dst:
                dst[key] += value or 0
        return dst

    @staticmethod
    def _availability_metrics(counters):
        measured = counters.get("measured_minutes") or 0
        available = sum(counters.get(k) or 0 for k in
                        ("up_minutes", "warning_minutes", "critical_minutes"))
        result = dict(counters)
        result["availability_pct"] = (
            100.0 * available / measured if measured else None)
        result["healthy_pct"] = (
            100.0 * (counters.get("up_minutes") or 0) / measured
            if measured else None)
        result["degraded_pct"] = (
            100.0 * ((counters.get("warning_minutes") or 0) +
                     (counters.get("critical_minutes") or 0)) / measured
            if measured else None)
        result["downtime_minutes"] = counters.get("down_minutes") or 0
        sent = counters.get("sent_packets") or 0
        received = counters.get("received_packets") or 0
        result["packet_loss_pct"] = (
            100.0 * (sent - received) / sent if sent else None)
        result["avg_latency_ms"] = (
            counters["latency_sum_ms"] / counters["latency_samples"]
            if counters.get("latency_samples") else None)
        result["avg_jitter_ms"] = (
            counters["jitter_sum_ms"] / counters["jitter_samples"]
            if counters.get("jitter_samples") else None)
        result["jitter_over_pct"] = (
            100.0 * counters["jitter_over_10ms_minutes"] / measured
            if measured else None)
        return result

    def period_bounds(self, period="day", mode="rolling", now=None):
        period = period if period in ("day", "week", "month", "year") else "day"
        now = int(now or time.time())
        if mode == "calendar":
            local = self._local_dt(now)
            if period == "day":
                start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
                previous_local = start_local - timedelta(days=1)
            elif period == "week":
                start_local = (local - timedelta(days=local.weekday())).replace(
                    hour=0, minute=0, second=0, microsecond=0)
                previous_local = start_local - timedelta(days=7)
            elif period == "month":
                start_local = local.replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0)
                previous_local = (start_local - timedelta(days=1)).replace(day=1)
            else:
                start_local = local.replace(
                    month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
                previous_local = start_local.replace(year=start_local.year - 1)
            start = int(start_local.timestamp())
            previous_start = int(previous_local.timestamp())
            previous_end = start
        else:
            duration = {"day": 86400, "week": 7 * 86400,
                        "month": 30 * 86400, "year": 365 * 86400}[period]
            start = now - duration
            previous_start = start - duration
            previous_end = start
        labels = {"day": "Daily", "week": "Weekly",
                  "month": "Monthly", "year": "Yearly"}
        return {
            "period": period, "mode": mode, "label": labels[period],
            "start_ts": start, "end_ts": now,
            "previous_start_ts": previous_start,
            "previous_end_ts": previous_end,
        }

    def _counters_locked(self, start_ts, end_ts):
        """回傳 {target_id: counters}；短期間用分鐘樣本，長期間用小時彙總。"""
        result = {}
        if end_ts - start_ts <= 14 * 86400:
            rows = self._conn.execute(
                """SELECT target_id, state, COUNT(*) AS minutes,
                          SUM(sent) AS sent_packets,
                          SUM(received) AS received_packets,
                          SUM(COALESCE(avg_ms,0)*received) AS latency_sum_ms,
                          SUM(received) AS latency_samples,
                          SUM(COALESCE(jitter_ms,0)*MAX(received-1,0))
                              AS jitter_sum_ms,
                          SUM(MAX(received-1,0)) AS jitter_samples,
                          SUM(CASE WHEN COALESCE(max_jitter_ms,0)>?
                              THEN 1 ELSE 0 END) AS jitter_over_10ms_minutes
                   FROM samples_1min
                   WHERE ts>=? AND ts<?
                   GROUP BY target_id, state""",
                (float(self.sla_cfg.get("maximum_jitter_ms") or 10),
                 start_ts, end_ts)).fetchall()
            for row in rows:
                counters = result.setdefault(
                    row["target_id"], self._empty_counters())
                state = row["state"] or "nodata"
                if state == "nodata":
                    counters["nodata_minutes"] += row["minutes"]
                else:
                    counters["measured_minutes"] += row["minutes"]
                    counters[f"{state}_minutes"] += row["minutes"]
                for key in ("sent_packets", "received_packets",
                            "latency_sum_ms", "latency_samples",
                            "jitter_sum_ms", "jitter_samples",
                            "jitter_over_10ms_minutes"):
                    counters[key] += row[key] or 0
            # incident/longest 以事件表補齊，避免只看分鐘狀態重算。
            events = self._conn.execute(
                """SELECT target_id,start_ts,end_ts FROM performance_events
                   WHERE peak_state='down' AND start_ts<? AND
                         COALESCE(end_ts,?)>=?""",
                (end_ts, end_ts, start_ts)).fetchall()
            for event in events:
                counters = result.setdefault(
                    event["target_id"], self._empty_counters())
                overlap_start = max(event["start_ts"], start_ts)
                overlap_end = min(event["end_ts"] or end_ts, end_ts)
                duration = max(0, int((overlap_end - overlap_start) / 60))
                if event["start_ts"] >= start_ts:
                    counters["incident_count"] += 1
                counters["longest_down_minutes"] = max(
                    counters["longest_down_minutes"], duration)
            return result

        start_hour = start_ts - start_ts % 3600
        rows = self._conn.execute(
            """SELECT target_id,
                      SUM(measured_minutes) AS measured_minutes,
                      SUM(up_minutes) AS up_minutes,
                      SUM(warning_minutes) AS warning_minutes,
                      SUM(critical_minutes) AS critical_minutes,
                      SUM(down_minutes) AS down_minutes,
                      SUM(nodata_minutes) AS nodata_minutes,
                      SUM(sent_packets) AS sent_packets,
                      SUM(received_packets) AS received_packets,
                      SUM(latency_sum_ms) AS latency_sum_ms,
                      SUM(latency_samples) AS latency_samples,
                      SUM(jitter_sum_ms) AS jitter_sum_ms,
                      SUM(jitter_samples) AS jitter_samples,
                      SUM(jitter_over_10ms_minutes)
                          AS jitter_over_10ms_minutes,
                      SUM(incident_count) AS incident_count,
                      MAX(longest_down_minutes) AS longest_down_minutes,
                      MAX(CASE WHEN quality='approx' THEN 1 ELSE 0 END)
                          AS approx
               FROM availability_hourly
               WHERE hour_ts>=? AND hour_ts<?
               GROUP BY target_id""",
            (start_hour, end_ts)).fetchall()
        for row in rows:
            counters = self._empty_counters()
            for key in counters:
                if key != "quality" and key in row.keys():
                    counters[key] = row[key] or 0
            if row["approx"] or start_ts != start_hour:
                counters["quality"] = "approx"
            result[row["target_id"]] = counters
        # 若小時彙總尚未建立（舊資料），退回每日彙總並標 approx。
        if not result:
            start_day = self._day_str(start_ts)
            end_day = self._day_str(max(end_ts - 1, start_ts))
            rows = self._conn.execute(
                """SELECT target_id,
                          SUM(measured_minutes) AS measured_minutes,
                          SUM(up_minutes) AS up_minutes,
                          SUM(warning_minutes) AS warning_minutes,
                          SUM(critical_minutes) AS critical_minutes,
                          SUM(down_minutes) AS down_minutes,
                          SUM(nodata_minutes) AS nodata_minutes,
                          SUM(sent_packets) AS sent_packets,
                          SUM(received_packets) AS received_packets,
                          SUM(latency_sum_ms) AS latency_sum_ms,
                          SUM(latency_samples) AS latency_samples,
                          SUM(jitter_sum_ms) AS jitter_sum_ms,
                          SUM(jitter_samples) AS jitter_samples,
                          SUM(jitter_over_10ms_minutes)
                              AS jitter_over_10ms_minutes,
                          SUM(incident_count) AS incident_count,
                          MAX(longest_down_minutes) AS longest_down_minutes
                   FROM availability_daily
                   WHERE day>=? AND day<=?
                   GROUP BY target_id""",
                (start_day, end_day)).fetchall()
            for row in rows:
                counters = self._empty_counters()
                for key in counters:
                    if key != "quality" and key in row.keys():
                        counters[key] = row[key] or 0
                counters["quality"] = "approx"
                result[row["target_id"]] = counters
        return result

    @staticmethod
    def _role_group(target):
        role = (target.get("role") or "").strip()
        return role or "Others"

    @staticmethod
    def _region_group(target):
        region = (target.get("group_region_tag") or "").strip().upper()
        return region if region in ("APAC", "CHINA", "EMEA", "AMER", "CLOUD") \
            else "Others"

    def availability(self, period="day", mode="rolling", group="role"):
        bounds = self.period_bounds(period, mode)
        with self._lock:
            targets = [dict(r) for r in self._conn.execute(
                "SELECT * FROM targets WHERE enabled=1").fetchall()]
            counters_by_target = self._counters_locked(
                bounds["start_ts"], bounds["end_ts"])
        groups = {}
        for target in targets:
            if group == "region":
                key = self._region_group(target)
                if key == "CLOUD":
                    key = "Cloud"
            elif group == "site":
                key = target.get("group_site") or "（未命名 Site）"
            elif group == "location":
                key = target.get("location_path") or target.get("location") \
                    or "（無 Location）"
            elif group == "target":
                key = target["name"]
            else:
                key = self._role_group(target)
            item = groups.setdefault(key, {
                "name": key, "device_count": 0,
                "counters": self._empty_counters()})
            item["device_count"] += 1
            self._add_counters(
                item["counters"],
                counters_by_target.get(target["id"], self._empty_counters()))
        rows = []
        for item in groups.values():
            metrics = self._availability_metrics(item.pop("counters"))
            rows.append({**item, **metrics})
        rows.sort(key=lambda r: (
            r["availability_pct"] is None,
            r["availability_pct"] if r["availability_pct"] is not None else 0,
            r["name"]))
        return {"bounds": bounds, "group": group, "rows": rows}

    def latest_status(self):
        """每個啟用 target 的最新狀態；過期樣本顯示 nodata。"""
        now = int(time.time())
        with self._lock:
            rows = self._conn.execute(
                """SELECT t.*, s.ts AS sample_ts, s.median_ms, s.min_ms,
                          s.max_ms, s.avg_ms, s.loss_pct, s.tcp_ms,
                          s.p95_ms, s.jitter_ms, s.max_jitter_ms,
                          s.state, s.state_reason
                   FROM targets t
                   LEFT JOIN samples_1min s ON s.target_id=t.id
                     AND s.ts=(SELECT MAX(ts) FROM samples_1min
                               WHERE target_id=t.id)
                   WHERE t.enabled=1
                   ORDER BY t.group_region_tag,t.group_region,t.group_site,
                            t.location_path,t.name"""
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                if not item.get("sample_ts") or now - item["sample_ts"] > 180:
                    item["state"] = "nodata"
                    item["state_reason"] = "尚無新鮮量測資料"
                    item["state_since_ts"] = item.get("sample_ts")
                else:
                    if not item.get("state"):
                        item["state"] = "down" if item.get("median_ms") is None \
                            else "up"
                        item["state_reason"] = item.get("state_reason") or "等待判定"
                    previous = self._conn.execute(
                        """SELECT MAX(ts) AS ts FROM samples_1min
                           WHERE target_id=? AND ts<? AND
                                 COALESCE(state,'')<>?""",
                        (item["id"], item["sample_ts"], item["state"]),
                    ).fetchone()
                    item["state_since_ts"] = (
                        previous["ts"] + 60 if previous and previous["ts"]
                        else item["sample_ts"])
                item["state_duration_minutes"] = (
                    max(0, int((now - item["state_since_ts"]) / 60))
                    if item.get("state_since_ts") else None)
                sla_path = self._sla_path_locked(item)
                item["sla_path"] = sla_path
                item["sla_reference_ms"] = (
                    sla_path["reference_ms"] if sla_path else None)
                item["sla_ratio"] = (
                    item["median_ms"] / sla_path["reference_ms"]
                    if sla_path and item.get("median_ms") is not None else None)
                item["role_group"] = self._role_group(item)
                region = self._region_group(item)
                item["region_group"] = "Cloud" if region == "CLOUD" else region
                result.append(item)
            return result

    def overview(self, period="day", mode="rolling"):
        targets = self.latest_status()
        bounds = self.period_bounds(period, mode)
        with self._lock:
            counters_by_target = self._counters_locked(
                bounds["start_ts"], bounds["end_ts"])
        total_counters = self._empty_counters()
        for target in targets:
            self._add_counters(
                total_counters,
                counters_by_target.get(target["id"], self._empty_counters()))
        total = self._availability_metrics(total_counters)

        def grouped(field):
            groups = {}
            for target in targets:
                key = target[field]
                item = groups.setdefault(key, {
                    "name": key, "total": 0,
                    "current": {state: 0 for state in
                                ("up", "warning", "critical", "down", "nodata")},
                    "counters": self._empty_counters()})
                item["total"] += 1
                item["current"][target["state"]] += 1
                self._add_counters(
                    item["counters"],
                    counters_by_target.get(target["id"], self._empty_counters()))
            rows = []
            for item in groups.values():
                metrics = self._availability_metrics(item.pop("counters"))
                rows.append({**item, **metrics})
            return rows

        by_role = grouped("role_group")
        by_region = grouped("region_group")
        region_order = {"APAC": 0, "CHINA": 1, "EMEA": 2, "AMER": 3,
                        "Cloud": 4, "Others": 5}
        by_region.sort(key=lambda r: region_order.get(r["name"], 99))
        by_role.sort(key=lambda r: r["name"])

        current = {state: sum(1 for t in targets if t["state"] == state)
                   for state in ("up", "warning", "critical", "down", "nodata")}
        hints = []
        measured_current = len(targets) - current["nodata"]
        abnormal = current["warning"] + current["critical"] + current["down"]
        if measured_current and abnormal >= 10 and abnormal / measured_current >= 0.5:
            hints.append({
                "scope": "global",
                "message": "全球大量設備同時異常，優先檢查 DC、監控跳板機與主要連線路徑。"})
        for row in by_region:
            region_abnormal = sum(row["current"][s] for s in
                                  ("warning", "critical", "down"))
            if row["total"] >= 3 and region_abnormal / row["total"] >= 0.5:
                hints.append({
                    "scope": "region", "name": row["name"],
                    "message": f"{row['name']} 多數設備異常，疑似區域或國際線路層級問題。"})
        sites = {}
        for target in targets:
            key = (target.get("group_region_tag") or "",
                   target.get("group_site") or "")
            sites.setdefault(key, []).append(target)
        for (region, site), devices in sites.items():
            if len(devices) > 1 and all(d["state"] == "down" for d in devices):
                hints.append({
                    "scope": "site", "name": site,
                    "message": f"{site} 全部設備 Down，疑似 Site WAN、電力或上行問題。"})
        def trigger_kinds(target):
            reason = target.get("state_reason") or ""
            kinds = []
            # 只算真正 Warning/Critical trigger；正常原因也含「路徑門檻」，
            # 不能用字串比對把 Up 設備算進 risk。
            if target["state"] in ("warning", "critical"):
                if "[觀測Baseline]" in reason:
                    kinds.append("baseline")
                if "[路徑門檻]" in reason or "[NTT路徑參考]" in reason:
                    kinds.append("path")
                if "掉包" in reason or "jitter" in reason.lower():
                    kinds.append("loss_jitter")
            if target["state"] == "down":
                kinds.append("down")
            if target["state"] == "nodata":
                kinds.append("nodata")
            return kinds
        risk = {kind: 0 for kind in
                ("baseline", "path", "loss_jitter", "down", "nodata")}
        for target in targets:
            for kind in trigger_kinds(target):
                risk[kind] += 1
        attention = []
        order = {"down": 0, "critical": 1, "warning": 2, "nodata": 3}
        abnormal_targets = [t for t in targets if t["state"] in order]
        abnormal_targets.sort(key=lambda t: (
            order[t["state"]], -(t.get("state_duration_sec") or 0)))
        with self._lock:
            for target in abnormal_targets[:20]:
                baseline = self._baseline_locked(
                    target["id"], int(time.time()))
                attention.append({
                    "id": target["id"], "name": target["name"],
                    "site": target.get("group_site"),
                    "location": target.get("location"),
                    "region": target.get("region_group"),
                    "state": target["state"],
                    "median_ms": target.get("median_ms"),
                    "loss_pct": target.get("loss_pct"),
                    "jitter_ms": target.get("jitter_ms"),
                    "baseline_p95_ms": (
                        baseline["p95_ms"] if baseline else None),
                    "baseline_ratio": (
                        target["median_ms"] / baseline["p95_ms"]
                        if baseline and baseline["p95_ms"] and
                        target.get("median_ms") is not None else None),
                    "triggers": trigger_kinds(target),
                    "reason": (target.get("state_reason") or "").replace(
                        "[NTT路徑參考]", "[路徑門檻]"),
                    "duration_sec": target.get("state_duration_sec"),
                })
        perf_sites = {}
        order_map = {"up": 0, "nodata": 1, "warning": 2, "critical": 3, "down": 4}
        for t in targets:
            if not t.get("performance_monitored"):
                continue
            key = (t["region_group"], t.get("group_site") or "（未命名 Site）")
            item = perf_sites.setdefault(key, {"region": key[0], "site": key[1], "total": 0, "abnormal": 0, "latencies": [], "loss": [], "jitter": [], "states": []})
            item["total"] += 1; item["states"].append(t["state"])
            if t["state"] != "up": item["abnormal"] += 1
            if t.get("median_ms") is not None: item["latencies"].append(t["median_ms"])
            if t.get("loss_pct") is not None: item["loss"].append(t["loss_pct"])
            if t.get("jitter_ms") is not None: item["jitter"].append(t["jitter_ms"])
        site_performance = []
        for item in perf_sites.values():
            states = item.pop("states"); lat = sorted(item.pop("latencies")); loss = item.pop("loss"); jit = item.pop("jitter")
            if states and all(x == "down" for x in states): state = "down"
            elif states and all(x == "nodata" for x in states): state = "nodata"
            else: state = max((x for x in states if x != "down"), key=lambda x: order_map[x], default="down")
            item.update({"state": state, "latency_ms": lat[len(lat)//2] if lat else None, "loss_pct": max(loss) if loss else None, "jitter_ms": max(jit) if jit else None})
            site_performance.append(item)
        site_performance.sort(key=lambda x: (region_order.get(x["region"], 99), x["site"]))
        return {
            "site_performance": site_performance,
            "bounds": bounds, "generated_at": int(time.time()),
            "performance_risk": risk, "attention": attention,
            "total_devices": len(targets), "current": current,
            "availability": total, "by_role": by_role, "by_region": by_region,
            "hints": hints[:12], "targets": targets,
            "performance_config": self.performance_cfg,
            "sla_config": self.sla_cfg,
        }

    def performance(self, target_id, period="day", mode="rolling"):
        bounds = self.period_bounds(period, mode)
        with self._lock:
            target_row = self._conn.execute(
                "SELECT * FROM targets WHERE id=?", (target_id,)).fetchone()
            if not target_row:
                return None
            target = dict(target_row)
            counters = self._counters_locked(
                bounds["start_ts"], bounds["end_ts"]).get(
                    target_id, self._empty_counters())
            previous_counters = self._counters_locked(
                bounds["previous_start_ts"], bounds["previous_end_ts"]).get(
                    target_id, self._empty_counters())
            duration = bounds["end_ts"] - bounds["start_ts"]
            if duration <= 14 * 86400:
                table = "samples_1min"
            elif duration <= 90 * 86400:
                table = "agg_5min"
            else:
                table = "agg_1hour"
            rows = self._conn.execute(
                f"""SELECT median_ms,max_ms,loss_pct,jitter_ms
                    FROM {table}
                    WHERE target_id=? AND ts>=? AND ts<? ORDER BY ts""",
                (target_id, bounds["start_ts"], bounds["end_ts"])).fetchall()
            events = [dict(r) for r in self._conn.execute(
                """SELECT * FROM performance_events
                   WHERE target_id=? AND start_ts<? AND
                         COALESCE(end_ts,?)>=?
                   ORDER BY start_ts DESC LIMIT 100""",
                (target_id, bounds["end_ts"], bounds["end_ts"],
                 bounds["start_ts"])).fetchall()]
            baseline = self._baseline_locked(target_id, bounds["end_ts"])
        medians = [r["median_ms"] for r in rows if r["median_ms"] is not None]
        jitters = [r["jitter_ms"] for r in rows if r["jitter_ms"] is not None]
        metrics = self._availability_metrics(counters)
        previous_metrics = self._availability_metrics(previous_counters)
        stats = {
            "points": len(rows),
            "latency_avg_ms": sum(medians) / len(medians) if medians else None,
            "latency_p50_ms": _percentile(medians, 50),
            "latency_p95_ms": _percentile(medians, 95),
            "latency_max_ms": max(
                [r["max_ms"] for r in rows if r["max_ms"] is not None],
                default=None),
            "loss_avg_pct": metrics["packet_loss_pct"],
            "loss_max_pct": max(
                [r["loss_pct"] for r in rows if r["loss_pct"] is not None],
                default=None),
            "jitter_avg_ms": metrics["avg_jitter_ms"],
            "jitter_p95_ms": _percentile(jitters, 95),
        }
        for event in events:
            event["duration_minutes"] = max(
                0, int(((event["end_ts"] or bounds["end_ts"]) -
                        event["start_ts"]) / 60))
        latest = next((t for t in self.latest_status()
                       if t["id"] == target_id), {})
        sla_path = latest.get("sla_path")
        current_ms = latest.get("median_ms")
        tracks = {
            "current_ms": current_ms,
            "ntt_path": sla_path,
            "ntt_ratio": (current_ms / sla_path["reference_ms"]
                          if sla_path and current_ms is not None else None),
            "baseline": baseline,
            "baseline_ratio": (current_ms / baseline["p95_ms"]
                               if baseline and baseline["p95_ms"] and
                               current_ms is not None else None),
            "baseline_warn_ms": (
                max(baseline["p95_ms"] * float(
                    self.performance_cfg["baseline_warn_ratio"]),
                    baseline["median_ms"] + float(
                    self.performance_cfg["baseline_warn_delta_ms"]))
                if baseline else None),
            "baseline_crit_ms": (
                max(baseline["p95_ms"] * float(
                    self.performance_cfg["baseline_crit_ratio"]),
                    baseline["median_ms"] + float(
                    self.performance_cfg["baseline_crit_delta_ms"]))
                if baseline else None),
            "state": latest.get("state"),
            "state_reason": latest.get("state_reason"),
        }
        return {
            "target": target, "bounds": bounds, "availability": metrics,
            "tracks": tracks,
            "previous_availability": previous_metrics, "stats": stats,
            "baseline": baseline, "events": events,
            "performance_config": self.performance_cfg,
            "sla_config": self.sla_cfg,
        }

    def sla_reference(self, month=None):
        now_local = self._local_dt(int(time.time()))
        if month:
            year, month_number = [int(part) for part in month.split("-", 1)]
        else:
            year, month_number = now_local.year, now_local.month
        start_local = now_local.replace(
            year=year, month=month_number, day=1,
            hour=0, minute=0, second=0, microsecond=0)
        if month_number == 12:
            end_local = start_local.replace(year=year + 1, month=1)
        else:
            end_local = start_local.replace(month=month_number + 1)
        start_ts = int(start_local.timestamp())
        end_ts = min(int(end_local.timestamp()), int(time.time()))
        with self._lock:
            targets = [dict(r) for r in self._conn.execute(
                "SELECT * FROM targets WHERE enabled=1").fetchall()]
            counters_by_target = self._counters_locked(start_ts, end_ts)
            outage_rows = [dict(r) for r in self._conn.execute(
                """SELECT e.*,t.name,t.group_region_tag,t.group_site,
                          t.location_path
                   FROM performance_events e
                   JOIN targets t ON t.id=e.target_id
                   WHERE e.peak_state='down' AND e.start_ts<? AND
                         COALESCE(e.end_ts,?)>=?
                   ORDER BY e.start_ts DESC""",
                (end_ts, end_ts, start_ts)).fetchall()]
        regions = {}
        device_rows = []
        ceilings = self.sla_cfg.get("latency_by_region_ms") or {}
        for target in targets:
            region = self._region_group(target)
            display_region = "Cloud" if region == "CLOUD" else region
            counters = counters_by_target.get(
                target["id"], self._empty_counters())
            metrics = self._availability_metrics(counters)
            ceiling = ceilings.get(region)
            item = regions.setdefault(display_region, {
                "name": display_region, "device_count": 0,
                "latency_ceiling_ms": ceiling,
                "counters": self._empty_counters()})
            item["device_count"] += 1
            self._add_counters(item["counters"], counters)
            device_rows.append({
                "id": target["id"], "name": target["name"],
                "region": display_region,
                "site": target.get("group_site") or "",
                "location": target.get("location_path") or "",
                "latency_ceiling_ms": ceiling, **metrics})
        region_rows = []
        for item in regions.values():
            metrics = self._availability_metrics(item.pop("counters"))
            region_rows.append({**item, **metrics})
        outages = []
        minimum = int(self.sla_cfg.get("outage_minutes") or 15)
        for event in outage_rows:
            duration = max(
                0, int(((event["end_ts"] or end_ts) - event["start_ts"]) / 60))
            if duration >= minimum:
                outages.append({**event, "duration_minutes": duration})
        device_rows.sort(key=lambda r: (
            r["packet_loss_pct"] is None,
            -(r["packet_loss_pct"] or 0),
            -(r["avg_latency_ms"] or 0)))
        return {
            "month": f"{year:04d}-{month_number:02d}",
            "start_ts": start_ts, "end_ts": end_ts,
            "profile": self.sla_cfg,
            "regions": region_rows,
            "worst_devices": device_rows[:50],
            "outages_over_threshold": outages,
            "disclaimer": "內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。",
        }

    def series(self, target_id, range_seconds):
        """依時間範圍自動選粒度，回傳趨勢資料。"""
        now = int(time.time())
        if range_seconds <= 6 * 3600:
            table = "samples_1min"
            columns = ("ts,median_ms,min_ms,max_ms,loss_pct,jitter_ms,"
                       "max_jitter_ms,state,state_reason")
        elif range_seconds <= 14 * 86400:
            table = "agg_5min"
            columns = ("ts,median_ms,min_ms,max_ms,loss_pct,jitter_ms,"
                       "max_jitter_ms,warning_minutes,critical_minutes,down_minutes")
        else:
            table = "agg_1hour"
            columns = ("ts,median_ms,min_ms,max_ms,loss_pct,jitter_ms,"
                       "max_jitter_ms,warning_minutes,critical_minutes,down_minutes")
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT {columns} FROM {table}
                    WHERE target_id=? AND ts>=? ORDER BY ts""",
                (target_id, now - range_seconds)).fetchall()
            baseline = self._baseline_locked(target_id, now)
        return {
            "points": [dict(r) for r in rows],
            "baseline": baseline,
            "performance_config": self.performance_cfg,
        }

    def mini_series(self, range_seconds=3 * 3600, bucket_seconds=300):
        """總覽迷你圖用：所有啟用 target 最近 N 小時、每 bucket 一點。"""
        now = int(time.time())
        with self._lock:
            rows = self._conn.execute(
                """SELECT s.target_id, (s.ts / ?) * ? AS bucket,
                          AVG(s.median_ms) AS median_ms,
                          AVG(s.loss_pct) AS loss_pct
                   FROM samples_1min s
                   JOIN targets t ON t.id=s.target_id AND t.enabled=1
                   WHERE s.ts>=?
                   GROUP BY s.target_id,bucket
                   ORDER BY s.target_id,bucket""",
                (bucket_seconds, bucket_seconds, now - range_seconds)).fetchall()
        out = {}
        for row in rows:
            out.setdefault(row["target_id"], []).append(
                [row["bucket"], row["median_ms"], row["loss_pct"]])
        return out

    def stats(self):
        with self._lock:
            out = {}
            for table in ("targets", "samples_1min", "agg_5min", "agg_1hour",
                          "availability_hourly", "availability_daily",
                          "site_availability_daily", "performance_events"):
                out[table] = self._conn.execute(
                    f"SELECT COUNT(*) AS c FROM {table}").fetchone()["c"]
            return out

