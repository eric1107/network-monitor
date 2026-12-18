"""Dashboard 網頁：總覽（分組+異常置頂）+ 單一 target 趨勢圖。

- 標準函式庫 http.server，綁 8080，HTTP Basic Auth。
- 趨勢圖用內嵌 canvas 繪圖（SmokePing 式：中位數線 + min/max 分布帶 + 掉包著色），
  不依賴任何外部 CDN，離線可用。
- WeatherMap 世界地圖為 M2，本版先做總覽與趨勢圖。
"""

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-TW"><head><meta charset="utf-8">
<title>DC–Branch 網路監控</title>
<style>
body{font-family:system-ui,sans-serif;margin:20px;background:#111;color:#ddd}
h1{font-size:20px} h2{font-size:16px;color:#9cf;margin:24px 0 8px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid #333;padding:5px 8px;text-align:left}
tr:hover{background:#1c1c1c} a{color:#9cf;text-decoration:none}
.ok{color:#7d7}.warn{color:#fd6}.crit{color:#f77}.nodata{color:#888}
.summary{color:#aaa;font-size:13px}
</style></head><body>
<h1>DC–Branch 網路監控</h1>
<div class="summary" id="summary">載入中…</div>
<div id="content"></div>
<script>
function cls(v,warn,crit){ if(v==null) return 'nodata'; if(v>=crit) return 'crit'; if(v>=warn) return 'warn'; return 'ok'; }
function fmt(v,suffix){ return v==null ? '—' : v.toFixed(1)+suffix; }
async function load(){
  const r = await fetch('/api/status'); const d = await r.json();
  const th = d.threshold;
  let crit=0,warn=0,ok=0,nodata=0;
  d.targets.forEach(t=>{
    if(t.median_ms==null && t.loss_pct==null) nodata++;
    else if((t.median_ms>=th.latency_crit_ms)||(t.loss_pct>=th.loss_crit_pct)) crit++;
    else if((t.median_ms>=th.latency_warn_ms)||(t.loss_pct>=th.loss_warn_pct)) warn++;
    else ok++;
  });
  document.getElementById('summary').textContent =
    `共 ${d.targets.length} 台｜正常 ${ok}｜警告 ${warn}｜異常 ${crit}｜無數據 ${nodata}｜更新 ${new Date().toLocaleTimeString()}`;
  // 異常置頂，其餘依分組
  const score=t=> (t.loss_pct==null?-1:t.loss_pct*10 + (t.median_ms||0)/100);
  const sorted=[...d.targets].sort((a,b)=>score(b)-score(a));
  const groups={};
  sorted.forEach(t=>{ const g=(t.group_region_tag||'未分組'); (groups[g]=groups[g]||[]).push(t); });
  let html='';
  for(const g of Object.keys(groups).sort()){
    html+=`<h2>${g}（${groups[g].length}）</h2><table>
      <tr><th>Site</th><th>設備</th><th>IP</th><th>延遲中位數</th><th>min–max</th><th>掉包</th><th>型號</th></tr>`;
    for(const t of groups[g]){
      html+=`<tr><td>${t.group_site||''}</td>
        <td><a href="/target?id=${t.id}">${t.name}</a></td><td>${t.ip}</td>
        <td class="${cls(t.median_ms,th.latency_warn_ms,th.latency_crit_ms)}">${fmt(t.median_ms,' ms')}</td>
        <td>${fmt(t.min_ms,'')}–${fmt(t.max_ms,' ms')}</td>
        <td class="${cls(t.loss_pct,th.loss_warn_pct,th.loss_crit_pct)}">${fmt(t.loss_pct,' %')}</td>
        <td>${t.device_model||''}</td></tr>`;
    }
    html+='</table>';
  }
  document.getElementById('content').innerHTML=html;
}
load(); setInterval(load,60000);
</script></body></html>"""

TARGET_HTML = """<!DOCTYPE html>
<html lang="zh-TW"><head><meta charset="utf-8">
<title>趨勢圖</title>
<style>
body{font-family:system-ui,sans-serif;margin:20px;background:#111;color:#ddd}
a{color:#9cf} button{background:#222;color:#ddd;border:1px solid #444;
padding:5px 12px;margin-right:6px;cursor:pointer;border-radius:4px}
button.active{background:#245} canvas{background:#181818;width:100%}
</style></head><body>
<p><a href="/">← 回總覽</a></p>
<h2 id="title">載入中…</h2>
<div id="ranges"></div>
<canvas id="chart" height="360"></canvas>
<p style="color:#888;font-size:12px">中位數線＋min/max 分布帶；背景色塊為掉包（黃 ≥20%、紅 ≥50%）</p>
<script>
const id=new URLSearchParams(location.search).get('id');
const RANGES=[['1小時',3600],['6小時',21600],['24小時',86400],['7天',604800],['30天',2592000],['1年',31536000]];
let current=86400;
const rangesEl=document.getElementById('ranges');
RANGES.forEach(([label,sec])=>{
  const b=document.createElement('button'); b.textContent=label;
  if(sec===current)b.className='active';
  b.onclick=()=>{current=sec;[...rangesEl.children].forEach(x=>x.className='');b.className='active';load();};
  rangesEl.appendChild(b);
});
async function load(){
  const r=await fetch(`/api/series?id=${id}&range=${current}`); const d=await r.json();
  document.getElementById('title').textContent=`${d.target.name}（${d.target.ip}）${d.target.group_site||''}`;
  draw(d.points);
}
function draw(points){
  const c=document.getElementById('chart');
  c.width=c.clientWidth*devicePixelRatio; c.height=360*devicePixelRatio;
  const ctx=c.getContext('2d'); ctx.scale(devicePixelRatio,devicePixelRatio);
  const W=c.clientWidth,H=360,padL=56,padR=10,padT=14,padB=26;
  ctx.clearRect(0,0,W,H);
  if(!points.length){ctx.fillStyle='#888';ctx.fillText('此範圍尚無數據',padL,H/2);return;}
  const t0=points[0].ts,t1=points[points.length-1].ts||t0+1;
  let ymax=0; points.forEach(p=>{if(p.max_ms)ymax=Math.max(ymax,p.max_ms);});
  ymax=Math.max(ymax*1.15,10);
  const X=ts=>padL+(W-padL-padR)*(ts-t0)/Math.max(1,(t1-t0));
  const Y=v=>H-padB-(H-padT-padB)*v/ymax;
  // 掉包背景
  points.forEach((p,i)=>{
    if(p.loss_pct>=20){
      ctx.fillStyle=p.loss_pct>=50?'rgba(255,60,60,.22)':'rgba(255,210,60,.16)';
      const x=X(p.ts), w=Math.max(2,(W-padL-padR)/points.length);
      ctx.fillRect(x,padT,w,H-padT-padB);
    }
  });
  // 格線與 Y 軸
  ctx.strokeStyle='#333';ctx.fillStyle='#888';ctx.font='11px sans-serif';
  for(let i=0;i<=4;i++){const v=ymax*i/4,y=Y(v);
    ctx.beginPath();ctx.moveTo(padL,y);ctx.lineTo(W-padR,y);ctx.stroke();
    ctx.fillText(v.toFixed(0)+' ms',6,y+3);}
  // min/max 分布帶
  ctx.beginPath();let started=false;
  points.forEach(p=>{if(p.max_ms==null)return;const x=X(p.ts),y=Y(p.max_ms);
    started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true;});
  [...points].reverse().forEach(p=>{if(p.min_ms==null)return;ctx.lineTo(X(p.ts),Y(p.min_ms));});
  ctx.closePath();ctx.fillStyle='rgba(110,170,255,.25)';ctx.fill();
  // 中位數線
  ctx.beginPath();started=false;
  points.forEach(p=>{if(p.median_ms==null){started=false;return;}
    const x=X(p.ts),y=Y(p.median_ms);
    started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true;});
  ctx.strokeStyle='#6af';ctx.lineWidth=1.6;ctx.stroke();
  // X 軸時間
  ctx.fillStyle='#888';
  [t0,(t0+t1)/2,t1].forEach(ts=>{
    const s=new Date(ts*1000).toLocaleString('zh-TW',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});
    ctx.fillText(s,X(ts)-30,H-8);});
}
load(); setInterval(load,60000);
</script></body></html>"""


def make_handler(storage, cfg):
    username = cfg["dashboard"].get("username", "")
    password = cfg["dashboard"].get("password", "")
    expected = "Basic " + base64.b64encode(
        f"{username}:{password}".encode()).decode() if password else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # 不洗版 log

        def _auth_ok(self):
            if expected is None:
                return True
            return self.headers.get("Authorization", "") == expected

        def _send(self, code, body, content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._auth_ok():
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="network-monitor"')
                self.end_headers()
                return
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send(200, INDEX_HTML)
            elif parsed.path == "/target":
                self._send(200, TARGET_HTML)
            elif parsed.path == "/api/status":
                body = json.dumps({
                    "targets": storage.latest_status(),
                    "threshold": cfg["threshold"],
                }, ensure_ascii=False)
                self._send(200, body, "application/json; charset=utf-8")
            elif parsed.path == "/api/series":
                qs = parse_qs(parsed.query)
                try:
                    tid = int(qs["id"][0])
                    range_sec = int(qs.get("range", ["86400"])[0])
                except (KeyError, ValueError, IndexError):
                    self._send(400, "bad request", "text/plain")
                    return
                target = next((t for t in storage.list_targets(enabled_only=False)
                               if t["id"] == tid), None)
                if not target:
                    self._send(404, "not found", "text/plain")
                    return
                body = json.dumps({
                    "target": target,
                    "points": storage.series(tid, range_sec),
                }, ensure_ascii=False)
                self._send(200, body, "application/json; charset=utf-8")
            elif parsed.path == "/api/stats":
                self._send(200, json.dumps(storage.stats()),
                           "application/json; charset=utf-8")
            else:
                self._send(404, "not found", "text/plain")

    return Handler


def serve(storage, cfg):
    """在背景 thread 啟動 Dashboard，回傳 server 物件。"""
    bind = cfg["dashboard"].get("bind", "0.0.0.0")
    port = cfg["dashboard"].get("port", 8080)
    server = ThreadingHTTPServer((bind, port), make_handler(storage, cfg))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
