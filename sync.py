"""Target 來源：NetBox API 同步、NetBox CSV 匯入、手動清單。

篩選規則（規格定版）：
  Role = SD-WAN Router AND Status = Active AND IP 非空
  含 Cloud Site（group_region_tag 標 Cloud 或依 Tags）；雙機都保留不去重。
"""

import csv
import io
import json
import ssl
import urllib.request

REGION_TAGS = ("APAC", "AMEC", "China", "EMEA")


def _clean_ip(value):
    """去除 /32 等 prefix，回傳純 IP；空值回 ''。"""
    if not value:
        return ""
    return str(value).split("/")[0].strip()


def _region_tag(tags):
    for tag in tags or []:
        name = tag.get("name", "") if isinstance(tag, dict) else str(tag)
        if name in REGION_TAGS:
            return name
    return ""


# ---------- NetBox API ----------

def fetch_netbox_targets(cfg):
    """從 NetBox API 拉 SD-WAN Router 清單，回傳 target dict 清單。"""
    base = cfg["base_url"].rstrip("/")
    role = cfg.get("role_slug", "sd-wan-router")
    status = cfg.get("status", "active")
    url = (f"{base}/api/dcim/devices/?role={role}&status={status}"
           f"&limit=1000")
    headers = {
        "Authorization": f"Token {cfg['token']}",
        "Accept": "application/json",
    }
    ctx = None
    if not cfg.get("verify_tls", True):
        ctx = ssl._create_unverified_context()

    targets = []
    while url:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for dev in data.get("results", []):
            ip = _clean_ip((dev.get("primary_ip4") or dev.get("primary_ip") or {})
                           .get("address", ""))
            if not ip or not dev.get("name"):
                continue
            site = dev.get("site") or {}
            region = site.get("region") or {}
            targets.append({
                "name": dev["name"],
                "ip": ip,
                "group_region_tag": _region_tag(dev.get("tags")),
                "group_region": region.get("name", ""),
                "group_site": site.get("name", ""),
                "device_model": (dev.get("device_type") or {}).get("model", ""),
                "platform": (dev.get("platform") or {}).get("name", ""),
                "source_id": str(dev.get("id", "")),
            })
        url = data.get("next")
    return targets


# ---------- NetBox CSV 匯入 ----------

def parse_netbox_csv(text):
    """解析 NetBox export CSV。注意：有兩個同名 Owner 欄位，用位置解析、忽略 Owner。"""
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return []
    header = rows[0]
    # 同名欄位只取第一次出現的位置
    col = {}
    for i, name in enumerate(header):
        col.setdefault(name.strip(), i)

    def get(row, *names):
        for name in names:
            if name in col and col[name] < len(row):
                return row[col[name]].strip()
        return ""

    targets = []
    for row in rows[1:]:
        if not row or all(not c.strip() for c in row):
            continue
        role = get(row, "Role")
        status = get(row, "Status")
        if role and "SD-WAN" not in role:
            continue
        if status and status.lower() != "active":
            continue
        name = get(row, "Name")
        ip = _clean_ip(get(row, "IP Address", "Primary IP", "IPv4 Address"))
        if not name or name.lower() == "unnamed" or not ip:
            continue
        tags = [t.strip() for t in get(row, "Tags").split(",")]
        targets.append({
            "name": name,
            "ip": ip,
            "group_region_tag": _region_tag(tags),
            "group_region": get(row, "Region"),
            "group_site": get(row, "Site"),
            "device_model": get(row, "Type", "Device Type"),
            "platform": get(row, "Platform"),
            "source_id": get(row, "ID"),
        })
    return targets


# ---------- 手動清單 ----------

def manual_targets(cfg):
    out = []
    for t in cfg.get("manual_targets", []):
        if not t.get("name") or not t.get("ip"):
            continue
        out.append({
            "name": t["name"],
            "ip": _clean_ip(t["ip"]),
            "group_region_tag": t.get("group_region_tag", ""),
            "group_region": t.get("group_region", ""),
            "group_site": t.get("group_site", ""),
            "device_model": t.get("device_model", ""),
            "platform": t.get("platform", ""),
            "source_id": t.get("name", ""),
        })
    return out
