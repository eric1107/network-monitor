"""Target 來源：NetBox API 同步、NetBox CSV 匯入、手動清單。

篩選規則：
  Role 在設定 roles 清單內（預設 SD-WAN Router / Core Router /
  Collapsed Core Router，config.json 的 import.roles 可調）
  AND Status = Active AND IP 非空；雙機都保留不去重。
"""

DEFAULT_ROLES = ["SD-WAN Router", "Core Router", "Collapsed Core Router"]

import csv
import io
import json
import ssl
import urllib.error
import urllib.request

REGION_TAGS = ("APAC", "AMEC", "China", "EMEA")


def _clean_ip(value):
    """去除 /32 等 prefix，回傳純 IP；空值回 ''。"""
    if not value:
        return ""
    return str(value).split("/")[0].strip()


def _rack_disp(name, position, face):
    """Rack 顯示字串：TWNTCCB004 (U19 / Front)；無 Rack 回 ''。"""
    if not name:
        return ""
    if position in (None, ""):
        return name
    try:
        pos = float(position)
        pos = int(pos) if pos.is_integer() else pos
    except (TypeError, ValueError):
        pos = position
    face = face.get("label", "") if isinstance(face, dict) else (face or "")
    return f"{name} (U{pos}" + (f" / {face})" if face else ")")


def _region_tag(tags):
    for tag in tags or []:
        name = tag.get("name", "") if isinstance(tag, dict) else str(tag)
        if name in REGION_TAGS:
            return name
    return ""


# ---------- NetBox API ----------

def _role_slug(role_name):
    return role_name.lower().replace(" ", "-")


def fetch_netbox_targets(cfg, roles=None):
    """從 NetBox API 拉指定 Role 清單（可多個），回傳 target dict 清單。"""
    base = cfg["base_url"].rstrip("/")
    status = cfg.get("status", "active")
    role_slugs = cfg.get("role_slugs") or [
        _role_slug(r) for r in (roles or DEFAULT_ROLES)]
    role_param = "&".join(f"role={s}" for s in role_slugs)
    url = (f"{base}/api/dcim/devices/?{role_param}&status={status}"
           f"&limit=1000")
    token = str(cfg["token"]).strip()
    # NetBox 4.5+ 的 v2 token（nbt_ 開頭）用 Bearer；舊版 v1 用 Token
    auth = f"Bearer {token}" if token.startswith("nbt_") else f"Token {token}"
    headers = {
        "Authorization": auth,
        "Accept": "application/json",
    }
    ctx = None
    if not cfg.get("verify_tls", True):
        ctx = ssl._create_unverified_context()

    def fetch_all(path):
        """抓整個清單（分頁）；抓不到回空清單，sync 本體不受影響。"""
        out, u = [], f"{base}{path}?limit=1000"
        try:
            while u:
                req = urllib.request.Request(u, headers=headers)
                with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                out += data.get("results", [])
                u = data.get("next")
        except Exception:
            return []
        return out

    def path_of(obj_id, table):
        names, seen = [], set()
        while obj_id and obj_id in table and obj_id not in seen:
            seen.add(obj_id)
            names.append(table[obj_id]["name"])
            obj_id = (table[obj_id].get("parent") or {}).get("id")
        return " / ".join(reversed(names))

    # NetBox 階層：Region（父子）→ Site Group / Site → Location（父子，機房）→ Rack
    regions = {r["id"]: r for r in fetch_all("/api/dcim/regions/")}
    sites = {r["id"]: r for r in fetch_all("/api/dcim/sites/")}
    locations = {r["id"]: r for r in fetch_all("/api/dcim/locations/")}

    targets = []
    while url:
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(
                f"NetBox API HTTP {e.code}（{url.split('?')[0]}）：{body}") from e
        for dev in data.get("results", []):
            ip = _clean_ip((dev.get("primary_ip4") or dev.get("primary_ip") or {})
                           .get("address", ""))
            if not ip or not dev.get("name"):
                continue
            role = dev.get("role") or dev.get("device_role") or {}
            site = dev.get("site") or {}
            site_full = sites.get(site.get("id"), {})
            region = site_full.get("region") or site.get("region") or {}
            loc = dev.get("location") or {}
            targets.append({
                "name": dev["name"],
                "ip": ip,
                "group_region_tag": _region_tag(dev.get("tags")),
                "group_region": region.get("name", ""),
                "group_site": site.get("name", ""),
                "region_path": path_of(region.get("id"), regions)
                               or region.get("name", ""),
                "site_group": (site_full.get("group") or {}).get("name", ""),
                "location": loc.get("name", ""),
                "location_path": path_of(loc.get("id"), locations)
                                 or loc.get("name", ""),
                "rack": _rack_disp((dev.get("rack") or {}).get("name", ""),
                                   dev.get("position"), dev.get("face")),
                "manufacturer": ((dev.get("device_type") or {})
                                 .get("manufacturer") or {}).get("name", ""),
                "serial": dev.get("serial", "") or "",
                "asset_tag": dev.get("asset_tag", "") or "",
                "tags": ", ".join(t.get("name", "") for t in dev.get("tags") or []),
                "netbox_status": (dev.get("status") or {}).get("label", "")
                                 if isinstance(dev.get("status"), dict)
                                 else dev.get("status", ""),
                "netbox_updated": dev.get("last_updated", "") or "",
                "comments": dev.get("comments", "") or "",
                "primary_ip6": _clean_ip((dev.get("primary_ip6") or {})
                                         .get("address", "")),
                "device_model": (dev.get("device_type") or {}).get("model", "")
                                or (dev.get("device_type") or {}).get("name", ""),
                "platform": (dev.get("platform") or {}).get("name", ""),
                "role": role.get("name", "") if isinstance(role, dict) else str(role),
                "source_id": str(dev.get("id", "")),
            })
        url = data.get("next")
    return targets


def fetch_netbox_device(cfg, device_id):
    """查單台 NetBox 設備詳細資料（Dashboard 彈窗用）。回傳整理過的 dict。"""
    base = cfg["base_url"].rstrip("/")
    token = str(cfg["token"]).strip()
    auth = f"Bearer {token}" if token.startswith("nbt_") else f"Token {token}"
    ctx = None
    if not cfg.get("verify_tls", True):
        ctx = ssl._create_unverified_context()

    def get(url):
        req = urllib.request.Request(url, headers={
            "Authorization": auth, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        dev = get(f"{base}/api/dcim/devices/{device_id}/")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"NetBox API HTTP {e.code}：{body}") from e

    def name_of(v):
        return v.get("name", "") if isinstance(v, dict) else (v or "")

    def fetch_obj(v):
        """device API 裡的巢狀物件只有 id/name/url，要完整資訊需再抓一次；
        抓不到（權限/網路）就退回巢狀物件本身，不讓彈窗整個失敗。"""
        if not isinstance(v, dict) or not v.get("url"):
            return v or {}
        try:
            return get(v["url"])
        except Exception:
            return v

    def chain(v, key="parent"):
        """往上追父層，組成 NetBox 畫面的「父 / 子」完整路徑。"""
        names, obj, seen = [], v, set()
        while isinstance(obj, dict) and obj.get("name") and obj.get("id") not in seen:
            seen.add(obj.get("id"))
            names.append(obj["name"])
            obj = fetch_obj(obj.get(key)) if obj.get(key) else None
        return " / ".join(reversed(names))

    site = fetch_obj(dev.get("site"))
    # NetBox 畫面 Site 顯示「Site Group / Site」
    site_disp = name_of(site)
    if name_of(site.get("group")):
        site_disp = f"{name_of(site.get('group'))} / {site_disp}"
    # Region 顯示完整父層路徑，如「APAC / Taiwan」
    region_disp = chain(fetch_obj(site.get("region"))) if site.get("region") else ""
    # Location 顯示「父 Location / Location」
    location_disp = chain(fetch_obj(dev.get("location"))) if dev.get("location") else ""
    # Rack 顯示「Rack (U19 / Front)」
    rack_disp = name_of(dev.get("rack"))
    if rack_disp and dev.get("position"):
        pos = dev["position"]
        pos = int(pos) if float(pos).is_integer() else pos
        face = dev.get("face") or {}
        face = face.get("label", "") if isinstance(face, dict) else face
        rack_disp += f" (U{pos}" + (f" / {face})" if face else ")")
    return {
        "name": dev.get("name", ""),
        "status": (dev.get("status") or {}).get("label", "")
                  if isinstance(dev.get("status"), dict) else dev.get("status", ""),
        "role": name_of(dev.get("role")),
        "device_type": name_of(dev.get("device_type")),
        "manufacturer": name_of((dev.get("device_type") or {}).get("manufacturer")),
        "platform": name_of(dev.get("platform")),
        "serial": dev.get("serial", ""),
        "asset_tag": dev.get("asset_tag", ""),
        "site": site_disp,
        "region": region_disp,
        "location": location_disp,
        "rack": rack_disp,
        "primary_ip4": _clean_ip((dev.get("primary_ip4") or {}).get("address", "")),
        "primary_ip6": _clean_ip((dev.get("primary_ip6") or {}).get("address", "")),
        "tags": [name_of(t) for t in dev.get("tags") or []],
        "comments": dev.get("comments", ""),
        "last_updated": dev.get("last_updated", ""),
        "url": dev.get("url", ""),
    }


# ---------- NetBox CSV 匯入 ----------

def parse_netbox_csv(text, roles=None):
    """解析 NetBox export CSV。注意：有兩個同名 Owner 欄位，用位置解析、忽略 Owner。
    roles 為要納入的 Role 名稱清單（None 用 DEFAULT_ROLES）；空清單 = 不篩 Role。"""
    allowed = None if roles == [] else set(roles or DEFAULT_ROLES)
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
        if allowed is not None and role and role not in allowed:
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
            "region_path": get(row, "Region"),
            "site_group": get(row, "Site Group"),
            "location": get(row, "Location"),
            "location_path": get(row, "Location"),
            "rack": _rack_disp(get(row, "Rack"), get(row, "Position"),
                               get(row, "Rack face")),
            "manufacturer": get(row, "Manufacturer"),
            "serial": get(row, "Serial number"),
            "asset_tag": get(row, "Asset tag"),
            "tags": get(row, "Tags"),
            "netbox_status": status,
            "netbox_updated": get(row, "Last updated"),
            "comments": get(row, "Comments"),
            "primary_ip6": _clean_ip(get(row, "IPv6 Address", "Primary IPv6")),
            "device_model": get(row, "Type", "Device Type"),
            "platform": get(row, "Platform"),
            "role": role,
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
            "region_path": t.get("region_path", ""),
            "site_group": t.get("site_group", ""),
            "location": t.get("location", ""),
            "location_path": t.get("location_path", "") or t.get("location", ""),
            "rack": t.get("rack", ""),
            "device_model": t.get("device_model", ""),
            "platform": t.get("platform", ""),
            "source_id": t.get("name", ""),
        })
    return out
