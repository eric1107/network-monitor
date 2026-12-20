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
.site-row{cursor:pointer;background:#181818;font-weight:600}
.loc-row{cursor:pointer;background:#141a22;font-weight:600}
.loc-row td:first-child{padding-left:34px}
.device-row td:first-child{padding-left:34px}
.device-row.in-loc td:first-child{padding-left:58px}
.site-row:hover{background:#202020}
.device-row td:first-child{padding-left:34px}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:8px;vertical-align:-1px}
.dot.green{background:#3d3}.dot.yellow{background:#fc3}.dot.red{background:#f44}.dot.gray{background:#666}
.arrow{display:inline-block;width:14px;color:#888}
canvas.mini{width:180px;height:36px;background:#181818;vertical-align:middle}
.nb-icon{cursor:pointer;margin-left:6px;vertical-align:-3px}
.nb-icon:hover{opacity:.75}
.conn-icon{cursor:pointer;margin-left:5px;vertical-align:-3px}
.conn-icon:hover{opacity:.75}
#modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:10}
#modal-box{background:#1c1c1c;border:1px solid #444;border-radius:8px;max-width:560px;
margin:8vh auto;padding:18px 22px;max-height:80vh;overflow:auto}
#modal-box h3{margin:0 0 10px;color:#9cf}
#modal-box table{font-size:13px}
#modal-box td:first-child{color:#999;width:130px}
#modal-close{float:right;background:#333;color:#ddd;border:1px solid #555;
border-radius:4px;padding:3px 12px;cursor:pointer}
</style></head><body>
<h1>DC–Branch 網路監控 <a href="/admin" style="font-size:13px">⚙ 後台管理</a></h1>
<div id="modal"><div id="modal-box"><button id="modal-close" onclick="closeModal()">關閉</button><h3 id="modal-title">設備詳細資料</h3><div id="modal-body">載入中…</div></div></div>
<div class="summary" id="summary">載入中…</div>
<div id="content"></div>
<script>
function cls(v,warn,crit){ if(v==null) return 'nodata'; if(v>=crit) return 'crit'; if(v>=warn) return 'warn'; return 'ok'; }
function fmt(v,suffix){ return v==null ? '—' : v.toFixed(1)+suffix; }
// 設備連通判定：有延遲數據=連得到；掉包100%或無數據=連不到
function reachable(t){ return t.median_ms!=null; }
// Site 紅綠燈：綠=全連得到、黃=部分連不到、紅=全部連不到、灰=尚無數據
function siteLight(devices){
  const withData=devices.filter(t=>t.loss_pct!=null);
  if(!withData.length) return 'gray';
  const up=withData.filter(reachable).length;
  if(up===withData.length) return 'green';
  if(up===0) return 'red';
  return 'yellow';
}
const expanded=new Set();  // 記住展開的 Site，自動更新時不收合
// 迷你趨勢圖（最近 3 小時）：中位數線 + 掉包紅底，點圖進大圖頁
function drawMini(cv,pts){
  const dpr=devicePixelRatio||1,W=180,H=36;
  cv.width=W*dpr;cv.height=H*dpr;
  const ctx=cv.getContext('2d');ctx.scale(dpr,dpr);
  if(!pts||!pts.length){ctx.fillStyle='#555';ctx.font='10px sans-serif';ctx.fillText('無數據',4,20);return;}
  const now=Date.now()/1000,t0=now-3*3600;
  let ymax=10;pts.forEach(p=>{if(p[1]!=null)ymax=Math.max(ymax,p[1]);});
  ymax*=1.15;
  const X=ts=>(ts-t0)/(3*3600)*W, Y=v=>H-2-(H-6)*v/ymax;
  pts.forEach(p=>{ if(p[2]>=20){ctx.fillStyle=p[2]>=50?'rgba(255,60,60,.35)':'rgba(255,210,60,.3)';
    ctx.fillRect(X(p[0]),0,Math.max(2,W/36),H);} });
  ctx.beginPath();let started=false;
  pts.forEach(p=>{ if(p[1]==null){started=false;return;}
    const x=X(p[0]),y=Y(p[1]); started?ctx.lineTo(x,y):ctx.moveTo(x,y); started=true; });
  ctx.strokeStyle='#6af';ctx.lineWidth=1.2;ctx.stroke();
}

// NetBox 設備 icon（router 圖示，內嵌 SVG 離線可用）；點開詳細資料彈窗，不開新頁
const NB_ICON='<svg class="nb-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#6af" stroke-width="1.8"><title>設備詳細資料（同步快取）</title><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v4M12 16.5v4M3.5 12h4M16.5 12h4"/><path d="M9.5 6l2.5-2.5L14.5 6M14.5 18l-2.5 2.5L9.5 18M6 14.5L3.5 12 6 9.5M18 9.5l2.5 2.5L18 14.5"/></svg>';
// 直連設備 icon：web（http/https，scheme 可在 config dashboard.device_web_scheme 設定，預設 https）與 ssh
const WEB_ICON='<svg class="conn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#7d7" stroke-width="1.8"><title>以瀏覽器連到設備</title><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.7 3.8 9S14.5 18.4 12 21c-2.5-2.6-3.8-5.7-3.8-9S9.5 5.6 12 3z"/></svg>';
const SSH_ICON='<svg class="conn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fd6" stroke-width="1.8"><title>SSH 連到設備</title><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12.5 15H17"/></svg>';
let webScheme='https';
function connIcons(t){
  const ip=encodeURIComponent(t.ip);
  return `<a href="${webScheme}://${ip}" target="_blank" rel="noopener" title="${webScheme}://${esc(t.ip)}">${WEB_ICON}</a>`+
         `<a href="ssh://${ip}" title="ssh ${esc(t.ip)}">${SSH_ICON}</a>`;
}
function esc(v){return String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;');}
async function showDevice(id,name){
  const m=document.getElementById('modal');m.style.display='block';
  document.getElementById('modal-title').textContent=name+' — 設備詳細資料（同步快取）';
  const body=document.getElementById('modal-body');body.textContent='載入中…';
  try{
    const r=await fetch('/api/device?id='+id);const d=await r.json();
    if(d.error){body.textContent='查詢失敗：'+d.error;return;}
    const rows=[['狀態',d.status],['Role',d.role],['型號',d.device_type],
      ['製造商',d.manufacturer],['Platform',d.platform],['序號',d.serial],
      ['Asset Tag',d.asset_tag],['Region',d.region],['Site',d.site],
      ['Location',d.location],['Rack',d.rack],['Primary IPv4',d.primary_ip4],
      ['Primary IPv6',d.primary_ip6],
      ['Tags',Array.isArray(d.tags)?d.tags.join(', '):d.tags],
      ['備註',d.comments],['NetBox 最後更新',d.last_updated]];
    const shown=rows.filter(r=>r[1]);
    body.innerHTML=shown.length?'<table>'+shown.map(r=>
      `<tr><td>${r[0]}</td><td>${esc(r[1])}</td></tr>`).join('')+'</table>'
      :'尚無快取資料，請先跑一次 --sync（或重新匯入 CSV）補齊。';
  }catch(e){body.textContent='查詢失敗：'+e;}
}
function closeModal(){document.getElementById('modal').style.display='none';}
document.getElementById('modal').addEventListener('click',e=>{
  if(e.target.id==='modal')closeModal();});
function toggleSite(key){
  expanded.has(key)?expanded.delete(key):expanded.add(key);
  refreshRows();
}
function refreshRows(){
  // Location 列：Site 展開才顯示；設備列：Site 展開且（無 Location 或 Location 展開）
  document.querySelectorAll('tr[data-sitekey]').forEach(tr=>{
    const siteOpen=expanded.has(tr.dataset.sitekey);
    const locKey=tr.dataset.lockey;
    tr.style.display=(siteOpen&&(!locKey||expanded.has(locKey)))?'':'none';
  });
  document.querySelectorAll('span[data-arrow]').forEach(sp=>{
    sp.textContent=expanded.has(sp.dataset.arrow)?'▾':'▸';});
}
async function load(){
  const [r,rm] = await Promise.all([fetch('/api/status'),fetch('/api/mini')]);
  const d = await r.json(); const mini = await rm.json();
  const th = d.threshold;
  if(d.web_scheme)webScheme=d.web_scheme;
  let crit=0,warn=0,ok=0,nodata=0;
  d.targets.forEach(t=>{
    if(t.median_ms==null && t.loss_pct==null) nodata++;
    else if((t.median_ms>=th.latency_crit_ms)||(t.loss_pct>=th.loss_crit_pct)) crit++;
    else if((t.median_ms>=th.latency_warn_ms)||(t.loss_pct>=th.loss_warn_pct)) warn++;
    else ok++;
  });
  // 兩層分組：Region Tag → Site → 設備
  const regions={};
  d.targets.forEach(t=>{
    const g=t.group_region_tag||'未分組';
    const s=t.group_site||'（未命名 Site）';
    regions[g]=regions[g]||{};
    (regions[g][s]=regions[g][s]||[]).push(t);
  });
  let siteTotal=0,siteRed=0,siteYellow=0;
  Object.values(regions).forEach(sites=>Object.values(sites).forEach(devs=>{
    siteTotal++;
    const light=siteLight(devs);
    if(light==='red')siteRed++; else if(light==='yellow')siteYellow++;
  }));
  document.getElementById('summary').textContent =
    `共 ${siteTotal} 個 Site、${d.targets.length} 台設備｜Site 異常 ${siteRed}、部分異常 ${siteYellow}`+
    `｜設備正常 ${ok}、警告 ${warn}、異常 ${crit}、無數據 ${nodata}｜更新 ${new Date().toLocaleTimeString()}`;
  const lightOrder={red:0,yellow:1,gray:2,green:3};
  let html='';
  for(const g of Object.keys(regions).sort()){
    const sites=regions[g];
    const siteNames=Object.keys(sites).sort((a,b)=>{
      const la=lightOrder[siteLight(sites[a])], lb=lightOrder[siteLight(sites[b])];
      return la!==lb?la-lb:a.localeCompare(b);});
    const devCount=siteNames.reduce((n,s)=>n+sites[s].length,0);
    html+=`<h2>${g}（${siteNames.length} 個 Site、${devCount} 台）</h2><table>
      <tr><th>Site / 設備</th><th>IP</th><th>延遲中位數</th><th>min–max</th><th>掉包</th><th>最近 3 小時</th><th>型號</th></tr>`;
    for(const s of siteNames){
      const devs=[...sites[s]].sort((a,b)=>
        (reachable(a)===reachable(b))?a.name.localeCompare(b.name):(reachable(a)?1:-1));
      const light=siteLight(devs);
      const up=devs.filter(reachable).length;
      const best=Math.min(...devs.filter(reachable).map(t=>t.median_ms),Infinity);
      const key=g+'|'+s;
      const isOpen=expanded.has(key);
      const regionPath=(devs.find(t=>t.region_path)||{}).region_path||'';
      const siteGroup=(devs.find(t=>t.site_group)||{}).site_group||'';
      const siteLabel=(siteGroup&&siteGroup!==s)?siteGroup+' / '+s:s;
      html+=`<tr class="site-row" onclick="toggleSite('${key.replace(/'/g,"\\'")}')">
        <td><span class="arrow" data-arrow="${key}">${isOpen?'▾':'▸'}</span><span class="dot ${light}"></span>${esc(siteLabel)}
          <span style="color:#888;font-weight:400">（${up}/${devs.length} 台連通${regionPath?'｜'+esc(regionPath):''}）</span></td>
        <td></td>
        <td class="${cls(isFinite(best)?best:null,th.latency_warn_ms,th.latency_crit_ms)}">${isFinite(best)?best.toFixed(1)+' ms（最佳）':'—'}</td>
        <td></td><td></td><td></td><td></td></tr>`;
      // Site 內依 Location（機房）分組；無 Location 的設備直接列在 Site 下
      const locs={};
      devs.forEach(t=>{const l=t.location_path||t.location||'';
        (locs[l]=locs[l]||[]).push(t);});
      const locNames=Object.keys(locs).sort((a,b)=>
        (a==='')-(b==='')||a.localeCompare(b));
      const devRow=(t,locKey)=>`<tr class="device-row${locKey?' in-loc':''}" data-sitekey="${key}"${locKey?` data-lockey="${locKey}"`:''} style="display:${isOpen&&(!locKey||expanded.has(locKey))?'':'none'}">
          <td><span class="dot ${t.loss_pct==null?'gray':(reachable(t)?'green':'red')}"></span><a href="/target?id=${t.id}">${esc(t.name)}</a>${connIcons(t)}${(t.source==='netbox'||t.source==='csv')?`<span onclick="showDevice(${t.id},'${t.name.replace(/'/g,"\\'")}')">${NB_ICON}</span>`:''}</td>
          <td>${t.ip}</td>
          <td class="${cls(t.median_ms,th.latency_warn_ms,th.latency_crit_ms)}">${fmt(t.median_ms,' ms')}</td>
          <td>${fmt(t.min_ms,'')}–${fmt(t.max_ms,' ms')}</td>
          <td class="${cls(t.loss_pct,th.loss_warn_pct,th.loss_crit_pct)}">${fmt(t.loss_pct,' %')}</td>
          <td><a href="/target?id=${t.id}"><canvas class="mini" data-mini="${t.id}"></canvas></a></td>
          <td>${esc(t.device_model||'')}</td></tr>`;
      for(const l of locNames){
        if(!l){ locs[l].forEach(t=>html+=devRow(t,'')); continue; }
        const ldevs=locs[l], lkey=key+'|'+l, lOpen=expanded.has(lkey);
        const lUp=ldevs.filter(reachable).length;
        const lBest=Math.min(...ldevs.filter(reachable).map(t=>t.median_ms),Infinity);
        html+=`<tr class="loc-row" data-sitekey="${key}" style="display:${isOpen?'':'none'}" onclick="toggleSite('${lkey.replace(/'/g,"\\'")}')">
          <td><span class="arrow" data-arrow="${lkey}">${lOpen?'▾':'▸'}</span><span class="dot ${siteLight(ldevs)}"></span>${esc(l)}
            <span style="color:#888;font-weight:400">（${lUp}/${ldevs.length} 台連通）</span></td>
          <td></td>
          <td class="${cls(isFinite(lBest)?lBest:null,th.latency_warn_ms,th.latency_crit_ms)}">${isFinite(lBest)?lBest.toFixed(1)+' ms（最佳）':'—'}</td>
          <td></td><td></td><td></td><td></td></tr>`;
        ldevs.forEach(t=>html+=devRow(t,lkey));
      }
    }
    html+='</table>';
  }
  document.getElementById('content').innerHTML=html;
  document.querySelectorAll('canvas[data-mini]').forEach(cv=>
    drawMini(cv,mini[cv.dataset.mini]));
}
load(); setInterval(load,60000);
</script></body></html>"""

TARGET_HTML = """<!DOCTYPE html>
<html lang="zh-TW"><head><meta charset="utf-8">
<title>趨勢圖</title>
<style>
body{font-family:system-ui,sans-serif;margin:20px;background:#111;color:#ddd}
a{color:#9cf} canvas{background:#fff;width:100%;border:1px solid #444}
h3{font-size:15px;color:#9cf;margin:22px 0 4px}
.stats{color:#aaa;font-size:13px;margin:2px 0 6px}
</style></head><body>
<p><a href="/">← 回總覽</a></p>
<h2 id="title">載入中…</h2>
<div id="charts"></div>
<p style="color:#888;font-size:12px">中位數線＋min/max 分布帶；掉包色階：藍 &lt;5%、金 5–20%、橘 20–50%、紅 ≥50%（線段顏色）</p>
<script>
const id=new URLSearchParams(location.search).get('id');
// SmokePing 標準四尺規：3 小時 / 30 小時 / 10 天 / 400 天
const RANGES=[['最近 3 小時',3*3600],['最近 30 小時',30*3600],
              ['最近 10 天',10*86400],['最近 400 天',400*86400]];
const chartsEl=document.getElementById('charts');
RANGES.forEach(([label],i)=>{
  const h=document.createElement('h3');h.textContent=label;chartsEl.appendChild(h);
  const st=document.createElement('div');st.className='stats';st.id='stats'+i;chartsEl.appendChild(st);
  const c=document.createElement('canvas');c.id='chart'+i;c.height=220;chartsEl.appendChild(c);
});
function lossColor(loss){
  if(loss==null||loss<5)return '#0057b8';
  if(loss<20)return '#c9a000';
  if(loss<50)return '#e67300';
  return '#d00';
}
async function load(){
  for(let i=0;i<RANGES.length;i++){
    const sec=RANGES[i][1];
    const r=await fetch(`/api/series?id=${id}&range=${sec}`); const d=await r.json();
    if(i===0)document.getElementById('title').textContent=
      `${d.target.name}（${d.target.ip}）${d.target.group_site||''}`;
    draw(document.getElementById('chart'+i),d.points,sec);
    const pts=d.points.filter(p=>p.median_ms!=null);
    const el=document.getElementById('stats'+i);
    if(pts.length){
      const med=pts.map(p=>p.median_ms);
      const avg=med.reduce((a,b)=>a+b,0)/med.length;
      const mx=Math.max(...pts.map(p=>p.max_ms||p.median_ms));
      const lossAvg=d.points.reduce((a,p)=>a+(p.loss_pct||0),0)/d.points.length;
      el.textContent=`平均 ${avg.toFixed(1)} ms｜最大 ${mx.toFixed(1)} ms｜平均掉包 ${lossAvg.toFixed(1)} %｜${d.points.length} 點`;
    }else el.textContent='此範圍尚無數據';
  }
}
function fmtTick(ts,rangeSec){
  const d=new Date(ts*1000);
  const p=n=>String(n).padStart(2,'0');
  if(rangeSec<=30*3600)return p(d.getHours())+':'+p(d.getMinutes());
  if(rangeSec<=10*86400)return (d.getMonth()+1)+'/'+d.getDate()+' '+p(d.getHours())+':00';
  return d.getFullYear()+'/'+(d.getMonth()+1);
}
function draw(c,points,rangeSec){
  const H=220,padL=70,padR=14,padT=12,padB=34;
  const W=c.clientWidth||900;
  c.width=W*devicePixelRatio; c.height=H*devicePixelRatio;
  const ctx=c.getContext('2d'); ctx.scale(devicePixelRatio,devicePixelRatio);
  ctx.clearRect(0,0,W,H);
  const now=Date.now()/1000,t1=now,t0=now-rangeSec;
  ctx.font='13px sans-serif';
  if(!points.length){ctx.fillStyle='#666';ctx.fillText('此範圍尚無數據',padL,H/2);return;}
  let ymax=0; points.forEach(p=>{if(p.max_ms)ymax=Math.max(ymax,p.max_ms);});
  ymax=Math.max(ymax*1.15,10);
  const X=ts=>padL+(W-padL-padR)*(ts-t0)/rangeSec;
  const Y=v=>H-padB-(H-padT-padB)*v/ymax;
  // 格線與 Y 軸（大字）
  ctx.strokeStyle='#ddd';ctx.fillStyle='#333';
  for(let i=0;i<=4;i++){const v=ymax*i/4,y=Y(v);
    ctx.beginPath();ctx.moveTo(padL,y);ctx.lineTo(W-padR,y);ctx.stroke();
    ctx.textAlign='right';ctx.fillText(v.toFixed(0)+' ms',padL-8,y+4);}
  // X 軸刻度（大字，約 8 格）
  ctx.textAlign='center';
  for(let i=0;i<=8;i++){const ts=t0+rangeSec*i/8,x=X(ts);
    ctx.strokeStyle='#eee';ctx.beginPath();ctx.moveTo(x,padT);ctx.lineTo(x,H-padB);ctx.stroke();
    ctx.fillStyle='#333';ctx.fillText(fmtTick(ts,rangeSec),x,H-12);}
  // min/max 分布帶（煙）
  ctx.beginPath();let started=false;
  points.forEach(p=>{if(p.max_ms==null){started=false;return;}
    const x=X(p.ts),y=Y(p.max_ms);
    started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true;});
  [...points].reverse().forEach(p=>{if(p.min_ms==null)return;ctx.lineTo(X(p.ts),Y(p.min_ms));});
  ctx.closePath();ctx.fillStyle='rgba(90,140,220,.35)';ctx.fill();
  // 中位數線（依掉包率著色，逐段畫）
  ctx.lineWidth=1.8;
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i];
    if(a.median_ms==null||b.median_ms==null)continue;
    ctx.beginPath();ctx.moveTo(X(a.ts),Y(a.median_ms));ctx.lineTo(X(b.ts),Y(b.median_ms));
    ctx.strokeStyle=lossColor(b.loss_pct);ctx.stroke();
  }
  // 全掉包點：底部紅標記
  points.forEach(p=>{if(p.median_ms==null&&p.loss_pct>=50){
    ctx.fillStyle='#d00';ctx.fillRect(X(p.ts)-1,H-padB-4,2,4);}});
}
load(); setInterval(load,60000);
window.addEventListener('resize',load);
</script></body></html>"""


ADMIN_HTML = """<!DOCTYPE html>
<html lang="zh-TW"><head><meta charset="utf-8">
<title>後台管理 — DC–Branch 網路監控</title>
<style>
body{font-family:system-ui,sans-serif;margin:20px;background:#111;color:#ddd}
h1{font-size:20px} h2{font-size:16px;color:#9cf;margin:26px 0 8px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid #333;padding:5px 8px;text-align:left}
tr:hover{background:#1c1c1c} a{color:#9cf;text-decoration:none}
input,select{background:#1c1c1c;color:#ddd;border:1px solid #444;border-radius:4px;
padding:5px 8px;margin:0 6px 8px 0}
button{background:#245;color:#ddd;border:1px solid #468;border-radius:4px;
padding:5px 14px;cursor:pointer}
button.danger{background:#522;border-color:#844}
button.plain{background:#222;border-color:#444}
.off{color:#777}.src{color:#9cf}
#msg{color:#7d7;font-size:13px;margin-left:10px}
</style></head><body>
<p><a href="/">← 回總覽</a></p>
<h1>後台管理</h1>

<h2>新增自訂設備</h2>
<div>
  <input id="f-name" placeholder="設備名稱（hostname）" size="22">
  <input id="f-ip" placeholder="IP" size="16">
  <input id="f-catalog" placeholder="Catalog（分組，如 APAC）" size="20" list="catalogs">
  <datalist id="catalogs"></datalist>
  <input id="f-site" placeholder="Site" size="20" list="sites">
  <datalist id="sites"></datalist>
  <input id="f-location" placeholder="Location（機房，如 NTC.MER.02F）" size="24" list="locations">
  <datalist id="locations"></datalist>
  <input id="f-model" placeholder="型號（可空）" size="16">
  <button onclick="addTarget()">新增</button><span id="msg"></span>
  <div style="color:#888;font-size:12px">Catalog / Site / Location 可直接打新的名稱，就會建立新分組；打既有名稱則歸入該組。Location 是機房名稱，之後與溫控整合時用它對房間。</div>
</div>

<h2>監控設備清單 <span id="count" style="color:#888;font-size:13px"></span></h2>
<input id="filter" placeholder="篩選：名稱 / IP / Site / Location / 來源" size="34" oninput="render()">
<div id="content">載入中…</div>

<script>
let all=[];
function esc(v){return String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;');}
async function load(){
  const r=await fetch('/api/admin/targets');all=await r.json();
  const cats=[...new Set(all.map(t=>t.group_region_tag).filter(Boolean))];
  const sites=[...new Set(all.map(t=>t.group_site).filter(Boolean))];
  const locs=[...new Set(all.map(t=>t.location).filter(Boolean))];
  document.getElementById('catalogs').innerHTML=cats.map(c=>`<option value="${esc(c)}">`).join('');
  document.getElementById('sites').innerHTML=sites.map(c=>`<option value="${esc(c)}">`).join('');
  document.getElementById('locations').innerHTML=locs.map(c=>`<option value="${esc(c)}">`).join('');
  render();
}
function render(){
  const q=document.getElementById('filter').value.toLowerCase();
  const rows=all.filter(t=>!q||[t.name,t.ip,t.group_site,t.location,t.location_path,t.region_path,t.group_region_tag,t.source]
    .join(' ').toLowerCase().includes(q));
  document.getElementById('count').textContent=
    `共 ${all.length} 台（啟用 ${all.filter(t=>t.enabled).length}）`+
    (q?`，篩選後 ${rows.length} 台`:'');
  let html='<table><tr><th>名稱</th><th>IP</th><th>Catalog</th><th>Region</th><th>Site</th>'+
    '<th>Location（機房）</th><th>Rack</th><th>型號</th><th>來源</th><th>狀態</th><th>操作</th></tr>';
  for(const t of rows){
    html+=`<tr class="${t.enabled?'':'off'}"><td>${esc(t.name)}</td><td>${esc(t.ip)}</td>`+
      `<td>${esc(t.group_region_tag)}</td><td>${esc(t.region_path)}</td>`+
      `<td>${esc((t.site_group&&t.site_group!==t.group_site)?t.site_group+' / '+t.group_site:t.group_site)}</td>`+
      `<td>${esc(t.location_path||t.location)}</td><td>${esc(t.rack)}</td>`+
      `<td>${esc(t.device_model)}</td><td class="src">${esc(t.source)}</td>`+
      `<td>${t.enabled?'啟用':'停用'}</td><td>`+
      `<button class="plain" onclick="toggle(${t.id},${t.enabled?0:1})">${t.enabled?'停用':'啟用'}</button> `+
      `<button class="danger" onclick="del(${t.id},'${esc(t.name).replace(/'/g,"\\\\'")}')">刪除</button></td></tr>`;
  }
  document.getElementById('content').innerHTML=html+'</table>';
}
async function post(url,data){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(data)});
  return r.json();
}
async function addTarget(){
  const name=document.getElementById('f-name').value.trim();
  const ip=document.getElementById('f-ip').value.trim();
  if(!name||!ip){alert('名稱和 IP 必填');return;}
  const d=await post('/api/admin/add',{name,ip,
    group_region_tag:document.getElementById('f-catalog').value.trim(),
    group_site:document.getElementById('f-site').value.trim(),
    location:document.getElementById('f-location').value.trim(),
    location_path:document.getElementById('f-location').value.trim(),
    device_model:document.getElementById('f-model').value.trim()});
  document.getElementById('msg').textContent=d.error?('失敗：'+d.error):('已新增 '+name);
  if(!d.error){document.getElementById('f-name').value='';
    document.getElementById('f-ip').value='';load();}
}
async function toggle(id,enabled){await post('/api/admin/toggle',{id,enabled});load();}
async function del(id,name){
  if(!confirm('刪除 '+name+'？量測歷史也會一起刪除。'+
    '\\n（netbox/csv 來源的設備下次同步/匯入會再回來）'))return;
  await post('/api/admin/delete',{id});load();
}
load();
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
            elif parsed.path == "/admin":
                self._send(200, ADMIN_HTML)
            elif parsed.path == "/api/device":
                # v1.7：直接讀 sync/CSV 匯入時存進 DB 的快取，不再即時打 NetBox API
                qs = parse_qs(parsed.query)
                try:
                    tid = int(qs["id"][0])
                except (KeyError, ValueError, IndexError):
                    self._send(400, "bad request", "text/plain")
                    return
                target = next((t for t in storage.list_targets(enabled_only=False)
                               if t["id"] == tid), None)
                if not target:
                    self._send(200, json.dumps({"error": "找不到設備"}),
                               "application/json; charset=utf-8")
                    return
                site_disp = target.get("group_site", "")
                if target.get("site_group") and target["site_group"] != site_disp:
                    site_disp = f"{target['site_group']} / {site_disp}"
                detail = {
                    "name": target.get("name", ""),
                    "status": target.get("netbox_status", ""),
                    "role": target.get("role", ""),
                    "device_type": target.get("device_model", ""),
                    "manufacturer": target.get("manufacturer", ""),
                    "platform": target.get("platform", ""),
                    "serial": target.get("serial", ""),
                    "asset_tag": target.get("asset_tag", ""),
                    "site": site_disp,
                    "region": target.get("region_path", ""),
                    "location": target.get("location_path", "")
                                or target.get("location", ""),
                    "rack": target.get("rack", ""),
                    "primary_ip4": target.get("ip", ""),
                    "primary_ip6": target.get("primary_ip6", ""),
                    "tags": target.get("tags", ""),
                    "comments": target.get("comments", ""),
                    "last_updated": target.get("netbox_updated", ""),
                }
                self._send(200, json.dumps(detail, ensure_ascii=False),
                           "application/json; charset=utf-8")
            elif parsed.path == "/api/admin/targets":
                body = json.dumps(storage.list_targets(enabled_only=False),
                                  ensure_ascii=False)
                self._send(200, body, "application/json; charset=utf-8")
            elif parsed.path == "/api/status":
                body = json.dumps({
                    "targets": storage.latest_status(),
                    "threshold": cfg["threshold"],
                    "web_scheme": cfg["dashboard"].get(
                        "device_web_scheme", "https"),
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
            elif parsed.path == "/api/mini":
                body = json.dumps(storage.mini_series())
                self._send(200, body, "application/json; charset=utf-8")
            elif parsed.path == "/api/stats":
                self._send(200, json.dumps(storage.stats()),
                           "application/json; charset=utf-8")
            else:
                self._send(404, "not found", "text/plain")

        def do_POST(self):
            if not self._auth_ok():
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="network-monitor"')
                self.end_headers()
                return
            parsed = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            except (ValueError, UnicodeDecodeError):
                self._send(400, json.dumps({"error": "bad json"}),
                           "application/json; charset=utf-8")
                return
            if parsed.path == "/api/admin/add":
                name = str(data.get("name", "")).strip()
                ip = str(data.get("ip", "")).strip().split("/")[0]
                if not name or not ip:
                    self._send(200, json.dumps({"error": "名稱和 IP 必填"}),
                               "application/json; charset=utf-8")
                    return
                tid = storage.add_manual_target({
                    "name": name, "ip": ip,
                    "group_region_tag": str(data.get("group_region_tag", "")).strip(),
                    "group_site": str(data.get("group_site", "")).strip(),
                    "location": str(data.get("location", "")).strip(),
                    "location_path": str(data.get("location_path", "")).strip()
                                     or str(data.get("location", "")).strip(),
                    "device_model": str(data.get("device_model", "")).strip(),
                })
                self._send(200, json.dumps({"ok": True, "id": tid}),
                           "application/json; charset=utf-8")
            elif parsed.path == "/api/admin/toggle":
                storage.set_target_enabled(int(data["id"]), bool(data.get("enabled")))
                self._send(200, json.dumps({"ok": True}),
                           "application/json; charset=utf-8")
            elif parsed.path == "/api/admin/delete":
                storage.delete_target(int(data["id"]))
                self._send(200, json.dumps({"ok": True}),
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
