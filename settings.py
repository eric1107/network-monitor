"""後台可調整的營運設定。

config.json 仍是敏感值與初始值的來源；後台只把非敏感覆寫值存進
SQLite app_settings。NetBox token、base_url、Dashboard 帳密不進後台 API，
也不存進 DB。
"""

import copy


# key: (型別, 最小值, 最大值, 預設值)
SETTING_DEFS = {
    "netbox.enabled": ("bool", None, None, False),
    "netbox.sync_interval_minutes": ("int", 5, 1440, 360),
    "netbox.verify_tls": ("bool", None, None, True),
    "import.roles": ("roles", None, None,
                     ["SD-WAN Router", "Core Router", "Collapsed Core Router"]),
    "measure.interval_seconds": ("int", 30, 3600, 60),
    "measure.pings_per_round": ("int", 1, 20, 5),
    "measure.ping_interval_seconds": ("float", 0.05, 2.0, 0.2),
    "measure.ping_timeout_seconds": ("float", 0.2, 10.0, 2.0),
    "measure.tcp_timeout_seconds": ("float", 0.2, 30.0, 3.0),
    "dashboard.language": ("enum", ("zh-TW", "en", "ja", "ko"), None, "zh-TW"),
    "dashboard.device_web_scheme": ("enum", ("http", "https"), None, "https"),
    "performance.rolling_minutes": ("int", 1, 60, 5),
    "performance.down_confirm_rounds": ("int", 1, 10, 2),
    "performance.loss_warn_pct": ("float", 0.1, 100, 5),
    "performance.loss_crit_pct": ("float", 0.1, 100, 20),
    "performance.latency_warn_ms": ("float", 1, 10000, 300),
    "performance.latency_crit_ms": ("float", 1, 10000, 600),
    "performance.jitter_warn_ms": ("float", 0.1, 10000, 30),
    "performance.jitter_crit_ms": ("float", 0.1, 10000, 75),
    "performance.baseline_days": ("int", 7, 90, 28),
    "performance.baseline_warn_ratio": ("float", 1.0, 10, 1.5),
    "performance.baseline_warn_delta_ms": ("float", 0, 10000, 30),
    "performance.baseline_crit_ratio": ("float", 1.0, 20, 2.0),
    "performance.baseline_crit_delta_ms": ("float", 0, 10000, 100),
    "sla.profile": ("enum",
                    ("ntt_gin_ip_transit_reference",
                     "ntt_gin_backbone_reference",
                     "ntt_gin_vlink_asia_reference",
                     "ntt_gin_global_virtual_link_reference"),
                    None, "ntt_gin_ip_transit_reference"),
    "sla.source_region": ("enum", ("APAC", "CHINA", "EMEA", "AMER"), None, "APAC"),
    "sla.reference_warn_ratio": ("float", 1.0, 3.0, 1.10),
    "sla.reference_warn_delta_ms": ("float", 0, 1000, 20),
    "sla.reference_crit_ratio": ("float", 1.0, 5.0, 1.25),
    "sla.reference_crit_delta_ms": ("float", 0, 2000, 50),
    "sla.packet_loss_pct": ("float", 0.001, 100, 0.1),
    "sla.average_jitter_ms": ("float", 0.001, 1000, 0.25),
    "sla.maximum_jitter_ms": ("float", 0.1, 10000, 10),
    "sla.maximum_jitter_exceed_pct": ("float", 0.001, 100, 0.1),
    "sla.outage_minutes": ("int", 1, 1440, 15),
    "sla.latency_by_region_ms.APAC": ("float", 1, 10000, 95),
    "sla.latency_by_region_ms.CHINA": ("float", 1, 10000, 95),
    "sla.latency_by_region_ms.EMEA": ("float", 1, 10000, 285),
    "sla.latency_by_region_ms.AMER": ("float", 1, 10000, 130),
    "storage.retention.raw_1min_days": ("int", 1, 365, 14),
    "storage.retention.agg_5min_days": ("int", 7, 1825, 90),
    "storage.retention.agg_1hour_days": ("int", 30, 3650, 730),
}

PROFILE_PACKET_LOSS = {
    "ntt_gin_ip_transit_reference": 0.1,
    "ntt_gin_backbone_reference": 0.1,
    "ntt_gin_vlink_asia_reference": 0.1,
    "ntt_gin_global_virtual_link_reference": 0.3,
}


def _get_path(cfg, key, default=None):
    current = cfg
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            return default
        current = current[part]
    return current


def _set_path(cfg, key, value):
    parts = key.split(".")
    current = cfg
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    current[parts[-1]] = value


def validate_setting(key, value):
    if key not in SETTING_DEFS:
        raise ValueError(f"不允許的設定：{key}")
    kind, minimum, maximum, _default = SETTING_DEFS[key]
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key} 必須是 true/false")
        return value
    if kind == "roles":
        if isinstance(value, str):
            value = [part.strip() for part in value.replace("\n", ",").split(",")]
        if not isinstance(value, list):
            raise ValueError("import.roles 必須是清單")
        roles = []
        for role in value:
            role = str(role).strip()
            if role and role not in roles:
                roles.append(role[:80])
        if len(roles) > 20:
            raise ValueError("import.roles 最多 20 個")
        return roles
    if kind == "enum":
        if value not in minimum:
            raise ValueError(f"{key} 必須是 {' / '.join(minimum)}")
        return value
    if isinstance(value, bool):
        raise ValueError(f"{key} 必須是數字")
    try:
        number = int(value) if kind == "int" else float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} 必須是數字")
    if number < minimum or number > maximum:
        raise ValueError(f"{key} 必須介於 {minimum} 與 {maximum}")
    return number


def validate_settings(values):
    if not isinstance(values, dict):
        raise ValueError("設定格式錯誤")
    validated = {key: validate_setting(key, value)
                 for key, value in values.items()}
    pairs = [
        ("performance.loss_warn_pct", "performance.loss_crit_pct"),
        ("performance.latency_warn_ms", "performance.latency_crit_ms"),
        ("performance.jitter_warn_ms", "performance.jitter_crit_ms"),
        ("performance.baseline_warn_ratio", "performance.baseline_crit_ratio"),
        ("performance.baseline_warn_delta_ms",
         "performance.baseline_crit_delta_ms"),
        ("sla.reference_warn_ratio", "sla.reference_crit_ratio"),
        ("sla.reference_warn_delta_ms", "sla.reference_crit_delta_ms"),
    ]
    for warn_key, crit_key in pairs:
        if warn_key in validated and crit_key in validated and \
                validated[warn_key] > validated[crit_key]:
            raise ValueError(f"{warn_key} 不可大於 {crit_key}")
    return validated


def effective_config(base_cfg, overrides):
    cfg = copy.deepcopy(base_cfg or {})
    # 舊 threshold 先映射到 performance，後台值再覆寫。
    threshold = cfg.get("threshold") or {}
    if "latency_warn_ms" in threshold:
        _set_path(cfg, "performance.latency_warn_ms",
                  threshold["latency_warn_ms"])
    if "latency_crit_ms" in threshold:
        _set_path(cfg, "performance.latency_crit_ms",
                  threshold["latency_crit_ms"])
    for key, value in (overrides or {}).items():
        if key.startswith("_") or key not in SETTING_DEFS:
            continue
        try:
            _set_path(cfg, key, validate_setting(key, value))
        except ValueError:
            continue
    return cfg


def settings_payload(base_cfg, overrides):
    cfg = effective_config(base_cfg, overrides)
    values = {}
    sources = {}
    for key, (_kind, _min, _max, default) in SETTING_DEFS.items():
        values[key] = _get_path(cfg, key, default)
        if key in (overrides or {}):
            sources[key] = "admin"
        elif _get_path(base_cfg, key, None) is not None:
            sources[key] = "config"
        else:
            sources[key] = "default"
    netbox = (base_cfg or {}).get("netbox") or {}
    token = str(netbox.get("token") or "")
    return {
        "values": values,
        "sources": sources,
        "sensitive": {
            "netbox_base_url_configured": bool(netbox.get("base_url")),
            "netbox_token_configured": bool(
                token and "填你的" not in token and "example" not in token.lower()),
            "dashboard_password_configured": bool(
                ((base_cfg or {}).get("dashboard") or {}).get("password")),
        },
        "last_netbox_sync_ts": (overrides or {}).get("_runtime.last_netbox_sync_ts"),
        "note": "後台覆寫值存於 monitor.db；token、base_url 與 Dashboard 帳密只留在 config.json。",
    }
