"""Dashboard：Availability 總覽、Performance、SLA Reference 與後台設定。

- 標準函式庫 http.server，HTTP Basic Auth，離線可用。
- 首頁以設備類型／區域 100% 堆疊條呈現目前狀態，點選可篩選。
- 設備頁顯示 latency／loss／jitter、baseline、事件與 SmokePing 趨勢圖。
- 後台可調整非敏感營運設定；NetBox token、base_url 與帳密只留在 config.json。
"""

import base64
from collections import Counter
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import settings as settings_mod
import sync as sync_mod


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-TW" data-theme="__THEME__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>DC–Branch 網路監控</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--panel2:#1c2330;--line:#30363d;--text:#e6edf3;--muted:#b6c0cc;--blue:#58a6ff;--green:#3fb950;--yellow:#d29922;--orange:#f0883e;--red:#f85149;--gray:#6e7681}
html[data-theme="light"]{--bg:#f4f6f8;--panel:#fff;--panel2:#eef2f6;--line:#cfd8e3;--text:#17202a;--muted:#52606d;--blue:#075db3;--green:#137333;--yellow:#9a6a00;--orange:#b45309;--red:#b3261e;--gray:#68707a}
html[data-theme="light"] body{background:var(--bg);color:var(--text)}
html[data-theme="light"] .nav button.active,html[data-theme="light"] .seg button.active,html[data-theme="light"] .controls button.active{background:#cfe5fb;border-color:#7fb3e8;color:#17202a}
html[data-theme="light"] .stack{background:#e5e9ee;border-color:#c8d0da}
html[data-theme="light"] tr:hover{background:#f0f4f8}
html[data-theme="light"] .site-row{background:#edf2f7}html[data-theme="light"] .loc-row{background:#f7f9fb}
html[data-theme="light"] canvas.mini{background:#f7f9fb}
html[data-theme="light"] .heat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(105px,1fr));gap:7px}.heat-cell{border-radius:9px;padding:9px 7px;text-align:center;cursor:pointer;color:#101820}.heat-cell:hover{filter:brightness(1.12)}.heat-site{font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.heat-ms{font-size:12px}.heat-up{background:#54d17a}.heat-warning{background:#f2c94c}.heat-critical{background:#f2994a}.heat-down{background:#eb5757;color:#fff}.heat-nodata{background:#9aa4ae}.heat-region{font-weight:700;margin:12px 0 6px}.hint{background:#fff4d6;border-color:#d9b45b;color:#6b4e00}
html[data-theme="light"] select,html[data-theme="light"] input{background:#fff!important;color:#17202a!important;border-color:#b8c4d1!important}

*{box-sizing:border-box}body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:var(--bg);color:var(--text)}
a{color:var(--blue);text-decoration:none}button,input,select{font:inherit}
.wrap{max-width:1500px;margin:0 auto;padding:18px 22px 36px}
.top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap}
h1{font-size:24px;margin:0}h2{font-size:17px;margin:0 0 12px}h3{font-size:15px;color:var(--blue)}
.sub{color:var(--muted);font-size:13px;margin-top:5px}
.nav{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
.nav button,.seg button,.btn{background:var(--panel2);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:7px 13px;cursor:pointer}
.nav button.active,.seg button.active{background:#1f4d7a;border-color:#2f6fab}
.controls{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:12px 0}
.seg{display:flex;gap:5px}.seg button{padding:5px 10px;font-size:13px}
select,input[type=search],input[type=month]{background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:7px;padding:7px 9px}
.kpis{display:grid;grid-template-columns:repeat(6,minmax(130px,1fr));gap:12px;margin:14px 0}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;cursor:pointer;min-height:96px}
.kpi:hover{border-color:#4b5563}.kpi .num{font-size:30px;font-weight:700}.kpi .label{color:var(--muted);font-size:13px;margin-top:3px}
.kpi .small{font-size:12px;color:var(--muted);margin-top:7px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}
.bar-row{display:grid;grid-template-columns:150px 1fr 190px;gap:10px;align-items:center;margin:11px 0}
.bar-name{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.stack{display:flex;height:28px;background:#222;border-radius:6px;overflow:hidden;border:1px solid #333}
.segbar{min-width:0;display:flex;align-items:center;justify-content:center;color:#111;font-size:12px;font-weight:700;cursor:pointer;overflow:hidden}
.segbar:hover{filter:brightness(1.18)}.up-bg{background:var(--green)}.warning-bg{background:var(--yellow)}.critical-bg{background:var(--orange)}.down-bg{background:var(--red);color:#fff}.nodata-bg{background:var(--gray);color:#fff}
.bar-meta{font-size:12px;color:var(--muted);text-align:right}.bar-score{font-size:22px;font-weight:800;line-height:1.1}.score-good{color:var(--green)}.score-mid{color:var(--yellow)}.score-bad{color:var(--red)}
.legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:13px;margin:8px 0}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:7px;vertical-align:-1px}
.dot.up{background:var(--green)}.dot.warning{background:var(--yellow)}.dot.critical{background:var(--orange)}.dot.down{background:var(--red)}.dot.nodata{background:var(--gray)}
.heat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(105px,1fr));gap:7px}.heat-cell{border-radius:9px;padding:9px 7px;text-align:center;cursor:pointer;color:#101820}.heat-cell:hover{filter:brightness(1.12)}.heat-site{font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.heat-ms{font-size:12px}.heat-up{background:#54d17a}.heat-warning{background:#f2c94c}.heat-critical{background:#f2994a}.heat-down{background:#eb5757;color:#fff}.heat-nodata{background:#9aa4ae}.heat-region{font-weight:700;margin:12px 0 6px}.hint{background:#2b2111;border:1px solid #6b4e16;color:#f2cc60;border-radius:9px;padding:10px 13px;margin:8px 0;font-size:14px}
.filterbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:14px 0}
.chip{background:#1f4d7a;border:1px solid #2f6fab;border-radius:999px;padding:5px 11px;font-size:13px}
.chip button{background:none;border:0;color:white;cursor:pointer;margin-left:5px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:middle}
th{color:var(--muted);font-weight:600}tr:hover{background:#1a2029}
.site-row{cursor:pointer;background:#171d27;font-weight:650}.loc-row{cursor:pointer;background:#141a24;font-weight:600}
.loc-row td:first-child{padding-left:34px}.device-row td:first-child{padding-left:34px}.device-row.in-loc td:first-child{padding-left:58px}
.arrow{display:inline-block;width:15px;color:var(--muted)}canvas.mini{width:180px;height:36px;background:#11161d;vertical-align:middle}
.reason{color:var(--muted);font-size:12px;max-width:360px}.ok{color:var(--green)}.warn{color:var(--yellow)}.crit{color:var(--orange)}.bad{color:var(--red)}.muted{color:var(--muted)}
.nb-icon,.conn-icon{cursor:pointer;margin-left:5px;vertical-align:-3px}.nb-icon:hover,.conn-icon:hover{opacity:.75}
#modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.68);z-index:10}
#modal-box{background:var(--panel);border:1px solid var(--line);border-radius:10px;max-width:580px;margin:8vh auto;padding:18px 22px;max-height:80vh;overflow:auto}
#modal-close{float:right}.hidden{display:none!important}
@media(max-width:1000px){.kpis{grid-template-columns:repeat(3,1fr)}.grid2{grid-template-columns:1fr}.bar-row{grid-template-columns:110px 1fr}.bar-meta{grid-column:2;text-align:left}}
@media(max-width:620px){.wrap{padding:14px}.kpis{grid-template-columns:repeat(2,1fr)}canvas.mini{width:120px}}
</style></head><body><div class="wrap">
<div class="top"><div><h1>DC–Branch 網路監控</h1><div class="sub" id="summary">載入中…</div></div>
<div style="display:flex;gap:10px;align-items:center"><label style="display:inline-flex;gap:6px;align-items:center">🌐 <select id="langSel" aria-label="Language" style="background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:7px;padding:7px"><option value="zh-TW">繁體中文</option><option value="en">English</option><option value="ja">日本語</option><option value="ko">한국어</option></select></label><a class="btn" id="adminLink" href="/admin">⚙ 後台管理與設定</a><a class="btn" href="/logout">登出</a></div></div>
<div class="nav">
<button data-view="overview" class="active" onclick="showView('overview')">Availability 總覽</button>
<button data-view="report" onclick="showView('report')">Availability 清單</button><a class="btn" href="/events">Event Log</a>
</div>

<section id="view-overview">
<div class="controls"><span class="muted">期間</span><div class="seg" id="periodSeg">
<button data-period="day" class="active">Daily</button><button data-period="week">Weekly</button>
<button data-period="month">Monthly</button><button data-period="year">Yearly</button></div>
<select id="modeSel"><option value="rolling">Rolling（最近期間）</option><option value="calendar">Calendar（本日／本週／本月／本年）</option></select>
<span class="muted" id="periodText"></span></div>
<div id="hints"></div><div class="kpis" id="kpis"></div>
<div class="legend"><span><i class="dot up"></i>Up</span><span><i class="dot warning"></i>Warning</span>
<span><i class="dot critical"></i>Critical</span><span><i class="dot down"></i>Down</span><span><i class="dot nodata"></i>No data</span>
<span>堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。</span></div>
<div class="grid2">
<div class="panel"><h2>依設備類型 Availability</h2><div id="roleBars"></div></div>
<div class="panel"><h2>依全球區域 Availability</h2><div id="regionBars"></div></div>
</div>
<div class="panel"><h2>Site Performance</h2><div id="siteHeatmap">載入中…</div></div>
<div class="grid2" style="margin-top:14px"><div class="panel"><h2>高延遲 Top 10</h2><div id="topLatency">載入中…</div></div>
<div class="panel"><h2>高 Loss Top 10</h2><div id="topLoss">載入中…</div></div></div>
<div class="filterbar" id="deviceList"><strong>設備清單</strong><input type="search" id="search" placeholder="搜尋設備 / Site / Location / IP" size="34">
<span class="muted" id="filterCount"></span><span id="filterChip"></span>
<button class="btn" style="margin-left:auto" onclick="window.scrollTo({top:0,behavior:'smooth'})">回到頂部</button></div>
<div id="content"></div>
</section>

<section id="view-report" class="hidden">
<div class="controls"><label>分組 <select id="reportGroup">
<option value="role">設備類型</option><option value="region">區域</option>
<option value="site">Site</option><option value="location">Location（機房）</option>
<option value="target">設備</option></select></label>
<button class="btn" onclick="loadReport()">更新清單</button>
<span class="muted">期間與 Rolling／Calendar 沿用上方總覽設定。</span></div>
<div class="panel"><h2 id="reportTitle">Availability 清單</h2><div id="reportTable">載入中…</div></div>
</section>

</div>

<div id="modal"><div id="modal-box"><button id="modal-close" class="btn" onclick="closeModal()">關閉</button>
<h3 id="modal-title">設備詳細資料</h3><div id="modal-body">載入中…</div></div></div>

<script>
const STATES=['up','warning','critical','down','nodata'];
const STATE_LABEL={up:'Up',warning:'Warning',critical:'Critical',down:'Down',nodata:'No data'};
let period='day',mode='rolling',overview=null,mini={},filter=null,webScheme='https';
const expanded=new Set();
function esc(v){return String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function fmt(v,suffix='',digits=1){return v==null||!isFinite(v)?'—':Number(v).toFixed(digits)+suffix;}
function pct(v){return v==null?'—':Number(v).toFixed(v>=99.9?3:2)+'%';}
function stateClass(s){return s==='up'?'ok':s==='warning'?'warn':s==='critical'?'crit':s==='down'?'bad':'muted';}
function showView(view){
 document.querySelectorAll('.nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
 ['overview','report'].forEach(v=>document.getElementById('view-'+v).classList.toggle('hidden',v!==view));
 if(view==='report')loadReport();
}
document.querySelectorAll('#periodSeg button').forEach(b=>b.onclick=()=>{
 period=b.dataset.period;document.querySelectorAll('#periodSeg button').forEach(x=>x.classList.toggle('active',x===b));load();
});
document.getElementById('modeSel').onchange=e=>{mode=e.target.value;load();};
document.getElementById('search').oninput=renderTree;
const NB_ICON='<svg class="nb-icon" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#58a6ff" stroke-width="1.8"><title>設備詳細資料（同步快取）</title><circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v4M12 16.5v4M3.5 12h4M16.5 12h4"/><path d="M9.5 6l2.5-2.5L14.5 6M14.5 18l-2.5 2.5L9.5 18M6 14.5L3.5 12 6 9.5M18 9.5l2.5 2.5L18 14.5"/></svg>';
const WEB_ICON='<svg class="conn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3fb950" stroke-width="1.8"><title>以瀏覽器連到設備</title><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.7 3.8 9S14.5 18.4 12 21c-2.5-2.6-3.8-5.7-3.8-9S9.5 5.6 12 3z"/></svg>';
const SSH_ICON='<svg class="conn-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#d29922" stroke-width="1.8"><title>SSH 連到設備</title><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12.5 15H17"/></svg>';
function connIcons(t){const ip=encodeURIComponent(t.ip);return `<a href="${webScheme}://${ip}" target="_blank" rel="noopener">${WEB_ICON}</a><a href="ssh://${ip}">${SSH_ICON}</a>`;}
async function showDevice(id,name){
 const m=document.getElementById('modal');m.style.display='block';
 document.getElementById('modal-title').textContent=name+' — 設備詳細資料（同步快取）';
 const body=document.getElementById('modal-body');body.textContent='載入中…';
 try{const d=await(await fetch('/api/device?id='+id)).json();
  if(d.error){body.textContent='查詢失敗：'+d.error;return;}
  const rows=[['狀態',d.status],['Role',d.role],['型號',d.device_type],['製造商',d.manufacturer],['Platform',d.platform],['序號',d.serial],['Asset Tag',d.asset_tag],['Region',d.region],['Site',d.site],['Location',d.location],['Rack',d.rack],['Primary IPv4',d.primary_ip4],['Primary IPv6',d.primary_ip6],['Tags',d.tags],['備註',d.comments],['NetBox 最後更新',d.last_updated]].filter(r=>r[1]);
  body.innerHTML=rows.length?'<table>'+rows.map(r=>`<tr><td>${r[0]}</td><td>${esc(r[1])}</td></tr>`).join('')+'</table>':'尚無快取資料，請先同步 NetBox 或重新匯入 CSV。';
 }catch(e){body.textContent='查詢失敗：'+e;}
}
function closeModal(){document.getElementById('modal').style.display='none';}
document.getElementById('modal').addEventListener('click',e=>{if(e.target.id==='modal')closeModal();});
function setFilter(next){filter=next;renderTree();document.getElementById('deviceList').scrollIntoView({behavior:'smooth',block:'start'});}
function clearFilter(){filter=null;renderTree();}
function drawMini(cv,pts){
 const dpr=devicePixelRatio||1,W=cv.clientWidth||180,H=36;cv.width=W*dpr;cv.height=H*dpr;
 const ctx=cv.getContext('2d');ctx.scale(dpr,dpr);
 if(!pts||!pts.length){ctx.fillStyle='#777';ctx.font='10px sans-serif';ctx.fillText('無數據',4,20);return;}
 const now=Date.now()/1000,t0=now-3*3600;let ymax=10;pts.forEach(p=>{if(p[1]!=null)ymax=Math.max(ymax,p[1]);});ymax*=1.15;
 const X=ts=>(ts-t0)/(3*3600)*W,Y=v=>H-2-(H-6)*v/ymax;
 pts.forEach(p=>{if(p[2]>=5){ctx.fillStyle=p[2]>=20?'rgba(248,81,73,.35)':'rgba(210,153,34,.32)';ctx.fillRect(X(p[0]),0,Math.max(2,W/36),H);}});
 ctx.beginPath();let started=false;
 pts.forEach(p=>{if(p[1]==null){started=false;return;}const x=X(p[0]),y=Y(p[1]);started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true;});
 ctx.strokeStyle='#58a6ff';ctx.lineWidth=1.2;ctx.stroke();
}
function renderBars(el,rows,kind){
 el.innerHTML=rows.map(row=>{
  const segments=STATES.map(state=>{
   const count=row.current[state]||0;if(!count)return '';
   const width=100*count/row.total;
   return `<div class="segbar ${state}-bg" style="width:${width}%" title="${esc(row.name)} ${STATE_LABEL[state]} ${count} 台" onclick='setFilter(${JSON.stringify({kind,name:row.name,state})})'>${width>=7?count:''}</div>`;
  }).join('');
  return `<div class="bar-row"><div class="bar-name" title="${esc(row.name)}">${esc(row.name)}</div>
   <div class="stack">${segments}</div>
   <div class="bar-meta"><span class="bar-score ${row.availability_pct>=99?'score-good':row.availability_pct>=95?'score-mid':'score-bad'}">${pct(row.availability_pct)}</span><br>${row.total} 台・Down ${row.downtime_minutes||0} 分</div></div>`;
 }).join('')||'<div class="muted">尚無資料</div>';
}
function durationText(sec){if(sec==null)return '—';if(sec<3600)return Math.round(sec/60)+' 分';if(sec<86400)return (sec/3600).toFixed(1)+' 小時';return (sec/86400).toFixed(1)+' 天';}
function renderRisk(){
 const risk=overview.performance_risk||{},total=Math.max(1,overview.total_devices);
 const rows=[['觀測 Baseline 異常',risk.baseline||0,'warning'],['路徑延遲超限',risk.path||0,'critical'],['Loss／Jitter 異常',risk.loss_jitter||0,'down'],['Down',risk.down||0,'down'],['No data',risk.nodata||0,'nodata']];
 document.getElementById('riskBars').innerHTML=rows.map(([label,count,state])=>`<div class="bar-row"><div class="bar-name">${label}</div><div class="stack"><div class="segbar ${state}-bg" style="width:${Math.max(count?2:0,100*count/total)}%">${count||''}</div></div><div class="bar-meta">${count} 台</div></div>`).join('');
}
function renderAttention(){
 const rows=overview.attention||[];
 const triggerLabel={baseline:'Baseline',path:'路徑門檻',loss_jitter:'Loss/Jitter',down:'Down',nodata:'No data'};
 document.getElementById('attention').innerHTML=rows.length?`<table><thead><tr><th>狀態</th><th>Site / 設備</th><th>延遲</th><th>Baseline P95</th><th>觸發</th><th>持續</th></tr></thead><tbody>${rows.map(t=>`<tr><td class="${stateClass(t.state)}">${STATE_LABEL[t.state]}</td><td><a href="/target?id=${t.id}">${esc(t.site||'')} / ${esc(t.name)}</a><div class="small">${esc(t.reason||'')}</div></td><td>${fmt(t.median_ms,' ms')}</td><td>${t.baseline_p95_ms==null?'learning':fmt(t.baseline_p95_ms,' ms')+(t.baseline_ratio?' · '+t.baseline_ratio.toFixed(2)+'×':'')}</td><td>${t.triggers.map(k=>triggerLabel[k]||k).join('＋')}</td><td>${durationText(t.duration_sec)}</td></tr>`).join('')}</tbody></table>`:'<div class="muted">目前沒有需要關注的異常設備。</div>';
}
function renderSiteHeatmap(){
 const rows=overview.site_performance||[];let html='',last='';
 for(const r of rows){if(r.region!==last){last=r.region;html+=`<div class="heat-region">${esc(r.region)}</div><div class="heat-grid">`;}
  html+=`<div class="heat-cell heat-${r.state}" title="${esc(r.site)} ${r.abnormal}/${r.total} abnormal" onclick='setFilter(${JSON.stringify({kind:"site",name:r.site})})'><div class="heat-site">${esc(r.site)}</div><div class="heat-ms">${r.state==='down'?'Down':r.latency_ms==null?'No data':fmt(r.latency_ms,' ms',0)}${r.abnormal?' · '+r.abnormal+'/'+r.total:''}</div></div>`;
  const next=rows[rows.indexOf(r)+1];if(!next||next.region!==r.region)html+='</div>';}
 document.getElementById('siteHeatmap').innerHTML=html||'<div class="muted">尚無 Performance 設備</div>';
}
function renderTopRankings(){
 const devs=(overview.targets||[]).filter(t=>t.performance_monitored);
 const table=(rows,field,unit)=>rows.length?'<table><tr><th>#</th><th>設備 / Site</th><th>狀態</th><th>'+unit+'</th></tr>'+rows.map((t,i)=>`<tr><td>${i+1}</td><td><a href="/target?id=${t.id}">${esc(t.name)}</a><div class="muted">${esc(t.group_site||'')} · ${esc(t.region_group||'')}</div></td><td><span class="${stateClass(t.state)}">${STATE_LABEL[t.state]}</span></td><td><strong>${fmt(t[field],' '+unit)}</strong></td></tr>`).join('')+'</table>':'<div class="muted">目前沒有資料</div>';
 document.getElementById('topLatency').innerHTML=table(devs.filter(t=>t.median_ms!=null).sort((a,b)=>b.median_ms-a.median_ms).slice(0,10),'median_ms','ms');
 document.getElementById('topLoss').innerHTML=table(devs.filter(t=>t.loss_pct>0).sort((a,b)=>b.loss_pct-a.loss_pct||(b.median_ms||0)-(a.median_ms||0)).slice(0,10),'loss_pct','%');
}
function renderOverview(){
 const d=overview,cur=d.current,av=d.availability;
 document.getElementById('summary').textContent=`共 ${d.total_devices} 台設備｜更新 ${new Date(d.generated_at*1000).toLocaleTimeString()}｜60 秒自動更新`;
 document.getElementById('periodText').textContent=`${d.bounds.label} ${mode==='rolling'?'rolling':'calendar'}：${new Date(d.bounds.start_ts*1000).toLocaleString()} ～ ${new Date(d.bounds.end_ts*1000).toLocaleString()}`;
 document.getElementById('hints').innerHTML=d.hints.map(h=>`<div class="hint">⚠ ${esc(h.message)}</div>`).join('');
 const cards=[
  ['Availability',pct(av.availability_pct),'Healthy '+pct(av.healthy_pct),null],
  ['Up',cur.up,'目前正常','up'],['Warning',cur.warning,'效能劣化','warning'],
  ['Critical',cur.critical,'嚴重劣化／待確認','critical'],['Down',cur.down,'確認連不到','down'],
  ['No data',cur.nodata,'無新鮮量測','nodata']];
 document.getElementById('kpis').innerHTML=cards.map(c=>`<div class="kpi" ${c[3]?`onclick="setFilter({kind:'state',state:'${c[3]}'})"`:''}>
  <div class="num ${c[3]?stateClass(c[3]):''}">${c[1]}</div><div class="label">${c[0]}</div><div class="small">${c[2]}</div></div>`).join('');
 renderBars(document.getElementById('roleBars'),d.by_role,'role');
 renderBars(document.getElementById('regionBars'),d.by_region,'region');
 renderSiteHeatmap();renderTopRankings();
 renderTree();
}
function matches(t){
 const q=document.getElementById('search').value.trim().toLowerCase();
 if(q&&![t.name,t.ip,t.group_site,t.location,t.location_path,t.role,t.region_group].join(' ').toLowerCase().includes(q))return false;
 if(!filter)return true;
 if(filter.state&&t.state!==filter.state)return false;
 if(filter.kind==='role'&&t.role_group!==filter.name)return false;
 if(filter.kind==='region'&&t.region_group!==filter.name)return false;
 if(filter.kind==='site'&&t.group_site!==filter.name)return false;
 return true;
}
function toggleKey(key){expanded.has(key)?expanded.delete(key):expanded.add(key);refreshRows();}
function refreshRows(){
 document.querySelectorAll('tr[data-sitekey]').forEach(tr=>{
  const siteOpen=expanded.has(tr.dataset.sitekey),locKey=tr.dataset.lockey;
  tr.style.display=(siteOpen&&(!locKey||expanded.has(locKey)))?'':'none';});
 document.querySelectorAll('span[data-arrow]').forEach(sp=>sp.textContent=expanded.has(sp.dataset.arrow)?'▾':'▸');
}
function groupLight(devices){
 if(devices.every(t=>t.state==='nodata'))return 'nodata';
 if(devices.every(t=>t.state==='down'))return 'down';
 if(devices.some(t=>t.state==='down'||t.state==='critical'))return 'critical';
 if(devices.some(t=>t.state==='warning'))return 'warning';
 if(devices.some(t=>t.state==='nodata'))return 'nodata';
 return 'up';
}
function countsText(devices){return STATES.filter(s=>devices.some(t=>t.state===s)).map(s=>`${STATE_LABEL[s]} ${devices.filter(t=>t.state===s).length}`).join('・');}
function renderTree(){
 if(!overview)return;
 const devices=overview.targets.filter(matches);
 document.getElementById('filterCount').textContent=`顯示 ${devices.length} / ${overview.targets.length} 台`;
 document.getElementById('filterChip').innerHTML=filter?`<span class="chip">${esc(filter.name||'全部')} ${filter.state?STATE_LABEL[filter.state]:''}<button onclick="clearFilter()">×</button></span>`:'';
 const regions={};
 devices.forEach(t=>{const r=t.region_group||'Others',s=t.group_site||'（未命名 Site）';
  regions[r]=regions[r]||{};(regions[r][s]=regions[r][s]||[]).push(t);});
 const order={down:0,critical:1,warning:2,nodata:3,up:4};let html='';
 for(const region of Object.keys(regions).sort()){
  const sites=regions[region];
  const siteNames=Object.keys(sites).sort((a,b)=>order[groupLight(sites[a])]-order[groupLight(sites[b])]||a.localeCompare(b));
  html+=`<div class="panel"><h2>${esc(region)}（${siteNames.length} 個 Site）</h2><table>
  <tr><th>Site / Location / 設備</th><th>狀態／原因</th><th>延遲</th><th>掉包</th><th>Jitter</th><th>最近 3 小時</th><th>型號</th></tr>`;
  for(const site of siteNames){
   const devs=[...sites[site]].sort((a,b)=>order[a.state]-order[b.state]||a.name.localeCompare(b.name));
   const key=region+'|'+site,open=expanded.has(key)||!!filter||!!document.getElementById('search').value;
   const regionPath=(devs.find(t=>t.region_path)||{}).region_path||'';
   html+=`<tr class="site-row" onclick="toggleKey('${key.replace(/'/g,"\\'")}')">
    <td><span class="arrow" data-arrow="${esc(key)}">${open?'▾':'▸'}</span><i class="dot ${groupLight(devs)}"></i>${esc(site)}
    <span class="muted">（${countsText(devs)}${regionPath?'｜'+esc(regionPath):''}）</span></td>
    <td colspan="6"></td></tr>`;
   const locs={};devs.forEach(t=>{const l=t.location_path||t.location||'';(locs[l]=locs[l]||[]).push(t);});
   const devRow=(t,locKey)=>`<tr class="device-row${locKey?' in-loc':''}" data-sitekey="${esc(key)}" ${locKey?`data-lockey="${esc(locKey)}"`:''} style="display:${open&&(!locKey||expanded.has(locKey)||filter)?'':'none'}">
    <td><i class="dot ${t.state}"></i><a href="/target?id=${t.id}">${esc(t.name)}</a>${connIcons(t)}${(t.source==='netbox'||t.source==='csv')?`<span onclick="showDevice(${t.id},'${t.name.replace(/'/g,"\\'")}')">${NB_ICON}</span>`:''}<div class="muted">${esc(t.ip)}</div></td>
    <td><span class="${stateClass(t.state)}"><strong>${STATE_LABEL[t.state]}</strong></span>
    <div class="reason">${esc(t.state_reason||'')}${t.state_duration_minutes!=null?'・持續 '+t.state_duration_minutes+' 分':''}</div></td>
    <td>${fmt(t.median_ms,' ms')}</td><td>${fmt(t.loss_pct,' %')}</td><td>${fmt(t.jitter_ms,' ms')}</td>
    <td><a href="/target?id=${t.id}"><canvas class="mini" data-mini="${t.id}"></canvas></a></td>
    <td>${esc(t.device_model||'')}</td></tr>`;
   for(const loc of Object.keys(locs).sort((a,b)=>(a==='')-(b==='')||a.localeCompare(b))){
    if(!loc){locs[loc].forEach(t=>html+=devRow(t,''));continue;}
    const ldevs=locs[loc],lkey=key+'|'+loc,lopen=expanded.has(lkey)||!!filter;
    html+=`<tr class="loc-row" data-sitekey="${esc(key)}" style="display:${open?'':'none'}" onclick="toggleKey('${lkey.replace(/'/g,"\\'")}')">
     <td><span class="arrow" data-arrow="${esc(lkey)}">${lopen?'▾':'▸'}</span><i class="dot ${groupLight(ldevs)}"></i>${esc(loc)}
     <span class="muted">（${countsText(ldevs)}）</span></td><td colspan="6"></td></tr>`;
    ldevs.forEach(t=>html+=devRow(t,lkey));
   }
  }
  html+='</table></div>';
 }
 document.getElementById('content').innerHTML=html||'<div class="panel muted">沒有符合篩選的設備。</div>';
 document.querySelectorAll('canvas[data-mini]').forEach(cv=>drawMini(cv,mini[cv.dataset.mini]));
}
async function load(){
 fetch('/api/me').then(r=>r.json()).then(u=>{if(u.role!=='admin')document.getElementById('adminLink').style.display='none'}).catch(()=>{});
 try{
  const r=await fetch(`/api/overview?period=${period}&mode=${mode}`);
  overview=await r.json();
  if(overview.error)throw new Error(overview.error);
  if(overview.web_scheme)webScheme=overview.web_scheme;
  renderOverview();
  // Mini 圖在 KPI/清單顯示後再載入，不阻塞首屏。
  fetch('/api/mini').then(x=>x.json()).then(d=>{mini=d;renderTree();}).catch(()=>{});
 }catch(e){document.getElementById('summary').textContent='載入失敗：'+e;}
}
async function loadReport(){
 const group=document.getElementById('reportGroup').value;
 const d=await(await fetch(`/api/availability?period=${period}&mode=${mode}&group=${group}`)).json();
 document.getElementById('reportTitle').textContent=`${d.bounds.label} Availability 清單（${mode}）`;
 document.getElementById('reportTable').innerHTML='<table><tr><th>名稱</th><th>設備</th><th>Availability</th><th>Healthy</th><th>Downtime</th><th>Incidents</th><th>最長 Down</th><th>Packet loss</th><th>平均延遲</th><th>資料品質</th></tr>'+
 d.rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${r.device_count}</td><td>${pct(r.availability_pct)}</td><td>${pct(r.healthy_pct)}</td><td>${r.downtime_minutes} 分</td><td>${r.incident_count}</td><td>${r.longest_down_minutes} 分</td><td>${fmt(r.packet_loss_pct,' %',3)}</td><td>${fmt(r.avg_latency_ms,' ms')}</td><td>${esc(r.quality)}</td></tr>`).join('')+'</table>';
}
function slaStatus(value,limit){if(value==null)return '<span class="muted">無資料</span>';return value<=limit?'<span class="ok">Reference 內</span>':'<span class="bad">超過 Reference</span>';}
const DEFAULT_LANG='__DEFAULT_LANGUAGE__';
const NM_LANG=localStorage.getItem('nm_lang')||DEFAULT_LANG||'zh-TW';
const I18N={
'en':{
'DC–Branch 網路監控':'DC–Branch Network Monitor','後台管理與設定':'Admin & Settings','Availability 總覽':'Availability Overview','Availability 清單':'Availability List','期間':'Period','Rolling（最近期間）':'Rolling (recent period)','Calendar（本日／本週／本月／本年）':'Calendar (today/week/month/year)','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'Bars show current device counts; right side is period Availability. Click a segment to filter.','依設備類型 Availability':'Availability by Device Type','依全球區域 Availability':'Availability by Global Region','設備清單':'Devices','搜尋設備 / Site / Location / IP':'Search device / Site / Location / IP','分組':'Group by','設備類型':'Device type','區域':'Region','Location（機房）':'Location (server room)','設備':'Device','更新清單':'Refresh list','期間與 Rolling／Calendar 沿用上方總覽設定。':'Period and Rolling/Calendar follow the overview settings.','查詢':'Query','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'Internal DC-to-device ICMP comparison, not an official NTT SLA determination.','依區域對照':'By Region','超過門檻的 Down 事件':'Down Events Over Threshold','Packet loss／Latency 較差設備':'Worst Packet Loss / Latency Devices','關閉':'Close','設備詳細資料':'Device Details','載入中…':'Loading…','回 Availability 總覽':'Back to Availability Overview','Baseline 與判定':'Baseline & Assessment','多軌比較':'Multi-track comparison','目前延遲':'Current latency','目前判定':'Current assessment','Performance 事件':'Performance Events','回總覽':'Back to Overview','NetBox 同步':'NetBox Sync','同步 Role（每行一個；空白＝全部 Role，慎用）':'Sync Roles (one per line; blank = all Roles)','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'After changing Roles, use Sync NetBox Now; scheduled sync also uses the new list.','立即同步 NetBox':'Sync NetBox Now','量測設定':'Measurement Settings','Performance 判定門檻':'Performance Thresholds','資料保留與顯示':'Retention & Display','儲存全部設定':'Save All Settings','清除後台覆寫，回到 config.json':'Clear admin overrides, revert to config.json','新增自訂設備':'Add Custom Device','設備名稱（hostname）':'Device name (hostname)','Catalog（分組，如 APAC）':'Catalog (group, e.g. APAC)','型號（可空）':'Model (optional)','新增設備':'Add Device','監控設備清單':'Monitored Devices','篩選':'Filter','名稱 / IP / Site / Location / 來源':'Name / IP / Site / Location / Source','啟用':'Enable','停用':'Disable','刪除':'Delete','語言':'Language','預設顯示語言':'Default display language','中文（繁體）':'Chinese (Traditional)','英文':'English','日文':'Japanese','韓文':'Korean','最後更新':'Last updated','台設備':'devices','個 Site':'Sites','分鐘':'min','小時':'h','天':'days','全部':'All','無資料':'No data','尚無資料':'No data yet','名稱':'Name','來源':'Source','狀態':'State','原因':'Reason','持續時間':'Duration','延遲':'Latency','掉包':'Loss','平均':'Average','最長 Down':'Longest Down','事件數':'Incidents','資料品質':'Data quality','開始':'Start','結束':'End','峰值狀態':'Peak state','設定':'Settings','儲存成功':'Saved','同步中…':'Syncing…','已啟用':'Enabled','已停用':'Disabled','自訂':'Custom','未知':'Unknown','正常':'Normal','異常':'Abnormal','學習中':'Learning','觀測Baseline':'Observed Baseline','NTT路徑參考':'NTT Path Reference','絕對門檻':'Absolute Threshold','高於':'above','低於':'below','參考上限':'reference ceiling','同時間':'same-time','最近':'Last','目前':'Current','台':'devices','筆':'records','顯示':'Showing','搜尋':'Search','清除篩選':'Clear filter','展開':'Expand','收合':'Collapse','設備詳細資料（同步快取）':'Device details (synced cache)','以瀏覽器連到設備':'Open device in browser','SSH 連到設備':'SSH to device','公開 SLA 參考':'Public SLA reference','實際合約與 endpoint 以公司合約為準。':'Actual contract and endpoints are governed by the company contract.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'Enter new Catalog/Site/Location names to create groups; Location is the server-room name used for future temperature-control mapping.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'Median line + min/max band; blue band is same-time baseline median–P95; yellow/orange dashed lines are Warning/Critical latency thresholds; shaded areas are abnormal periods. Loss colors: blue <5%, gold 5–20%, orange 20–50%, red ≥50%.'
},
'ja':{
'DC–Branch 網路監控':'DC–Branch ネットワーク監視','後台管理與設定':'管理と設定','Availability 總覽':'Availability 概要','Availability 清單':'Availability リスト','期間':'期間','Rolling（最近期間）':'Rolling（直近期間）','Calendar（本日／本週／本月／本年）':'Calendar（今日／今週／今月／今年）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'バーは現在の台数、右側は選択期間の Availability です。色をクリックすると絞り込みます。','依設備類型 Availability':'機器種別 Availability','依全球區域 Availability':'グローバルリージョン別 Availability','設備清單':'機器一覧','搜尋設備 / Site / Location / IP':'機器 / Site / Location / IP を検索','分組':'グループ','設備類型':'機器種別','區域':'リージョン','Location（機房）':'Location（サーバー室）','設備':'機器','更新清單':'リスト更新','期間與 Rolling／Calendar 沿用上方總覽設定。':'期間と Rolling／Calendar は概要の設定を使用します。','查詢':'検索','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DCから機器への社内ICMP比較であり、NTT公式SLA判定ではありません。','依區域對照':'リージョン別比較','超過門檻的 Down 事件':'しきい値超過 Down イベント','Packet loss／Latency 較差設備':'Packet loss／Latency ワースト機器','關閉':'閉じる','設備詳細資料':'機器詳細','載入中…':'読み込み中…','回 Availability 總覽':'Availability 概要に戻る','Baseline 與判定':'Baseline と判定','多軌比較':'多軸比較','目前延遲':'現在の遅延','目前判定':'現在の判定','Performance 事件':'Performance イベント','回總覽':'概要に戻る','NetBox 同步':'NetBox 同期','同步 Role（每行一個；空白＝全部 Role，慎用）':'同期 Role（1行に1つ；空欄＝全Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role変更後「今すぐ同期」で適用できます。定期同期も新しい一覧を使用します。','立即同步 NetBox':'NetBox を今すぐ同期','量測設定':'測定設定','Performance 判定門檻':'Performance 判定しきい値','資料保留與顯示':'データ保持と表示','儲存全部設定':'全設定を保存','清除後台覆寫，回到 config.json':'管理上書きを消去し config.json に戻す','新增自訂設備':'カスタム機器を追加','設備名稱（hostname）':'機器名（hostname）','Catalog（分組，如 APAC）':'Catalog（グループ、例 APAC）','型號（可空）':'型番（任意）','新增設備':'機器を追加','監控設備清單':'監視機器一覧','篩選':'絞り込み','名稱 / IP / Site / Location / 來源':'名前 / IP / Site / Location / ソース','啟用':'有効化','停用':'無効化','刪除':'削除','語言':'言語','預設顯示語言':'既定の表示言語','中文（繁體）':'中国語（繁体字）','英文':'英語','日文':'日本語','韓文':'韓国語','最後更新':'最終更新','台設備':'台','個 Site':'Site','分鐘':'分','小時':'時間','天':'日','全部':'すべて','無資料':'データなし','尚無資料':'データはまだありません','名稱':'名前','來源':'ソース','狀態':'状態','原因':'理由','持續時間':'継続時間','延遲':'遅延','掉包':'損失','平均':'平均','最長 Down':'最長 Down','事件數':'イベント数','資料品質':'データ品質','開始':'開始','結束':'終了','峰值狀態':'ピーク状態','設定':'設定','儲存成功':'保存しました','同步中…':'同期中…','已啟用':'有効','已停用':'無効','自訂':'カスタム','未知':'不明','正常':'正常','異常':'異常','學習中':'学習中','觀測Baseline':'観測 Baseline','NTT路徑參考':'NTT パス参考','絕對門檻':'絶対しきい値','高於':'上回る','低於':'下回る','參考上限':'参考上限','同時間':'同時間帯','最近':'直近','目前':'現在','台':'台','筆':'件','顯示':'表示','搜尋':'検索','清除篩選':'絞り込み解除','展開':'展開','收合':'折りたたむ','設備詳細資料（同步快取）':'機器詳細（同期キャッシュ）','以瀏覽器連到設備':'ブラウザで機器を開く','SSH 連到設備':'SSH で接続','公開 SLA 參考':'公開 SLA 参考','實際合約與 endpoint 以公司合約為準。':'実際の契約と endpoint は会社契約が優先します。','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'新しい Catalog／Site／Location 名でグループを作成できます。Location はサーバー室名です。','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'中央値線＋min/max帯；青帯は同時間帯 baseline median～P95；黄／橙の破線は Warning／Critical 遅延しきい値；背景色は異常期間です。'
},
'ko':{
'DC–Branch 網路監控':'DC–Branch 네트워크 모니터링','後台管理與設定':'관리 및 설정','Availability 總覽':'Availability 개요','Availability 清單':'Availability 목록','期間':'기간','Rolling（最近期間）':'Rolling（최근 기간）','Calendar（本日／本週／本月／本年）':'Calendar（오늘／이번 주／이번 달／올해）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'막대는 현재 장비 수, 오른쪽은 선택 기간 Availability입니다. 색상을 클릭해 필터링하세요.','依設備類型 Availability':'장비 유형별 Availability','依全球區域 Availability':'글로벌 리전별 Availability','設備清單':'장비 목록','搜尋設備 / Site / Location / IP':'장비 / Site / Location / IP 검색','分組':'그룹','設備類型':'장비 유형','區域':'리전','Location（機房）':'Location（서버실）','設備':'장비','更新清單':'목록 새로고침','期間與 Rolling／Calendar 沿用上方總覽設定。':'기간과 Rolling／Calendar는 개요 설정을 따릅니다.','查詢':'조회','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DC에서 장비까지의 내부 ICMP 비교이며 NTT 공식 SLA 판정이 아닙니다.','依區域對照':'리전별 비교','超過門檻的 Down 事件':'임계값 초과 Down 이벤트','Packet loss／Latency 較差設備':'Packet loss／Latency 하위 장비','關閉':'닫기','設備詳細資料':'장비 상세','載入中…':'로딩 중…','回 Availability 總覽':'Availability 개요로 돌아가기','Baseline 與判定':'Baseline 및 판정','多軌比較':'다중 비교','目前延遲':'현재 지연','目前判定':'현재 판정','Performance 事件':'Performance 이벤트','回總覽':'개요로 돌아가기','NetBox 同步':'NetBox 동기화','同步 Role（每行一個；空白＝全部 Role，慎用）':'동기화 Role（한 줄에 하나；비움＝전체 Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role 변경 후 지금 동기화로 적용할 수 있으며 예약 동기화도 새 목록을 사용합니다.','立即同步 NetBox':'NetBox 지금 동기화','量測設定':'측정 설정','Performance 判定門檻':'Performance 판정 임계값','資料保留與顯示':'데이터 보관 및 표시','儲存全部設定':'모든 설정 저장','清除後台覆寫，回到 config.json':'관리자 덮어쓰기 지우고 config.json으로 복귀','新增自訂設備':'사용자 장비 추가','設備名稱（hostname）':'장비 이름（hostname）','Catalog（分組，如 APAC）':'Catalog（그룹, 예 APAC）','型號（可空）':'모델（선택）','新增設備':'장비 추가','監控設備清單':'모니터링 장비 목록','篩選':'필터','名稱 / IP / Site / Location / 來源':'이름 / IP / Site / Location / 출처','啟用':'활성화','停用':'비활성화','刪除':'삭제','語言':'언어','預設顯示語言':'기본 표시 언어','中文（繁體）':'중국어（번체）','英文':'영어','日文':'일본어','韓文':'한국어','最後更新':'마지막 업데이트','台設備':'대','個 Site':'Site','分鐘':'분','小時':'시간','天':'일','全部':'전체','無資料':'데이터 없음','尚無資料':'아직 데이터 없음','名稱':'이름','來源':'출처','狀態':'상태','原因':'사유','持續時間':'지속 시간','延遲':'지연','掉包':'손실','平均':'평균','最長 Down':'최장 Down','事件數':'이벤트 수','資料品質':'데이터 품질','開始':'시작','結束':'종료','峰值狀態':'최고 상태','設定':'설정','儲存成功':'저장됨','同步中…':'동기화 중…','已啟用':'활성','已停用':'비활성','自訂':'사용자','未知':'알 수 없음','正常':'정상','異常':'이상','學習中':'학습 중','觀測Baseline':'관측 Baseline','NTT路徑參考':'NTT 경로 참고','絕對門檻':'절대 임계값','高於':'초과','低於':'미만','參考上限':'참고 상한','同時間':'동일 시간대','最近':'최근','目前':'현재','台':'대','筆':'건','顯示':'표시','搜尋':'검색','清除篩選':'필터 지우기','展開':'펼치기','收合':'접기','設備詳細資料（同步快取）':'장비 상세（동기화 캐시）','以瀏覽器連到設備':'브라우저로 장비 열기','SSH 連到設備':'SSH로 연결','公開 SLA 參考':'공개 SLA 참고','實際合約與 endpoint 以公司合約為準。':'실제 계약과 endpoint는 회사 계약을 따릅니다.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'새 Catalog／Site／Location 이름으로 그룹을 만들 수 있습니다. Location은 서버실 이름입니다.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'중앙값 선＋min/max 밴드；파란 밴드는 동일 시간대 baseline median～P95；노랑／주황 점선은 Warning／Critical 지연 임계값；배경색은 이상 구간입니다.'
}};
Object.assign(I18N.en,{
'啟用排程同步':'Enable scheduled sync','同步間隔（分鐘）':'Sync interval (minutes)','驗證 TLS':'Verify TLS','量測間隔（秒）':'Measurement interval (seconds)','每輪 ping 包數':'Pings per round','Ping 間隔（秒）':'Ping interval (seconds)','Ping timeout（秒）':'Ping timeout (seconds)','TCP timeout（秒）':'TCP timeout (seconds)','滾動判定分鐘':'Rolling assessment minutes','Down 確認輪數':'Down confirmation rounds','Baseline 天數':'Baseline days','Baseline Warning 倍數':'Baseline Warning multiplier','Baseline Warning 最小增量 ms':'Baseline Warning minimum delta ms','Baseline Critical 倍數':'Baseline Critical multiplier','Baseline Critical 最小增量 ms':'Baseline Critical minimum delta ms','同區／跨區路徑參考':'Company service: NTT-GIN IP Transit','來源區域':'Source region','主要 DC 所在區域':'Main DC region','路徑參考 Warning 倍數':'NTT reference Warning multiplier','乘路徑參考上限':'× path reference ceiling','路徑參考 Warning 最小增量 ms':'NTT reference Warning minimum delta ms','路徑參考 Critical 倍數':'NTT reference Critical multiplier','路徑參考 Critical 最小增量 ms':'NTT reference Critical minimum delta ms','Packet loss 上限 %':'Packet loss ceiling %','Average jitter 上限 ms':'Average jitter ceiling ms','Maximum jitter 門檻 ms':'Maximum jitter threshold ms','Jitter 超限時間上限 %':'Jitter exceedance time ceiling %','Outage 事件門檻（分鐘）':'Outage event threshold (minutes)','上限 ms':'ceiling ms','新瀏覽器預設；右上角可即時切換個人語言':'Default for new browsers; use top-right selector for personal language','1 分鐘資料保留天數':'1-minute data retention days','5 分鐘彙總保留天數':'5-minute aggregate retention days','1 小時彙總保留天數':'1-hour aggregate retention days','設備 web 連線 scheme':'Device web link scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'Admin overrides are stored in monitor.db, take precedence over config.json, and apply next round without restart.','已在 config.json 設定':'configured in config.json','尚未設定':'not configured','已設定':'configured','敏感值不會顯示在後台。':'Sensitive values are not shown in admin.','上次成功同步：':'Last successful sync: ','尚無成功同步紀錄':'No successful sync yet','儲存中…':'Saving…','儲存失敗：':'Save failed: ','已儲存，下一輪量測／同步排程生效。':'Saved; applies to the next measurement/sync cycle.','清除全部後台覆寫，回到 config.json？':'Clear all admin overrides and revert to config.json?','已回到 config.json 設定。':'Reverted to config.json settings.','失敗：':'Failed: ','最近滾動窗':'Recent rolling window','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT published value','NTT 定義超過 15 分鐘':'NTT definition: over 15 minutes'
});
Object.assign(I18N.ja,{
'啟用排程同步':'定期同期を有効化','同步間隔（分鐘）':'同期間隔（分）','驗證 TLS':'TLS 検証','量測間隔（秒）':'測定間隔（秒）','每輪 ping 包數':'1回あたり ping 数','Ping 間隔（秒）':'Ping 間隔（秒）','Ping timeout（秒）':'Ping timeout（秒）','TCP timeout（秒）':'TCP timeout（秒）','滾動判定分鐘':'ローリング判定分','Down 確認輪數':'Down 確認回数','Baseline 天數':'Baseline 日数','Baseline Warning 倍數':'Baseline Warning 倍率','Baseline Warning 最小增量 ms':'Baseline Warning 最小増加 ms','Baseline Critical 倍數':'Baseline Critical 倍率','Baseline Critical 最小增量 ms':'Baseline Critical 最小増加 ms','同區／跨區路徑參考':'会社サービスは NTT-GIN IP Transit','來源區域':'送信元リージョン','主要 DC 所在區域':'メイン DC リージョン','路徑參考 Warning 倍數':'NTT 参考 Warning 倍率','乘路徑參考上限':'× パス参考上限','路徑參考 Warning 最小增量 ms':'NTT 参考 Warning 最小増加 ms','路徑參考 Critical 倍數':'NTT 参考 Critical 倍率','路徑參考 Critical 最小增量 ms':'NTT 参考 Critical 最小増加 ms','Packet loss 上限 %':'Packet loss 上限 %','Average jitter 上限 ms':'Average jitter 上限 ms','Maximum jitter 門檻 ms':'Maximum jitter しきい値 ms','Jitter 超限時間上限 %':'Jitter 超過時間上限 %','Outage 事件門檻（分鐘）':'Outage イベントしきい値（分）','上限 ms':'上限 ms','新瀏覽器預設；右上角可即時切換個人語言':'新規ブラウザの既定；右上で個人言語を切替可能','1 分鐘資料保留天數':'1分データ保持日数','5 分鐘彙總保留天數':'5分集計保持日数','1 小時彙總保留天數':'1時間集計保持日数','設備 web 連線 scheme':'機器 Web リンク scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'管理上書きは monitor.db に保存され config.json より優先し、次回から再起動なしで有効です。','已在 config.json 設定':'config.json に設定済み','尚未設定':'未設定','已設定':'設定済み','敏感值不會顯示在後台。':'機密値は管理画面に表示されません。','上次成功同步：':'前回成功同期：','尚無成功同步紀錄':'成功同期記録なし','儲存中…':'保存中…','儲存失敗：':'保存失敗：','已儲存，下一輪量測／同步排程生效。':'保存しました。次回測定／同期から有効です。','清除全部後台覆寫，回到 config.json？':'全ての管理上書きを消去し config.json に戻しますか？','已回到 config.json 設定。':'config.json 設定に戻りました。','失敗：':'失敗：','最近滾動窗':'直近ローリング窓','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 公開値','NTT 定義超過 15 分鐘':'NTT 定義：15分超'
});
Object.assign(I18N.ko,{
'啟用排程同步':'예약 동기화 활성화','同步間隔（分鐘）':'동기화 간격（분）','驗證 TLS':'TLS 검증','量測間隔（秒）':'측정 간격（초）','每輪 ping 包數':'회차당 ping 수','Ping 間隔（秒）':'Ping 간격（초）','Ping timeout（秒）':'Ping timeout（초）','TCP timeout（秒）':'TCP timeout（초）','滾動判定分鐘':'롤링 판정 분','Down 確認輪數':'Down 확인 횟수','Baseline 天數':'Baseline 일수','Baseline Warning 倍數':'Baseline Warning 배수','Baseline Warning 最小增量 ms':'Baseline Warning 최소 증가 ms','Baseline Critical 倍數':'Baseline Critical 배수','Baseline Critical 最小增量 ms':'Baseline Critical 최소 증가 ms','同區／跨區路徑參考':'회사 서비스는 NTT-GIN IP Transit','來源區域':'출발 리전','主要 DC 所在區域':'메인 DC 리전','路徑參考 Warning 倍數':'NTT 참고 Warning 배수','乘路徑參考上限':'× 경로 참고 상한','路徑參考 Warning 最小增量 ms':'NTT 참고 Warning 최소 증가 ms','路徑參考 Critical 倍數':'NTT 참고 Critical 배수','路徑參考 Critical 最小增量 ms':'NTT 참고 Critical 최소 증가 ms','Packet loss 上限 %':'Packet loss 상한 %','Average jitter 上限 ms':'Average jitter 상한 ms','Maximum jitter 門檻 ms':'Maximum jitter 임계값 ms','Jitter 超限時間上限 %':'Jitter 초과 시간 상한 %','Outage 事件門檻（分鐘）':'Outage 이벤트 임계값（분）','上限 ms':'상한 ms','新瀏覽器預設；右上角可即時切換個人語言':'새 브라우저 기본값；오른쪽 위에서 개인 언어 전환 가능','1 分鐘資料保留天數':'1분 데이터 보관 일수','5 分鐘彙總保留天數':'5분 집계 보관 일수','1 小時彙總保留天數':'1시간 집계 보관 일수','設備 web 連線 scheme':'장비 웹 링크 scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'관리자 덮어쓰기는 monitor.db에 저장되고 config.json보다 우선하며 다음 회차부터 재시작 없이 적용됩니다.','已在 config.json 設定':'config.json에 설정됨','尚未設定':'미설정','已設定':'설정됨','敏感值不會顯示在後台。':'민감한 값은 관리자 화면에 표시되지 않습니다.','上次成功同步：':'마지막 성공 동기화: ','尚無成功同步紀錄':'성공 동기화 기록 없음','儲存中…':'저장 중…','儲存失敗：':'저장 실패: ','已儲存，下一輪量測／同步排程生效。':'저장됨; 다음 측정/동기화부터 적용됩니다.','清除全部後台覆寫，回到 config.json？':'모든 관리자 덮어쓰기를 지우고 config.json으로 돌아갈까요?','已回到 config.json 設定。':'config.json 설정으로 복귀했습니다.','失敗：':'실패: ','最近滾動窗':'최근 롤링 구간','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 공개값','NTT 定義超過 15 分鐘':'NTT 정의: 15분 초과'
});

Object.assign(I18N.en,{'Performance 風險來源':'Performance Risk Sources','需要關注':'Needs Attention','觀測 Baseline 異常':'Observed Baseline anomalies','路徑延遲超限':'Path latency over threshold','Loss／Jitter 異常':'Loss/Jitter anomalies','目前沒有需要關注的異常設備。':'No devices currently need attention.','觸發':'Trigger','持續':'Duration','路徑門檻':'Path Threshold','路徑參考門檻':'Path Reference Thresholds','Performance 比較':'Performance Comparison'});
Object.assign(I18N.ja,{'Performance 風險來源':'Performance リスク要因','需要關注':'要確認','觀測 Baseline 異常':'観測 Baseline 異常','路徑延遲超限':'パス遅延しきい値超過','Loss／Jitter 異常':'Loss／Jitter 異常','目前沒有需要關注的異常設備。':'現在、要確認の異常機器はありません。','觸發':'トリガー','持續':'継続','路徑門檻':'パスしきい値','路徑參考門檻':'パス参考しきい値','Performance 比較':'Performance 比較'});
Object.assign(I18N.ko,{'Performance 風險來源':'Performance 위험 요인','需要關注':'주의 필요','觀測 Baseline 異常':'관측 Baseline 이상','路徑延遲超限':'경로 지연 임계값 초과','Loss／Jitter 異常':'Loss／Jitter 이상','目前沒有需要關注的異常設備。':'현재 주의가 필요한 이상 장비가 없습니다.','觸發':'트리거','持續':'지속','路徑門檻':'경로 임계값','路徑參考門檻':'경로 참고 임계값','Performance 比較':'Performance 비교'});
Object.assign(I18N.en,{
'路徑門檻與觀測 baseline 均在正常範圍內':'Path threshold and observed baseline are within normal range','與觀測 baseline 均在正常範圍內':' and observed baseline are within normal range','均在正常範圍內':'are within normal range','連續':'Consecutive ','輪':'rounds','掉包':'packet loss','持續':'Duration',' 分':' min','本輪':'This round','等待下一輪確認':'waiting for next-round confirmation','最近':'Last ','分鐘掉包':'-minute packet loss','延遲中位數':'median latency','jitter 中位數':'median jitter','延遲':'latency','超過':'exceeds','門檻':'threshold','偏高，但未達營運告警門檻':'is elevated but below the operational alert threshold','嚴重高於同時間 baseline':'well above same-time baseline','高於同時間 baseline':'above same-time baseline','尚無新鮮量測資料':'No fresh measurement data','等待判定':'Waiting for assessment','全球大量設備同時異常，優先檢查 DC、監控跳板機與主要連線路徑。':'Many devices worldwide are abnormal simultaneously; check the DC, monitoring jump host and main path first.','多數設備異常，疑似區域或國際線路層級問題。':'most devices are abnormal; possible regional or international path issue.','全部設備 Down，疑似 Site WAN、電力或上行問題。':'all devices are Down; possible Site WAN, power or upstream issue.','沒有符合篩選的設備。':'No devices match the filter.','未命名 Site':'Unnamed Site','共':'Total ','台設備':'devices','更新':'Updated','秒自動更新':'s auto-refresh'
});
Object.assign(I18N.ja,{
'路徑門檻與觀測 baseline 均在正常範圍內':'パスしきい値と観測 baseline は正常範囲内です','與觀測 baseline 均在正常範圍內':'と観測 baseline は正常範囲内です','均在正常範圍內':'正常範囲内です','連續':'連続 ','輪':'回','掉包':'パケット損失','持續':'継続',' 分':' 分','本輪':'今回','等待下一輪確認':'次回確認待ち','最近':'直近 ','分鐘掉包':'分間のパケット損失','延遲中位數':'遅延中央値','jitter 中位數':'jitter 中央値','延遲':'遅延','超過':'超過','門檻':'しきい値','偏高，但未達營運告警門檻':'高めですが運用アラートしきい値未満です','嚴重高於同時間 baseline':'同時間帯 baseline を大きく上回ります','高於同時間 baseline':'同時間帯 baseline を上回ります','尚無新鮮量測資料':'新しい測定データがありません','等待判定':'判定待ち','沒有符合篩選的設備。':'絞り込みに一致する機器がありません。','未命名 Site':'未命名 Site','共':'合計 ','台設備':'台','更新':'更新','秒自動更新':'秒自動更新'
});
Object.assign(I18N.ko,{
'路徑門檻與觀測 baseline 均在正常範圍內':'경로 임계값과 관측 baseline이 정상 범위입니다','與觀測 baseline 均在正常範圍內':' 및 관측 baseline이 정상 범위입니다','均在正常範圍內':'정상 범위입니다','連續':'연속 ','輪':'회','掉包':'패킷 손실','持續':'지속',' 分':'분','本輪':'이번 회차','等待下一輪確認':'다음 회차 확인 대기','最近':'최근 ','分鐘掉包':'분 패킷 손실','延遲中位數':'지연 중앙값','jitter 中位數':'jitter 중앙값','延遲':'지연','超過':'초과','門檻':'임계값','偏高，但未達營運告警門檻':'높지만 운영 알림 임계값 미만입니다','嚴重高於同時間 baseline':'동일 시간대 baseline을 크게 초과합니다','高於同時間 baseline':'동일 시간대 baseline을 초과합니다','尚無新鮮量測資料':'최신 측정 데이터 없음','等待判定':'판정 대기','沒有符合篩選的設備。':'필터와 일치하는 장비가 없습니다.','未命名 Site':'이름 없는 Site','共':'총 ','台設備':'대','更新':'업데이트','秒自動更新':'초 자동 새로고침'
});
Object.assign(I18N.en,{'回到頂部':'Back to top','日／夜版主題':'Day / Night theme','夜版（Dark）':'Night (Dark)','日版（Light）':'Day (Light)','後台統一設定；儲存後重新整理頁面生效':'Admin-wide setting; refresh after saving','Path Reference 業者':'Path Reference provider','目前只留 NTT-GIN；之後其它業者再加入':'NTT-GIN only for now; other providers later','目前正常':'Currently normal','效能劣化':'Performance degraded','嚴重劣化／待確認':'Severely degraded / confirming','確認連不到':'Confirmed unreachable','無新鮮量測':'No fresh measurement','共 ':'Total ','台設備｜更新 ':' devices | Updated ','60 秒自動更新':'60s auto-refresh','觀測 Baseline P95':'Observed Baseline P95','同時間 baseline':'Same-time baseline','過去':'past','天':'days','週末':'weekend','工作日':'weekday','前後':'±1h','樣本':'samples','Warning 門檻約':'Warning threshold approx.','Critical 門檻約':'Critical threshold approx.','Baseline 資料尚不足（learning），目前先以 NTT 路徑參考與絕對門檻判定；累積同時間歷史後自動啟用。':'Baseline is still learning; using path reference and absolute thresholds until same-time history accumulates.','平均':'Average','最大':'Max','平均掉包':'Average loss','平均 jitter':'Average jitter','點':'points','此範圍尚無數據':'No data in this range','進行中':'ongoing','此期間沒有 Warning／Critical／Down 事件。':'No Warning/Critical/Down events in this period.','開始':'Start','結束':'End','最高狀態':'Peak state','原因':'Reason'});
Object.assign(I18N.ja,{'回到頂部':'トップへ戻る','日／夜版主題':'昼／夜テーマ','夜版（Dark）':'夜（Dark）','日版（Light）':'昼（Light）','後台統一設定；儲存後重新整理頁面生效':'管理統一設定；保存後に再読み込み','Path Reference 業者':'Path Reference 事業者','目前只留 NTT-GIN；之後其它業者再加入':'現在は NTT-GIN のみ；他事業者は後で追加','目前正常':'現在正常','效能劣化':'性能劣化','嚴重劣化／待確認':'重度劣化／確認中','確認連不到':'接続不可を確認','無新鮮量測':'新しい測定なし','觀測 Baseline P95':'観測 Baseline P95','平均':'平均','最大':'最大','平均掉包':'平均損失','平均 jitter':'平均 jitter','點':'点','此範圍尚無數據':'この範囲にデータなし','進行中':'進行中'});
Object.assign(I18N.ko,{'回到頂部':'맨 위로','日／夜版主題':'주간／야간 테마','夜版（Dark）':'야간（Dark）','日版（Light）':'주간（Light）','後台統一設定；儲存後重新整理頁面生效':'관리자 통합 설정；저장 후 새로고침','Path Reference 業者':'Path Reference 제공업체','目前只留 NTT-GIN；之後其它業者再加入':'현재 NTT-GIN만；다른 제공업체는 추후 추가','目前正常':'현재 정상','效能劣化':'성능 저하','嚴重劣化／待確認':'심각한 저하／확인 중','確認連不到':'연결 불가 확인','無新鮮量測':'최신 측정 없음','觀測 Baseline P95':'관측 Baseline P95','平均':'평균','最大':'최대','平均掉包':'평균 손실','平均 jitter':'평균 jitter','點':'점','此範圍尚無數據':'이 범위에 데이터 없음','進行中':'진행 중'});
function translateText(value){
 if(NM_LANG==='zh-TW'||!value)return value;
 const dict=I18N[NM_LANG]||{};let out=value;
 Object.keys(dict).sort((a,b)=>b.length-a.length).forEach(k=>{out=out.split(k).join(dict[k])});
 return out;
}
function applyI18n(root){
 if(NM_LANG==='zh-TW')return;
 const walker=document.createTreeWalker(root||document.body,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
 nodes.forEach(n=>{const v=translateText(n.nodeValue);if(v!==n.nodeValue)n.nodeValue=v});
 (root||document).querySelectorAll?.('[placeholder],[title]').forEach(el=>{
  ['placeholder','title'].forEach(a=>{if(el.hasAttribute(a))el.setAttribute(a,translateText(el.getAttribute(a)))});
 });
 document.title=translateText(document.title);
 document.documentElement.lang=NM_LANG;
}
function initLanguageSwitcher(){
 const sel=document.getElementById('langSel');if(!sel)return;
 sel.value=NM_LANG;
 sel.addEventListener('change',()=>{localStorage.setItem('nm_lang',sel.value);location.reload()});
}
document.addEventListener('DOMContentLoaded',()=>{
 initLanguageSwitcher();applyI18n(document.body);
 if(NM_LANG!=='zh-TW'){
  let timer=null;
  new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(()=>applyI18n(document.body),30)})
   .observe(document.body,{childList:true,subtree:true});
 }
});
</script>
</body></html>"""


TARGET_HTML = r"""<!DOCTYPE html>
<html lang="zh-TW" data-theme="__THEME__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>設備 Performance</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--line:#30363d;--text:#e6edf3;--muted:#b6c0cc;--blue:#58a6ff;--green:#3fb950;--yellow:#d29922;--orange:#f0883e;--red:#f85149}
html[data-theme="light"]{--bg:#f4f6f8;--panel:#fff;--panel2:#eef2f6;--line:#cfd8e3;--text:#17202a;--muted:#52606d;--blue:#075db3;--green:#137333;--yellow:#9a6a00;--orange:#b45309;--red:#b3261e;--gray:#68707a}
html[data-theme="light"] body{background:var(--bg);color:var(--text)}
html[data-theme="light"] .nav button.active,html[data-theme="light"] .seg button.active,html[data-theme="light"] .controls button.active{background:#cfe5fb;border-color:#7fb3e8;color:#17202a}
html[data-theme="light"] .stack{background:#e5e9ee;border-color:#c8d0da}
html[data-theme="light"] tr:hover{background:#f0f4f8}
html[data-theme="light"] .site-row{background:#edf2f7}html[data-theme="light"] .loc-row{background:#f7f9fb}
html[data-theme="light"] canvas.mini{background:#f7f9fb}
html[data-theme="light"] .heat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(105px,1fr));gap:7px}.heat-cell{border-radius:9px;padding:9px 7px;text-align:center;cursor:pointer;color:#101820}.heat-cell:hover{filter:brightness(1.12)}.heat-site{font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.heat-ms{font-size:12px}.heat-up{background:#54d17a}.heat-warning{background:#f2c94c}.heat-critical{background:#f2994a}.heat-down{background:#eb5757;color:#fff}.heat-nodata{background:#9aa4ae}.heat-region{font-weight:700;margin:12px 0 6px}.hint{background:#fff4d6;border-color:#d9b45b;color:#6b4e00}
html[data-theme="light"] select,html[data-theme="light"] input{background:#fff!important;color:#17202a!important;border-color:#b8c4d1!important}

*{box-sizing:border-box}body{font-family:system-ui,sans-serif;margin:0;background:var(--bg);color:var(--text)}
.wrap{max-width:1400px;margin:0 auto;padding:18px 22px 36px}a{color:var(--blue);text-decoration:none}
h2{margin:8px 0 4px}h3{font-size:15px;color:var(--blue);margin:22px 0 4px}.muted{color:var(--muted)}.small{font-size:13px;color:var(--muted)}
.controls{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}.controls button,.btn{background:#1c2330;color:var(--text);border:1px solid var(--line);border-radius:7px;padding:7px 12px;cursor:pointer}
.controls button.active{background:#1f4d7a}.cards{display:grid;grid-template-columns:repeat(6,minmax(140px,1fr));gap:12px;margin:14px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}.card .num{font-size:24px;font-weight:700}.card .label{color:var(--muted);font-size:13px;margin-top:4px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px;margin:14px 0}
canvas{background:#fff;width:100%;border:1px solid #444;border-radius:4px}.stats{color:var(--text);opacity:.82;font-size:13px;font-weight:550;margin:2px 0 6px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}th{color:var(--muted)}
.ok{color:var(--green)}.warn{color:var(--yellow)}.crit{color:var(--orange)}.bad{color:var(--red)}
@media(max-width:1000px){.cards{grid-template-columns:repeat(3,1fr)}}@media(max-width:620px){.cards{grid-template-columns:repeat(2,1fr)}.wrap{padding:14px}}
</style></head><body><div class="wrap">
<p style="display:flex;justify-content:space-between;align-items:center"><a href="/">← 回 Availability 總覽</a><label style="display:inline-flex;gap:6px;align-items:center">🌐 <select id="langSel" aria-label="Language" style="background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:7px;padding:7px"><option value="zh-TW">繁體中文</option><option value="en">English</option><option value="ja">日本語</option><option value="ko">한국어</option></select></label></p>
<h2 id="title">載入中…</h2><div class="small" id="subtitle"></div>
<div class="controls" id="periodSeg">
<button data-period="day" class="active">Daily</button><button data-period="week">Weekly</button>
<button data-period="month">Monthly</button><button data-period="year">Yearly</button>
<select id="modeSel" style="background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:7px;padding:7px">
<option value="rolling">Rolling</option><option value="calendar">Calendar</option></select>
</div>
<div class="cards" id="cards"></div>
<div class="panel"><h3 style="margin-top:0">Baseline 與判定</h3><div id="baseline" class="small">載入中…</div></div>
<div id="charts"></div>
<p class="small">中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 &lt;5%、金 5–20%、橘 20–50%、紅 ≥50%。</p>
<div class="panel"><h3 style="margin-top:0">Performance 事件</h3><div id="events">載入中…</div></div>
</div>
<script>
const id=new URLSearchParams(location.search).get('id');
let period='day',mode='rolling',perf=null;
const RANGES=[['最近 3 小時',3*3600],['最近 30 小時',30*3600],['最近 10 天',10*86400],['最近 400 天',400*86400]];
const chartsEl=document.getElementById('charts');
RANGES.forEach(([label],i)=>{
 const h=document.createElement('h3');h.textContent=label;chartsEl.appendChild(h);
 const st=document.createElement('div');st.className='stats';st.id='stats'+i;chartsEl.appendChild(st);
 const c=document.createElement('canvas');c.id='chart'+i;c.height=220;chartsEl.appendChild(c);
});
function esc(v){return String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;');}
function fmt(v,suffix='',digits=1){return v==null||!isFinite(v)?'—':Number(v).toFixed(digits)+suffix;}
function pct(v){return v==null?'—':Number(v).toFixed(v>=99.9?3:2)+'%';}
document.querySelectorAll('#periodSeg button').forEach(b=>b.onclick=()=>{
 period=b.dataset.period;document.querySelectorAll('#periodSeg button').forEach(x=>x.classList.toggle('active',x===b));loadPerformance();});
document.getElementById('modeSel').onchange=e=>{mode=e.target.value;loadPerformance();};
async function loadPerformance(){
 perf=await(await fetch(`/api/performance?id=${id}&period=${period}&mode=${mode}`)).json();
 const t=perf.target,av=perf.availability,st=perf.stats;
 document.getElementById('title').textContent=`${t.name}（${t.ip}）`;
 document.getElementById('subtitle').textContent=[t.group_region_tag,t.region_path,t.group_site,t.location_path||t.location,t.rack,t.role,t.device_model].filter(Boolean).join('｜');
 const cards=[
  [pct(av.availability_pct),'Availability'],[pct(av.healthy_pct),'Healthy'],
  [(av.downtime_minutes||0)+' 分','Downtime'],[av.incident_count||0,'Down incidents'],
  [fmt(st.latency_p95_ms,' ms'),'Latency P95'],[fmt(st.loss_avg_pct,' %',3),'Packet loss'],
  [fmt(st.jitter_avg_ms,' ms',3),'Average jitter'],[fmt(st.jitter_p95_ms,' ms'),'Jitter P95'],
  [fmt(st.latency_avg_ms,' ms'),'Latency average'],[fmt(st.latency_max_ms,' ms'),'Latency max'],
  [(av.warning_minutes||0)+' 分','Warning'],[(av.critical_minutes||0)+' 分','Critical']];
 document.getElementById('cards').innerHTML=cards.map(c=>`<div class="card"><div class="num">${c[0]}</div><div class="label">${c[1]}</div></div>`).join('');
 const b=perf.baseline,cfg=perf.performance_config,tr=perf.tracks||{},np=tr.ntt_path;
 const trackHtml=`<div style="margin-bottom:10px"><strong>Performance 比較</strong><br>
  目前延遲 ${fmt(tr.current_ms,' ms')}｜觀測 Baseline P95 ${b?fmt(b.p95_ms,' ms'):'learning'}（${tr.baseline_ratio?tr.baseline_ratio.toFixed(2)+'×':'—'}），Warning ${fmt(tr.baseline_warn_ms,' ms')}／Critical ${fmt(tr.baseline_crit_ms,' ms')}<br>
  目前判定：${esc(tr.state||'')} — ${esc((tr.state_reason||'').replace('[NTT路徑參考]','[路徑門檻]'))}</div>`;
 document.getElementById('baseline').innerHTML=trackHtml+(b?
  `同時間 baseline（過去 ${cfg.baseline_days} 天、${b.day_type==='weekend'?'週末':'工作日'} ${b.hour}:00 前後）：median <strong>${fmt(b.median_ms,' ms')}</strong>、P95 <strong>${fmt(b.p95_ms,' ms')}</strong>、樣本 ${b.samples}。`+
  `Warning 門檻約 ${fmt(Math.max(b.p95_ms*cfg.baseline_warn_ratio,b.median_ms+cfg.baseline_warn_delta_ms),' ms')}；Critical 門檻約 ${fmt(Math.max(b.p95_ms*cfg.baseline_crit_ratio,b.median_ms+cfg.baseline_crit_delta_ms),' ms')}。`
  :'Baseline 資料尚不足（learning），目前先以 NTT 路徑參考與絕對門檻判定；累積同時間歷史後自動啟用。');
 document.getElementById('events').innerHTML=perf.events.length?
 '<table><tr><th>開始</th><th>結束</th><th>持續</th><th>最高狀態</th><th>原因</th><th>Peak latency</th><th>Peak loss</th><th>Peak jitter</th></tr>'+
 perf.events.map(e=>`<tr><td>${new Date(e.start_ts*1000).toLocaleString()}</td><td>${e.end_ts?new Date(e.end_ts*1000).toLocaleString():'進行中'}</td><td>${e.duration_minutes} 分</td><td>${esc(e.peak_state)}</td><td>${esc(e.message||e.reason||'')}</td><td>${fmt(e.peak_latency_ms,' ms')}</td><td>${fmt(e.peak_loss_pct,' %')}</td><td>${fmt(e.peak_jitter_ms,' ms')}</td></tr>`).join('')+'</table>'
 :'<div class="muted">此期間沒有 Warning／Critical／Down 事件。</div>';
}
function lossColor(loss){if(loss==null||loss<5)return '#0057b8';if(loss<20)return '#c9a000';if(loss<50)return '#e67300';return '#d00';}
function fmtTick(ts,rangeSec){const d=new Date(ts*1000),p=n=>String(n).padStart(2,'0');
 if(rangeSec<=30*3600)return p(d.getHours())+':'+p(d.getMinutes());
 if(rangeSec<=10*86400)return(d.getMonth()+1)+'/'+d.getDate()+' '+p(d.getHours())+':00';
 return d.getFullYear()+'/'+(d.getMonth()+1);}
async function loadCharts(){
 for(let i=0;i<RANGES.length;i++){
  const sec=RANGES[i][1];
  const d=await(await fetch(`/api/series?id=${id}&range=${sec}`)).json();
  draw(document.getElementById('chart'+i),d.points,sec,d.baseline,d.performance_config,perf&&perf.tracks);
  const pts=d.points.filter(p=>p.median_ms!=null),el=document.getElementById('stats'+i);
  if(pts.length){
   const med=pts.map(p=>p.median_ms),avg=med.reduce((a,b)=>a+b,0)/med.length;
   const mx=Math.max(...pts.map(p=>p.max_ms||p.median_ms));
   const lossAvg=d.points.reduce((a,p)=>a+(p.loss_pct||0),0)/d.points.length;
   const jit=d.points.filter(p=>p.jitter_ms!=null).map(p=>p.jitter_ms);
   el.textContent=`平均 ${avg.toFixed(1)} ms｜最大 ${mx.toFixed(1)} ms｜平均掉包 ${lossAvg.toFixed(2)} %｜平均 jitter ${jit.length?(jit.reduce((a,b)=>a+b,0)/jit.length).toFixed(2):'—'} ms｜${d.points.length} 點`;
  }else el.textContent='此範圍尚無數據';
 }
}
function draw(c,points,rangeSec,baseline,cfg,tracks){
 const H=220,padL=70,padR=14,padT=12,padB=34,W=c.clientWidth||900;
 c.width=W*devicePixelRatio;c.height=H*devicePixelRatio;
 const ctx=c.getContext('2d');ctx.scale(devicePixelRatio,devicePixelRatio);ctx.clearRect(0,0,W,H);
 const now=Date.now()/1000,t0=now-rangeSec;ctx.font='13px sans-serif';
 if(!points.length){ctx.fillStyle='#666';ctx.fillText('此範圍尚無數據',padL,H/2);return;}
 let ymax=0;points.forEach(p=>{if(p.max_ms)ymax=Math.max(ymax,p.max_ms);});
 if(baseline)ymax=Math.max(ymax,baseline.p95_ms*1.4);
 ymax=Math.max(ymax*1.15,10);
 const X=ts=>padL+(W-padL-padR)*(ts-t0)/rangeSec,Y=v=>H-padB-(H-padT-padB)*v/ymax;
 // 異常時段背景
 points.forEach((p,i)=>{
  let state=p.state;
  if(!state){if(p.down_minutes)state='down';else if(p.critical_minutes)state='critical';else if(p.warning_minutes)state='warning';}
  if(!state||state==='up')return;
  const next=points[i+1]?points[i+1].ts:p.ts+rangeSec/points.length;
  ctx.fillStyle=state==='down'?'rgba(248,81,73,.16)':state==='critical'?'rgba(240,136,62,.16)':'rgba(210,153,34,.14)';
  ctx.fillRect(X(p.ts),padT,Math.max(1,X(next)-X(p.ts)),H-padT-padB);
 });
 ctx.strokeStyle='#ddd';ctx.fillStyle='#333';
 for(let i=0;i<=4;i++){const v=ymax*i/4,y=Y(v);ctx.beginPath();ctx.moveTo(padL,y);ctx.lineTo(W-padR,y);ctx.stroke();ctx.textAlign='right';ctx.fillText(v.toFixed(0)+' ms',padL-8,y+4);}
 ctx.textAlign='center';
 for(let i=0;i<=8;i++){const ts=t0+rangeSec*i/8,x=X(ts);ctx.strokeStyle='#eee';ctx.beginPath();ctx.moveTo(x,padT);ctx.lineTo(x,H-padB);ctx.stroke();ctx.fillStyle='#333';ctx.fillText(fmtTick(ts,rangeSec),x,H-12);}
 if(baseline){
  ctx.fillStyle='rgba(88,166,255,.16)';
  ctx.fillRect(padL,Y(baseline.p95_ms),W-padL-padR,Math.max(1,Y(baseline.median_ms)-Y(baseline.p95_ms)));
  ctx.strokeStyle='rgba(31,111,235,.75)';ctx.setLineDash([2,4]);ctx.beginPath();ctx.moveTo(padL,Y(baseline.p95_ms));ctx.lineTo(W-padR,Y(baseline.p95_ms));ctx.stroke();
  ctx.strokeStyle='rgba(31,111,235,.9)';ctx.setLineDash([7,5]);ctx.beginPath();ctx.moveTo(padL,Y(baseline.median_ms));ctx.lineTo(W-padR,Y(baseline.median_ms));ctx.stroke();ctx.setLineDash([]);
  ctx.fillStyle='#245';ctx.textAlign='left';ctx.fillText('baseline P95 '+baseline.p95_ms.toFixed(1)+' ms',padL+6,Y(baseline.p95_ms)-4);
  ctx.fillText('baseline median '+baseline.median_ms.toFixed(1)+' ms',padL+6,Y(baseline.median_ms)+14);
 }
 if(cfg){
  [[tracks&&tracks.ntt_path&&tracks.ntt_path.warn_ms||cfg.latency_warn_ms,'#c9a000','Warning'],[tracks&&tracks.ntt_path&&tracks.ntt_path.crit_ms||cfg.latency_crit_ms,'#e67300','Critical']].forEach(([v,color,label])=>{
   if(v<ymax){ctx.strokeStyle=color;ctx.setLineDash([6,4]);ctx.beginPath();ctx.moveTo(padL,Y(v));ctx.lineTo(W-padR,Y(v));ctx.stroke();ctx.setLineDash([]);ctx.fillStyle=color;ctx.textAlign='right';ctx.fillText(label+' '+v+' ms',W-padR-4,Y(v)-4);}
  });
 }
 ctx.beginPath();let started=false;
 points.forEach(p=>{if(p.max_ms==null){started=false;return;}const x=X(p.ts),y=Y(p.max_ms);started?ctx.lineTo(x,y):ctx.moveTo(x,y);started=true;});
 [...points].reverse().forEach(p=>{if(p.min_ms!=null)ctx.lineTo(X(p.ts),Y(p.min_ms));});
 ctx.closePath();ctx.fillStyle='rgba(90,140,220,.35)';ctx.fill();
 ctx.lineWidth=1.8;
 for(let i=1;i<points.length;i++){const a=points[i-1],b=points[i];if(a.median_ms==null||b.median_ms==null)continue;
  ctx.beginPath();ctx.moveTo(X(a.ts),Y(a.median_ms));ctx.lineTo(X(b.ts),Y(b.median_ms));ctx.strokeStyle=lossColor(b.loss_pct);ctx.stroke();}
 points.forEach(p=>{if(p.median_ms==null&&p.loss_pct>=50){ctx.fillStyle='#d00';ctx.fillRect(X(p.ts)-1,H-padB-4,2,4);}});
}
async function load(){await loadPerformance();await loadCharts();}
load();setInterval(load,60000);window.addEventListener('resize',loadCharts);
</script><script>
const DEFAULT_LANG='__DEFAULT_LANGUAGE__';
const NM_LANG=localStorage.getItem('nm_lang')||DEFAULT_LANG||'zh-TW';
const I18N={
'en':{
'DC–Branch 網路監控':'DC–Branch Network Monitor','後台管理與設定':'Admin & Settings','Availability 總覽':'Availability Overview','Availability 清單':'Availability List','期間':'Period','Rolling（最近期間）':'Rolling (recent period)','Calendar（本日／本週／本月／本年）':'Calendar (today/week/month/year)','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'Bars show current device counts; right side is period Availability. Click a segment to filter.','依設備類型 Availability':'Availability by Device Type','依全球區域 Availability':'Availability by Global Region','設備清單':'Devices','搜尋設備 / Site / Location / IP':'Search device / Site / Location / IP','分組':'Group by','設備類型':'Device type','區域':'Region','Location（機房）':'Location (server room)','設備':'Device','更新清單':'Refresh list','期間與 Rolling／Calendar 沿用上方總覽設定。':'Period and Rolling/Calendar follow the overview settings.','查詢':'Query','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'Internal DC-to-device ICMP comparison, not an official NTT SLA determination.','依區域對照':'By Region','超過門檻的 Down 事件':'Down Events Over Threshold','Packet loss／Latency 較差設備':'Worst Packet Loss / Latency Devices','關閉':'Close','設備詳細資料':'Device Details','載入中…':'Loading…','回 Availability 總覽':'Back to Availability Overview','Baseline 與判定':'Baseline & Assessment','多軌比較':'Multi-track comparison','目前延遲':'Current latency','目前判定':'Current assessment','Performance 事件':'Performance Events','回總覽':'Back to Overview','NetBox 同步':'NetBox Sync','同步 Role（每行一個；空白＝全部 Role，慎用）':'Sync Roles (one per line; blank = all Roles)','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'After changing Roles, use Sync NetBox Now; scheduled sync also uses the new list.','立即同步 NetBox':'Sync NetBox Now','量測設定':'Measurement Settings','Performance 判定門檻':'Performance Thresholds','資料保留與顯示':'Retention & Display','儲存全部設定':'Save All Settings','清除後台覆寫，回到 config.json':'Clear admin overrides, revert to config.json','新增自訂設備':'Add Custom Device','設備名稱（hostname）':'Device name (hostname)','Catalog（分組，如 APAC）':'Catalog (group, e.g. APAC)','型號（可空）':'Model (optional)','新增設備':'Add Device','監控設備清單':'Monitored Devices','篩選':'Filter','名稱 / IP / Site / Location / 來源':'Name / IP / Site / Location / Source','啟用':'Enable','停用':'Disable','刪除':'Delete','語言':'Language','預設顯示語言':'Default display language','中文（繁體）':'Chinese (Traditional)','英文':'English','日文':'Japanese','韓文':'Korean','最後更新':'Last updated','台設備':'devices','個 Site':'Sites','分鐘':'min','小時':'h','天':'days','全部':'All','無資料':'No data','尚無資料':'No data yet','名稱':'Name','來源':'Source','狀態':'State','原因':'Reason','持續時間':'Duration','延遲':'Latency','掉包':'Loss','平均':'Average','最長 Down':'Longest Down','事件數':'Incidents','資料品質':'Data quality','開始':'Start','結束':'End','峰值狀態':'Peak state','設定':'Settings','儲存成功':'Saved','同步中…':'Syncing…','已啟用':'Enabled','已停用':'Disabled','自訂':'Custom','未知':'Unknown','正常':'Normal','異常':'Abnormal','學習中':'Learning','觀測Baseline':'Observed Baseline','NTT路徑參考':'NTT Path Reference','絕對門檻':'Absolute Threshold','高於':'above','低於':'below','參考上限':'reference ceiling','同時間':'same-time','最近':'Last','目前':'Current','台':'devices','筆':'records','顯示':'Showing','搜尋':'Search','清除篩選':'Clear filter','展開':'Expand','收合':'Collapse','設備詳細資料（同步快取）':'Device details (synced cache)','以瀏覽器連到設備':'Open device in browser','SSH 連到設備':'SSH to device','公開 SLA 參考':'Public SLA reference','實際合約與 endpoint 以公司合約為準。':'Actual contract and endpoints are governed by the company contract.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'Enter new Catalog/Site/Location names to create groups; Location is the server-room name used for future temperature-control mapping.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'Median line + min/max band; blue band is same-time baseline median–P95; yellow/orange dashed lines are Warning/Critical latency thresholds; shaded areas are abnormal periods. Loss colors: blue <5%, gold 5–20%, orange 20–50%, red ≥50%.'
},
'ja':{
'DC–Branch 網路監控':'DC–Branch ネットワーク監視','後台管理與設定':'管理と設定','Availability 總覽':'Availability 概要','Availability 清單':'Availability リスト','期間':'期間','Rolling（最近期間）':'Rolling（直近期間）','Calendar（本日／本週／本月／本年）':'Calendar（今日／今週／今月／今年）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'バーは現在の台数、右側は選択期間の Availability です。色をクリックすると絞り込みます。','依設備類型 Availability':'機器種別 Availability','依全球區域 Availability':'グローバルリージョン別 Availability','設備清單':'機器一覧','搜尋設備 / Site / Location / IP':'機器 / Site / Location / IP を検索','分組':'グループ','設備類型':'機器種別','區域':'リージョン','Location（機房）':'Location（サーバー室）','設備':'機器','更新清單':'リスト更新','期間與 Rolling／Calendar 沿用上方總覽設定。':'期間と Rolling／Calendar は概要の設定を使用します。','查詢':'検索','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DCから機器への社内ICMP比較であり、NTT公式SLA判定ではありません。','依區域對照':'リージョン別比較','超過門檻的 Down 事件':'しきい値超過 Down イベント','Packet loss／Latency 較差設備':'Packet loss／Latency ワースト機器','關閉':'閉じる','設備詳細資料':'機器詳細','載入中…':'読み込み中…','回 Availability 總覽':'Availability 概要に戻る','Baseline 與判定':'Baseline と判定','多軌比較':'多軸比較','目前延遲':'現在の遅延','目前判定':'現在の判定','Performance 事件':'Performance イベント','回總覽':'概要に戻る','NetBox 同步':'NetBox 同期','同步 Role（每行一個；空白＝全部 Role，慎用）':'同期 Role（1行に1つ；空欄＝全Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role変更後「今すぐ同期」で適用できます。定期同期も新しい一覧を使用します。','立即同步 NetBox':'NetBox を今すぐ同期','量測設定':'測定設定','Performance 判定門檻':'Performance 判定しきい値','資料保留與顯示':'データ保持と表示','儲存全部設定':'全設定を保存','清除後台覆寫，回到 config.json':'管理上書きを消去し config.json に戻す','新增自訂設備':'カスタム機器を追加','設備名稱（hostname）':'機器名（hostname）','Catalog（分組，如 APAC）':'Catalog（グループ、例 APAC）','型號（可空）':'型番（任意）','新增設備':'機器を追加','監控設備清單':'監視機器一覧','篩選':'絞り込み','名稱 / IP / Site / Location / 來源':'名前 / IP / Site / Location / ソース','啟用':'有効化','停用':'無効化','刪除':'削除','語言':'言語','預設顯示語言':'既定の表示言語','中文（繁體）':'中国語（繁体字）','英文':'英語','日文':'日本語','韓文':'韓国語','最後更新':'最終更新','台設備':'台','個 Site':'Site','分鐘':'分','小時':'時間','天':'日','全部':'すべて','無資料':'データなし','尚無資料':'データはまだありません','名稱':'名前','來源':'ソース','狀態':'状態','原因':'理由','持續時間':'継続時間','延遲':'遅延','掉包':'損失','平均':'平均','最長 Down':'最長 Down','事件數':'イベント数','資料品質':'データ品質','開始':'開始','結束':'終了','峰值狀態':'ピーク状態','設定':'設定','儲存成功':'保存しました','同步中…':'同期中…','已啟用':'有効','已停用':'無効','自訂':'カスタム','未知':'不明','正常':'正常','異常':'異常','學習中':'学習中','觀測Baseline':'観測 Baseline','NTT路徑參考':'NTT パス参考','絕對門檻':'絶対しきい値','高於':'上回る','低於':'下回る','參考上限':'参考上限','同時間':'同時間帯','最近':'直近','目前':'現在','台':'台','筆':'件','顯示':'表示','搜尋':'検索','清除篩選':'絞り込み解除','展開':'展開','收合':'折りたたむ','設備詳細資料（同步快取）':'機器詳細（同期キャッシュ）','以瀏覽器連到設備':'ブラウザで機器を開く','SSH 連到設備':'SSH で接続','公開 SLA 參考':'公開 SLA 参考','實際合約與 endpoint 以公司合約為準。':'実際の契約と endpoint は会社契約が優先します。','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'新しい Catalog／Site／Location 名でグループを作成できます。Location はサーバー室名です。','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'中央値線＋min/max帯；青帯は同時間帯 baseline median～P95；黄／橙の破線は Warning／Critical 遅延しきい値；背景色は異常期間です。'
},
'ko':{
'DC–Branch 網路監控':'DC–Branch 네트워크 모니터링','後台管理與設定':'관리 및 설정','Availability 總覽':'Availability 개요','Availability 清單':'Availability 목록','期間':'기간','Rolling（最近期間）':'Rolling（최근 기간）','Calendar（本日／本週／本月／本年）':'Calendar（오늘／이번 주／이번 달／올해）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'막대는 현재 장비 수, 오른쪽은 선택 기간 Availability입니다. 색상을 클릭해 필터링하세요.','依設備類型 Availability':'장비 유형별 Availability','依全球區域 Availability':'글로벌 리전별 Availability','設備清單':'장비 목록','搜尋設備 / Site / Location / IP':'장비 / Site / Location / IP 검색','分組':'그룹','設備類型':'장비 유형','區域':'리전','Location（機房）':'Location（서버실）','設備':'장비','更新清單':'목록 새로고침','期間與 Rolling／Calendar 沿用上方總覽設定。':'기간과 Rolling／Calendar는 개요 설정을 따릅니다.','查詢':'조회','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DC에서 장비까지의 내부 ICMP 비교이며 NTT 공식 SLA 판정이 아닙니다.','依區域對照':'리전별 비교','超過門檻的 Down 事件':'임계값 초과 Down 이벤트','Packet loss／Latency 較差設備':'Packet loss／Latency 하위 장비','關閉':'닫기','設備詳細資料':'장비 상세','載入中…':'로딩 중…','回 Availability 總覽':'Availability 개요로 돌아가기','Baseline 與判定':'Baseline 및 판정','多軌比較':'다중 비교','目前延遲':'현재 지연','目前判定':'현재 판정','Performance 事件':'Performance 이벤트','回總覽':'개요로 돌아가기','NetBox 同步':'NetBox 동기화','同步 Role（每行一個；空白＝全部 Role，慎用）':'동기화 Role（한 줄에 하나；비움＝전체 Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role 변경 후 지금 동기화로 적용할 수 있으며 예약 동기화도 새 목록을 사용합니다.','立即同步 NetBox':'NetBox 지금 동기화','量測設定':'측정 설정','Performance 判定門檻':'Performance 판정 임계값','資料保留與顯示':'데이터 보관 및 표시','儲存全部設定':'모든 설정 저장','清除後台覆寫，回到 config.json':'관리자 덮어쓰기 지우고 config.json으로 복귀','新增自訂設備':'사용자 장비 추가','設備名稱（hostname）':'장비 이름（hostname）','Catalog（分組，如 APAC）':'Catalog（그룹, 예 APAC）','型號（可空）':'모델（선택）','新增設備':'장비 추가','監控設備清單':'모니터링 장비 목록','篩選':'필터','名稱 / IP / Site / Location / 來源':'이름 / IP / Site / Location / 출처','啟用':'활성화','停用':'비활성화','刪除':'삭제','語言':'언어','預設顯示語言':'기본 표시 언어','中文（繁體）':'중국어（번체）','英文':'영어','日文':'일본어','韓文':'한국어','最後更新':'마지막 업데이트','台設備':'대','個 Site':'Site','分鐘':'분','小時':'시간','天':'일','全部':'전체','無資料':'데이터 없음','尚無資料':'아직 데이터 없음','名稱':'이름','來源':'출처','狀態':'상태','原因':'사유','持續時間':'지속 시간','延遲':'지연','掉包':'손실','平均':'평균','最長 Down':'최장 Down','事件數':'이벤트 수','資料品質':'데이터 품질','開始':'시작','結束':'종료','峰值狀態':'최고 상태','設定':'설정','儲存成功':'저장됨','同步中…':'동기화 중…','已啟用':'활성','已停用':'비활성','自訂':'사용자','未知':'알 수 없음','正常':'정상','異常':'이상','學習中':'학습 중','觀測Baseline':'관측 Baseline','NTT路徑參考':'NTT 경로 참고','絕對門檻':'절대 임계값','高於':'초과','低於':'미만','參考上限':'참고 상한','同時間':'동일 시간대','最近':'최근','目前':'현재','台':'대','筆':'건','顯示':'표시','搜尋':'검색','清除篩選':'필터 지우기','展開':'펼치기','收合':'접기','設備詳細資料（同步快取）':'장비 상세（동기화 캐시）','以瀏覽器連到設備':'브라우저로 장비 열기','SSH 連到設備':'SSH로 연결','公開 SLA 參考':'공개 SLA 참고','實際合約與 endpoint 以公司合約為準。':'실제 계약과 endpoint는 회사 계약을 따릅니다.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'새 Catalog／Site／Location 이름으로 그룹을 만들 수 있습니다. Location은 서버실 이름입니다.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'중앙값 선＋min/max 밴드；파란 밴드는 동일 시간대 baseline median～P95；노랑／주황 점선은 Warning／Critical 지연 임계값；배경색은 이상 구간입니다.'
}};
Object.assign(I18N.en,{
'啟用排程同步':'Enable scheduled sync','同步間隔（分鐘）':'Sync interval (minutes)','驗證 TLS':'Verify TLS','量測間隔（秒）':'Measurement interval (seconds)','每輪 ping 包數':'Pings per round','Ping 間隔（秒）':'Ping interval (seconds)','Ping timeout（秒）':'Ping timeout (seconds)','TCP timeout（秒）':'TCP timeout (seconds)','滾動判定分鐘':'Rolling assessment minutes','Down 確認輪數':'Down confirmation rounds','Baseline 天數':'Baseline days','Baseline Warning 倍數':'Baseline Warning multiplier','Baseline Warning 最小增量 ms':'Baseline Warning minimum delta ms','Baseline Critical 倍數':'Baseline Critical multiplier','Baseline Critical 最小增量 ms':'Baseline Critical minimum delta ms','同區／跨區路徑參考':'Company service: NTT-GIN IP Transit','來源區域':'Source region','主要 DC 所在區域':'Main DC region','路徑參考 Warning 倍數':'NTT reference Warning multiplier','乘路徑參考上限':'× path reference ceiling','路徑參考 Warning 最小增量 ms':'NTT reference Warning minimum delta ms','路徑參考 Critical 倍數':'NTT reference Critical multiplier','路徑參考 Critical 最小增量 ms':'NTT reference Critical minimum delta ms','Packet loss 上限 %':'Packet loss ceiling %','Average jitter 上限 ms':'Average jitter ceiling ms','Maximum jitter 門檻 ms':'Maximum jitter threshold ms','Jitter 超限時間上限 %':'Jitter exceedance time ceiling %','Outage 事件門檻（分鐘）':'Outage event threshold (minutes)','上限 ms':'ceiling ms','新瀏覽器預設；右上角可即時切換個人語言':'Default for new browsers; use top-right selector for personal language','1 分鐘資料保留天數':'1-minute data retention days','5 分鐘彙總保留天數':'5-minute aggregate retention days','1 小時彙總保留天數':'1-hour aggregate retention days','設備 web 連線 scheme':'Device web link scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'Admin overrides are stored in monitor.db, take precedence over config.json, and apply next round without restart.','已在 config.json 設定':'configured in config.json','尚未設定':'not configured','已設定':'configured','敏感值不會顯示在後台。':'Sensitive values are not shown in admin.','上次成功同步：':'Last successful sync: ','尚無成功同步紀錄':'No successful sync yet','儲存中…':'Saving…','儲存失敗：':'Save failed: ','已儲存，下一輪量測／同步排程生效。':'Saved; applies to the next measurement/sync cycle.','清除全部後台覆寫，回到 config.json？':'Clear all admin overrides and revert to config.json?','已回到 config.json 設定。':'Reverted to config.json settings.','失敗：':'Failed: ','最近滾動窗':'Recent rolling window','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT published value','NTT 定義超過 15 分鐘':'NTT definition: over 15 minutes'
});
Object.assign(I18N.ja,{
'啟用排程同步':'定期同期を有効化','同步間隔（分鐘）':'同期間隔（分）','驗證 TLS':'TLS 検証','量測間隔（秒）':'測定間隔（秒）','每輪 ping 包數':'1回あたり ping 数','Ping 間隔（秒）':'Ping 間隔（秒）','Ping timeout（秒）':'Ping timeout（秒）','TCP timeout（秒）':'TCP timeout（秒）','滾動判定分鐘':'ローリング判定分','Down 確認輪數':'Down 確認回数','Baseline 天數':'Baseline 日数','Baseline Warning 倍數':'Baseline Warning 倍率','Baseline Warning 最小增量 ms':'Baseline Warning 最小増加 ms','Baseline Critical 倍數':'Baseline Critical 倍率','Baseline Critical 最小增量 ms':'Baseline Critical 最小増加 ms','同區／跨區路徑參考':'会社サービスは NTT-GIN IP Transit','來源區域':'送信元リージョン','主要 DC 所在區域':'メイン DC リージョン','路徑參考 Warning 倍數':'NTT 参考 Warning 倍率','乘路徑參考上限':'× パス参考上限','路徑參考 Warning 最小增量 ms':'NTT 参考 Warning 最小増加 ms','路徑參考 Critical 倍數':'NTT 参考 Critical 倍率','路徑參考 Critical 最小增量 ms':'NTT 参考 Critical 最小増加 ms','Packet loss 上限 %':'Packet loss 上限 %','Average jitter 上限 ms':'Average jitter 上限 ms','Maximum jitter 門檻 ms':'Maximum jitter しきい値 ms','Jitter 超限時間上限 %':'Jitter 超過時間上限 %','Outage 事件門檻（分鐘）':'Outage イベントしきい値（分）','上限 ms':'上限 ms','新瀏覽器預設；右上角可即時切換個人語言':'新規ブラウザの既定；右上で個人言語を切替可能','1 分鐘資料保留天數':'1分データ保持日数','5 分鐘彙總保留天數':'5分集計保持日数','1 小時彙總保留天數':'1時間集計保持日数','設備 web 連線 scheme':'機器 Web リンク scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'管理上書きは monitor.db に保存され config.json より優先し、次回から再起動なしで有効です。','已在 config.json 設定':'config.json に設定済み','尚未設定':'未設定','已設定':'設定済み','敏感值不會顯示在後台。':'機密値は管理画面に表示されません。','上次成功同步：':'前回成功同期：','尚無成功同步紀錄':'成功同期記録なし','儲存中…':'保存中…','儲存失敗：':'保存失敗：','已儲存，下一輪量測／同步排程生效。':'保存しました。次回測定／同期から有効です。','清除全部後台覆寫，回到 config.json？':'全ての管理上書きを消去し config.json に戻しますか？','已回到 config.json 設定。':'config.json 設定に戻りました。','失敗：':'失敗：','最近滾動窗':'直近ローリング窓','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 公開値','NTT 定義超過 15 分鐘':'NTT 定義：15分超'
});
Object.assign(I18N.ko,{
'啟用排程同步':'예약 동기화 활성화','同步間隔（分鐘）':'동기화 간격（분）','驗證 TLS':'TLS 검증','量測間隔（秒）':'측정 간격（초）','每輪 ping 包數':'회차당 ping 수','Ping 間隔（秒）':'Ping 간격（초）','Ping timeout（秒）':'Ping timeout（초）','TCP timeout（秒）':'TCP timeout（초）','滾動判定分鐘':'롤링 판정 분','Down 確認輪數':'Down 확인 횟수','Baseline 天數':'Baseline 일수','Baseline Warning 倍數':'Baseline Warning 배수','Baseline Warning 最小增量 ms':'Baseline Warning 최소 증가 ms','Baseline Critical 倍數':'Baseline Critical 배수','Baseline Critical 最小增量 ms':'Baseline Critical 최소 증가 ms','同區／跨區路徑參考':'회사 서비스는 NTT-GIN IP Transit','來源區域':'출발 리전','主要 DC 所在區域':'메인 DC 리전','路徑參考 Warning 倍數':'NTT 참고 Warning 배수','乘路徑參考上限':'× 경로 참고 상한','路徑參考 Warning 最小增量 ms':'NTT 참고 Warning 최소 증가 ms','路徑參考 Critical 倍數':'NTT 참고 Critical 배수','路徑參考 Critical 最小增量 ms':'NTT 참고 Critical 최소 증가 ms','Packet loss 上限 %':'Packet loss 상한 %','Average jitter 上限 ms':'Average jitter 상한 ms','Maximum jitter 門檻 ms':'Maximum jitter 임계값 ms','Jitter 超限時間上限 %':'Jitter 초과 시간 상한 %','Outage 事件門檻（分鐘）':'Outage 이벤트 임계값（분）','上限 ms':'상한 ms','新瀏覽器預設；右上角可即時切換個人語言':'새 브라우저 기본값；오른쪽 위에서 개인 언어 전환 가능','1 分鐘資料保留天數':'1분 데이터 보관 일수','5 分鐘彙總保留天數':'5분 집계 보관 일수','1 小時彙總保留天數':'1시간 집계 보관 일수','設備 web 連線 scheme':'장비 웹 링크 scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'관리자 덮어쓰기는 monitor.db에 저장되고 config.json보다 우선하며 다음 회차부터 재시작 없이 적용됩니다.','已在 config.json 設定':'config.json에 설정됨','尚未設定':'미설정','已設定':'설정됨','敏感值不會顯示在後台。':'민감한 값은 관리자 화면에 표시되지 않습니다.','上次成功同步：':'마지막 성공 동기화: ','尚無成功同步紀錄':'성공 동기화 기록 없음','儲存中…':'저장 중…','儲存失敗：':'저장 실패: ','已儲存，下一輪量測／同步排程生效。':'저장됨; 다음 측정/동기화부터 적용됩니다.','清除全部後台覆寫，回到 config.json？':'모든 관리자 덮어쓰기를 지우고 config.json으로 돌아갈까요?','已回到 config.json 設定。':'config.json 설정으로 복귀했습니다.','失敗：':'실패: ','最近滾動窗':'최근 롤링 구간','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 공개값','NTT 定義超過 15 分鐘':'NTT 정의: 15분 초과'
});

Object.assign(I18N.en,{'Performance 風險來源':'Performance Risk Sources','需要關注':'Needs Attention','觀測 Baseline 異常':'Observed Baseline anomalies','路徑延遲超限':'Path latency over threshold','Loss／Jitter 異常':'Loss/Jitter anomalies','目前沒有需要關注的異常設備。':'No devices currently need attention.','觸發':'Trigger','持續':'Duration','路徑門檻':'Path Threshold','路徑參考門檻':'Path Reference Thresholds','Performance 比較':'Performance Comparison'});
Object.assign(I18N.ja,{'Performance 風險來源':'Performance リスク要因','需要關注':'要確認','觀測 Baseline 異常':'観測 Baseline 異常','路徑延遲超限':'パス遅延しきい値超過','Loss／Jitter 異常':'Loss／Jitter 異常','目前沒有需要關注的異常設備。':'現在、要確認の異常機器はありません。','觸發':'トリガー','持續':'継続','路徑門檻':'パスしきい値','路徑參考門檻':'パス参考しきい値','Performance 比較':'Performance 比較'});
Object.assign(I18N.ko,{'Performance 風險來源':'Performance 위험 요인','需要關注':'주의 필요','觀測 Baseline 異常':'관측 Baseline 이상','路徑延遲超限':'경로 지연 임계값 초과','Loss／Jitter 異常':'Loss／Jitter 이상','目前沒有需要關注的異常設備。':'현재 주의가 필요한 이상 장비가 없습니다.','觸發':'트리거','持續':'지속','路徑門檻':'경로 임계값','路徑參考門檻':'경로 참고 임계값','Performance 比較':'Performance 비교'});
Object.assign(I18N.en,{
'路徑門檻與觀測 baseline 均在正常範圍內':'Path threshold and observed baseline are within normal range','與觀測 baseline 均在正常範圍內':' and observed baseline are within normal range','均在正常範圍內':'are within normal range','連續':'Consecutive ','輪':'rounds','掉包':'packet loss','持續':'Duration',' 分':' min','本輪':'This round','等待下一輪確認':'waiting for next-round confirmation','最近':'Last ','分鐘掉包':'-minute packet loss','延遲中位數':'median latency','jitter 中位數':'median jitter','延遲':'latency','超過':'exceeds','門檻':'threshold','偏高，但未達營運告警門檻':'is elevated but below the operational alert threshold','嚴重高於同時間 baseline':'well above same-time baseline','高於同時間 baseline':'above same-time baseline','尚無新鮮量測資料':'No fresh measurement data','等待判定':'Waiting for assessment','全球大量設備同時異常，優先檢查 DC、監控跳板機與主要連線路徑。':'Many devices worldwide are abnormal simultaneously; check the DC, monitoring jump host and main path first.','多數設備異常，疑似區域或國際線路層級問題。':'most devices are abnormal; possible regional or international path issue.','全部設備 Down，疑似 Site WAN、電力或上行問題。':'all devices are Down; possible Site WAN, power or upstream issue.','沒有符合篩選的設備。':'No devices match the filter.','未命名 Site':'Unnamed Site','共':'Total ','台設備':'devices','更新':'Updated','秒自動更新':'s auto-refresh'
});
Object.assign(I18N.ja,{
'路徑門檻與觀測 baseline 均在正常範圍內':'パスしきい値と観測 baseline は正常範囲内です','與觀測 baseline 均在正常範圍內':'と観測 baseline は正常範囲内です','均在正常範圍內':'正常範囲内です','連續':'連続 ','輪':'回','掉包':'パケット損失','持續':'継続',' 分':' 分','本輪':'今回','等待下一輪確認':'次回確認待ち','最近':'直近 ','分鐘掉包':'分間のパケット損失','延遲中位數':'遅延中央値','jitter 中位數':'jitter 中央値','延遲':'遅延','超過':'超過','門檻':'しきい値','偏高，但未達營運告警門檻':'高めですが運用アラートしきい値未満です','嚴重高於同時間 baseline':'同時間帯 baseline を大きく上回ります','高於同時間 baseline':'同時間帯 baseline を上回ります','尚無新鮮量測資料':'新しい測定データがありません','等待判定':'判定待ち','沒有符合篩選的設備。':'絞り込みに一致する機器がありません。','未命名 Site':'未命名 Site','共':'合計 ','台設備':'台','更新':'更新','秒自動更新':'秒自動更新'
});
Object.assign(I18N.ko,{
'路徑門檻與觀測 baseline 均在正常範圍內':'경로 임계값과 관측 baseline이 정상 범위입니다','與觀測 baseline 均在正常範圍內':' 및 관측 baseline이 정상 범위입니다','均在正常範圍內':'정상 범위입니다','連續':'연속 ','輪':'회','掉包':'패킷 손실','持續':'지속',' 分':'분','本輪':'이번 회차','等待下一輪確認':'다음 회차 확인 대기','最近':'최근 ','分鐘掉包':'분 패킷 손실','延遲中位數':'지연 중앙값','jitter 中位數':'jitter 중앙값','延遲':'지연','超過':'초과','門檻':'임계값','偏高，但未達營運告警門檻':'높지만 운영 알림 임계값 미만입니다','嚴重高於同時間 baseline':'동일 시간대 baseline을 크게 초과합니다','高於同時間 baseline':'동일 시간대 baseline을 초과합니다','尚無新鮮量測資料':'최신 측정 데이터 없음','等待判定':'판정 대기','沒有符合篩選的設備。':'필터와 일치하는 장비가 없습니다.','未命名 Site':'이름 없는 Site','共':'총 ','台設備':'대','更新':'업데이트','秒自動更新':'초 자동 새로고침'
});
Object.assign(I18N.en,{'回到頂部':'Back to top','日／夜版主題':'Day / Night theme','夜版（Dark）':'Night (Dark)','日版（Light）':'Day (Light)','後台統一設定；儲存後重新整理頁面生效':'Admin-wide setting; refresh after saving','Path Reference 業者':'Path Reference provider','目前只留 NTT-GIN；之後其它業者再加入':'NTT-GIN only for now; other providers later','目前正常':'Currently normal','效能劣化':'Performance degraded','嚴重劣化／待確認':'Severely degraded / confirming','確認連不到':'Confirmed unreachable','無新鮮量測':'No fresh measurement','共 ':'Total ','台設備｜更新 ':' devices | Updated ','60 秒自動更新':'60s auto-refresh','觀測 Baseline P95':'Observed Baseline P95','同時間 baseline':'Same-time baseline','過去':'past','天':'days','週末':'weekend','工作日':'weekday','前後':'±1h','樣本':'samples','Warning 門檻約':'Warning threshold approx.','Critical 門檻約':'Critical threshold approx.','Baseline 資料尚不足（learning），目前先以 NTT 路徑參考與絕對門檻判定；累積同時間歷史後自動啟用。':'Baseline is still learning; using path reference and absolute thresholds until same-time history accumulates.','平均':'Average','最大':'Max','平均掉包':'Average loss','平均 jitter':'Average jitter','點':'points','此範圍尚無數據':'No data in this range','進行中':'ongoing','此期間沒有 Warning／Critical／Down 事件。':'No Warning/Critical/Down events in this period.','開始':'Start','結束':'End','最高狀態':'Peak state','原因':'Reason'});
Object.assign(I18N.ja,{'回到頂部':'トップへ戻る','日／夜版主題':'昼／夜テーマ','夜版（Dark）':'夜（Dark）','日版（Light）':'昼（Light）','後台統一設定；儲存後重新整理頁面生效':'管理統一設定；保存後に再読み込み','Path Reference 業者':'Path Reference 事業者','目前只留 NTT-GIN；之後其它業者再加入':'現在は NTT-GIN のみ；他事業者は後で追加','目前正常':'現在正常','效能劣化':'性能劣化','嚴重劣化／待確認':'重度劣化／確認中','確認連不到':'接続不可を確認','無新鮮量測':'新しい測定なし','觀測 Baseline P95':'観測 Baseline P95','平均':'平均','最大':'最大','平均掉包':'平均損失','平均 jitter':'平均 jitter','點':'点','此範圍尚無數據':'この範囲にデータなし','進行中':'進行中'});
Object.assign(I18N.ko,{'回到頂部':'맨 위로','日／夜版主題':'주간／야간 테마','夜版（Dark）':'야간（Dark）','日版（Light）':'주간（Light）','後台統一設定；儲存後重新整理頁面生效':'관리자 통합 설정；저장 후 새로고침','Path Reference 業者':'Path Reference 제공업체','目前只留 NTT-GIN；之後其它業者再加入':'현재 NTT-GIN만；다른 제공업체는 추후 추가','目前正常':'현재 정상','效能劣化':'성능 저하','嚴重劣化／待確認':'심각한 저하／확인 중','確認連不到':'연결 불가 확인','無新鮮量測':'최신 측정 없음','觀測 Baseline P95':'관측 Baseline P95','平均':'평균','最大':'최대','平均掉包':'평균 손실','平均 jitter':'평균 jitter','點':'점','此範圍尚無數據':'이 범위에 데이터 없음','進行中':'진행 중'});
function translateText(value){
 if(NM_LANG==='zh-TW'||!value)return value;
 const dict=I18N[NM_LANG]||{};let out=value;
 Object.keys(dict).sort((a,b)=>b.length-a.length).forEach(k=>{out=out.split(k).join(dict[k])});
 return out;
}
function applyI18n(root){
 if(NM_LANG==='zh-TW')return;
 const walker=document.createTreeWalker(root||document.body,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
 nodes.forEach(n=>{const v=translateText(n.nodeValue);if(v!==n.nodeValue)n.nodeValue=v});
 (root||document).querySelectorAll?.('[placeholder],[title]').forEach(el=>{
  ['placeholder','title'].forEach(a=>{if(el.hasAttribute(a))el.setAttribute(a,translateText(el.getAttribute(a)))});
 });
 document.title=translateText(document.title);
 document.documentElement.lang=NM_LANG;
}
function initLanguageSwitcher(){
 const sel=document.getElementById('langSel');if(!sel)return;
 sel.value=NM_LANG;
 sel.addEventListener('change',()=>{localStorage.setItem('nm_lang',sel.value);location.reload()});
}
document.addEventListener('DOMContentLoaded',()=>{
 initLanguageSwitcher();applyI18n(document.body);
 if(NM_LANG!=='zh-TW'){
  let timer=null;
  new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(()=>applyI18n(document.body),30)})
   .observe(document.body,{childList:true,subtree:true});
 }
});
</script>
</body></html>"""


ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="zh-TW" data-theme="__THEME__"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>後台管理與設定 — DC–Branch 網路監控</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--line:#30363d;--text:#e6edf3;--muted:#b6c0cc;--blue:#58a6ff;--green:#3fb950;--red:#f85149}
html[data-theme="light"]{--bg:#f4f6f8;--panel:#fff;--panel2:#eef2f6;--line:#cfd8e3;--text:#17202a;--muted:#52606d;--blue:#075db3;--green:#137333;--yellow:#9a6a00;--orange:#b45309;--red:#b3261e;--gray:#68707a}
html[data-theme="light"] body{background:var(--bg);color:var(--text)}
html[data-theme="light"] .nav button.active,html[data-theme="light"] .seg button.active,html[data-theme="light"] .controls button.active{background:#cfe5fb;border-color:#7fb3e8;color:#17202a}
html[data-theme="light"] .stack{background:#e5e9ee;border-color:#c8d0da}
html[data-theme="light"] tr:hover{background:#f0f4f8}
html[data-theme="light"] .site-row{background:#edf2f7}html[data-theme="light"] .loc-row{background:#f7f9fb}
html[data-theme="light"] canvas.mini{background:#f7f9fb}
html[data-theme="light"] .heat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(105px,1fr));gap:7px}.heat-cell{border-radius:9px;padding:9px 7px;text-align:center;cursor:pointer;color:#101820}.heat-cell:hover{filter:brightness(1.12)}.heat-site{font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.heat-ms{font-size:12px}.heat-up{background:#54d17a}.heat-warning{background:#f2c94c}.heat-critical{background:#f2994a}.heat-down{background:#eb5757;color:#fff}.heat-nodata{background:#9aa4ae}.heat-region{font-weight:700;margin:12px 0 6px}.hint{background:#fff4d6;border-color:#d9b45b;color:#6b4e00}
html[data-theme="light"] select,html[data-theme="light"] input{background:#fff!important;color:#17202a!important;border-color:#b8c4d1!important}

*{box-sizing:border-box}body{font-family:system-ui,sans-serif;margin:0;background:var(--bg);color:var(--text)}
.wrap{max-width:1400px;margin:0 auto;padding:18px 22px 36px}h1{font-size:24px}h2{font-size:17px;color:var(--blue);margin:0 0 14px}
a{color:var(--blue);text-decoration:none}.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px;margin:16px 0}
.grid{display:grid;grid-template-columns:repeat(3,minmax(240px,1fr));gap:14px 18px}
.field label{display:block;font-size:13px;color:var(--muted);margin-bottom:5px}.field .help{font-size:12px;color:var(--muted);margin-top:4px}
input,select,textarea{background:#0d1117;color:var(--text);border:1px solid var(--line);border-radius:7px;padding:8px 10px;width:100%}
textarea{min-height:82px}button{background:#1f4d7a;color:white;border:1px solid #2f6fab;border-radius:7px;padding:8px 15px;cursor:pointer}
button.plain{background:#1c2330;border-color:var(--line);color:var(--text)}button.danger{background:#5a2020;border-color:#8b3030}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:16px}.msg{color:var(--green);font-size:14px}.err{color:var(--red)}
.note{background:#17202b;border:1px solid #2c3e50;border-radius:9px;padding:12px 14px;color:#c9d6e3;line-height:1.55}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left}th{color:var(--muted)}
tr:hover{background:#1a2029}.off{color:#777}.src{color:var(--blue)}.source{font-size:11px;color:#8b949e}
@media(max-width:1000px){.grid{grid-template-columns:repeat(2,1fr)}}@media(max-width:640px){.grid{grid-template-columns:1fr}.wrap{padding:14px}}
</style></head><body><div class="wrap">
<p style="display:flex;justify-content:space-between;align-items:center"><a href="/">← 回總覽</a><label style="display:inline-flex;gap:6px;align-items:center">🌐 <select id="langSel" aria-label="Language" style="background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:7px;padding:7px"><option value="zh-TW">繁體中文</option><option value="en">English</option><option value="ja">日本語</option><option value="ko">한국어</option></select></label></p><h1>後台管理與設定</h1>
<div class="note" id="settingsNote">載入設定中…</div>

<section class="panel"><h2>NetBox 同步</h2>
<div class="grid" id="netboxSettings"></div>
<div class="field" style="margin-top:14px"><label>同步 Role（每行一個；空白＝全部 Role，慎用）</label>
<textarea id="roles"></textarea><div class="help">修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。</div></div>
<div class="actions"><button onclick="syncNow()">立即同步 NetBox</button>
<span id="syncMsg" class="msg"></span><span class="source" id="lastSync"></span></div>
</section>

<section class="panel"><h2>量測設定</h2><div class="grid" id="measureSettings"></div></section>
<section class="panel"><h2>Performance 判定門檻</h2><div class="grid" id="performanceSettings"></div></section>
<section class="panel"><h2>路徑參考門檻</h2><div class="grid" id="slaSettings"></div>
<p class="source">公開 SLA 參考：<a href="https://www.gin.ntt.net/support-center/service-level-agreements-slas/our-global-ip-network/" target="_blank" rel="noopener">NTT-GIN Our Global IP Network</a>。實際合約與 endpoint 以公司合約為準。</p></section>
<section class="panel"><h2>資料保留與顯示</h2><div class="grid" id="retentionSettings"></div></section>

<div class="actions"><button onclick="saveSettings()">儲存全部設定</button>
<button class="plain" onclick="resetSettings()">清除後台覆寫，回到 config.json</button>
<span id="settingsMsg" class="msg"></span></div>

<section class="panel"><h2>新增自訂設備</h2>
<div class="grid">
<div class="field"><label>設備名稱（hostname）</label><input id="f-name"></div>
<div class="field"><label>IP</label><input id="f-ip"></div>
<div class="field"><label>Catalog（分組，如 APAC）</label><input id="f-catalog" list="catalogs"><datalist id="catalogs"></datalist></div>
<div class="field"><label>Site</label><input id="f-site" list="sites"><datalist id="sites"></datalist></div>
<div class="field"><label>Location（機房，如 NTC.MER.02F）</label><input id="f-location" list="locations"><datalist id="locations"></datalist></div>
<div class="field"><label>型號（可空）</label><input id="f-model"></div>
</div>
<div class="actions"><button onclick="addTarget()">新增設備</button><span id="msg" class="msg"></span></div>
<p class="source">Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。</p>
</section>

<section class="panel"><h2>User 管理</h2>
<div class="grid"><div class="field"><label>Username</label><input id="u-name"></div>
<div class="field"><label>Password</label><input id="u-pass" type="password"></div>
<div class="field"><label>Role</label><select id="u-role"><option value="viewer">Viewer</option><option value="admin">Admin</option></select></div></div>
<div class="actions"><button onclick="addUser()">新增 User</button><span id="userMsg" class="msg"></span></div>
<div id="users" style="margin-top:14px">載入中…</div></section>
<section class="panel"><h2>監控設備清單 <span id="count" class="source"></span></h2>
<div id="regionTabs" style="display:flex;gap:8px;flex-wrap:wrap;margin:10px 0"></div>
<div class="field" style="max-width:520px"><label>篩選</label>
<input id="filter" placeholder="名稱 / IP / Site / Location / 來源" oninput="renderTargets()"></div>
<div id="content" style="margin-top:14px">載入中…</div></section>
</div>
<script>
let all=[],settings=null,regionFilter='All';
const FIELD_GROUPS={
 netboxSettings:[
  ['netbox.enabled','啟用排程同步','bool','關閉後仍可按立即同步'],
  ['netbox.sync_interval_minutes','同步間隔（分鐘）','number','預設 360 分鐘＝6 小時；修改後不需重啟'],
  ['netbox.verify_tls','驗證 NetBox TLS 憑證','bool','公司憑證鏈不完整時才關閉']],
 measureSettings:[
  ['measure.interval_seconds','量測間隔（秒）','number','預設 60 秒'],
  ['measure.pings_per_round','每輪 ping 包數','number','預設 5；提高可改善 loss／jitter 統計'],
  ['measure.ping_interval_seconds','Ping 間隔（秒）','number',''],
  ['measure.ping_timeout_seconds','Ping timeout（秒）','number',''],
  ['measure.tcp_timeout_seconds','TCP timeout（秒）','number','']],
 performanceSettings:[
  ['performance.rolling_minutes','滾動判定分鐘','number',''],
  ['performance.down_confirm_rounds','Down 確認輪數','number',''],
  ['performance.loss_warn_pct','Loss Warning %','number','最近滾動窗'],
  ['performance.loss_crit_pct','Loss Critical %','number','最近滾動窗'],
  ['performance.latency_warn_ms','Latency Warning ms','number',''],
  ['performance.latency_crit_ms','Latency Critical ms','number',''],
  ['performance.jitter_warn_ms','Jitter Warning ms','number',''],
  ['performance.jitter_crit_ms','Jitter Critical ms','number',''],
  ['performance.baseline_days','Baseline 天數','number',''],
  ['performance.baseline_warn_ratio','Baseline Warning 倍數','number','乘 baseline P95'],
  ['performance.baseline_warn_delta_ms','Baseline Warning 最小增量 ms','number',''],
  ['performance.baseline_crit_ratio','Baseline Critical 倍數','number',''],
  ['performance.baseline_crit_delta_ms','Baseline Critical 最小增量 ms','number','']],
 slaSettings:[
  ['sla.profile','Path Reference 業者','profile','目前只留 NTT-GIN；之後其它業者再加入'],
  ['sla.source_region','來源區域','sourceRegion','主要 DC 所在區域'],
  ['sla.reference_warn_ratio','路徑參考 Warning 倍數','number','乘路徑參考上限'],
  ['sla.reference_warn_delta_ms','路徑參考 Warning 最小增量 ms','number',''],
  ['sla.reference_crit_ratio','路徑參考 Critical 倍數','number','Asia→Europe 285×1.25≈356ms'],
  ['sla.reference_crit_delta_ms','路徑參考 Critical 最小增量 ms','number',''],
  ['sla.packet_loss_pct','Packet loss 上限 %','number','NTT-GIN IP Transit 0.1'],
  ['sla.average_jitter_ms','Average jitter 上限 ms','number','NTT 公開值 0.25 ms'],
  ['sla.maximum_jitter_ms','Maximum jitter 門檻 ms','number','NTT 公開值 10 ms'],
  ['sla.maximum_jitter_exceed_pct','Jitter 超限時間上限 %','number','NTT 公開值 0.1%'],
  ['sla.outage_minutes','Outage 事件門檻（分鐘）','number','NTT 定義超過 15 分鐘'],
  ['sla.latency_by_region_ms.APAC','APAC latency 上限 ms','number','Intra Asia 95'],
  ['sla.latency_by_region_ms.CHINA','CHINA latency 上限 ms','number','Intra Asia 95'],
  ['sla.latency_by_region_ms.EMEA','EMEA latency 上限 ms','number','Asia to Europe 285'],
  ['sla.latency_by_region_ms.AMER','AMER latency 上限 ms','number','Trans-Pacific 130']],
 retentionSettings:[
  ['dashboard.language','預設顯示語言','language','新瀏覽器預設；右上角可即時切換個人語言'],
  ['dashboard.theme','日／夜版主題','theme','後台統一設定；儲存後重新整理頁面生效'],
  ['storage.retention.raw_1min_days','1 分鐘資料保留天數','number',''],
  ['storage.retention.agg_5min_days','5 分鐘彙總保留天數','number',''],
  ['storage.retention.agg_1hour_days','1 小時彙總保留天數','number',''],
  ['dashboard.device_web_scheme','設備 web 連線 scheme','scheme','https 或 http']]
};
function esc(v){return String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function fieldHtml([key,label,type,help]){
 const value=settings.values[key],source=settings.sources[key];
 let input='';
 if(type==='bool')input=`<select data-setting="${key}"><option value="true" ${value?'selected':''}>啟用</option><option value="false" ${!value?'selected':''}>停用</option></select>`;
 else if(type==='profile')input=`<select data-setting="${key}">
  <option value="ntt_gin_ip_transit_reference" ${value==='ntt_gin_ip_transit_reference'?'selected':''}>NTT-GIN IP Transit</option></select>`;
 else if(type==='theme')input=`<select data-setting="${key}"><option value="dark" ${value==='dark'?'selected':''}>夜版（Dark）</option><option value="light" ${value==='light'?'selected':''}>日版（Light）</option></select>`;
 else if(type==='language')input=`<select data-setting="${key}">${[['zh-TW','中文（繁體）'],['en','英文'],['ja','日文'],['ko','韓文']].map(([v,l])=>`<option value="${v}" ${value===v?'selected':''}>${l}</option>`).join('')}</select>`;
 else if(type==='sourceRegion')input=`<select data-setting="${key}">${['APAC','CHINA','EMEA','AMER'].map(r=>`<option ${value===r?'selected':''}>${r}</option>`).join('')}</select>`;
 else if(type==='scheme')input=`<select data-setting="${key}"><option ${value==='https'?'selected':''}>https</option><option ${value==='http'?'selected':''}>http</option></select>`;
 else input=`<input data-setting="${key}" type="number" step="any" value="${esc(value)}">`;
 return `<div class="field"><label>${label} <span class="source">(${source})</span></label>${input}${help?`<div class="help">${help}</div>`:''}</div>`;
}
async function loadSettings(){
 settings=await(await fetch('/api/admin/settings')).json();
 for(const [id,fields] of Object.entries(FIELD_GROUPS))
  document.getElementById(id).innerHTML=fields.map(fieldHtml).join('');
 document.getElementById('roles').value=(settings.values['import.roles']||[]).join('\n');
 const s=settings.sensitive;
 document.getElementById('settingsNote').innerHTML=
  `後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。<br>`+
  `NetBox base_url：${s.netbox_base_url_configured?'已在 config.json 設定':'尚未設定'}；`+
  `token：${s.netbox_token_configured?'已在 config.json 設定':'尚未設定'}；`+
  `Dashboard 密碼：${s.dashboard_password_configured?'已設定':'尚未設定'}。敏感值不會顯示在後台。`;
 document.getElementById('lastSync').textContent=settings.last_netbox_sync_ts?
  '上次成功同步：'+new Date(settings.last_netbox_sync_ts*1000).toLocaleString():'尚無成功同步紀錄';
}
function collectSettings(){
 const values={};
 document.querySelectorAll('[data-setting]').forEach(el=>{
  const key=el.dataset.setting;
  if(el.value==='true'||el.value==='false')values[key]=el.value==='true';
  else if(el.type==='number')values[key]=Number(el.value);
  else values[key]=el.value;
 });
 values['import.roles']=document.getElementById('roles').value.split('\n').map(x=>x.trim()).filter(Boolean);
 return values;
}
async function post(url,data){
 const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data||{})});
 return r.json();
}
async function saveSettings(){
 const msg=document.getElementById('settingsMsg');msg.textContent='儲存中…';msg.className='msg';
 const d=await post('/api/admin/settings',{values:collectSettings()});
 if(d.error){msg.textContent='儲存失敗：'+d.error;msg.className='msg err';return;}
 msg.textContent='已儲存，下一輪量測／同步排程生效。';await loadSettings();
}
async function resetSettings(){
 if(!confirm('清除全部後台覆寫，回到 config.json？'))return;
 const d=await post('/api/admin/settings/reset',{});
 document.getElementById('settingsMsg').textContent=d.error?('失敗：'+d.error):'已回到 config.json 設定。';
 await loadSettings();
}
async function syncNow(){
 const msg=document.getElementById('syncMsg');msg.textContent='同步中…';msg.className='msg';
 await saveSettings();
 const d=await post('/api/admin/netbox-sync',{});
 if(d.error){msg.textContent='同步失敗：'+d.error;msg.className='msg err';return;}
 msg.textContent=`同步完成：共 ${d.total} 台（${Object.entries(d.by_role).map(([k,v])=>k+' '+v).join('、')}）`;
 await loadSettings();await loadTargets();
}
async function togglePerf(id,enabled){await post('/api/admin/performance-toggle',{id,enabled:!!enabled});await loadTargets();}
async function loadUsers(){
 const users=await(await fetch('/api/admin/users')).json();
 document.getElementById('users').innerHTML='<table><tr><th>Username</th><th>Role</th><th>狀態</th><th>最後登入</th><th>操作</th></tr>'+users.map(u=>`<tr><td>${esc(u.username)}</td><td>${u.role}</td><td>${u.enabled?'啟用':'停用'}</td><td>${u.last_login?new Date(u.last_login*1000).toLocaleString():'—'}</td><td><button class="plain" onclick="updateUser(${u.id},'${u.role==='admin'?'viewer':'admin'}',null)">改 ${u.role==='admin'?'Viewer':'Admin'}</button> <button class="plain" onclick="updateUser(${u.id},null,${u.enabled?'false':'true'})">${u.enabled?'停用':'啟用'}</button> <button class="plain" onclick="resetUser(${u.id})">重設密碼</button> <button class="danger" onclick="deleteUser(${u.id})">刪除</button></td></tr>`).join('')+'</table>';
}
async function addUser(){const d=await post('/api/admin/users',{username:document.getElementById('u-name').value,password:document.getElementById('u-pass').value,role:document.getElementById('u-role').value});document.getElementById('userMsg').textContent=d.error||'已新增';if(!d.error)loadUsers();}
async function updateUser(id,role,enabled){await post('/api/admin/users/update',{id,role,enabled});loadUsers();}
async function resetUser(id){const password=prompt('新密碼（至少 8 碼）');if(password)await post('/api/admin/users/update',{id,password});}
async function deleteUser(id){if(confirm('刪除此 user？')){await post('/api/admin/users/delete',{id});loadUsers();}}
async function loadTargets(){
 all=await(await fetch('/api/admin/targets')).json();
 const fill=(id,values)=>document.getElementById(id).innerHTML=[...new Set(values.filter(Boolean))].map(v=>`<option value="${esc(v)}">`).join('');
 fill('catalogs',all.map(t=>t.group_region_tag));fill('sites',all.map(t=>t.group_site));fill('locations',all.map(t=>t.location));
 renderTargets();
}
function regionGroup(t){
 const tag=(t.group_region_tag||'').toUpperCase(),path=(t.region_path||'').toUpperCase();
 if(t.group_site==='Cloud'||tag==='CLOUD'||path.includes('CLOUD'))return 'Cloud';
 for(const r of ['APAC','CHINA','EMEA','AMER'])if(tag===r||path.includes(r))return r;
 return 'Others';
}
function renderRegionTabs(){
 const regions=['All','APAC','CHINA','EMEA','AMER','Cloud','Others'];
 document.getElementById('regionTabs').innerHTML=regions.map(r=>{
  const rows=r==='All'?all:all.filter(t=>regionGroup(t)===r);
  return `<button class="plain" style="${regionFilter===r?'background:#1f4d7a;color:#fff':''}" onclick="regionFilter='${r}';renderTargets()">${r} ${rows.length}（啟用 ${rows.filter(t=>t.enabled).length}）</button>`;
 }).join('');
}
function renderTargets(){
 renderRegionTabs();
 const q=document.getElementById('filter').value.toLowerCase();
 const rows=all.filter(t=>(regionFilter==='All'||regionGroup(t)===regionFilter)&&(!q||[t.name,t.ip,t.group_site,t.location,t.location_path,t.region_path,t.group_region_tag,t.source].join(' ').toLowerCase().includes(q)));
 document.getElementById('count').textContent=`共 ${all.length} 台（啟用 ${all.filter(t=>t.enabled).length}）`+(q?`，篩選後 ${rows.length} 台`:'');
 let html='<table><tr><th>名稱</th><th>IP</th><th>Catalog</th><th>Region</th><th>Site</th><th>Location</th><th>Rack</th><th>型號</th><th>來源</th><th>狀態</th><th>Performance</th><th>操作</th></tr>';
 for(const t of rows){
  html+=`<tr class="${t.enabled?'':'off'}"><td>${esc(t.name)}</td><td>${esc(t.ip)}</td><td>${esc(t.group_region_tag)}</td><td>${esc(t.region_path)}</td>
  <td>${esc((t.site_group&&t.site_group!==t.group_site)?t.site_group+' / '+t.group_site:t.group_site)}</td>
  <td>${esc(t.location_path||t.location)}</td><td>${esc(t.rack)}</td><td>${esc(t.device_model)}</td>
  <td class="src">${esc(t.source)}</td><td>${t.enabled?'啟用':'停用'}</td><td><button class="plain" onclick="togglePerf(${t.id},${t.performance_monitored?0:1})">${t.performance_monitored?'Yes':'No'}</button></td>
  <td><button class="plain" onclick="toggle(${t.id},${t.enabled?0:1})">${t.enabled?'停用':'啟用'}</button>
  <button class="danger" onclick="del(${t.id},'${esc(t.name).replace(/'/g,"\\'")}')">刪除</button></td></tr>`;
 }
 document.getElementById('content').innerHTML=html+'</table>';
}
async function addTarget(){
 const name=document.getElementById('f-name').value.trim(),ip=document.getElementById('f-ip').value.trim();
 if(!name||!ip){alert('名稱和 IP 必填');return;}
 const d=await post('/api/admin/add',{name,ip,
  group_region_tag:document.getElementById('f-catalog').value.trim(),
  group_site:document.getElementById('f-site').value.trim(),
  location:document.getElementById('f-location').value.trim(),
  location_path:document.getElementById('f-location').value.trim(),
  device_model:document.getElementById('f-model').value.trim()});
 document.getElementById('msg').textContent=d.error?('失敗：'+d.error):('已新增 '+name);
 if(!d.error){document.getElementById('f-name').value='';document.getElementById('f-ip').value='';loadTargets();}
}
async function toggle(id,enabled){await post('/api/admin/toggle',{id,enabled});loadTargets();}
async function del(id,name){
 if(!confirm('刪除 '+name+'？量測歷史也會一起刪除。\n（netbox/csv 來源下次同步/匯入會再回來）'))return;
 await post('/api/admin/delete',{id});loadTargets();
}
loadSettings();loadTargets();loadUsers();
</script><script>
const DEFAULT_LANG='__DEFAULT_LANGUAGE__';
const NM_LANG=localStorage.getItem('nm_lang')||DEFAULT_LANG||'zh-TW';
const I18N={
'en':{
'DC–Branch 網路監控':'DC–Branch Network Monitor','後台管理與設定':'Admin & Settings','Availability 總覽':'Availability Overview','Availability 清單':'Availability List','期間':'Period','Rolling（最近期間）':'Rolling (recent period)','Calendar（本日／本週／本月／本年）':'Calendar (today/week/month/year)','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'Bars show current device counts; right side is period Availability. Click a segment to filter.','依設備類型 Availability':'Availability by Device Type','依全球區域 Availability':'Availability by Global Region','設備清單':'Devices','搜尋設備 / Site / Location / IP':'Search device / Site / Location / IP','分組':'Group by','設備類型':'Device type','區域':'Region','Location（機房）':'Location (server room)','設備':'Device','更新清單':'Refresh list','期間與 Rolling／Calendar 沿用上方總覽設定。':'Period and Rolling/Calendar follow the overview settings.','查詢':'Query','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'Internal DC-to-device ICMP comparison, not an official NTT SLA determination.','依區域對照':'By Region','超過門檻的 Down 事件':'Down Events Over Threshold','Packet loss／Latency 較差設備':'Worst Packet Loss / Latency Devices','關閉':'Close','設備詳細資料':'Device Details','載入中…':'Loading…','回 Availability 總覽':'Back to Availability Overview','Baseline 與判定':'Baseline & Assessment','多軌比較':'Multi-track comparison','目前延遲':'Current latency','目前判定':'Current assessment','Performance 事件':'Performance Events','回總覽':'Back to Overview','NetBox 同步':'NetBox Sync','同步 Role（每行一個；空白＝全部 Role，慎用）':'Sync Roles (one per line; blank = all Roles)','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'After changing Roles, use Sync NetBox Now; scheduled sync also uses the new list.','立即同步 NetBox':'Sync NetBox Now','量測設定':'Measurement Settings','Performance 判定門檻':'Performance Thresholds','資料保留與顯示':'Retention & Display','儲存全部設定':'Save All Settings','清除後台覆寫，回到 config.json':'Clear admin overrides, revert to config.json','新增自訂設備':'Add Custom Device','設備名稱（hostname）':'Device name (hostname)','Catalog（分組，如 APAC）':'Catalog (group, e.g. APAC)','型號（可空）':'Model (optional)','新增設備':'Add Device','監控設備清單':'Monitored Devices','篩選':'Filter','名稱 / IP / Site / Location / 來源':'Name / IP / Site / Location / Source','啟用':'Enable','停用':'Disable','刪除':'Delete','語言':'Language','預設顯示語言':'Default display language','中文（繁體）':'Chinese (Traditional)','英文':'English','日文':'Japanese','韓文':'Korean','最後更新':'Last updated','台設備':'devices','個 Site':'Sites','分鐘':'min','小時':'h','天':'days','全部':'All','無資料':'No data','尚無資料':'No data yet','名稱':'Name','來源':'Source','狀態':'State','原因':'Reason','持續時間':'Duration','延遲':'Latency','掉包':'Loss','平均':'Average','最長 Down':'Longest Down','事件數':'Incidents','資料品質':'Data quality','開始':'Start','結束':'End','峰值狀態':'Peak state','設定':'Settings','儲存成功':'Saved','同步中…':'Syncing…','已啟用':'Enabled','已停用':'Disabled','自訂':'Custom','未知':'Unknown','正常':'Normal','異常':'Abnormal','學習中':'Learning','觀測Baseline':'Observed Baseline','NTT路徑參考':'NTT Path Reference','絕對門檻':'Absolute Threshold','高於':'above','低於':'below','參考上限':'reference ceiling','同時間':'same-time','最近':'Last','目前':'Current','台':'devices','筆':'records','顯示':'Showing','搜尋':'Search','清除篩選':'Clear filter','展開':'Expand','收合':'Collapse','設備詳細資料（同步快取）':'Device details (synced cache)','以瀏覽器連到設備':'Open device in browser','SSH 連到設備':'SSH to device','公開 SLA 參考':'Public SLA reference','實際合約與 endpoint 以公司合約為準。':'Actual contract and endpoints are governed by the company contract.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'Enter new Catalog/Site/Location names to create groups; Location is the server-room name used for future temperature-control mapping.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'Median line + min/max band; blue band is same-time baseline median–P95; yellow/orange dashed lines are Warning/Critical latency thresholds; shaded areas are abnormal periods. Loss colors: blue <5%, gold 5–20%, orange 20–50%, red ≥50%.'
},
'ja':{
'DC–Branch 網路監控':'DC–Branch ネットワーク監視','後台管理與設定':'管理と設定','Availability 總覽':'Availability 概要','Availability 清單':'Availability リスト','期間':'期間','Rolling（最近期間）':'Rolling（直近期間）','Calendar（本日／本週／本月／本年）':'Calendar（今日／今週／今月／今年）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'バーは現在の台数、右側は選択期間の Availability です。色をクリックすると絞り込みます。','依設備類型 Availability':'機器種別 Availability','依全球區域 Availability':'グローバルリージョン別 Availability','設備清單':'機器一覧','搜尋設備 / Site / Location / IP':'機器 / Site / Location / IP を検索','分組':'グループ','設備類型':'機器種別','區域':'リージョン','Location（機房）':'Location（サーバー室）','設備':'機器','更新清單':'リスト更新','期間與 Rolling／Calendar 沿用上方總覽設定。':'期間と Rolling／Calendar は概要の設定を使用します。','查詢':'検索','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DCから機器への社内ICMP比較であり、NTT公式SLA判定ではありません。','依區域對照':'リージョン別比較','超過門檻的 Down 事件':'しきい値超過 Down イベント','Packet loss／Latency 較差設備':'Packet loss／Latency ワースト機器','關閉':'閉じる','設備詳細資料':'機器詳細','載入中…':'読み込み中…','回 Availability 總覽':'Availability 概要に戻る','Baseline 與判定':'Baseline と判定','多軌比較':'多軸比較','目前延遲':'現在の遅延','目前判定':'現在の判定','Performance 事件':'Performance イベント','回總覽':'概要に戻る','NetBox 同步':'NetBox 同期','同步 Role（每行一個；空白＝全部 Role，慎用）':'同期 Role（1行に1つ；空欄＝全Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role変更後「今すぐ同期」で適用できます。定期同期も新しい一覧を使用します。','立即同步 NetBox':'NetBox を今すぐ同期','量測設定':'測定設定','Performance 判定門檻':'Performance 判定しきい値','資料保留與顯示':'データ保持と表示','儲存全部設定':'全設定を保存','清除後台覆寫，回到 config.json':'管理上書きを消去し config.json に戻す','新增自訂設備':'カスタム機器を追加','設備名稱（hostname）':'機器名（hostname）','Catalog（分組，如 APAC）':'Catalog（グループ、例 APAC）','型號（可空）':'型番（任意）','新增設備':'機器を追加','監控設備清單':'監視機器一覧','篩選':'絞り込み','名稱 / IP / Site / Location / 來源':'名前 / IP / Site / Location / ソース','啟用':'有効化','停用':'無効化','刪除':'削除','語言':'言語','預設顯示語言':'既定の表示言語','中文（繁體）':'中国語（繁体字）','英文':'英語','日文':'日本語','韓文':'韓国語','最後更新':'最終更新','台設備':'台','個 Site':'Site','分鐘':'分','小時':'時間','天':'日','全部':'すべて','無資料':'データなし','尚無資料':'データはまだありません','名稱':'名前','來源':'ソース','狀態':'状態','原因':'理由','持續時間':'継続時間','延遲':'遅延','掉包':'損失','平均':'平均','最長 Down':'最長 Down','事件數':'イベント数','資料品質':'データ品質','開始':'開始','結束':'終了','峰值狀態':'ピーク状態','設定':'設定','儲存成功':'保存しました','同步中…':'同期中…','已啟用':'有効','已停用':'無効','自訂':'カスタム','未知':'不明','正常':'正常','異常':'異常','學習中':'学習中','觀測Baseline':'観測 Baseline','NTT路徑參考':'NTT パス参考','絕對門檻':'絶対しきい値','高於':'上回る','低於':'下回る','參考上限':'参考上限','同時間':'同時間帯','最近':'直近','目前':'現在','台':'台','筆':'件','顯示':'表示','搜尋':'検索','清除篩選':'絞り込み解除','展開':'展開','收合':'折りたたむ','設備詳細資料（同步快取）':'機器詳細（同期キャッシュ）','以瀏覽器連到設備':'ブラウザで機器を開く','SSH 連到設備':'SSH で接続','公開 SLA 參考':'公開 SLA 参考','實際合約與 endpoint 以公司合約為準。':'実際の契約と endpoint は会社契約が優先します。','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'新しい Catalog／Site／Location 名でグループを作成できます。Location はサーバー室名です。','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'中央値線＋min/max帯；青帯は同時間帯 baseline median～P95；黄／橙の破線は Warning／Critical 遅延しきい値；背景色は異常期間です。'
},
'ko':{
'DC–Branch 網路監控':'DC–Branch 네트워크 모니터링','後台管理與設定':'관리 및 설정','Availability 總覽':'Availability 개요','Availability 清單':'Availability 목록','期間':'기간','Rolling（最近期間）':'Rolling（최근 기간）','Calendar（本日／本週／本月／本年）':'Calendar（오늘／이번 주／이번 달／올해）','堆疊條為目前台數；右側為所選期間 Availability。點色段可篩選。':'막대는 현재 장비 수, 오른쪽은 선택 기간 Availability입니다. 색상을 클릭해 필터링하세요.','依設備類型 Availability':'장비 유형별 Availability','依全球區域 Availability':'글로벌 리전별 Availability','設備清單':'장비 목록','搜尋設備 / Site / Location / IP':'장비 / Site / Location / IP 검색','分組':'그룹','設備類型':'장비 유형','區域':'리전','Location（機房）':'Location（서버실）','設備':'장비','更新清單':'목록 새로고침','期間與 Rolling／Calendar 沿用上方總覽設定。':'기간과 Rolling／Calendar는 개요 설정을 따릅니다.','查詢':'조회','內部 DC 到設備 ICMP 量測對照，非 NTT 官方 SLA 判定。':'DC에서 장비까지의 내부 ICMP 비교이며 NTT 공식 SLA 판정이 아닙니다.','依區域對照':'리전별 비교','超過門檻的 Down 事件':'임계값 초과 Down 이벤트','Packet loss／Latency 較差設備':'Packet loss／Latency 하위 장비','關閉':'닫기','設備詳細資料':'장비 상세','載入中…':'로딩 중…','回 Availability 總覽':'Availability 개요로 돌아가기','Baseline 與判定':'Baseline 및 판정','多軌比較':'다중 비교','目前延遲':'현재 지연','目前判定':'현재 판정','Performance 事件':'Performance 이벤트','回總覽':'개요로 돌아가기','NetBox 同步':'NetBox 동기화','同步 Role（每行一個；空白＝全部 Role，慎用）':'동기화 Role（한 줄에 하나；비움＝전체 Role）','修改 Role 後可按「立即同步 NetBox」套用；排程同步也會使用新清單。':'Role 변경 후 지금 동기화로 적용할 수 있으며 예약 동기화도 새 목록을 사용합니다.','立即同步 NetBox':'NetBox 지금 동기화','量測設定':'측정 설정','Performance 判定門檻':'Performance 판정 임계값','資料保留與顯示':'데이터 보관 및 표시','儲存全部設定':'모든 설정 저장','清除後台覆寫，回到 config.json':'관리자 덮어쓰기 지우고 config.json으로 복귀','新增自訂設備':'사용자 장비 추가','設備名稱（hostname）':'장비 이름（hostname）','Catalog（分組，如 APAC）':'Catalog（그룹, 예 APAC）','型號（可空）':'모델（선택）','新增設備':'장비 추가','監控設備清單':'모니터링 장비 목록','篩選':'필터','名稱 / IP / Site / Location / 來源':'이름 / IP / Site / Location / 출처','啟用':'활성화','停用':'비활성화','刪除':'삭제','語言':'언어','預設顯示語言':'기본 표시 언어','中文（繁體）':'중국어（번체）','英文':'영어','日文':'일본어','韓文':'한국어','最後更新':'마지막 업데이트','台設備':'대','個 Site':'Site','分鐘':'분','小時':'시간','天':'일','全部':'전체','無資料':'데이터 없음','尚無資料':'아직 데이터 없음','名稱':'이름','來源':'출처','狀態':'상태','原因':'사유','持續時間':'지속 시간','延遲':'지연','掉包':'손실','平均':'평균','最長 Down':'최장 Down','事件數':'이벤트 수','資料品質':'데이터 품질','開始':'시작','結束':'종료','峰值狀態':'최고 상태','設定':'설정','儲存成功':'저장됨','同步中…':'동기화 중…','已啟用':'활성','已停用':'비활성','自訂':'사용자','未知':'알 수 없음','正常':'정상','異常':'이상','學習中':'학습 중','觀測Baseline':'관측 Baseline','NTT路徑參考':'NTT 경로 참고','絕對門檻':'절대 임계값','高於':'초과','低於':'미만','參考上限':'참고 상한','同時間':'동일 시간대','最近':'최근','目前':'현재','台':'대','筆':'건','顯示':'표시','搜尋':'검색','清除篩選':'필터 지우기','展開':'펼치기','收合':'접기','設備詳細資料（同步快取）':'장비 상세（동기화 캐시）','以瀏覽器連到設備':'브라우저로 장비 열기','SSH 連到設備':'SSH로 연결','公開 SLA 參考':'공개 SLA 참고','實際合約與 endpoint 以公司合約為準。':'실제 계약과 endpoint는 회사 계약을 따릅니다.','Catalog／Site／Location 可輸入新名稱建立分組；Location 是機房名稱，之後與溫控整合時用它對房間。':'새 Catalog／Site／Location 이름으로 그룹을 만들 수 있습니다. Location은 서버실 이름입니다.','中位數線＋min/max 分布帶；藍色帶為同時間 baseline median～P95；黃／橘虛線為 Warning／Critical 延遲門檻；背景色為異常時段。掉包線色：藍 <5%、金 5–20%、橘 20–50%、紅 ≥50%。':'중앙값 선＋min/max 밴드；파란 밴드는 동일 시간대 baseline median～P95；노랑／주황 점선은 Warning／Critical 지연 임계값；배경색은 이상 구간입니다.'
}};
Object.assign(I18N.en,{
'啟用排程同步':'Enable scheduled sync','同步間隔（分鐘）':'Sync interval (minutes)','驗證 TLS':'Verify TLS','量測間隔（秒）':'Measurement interval (seconds)','每輪 ping 包數':'Pings per round','Ping 間隔（秒）':'Ping interval (seconds)','Ping timeout（秒）':'Ping timeout (seconds)','TCP timeout（秒）':'TCP timeout (seconds)','滾動判定分鐘':'Rolling assessment minutes','Down 確認輪數':'Down confirmation rounds','Baseline 天數':'Baseline days','Baseline Warning 倍數':'Baseline Warning multiplier','Baseline Warning 最小增量 ms':'Baseline Warning minimum delta ms','Baseline Critical 倍數':'Baseline Critical multiplier','Baseline Critical 最小增量 ms':'Baseline Critical minimum delta ms','同區／跨區路徑參考':'Company service: NTT-GIN IP Transit','來源區域':'Source region','主要 DC 所在區域':'Main DC region','路徑參考 Warning 倍數':'NTT reference Warning multiplier','乘路徑參考上限':'× path reference ceiling','路徑參考 Warning 最小增量 ms':'NTT reference Warning minimum delta ms','路徑參考 Critical 倍數':'NTT reference Critical multiplier','路徑參考 Critical 最小增量 ms':'NTT reference Critical minimum delta ms','Packet loss 上限 %':'Packet loss ceiling %','Average jitter 上限 ms':'Average jitter ceiling ms','Maximum jitter 門檻 ms':'Maximum jitter threshold ms','Jitter 超限時間上限 %':'Jitter exceedance time ceiling %','Outage 事件門檻（分鐘）':'Outage event threshold (minutes)','上限 ms':'ceiling ms','新瀏覽器預設；右上角可即時切換個人語言':'Default for new browsers; use top-right selector for personal language','1 分鐘資料保留天數':'1-minute data retention days','5 分鐘彙總保留天數':'5-minute aggregate retention days','1 小時彙總保留天數':'1-hour aggregate retention days','設備 web 連線 scheme':'Device web link scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'Admin overrides are stored in monitor.db, take precedence over config.json, and apply next round without restart.','已在 config.json 設定':'configured in config.json','尚未設定':'not configured','已設定':'configured','敏感值不會顯示在後台。':'Sensitive values are not shown in admin.','上次成功同步：':'Last successful sync: ','尚無成功同步紀錄':'No successful sync yet','儲存中…':'Saving…','儲存失敗：':'Save failed: ','已儲存，下一輪量測／同步排程生效。':'Saved; applies to the next measurement/sync cycle.','清除全部後台覆寫，回到 config.json？':'Clear all admin overrides and revert to config.json?','已回到 config.json 設定。':'Reverted to config.json settings.','失敗：':'Failed: ','最近滾動窗':'Recent rolling window','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT published value','NTT 定義超過 15 分鐘':'NTT definition: over 15 minutes'
});
Object.assign(I18N.ja,{
'啟用排程同步':'定期同期を有効化','同步間隔（分鐘）':'同期間隔（分）','驗證 TLS':'TLS 検証','量測間隔（秒）':'測定間隔（秒）','每輪 ping 包數':'1回あたり ping 数','Ping 間隔（秒）':'Ping 間隔（秒）','Ping timeout（秒）':'Ping timeout（秒）','TCP timeout（秒）':'TCP timeout（秒）','滾動判定分鐘':'ローリング判定分','Down 確認輪數':'Down 確認回数','Baseline 天數':'Baseline 日数','Baseline Warning 倍數':'Baseline Warning 倍率','Baseline Warning 最小增量 ms':'Baseline Warning 最小増加 ms','Baseline Critical 倍數':'Baseline Critical 倍率','Baseline Critical 最小增量 ms':'Baseline Critical 最小増加 ms','同區／跨區路徑參考':'会社サービスは NTT-GIN IP Transit','來源區域':'送信元リージョン','主要 DC 所在區域':'メイン DC リージョン','路徑參考 Warning 倍數':'NTT 参考 Warning 倍率','乘路徑參考上限':'× パス参考上限','路徑參考 Warning 最小增量 ms':'NTT 参考 Warning 最小増加 ms','路徑參考 Critical 倍數':'NTT 参考 Critical 倍率','路徑參考 Critical 最小增量 ms':'NTT 参考 Critical 最小増加 ms','Packet loss 上限 %':'Packet loss 上限 %','Average jitter 上限 ms':'Average jitter 上限 ms','Maximum jitter 門檻 ms':'Maximum jitter しきい値 ms','Jitter 超限時間上限 %':'Jitter 超過時間上限 %','Outage 事件門檻（分鐘）':'Outage イベントしきい値（分）','上限 ms':'上限 ms','新瀏覽器預設；右上角可即時切換個人語言':'新規ブラウザの既定；右上で個人言語を切替可能','1 分鐘資料保留天數':'1分データ保持日数','5 分鐘彙總保留天數':'5分集計保持日数','1 小時彙總保留天數':'1時間集計保持日数','設備 web 連線 scheme':'機器 Web リンク scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'管理上書きは monitor.db に保存され config.json より優先し、次回から再起動なしで有効です。','已在 config.json 設定':'config.json に設定済み','尚未設定':'未設定','已設定':'設定済み','敏感值不會顯示在後台。':'機密値は管理画面に表示されません。','上次成功同步：':'前回成功同期：','尚無成功同步紀錄':'成功同期記録なし','儲存中…':'保存中…','儲存失敗：':'保存失敗：','已儲存，下一輪量測／同步排程生效。':'保存しました。次回測定／同期から有効です。','清除全部後台覆寫，回到 config.json？':'全ての管理上書きを消去し config.json に戻しますか？','已回到 config.json 設定。':'config.json 設定に戻りました。','失敗：':'失敗：','最近滾動窗':'直近ローリング窓','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 公開値','NTT 定義超過 15 分鐘':'NTT 定義：15分超'
});
Object.assign(I18N.ko,{
'啟用排程同步':'예약 동기화 활성화','同步間隔（分鐘）':'동기화 간격（분）','驗證 TLS':'TLS 검증','量測間隔（秒）':'측정 간격（초）','每輪 ping 包數':'회차당 ping 수','Ping 間隔（秒）':'Ping 간격（초）','Ping timeout（秒）':'Ping timeout（초）','TCP timeout（秒）':'TCP timeout（초）','滾動判定分鐘':'롤링 판정 분','Down 確認輪數':'Down 확인 횟수','Baseline 天數':'Baseline 일수','Baseline Warning 倍數':'Baseline Warning 배수','Baseline Warning 最小增量 ms':'Baseline Warning 최소 증가 ms','Baseline Critical 倍數':'Baseline Critical 배수','Baseline Critical 最小增量 ms':'Baseline Critical 최소 증가 ms','同區／跨區路徑參考':'회사 서비스는 NTT-GIN IP Transit','來源區域':'출발 리전','主要 DC 所在區域':'메인 DC 리전','路徑參考 Warning 倍數':'NTT 참고 Warning 배수','乘路徑參考上限':'× 경로 참고 상한','路徑參考 Warning 最小增量 ms':'NTT 참고 Warning 최소 증가 ms','路徑參考 Critical 倍數':'NTT 참고 Critical 배수','路徑參考 Critical 最小增量 ms':'NTT 참고 Critical 최소 증가 ms','Packet loss 上限 %':'Packet loss 상한 %','Average jitter 上限 ms':'Average jitter 상한 ms','Maximum jitter 門檻 ms':'Maximum jitter 임계값 ms','Jitter 超限時間上限 %':'Jitter 초과 시간 상한 %','Outage 事件門檻（分鐘）':'Outage 이벤트 임계값（분）','上限 ms':'상한 ms','新瀏覽器預設；右上角可即時切換個人語言':'새 브라우저 기본값；오른쪽 위에서 개인 언어 전환 가능','1 分鐘資料保留天數':'1분 데이터 보관 일수','5 分鐘彙總保留天數':'5분 집계 보관 일수','1 小時彙總保留天數':'1시간 집계 보관 일수','設備 web 連線 scheme':'장비 웹 링크 scheme','後台覆寫值存於 monitor.db，優先於 config.json，儲存後下一輪生效、不需重啟。':'관리자 덮어쓰기는 monitor.db에 저장되고 config.json보다 우선하며 다음 회차부터 재시작 없이 적용됩니다.','已在 config.json 設定':'config.json에 설정됨','尚未設定':'미설정','已設定':'설정됨','敏感值不會顯示在後台。':'민감한 값은 관리자 화면에 표시되지 않습니다.','上次成功同步：':'마지막 성공 동기화: ','尚無成功同步紀錄':'성공 동기화 기록 없음','儲存中…':'저장 중…','儲存失敗：':'저장 실패: ','已儲存，下一輪量測／同步排程生效。':'저장됨; 다음 측정/동기화부터 적용됩니다.','清除全部後台覆寫，回到 config.json？':'모든 관리자 덮어쓰기를 지우고 config.json으로 돌아갈까요?','已回到 config.json 設定。':'config.json 설정으로 복귀했습니다.','失敗：':'실패: ','最近滾動窗':'최근 롤링 구간','乘 baseline P95':'× baseline P95','NTT 公開值':'NTT 공개값','NTT 定義超過 15 分鐘':'NTT 정의: 15분 초과'
});

Object.assign(I18N.en,{'Performance 風險來源':'Performance Risk Sources','需要關注':'Needs Attention','觀測 Baseline 異常':'Observed Baseline anomalies','路徑延遲超限':'Path latency over threshold','Loss／Jitter 異常':'Loss/Jitter anomalies','目前沒有需要關注的異常設備。':'No devices currently need attention.','觸發':'Trigger','持續':'Duration','路徑門檻':'Path Threshold','路徑參考門檻':'Path Reference Thresholds','Performance 比較':'Performance Comparison'});
Object.assign(I18N.ja,{'Performance 風險來源':'Performance リスク要因','需要關注':'要確認','觀測 Baseline 異常':'観測 Baseline 異常','路徑延遲超限':'パス遅延しきい値超過','Loss／Jitter 異常':'Loss／Jitter 異常','目前沒有需要關注的異常設備。':'現在、要確認の異常機器はありません。','觸發':'トリガー','持續':'継続','路徑門檻':'パスしきい値','路徑參考門檻':'パス参考しきい値','Performance 比較':'Performance 比較'});
Object.assign(I18N.ko,{'Performance 風險來源':'Performance 위험 요인','需要關注':'주의 필요','觀測 Baseline 異常':'관측 Baseline 이상','路徑延遲超限':'경로 지연 임계값 초과','Loss／Jitter 異常':'Loss／Jitter 이상','目前沒有需要關注的異常設備。':'현재 주의가 필요한 이상 장비가 없습니다.','觸發':'트리거','持續':'지속','路徑門檻':'경로 임계값','路徑參考門檻':'경로 참고 임계값','Performance 比較':'Performance 비교'});
Object.assign(I18N.en,{
'路徑門檻與觀測 baseline 均在正常範圍內':'Path threshold and observed baseline are within normal range','與觀測 baseline 均在正常範圍內':' and observed baseline are within normal range','均在正常範圍內':'are within normal range','連續':'Consecutive ','輪':'rounds','掉包':'packet loss','持續':'Duration',' 分':' min','本輪':'This round','等待下一輪確認':'waiting for next-round confirmation','最近':'Last ','分鐘掉包':'-minute packet loss','延遲中位數':'median latency','jitter 中位數':'median jitter','延遲':'latency','超過':'exceeds','門檻':'threshold','偏高，但未達營運告警門檻':'is elevated but below the operational alert threshold','嚴重高於同時間 baseline':'well above same-time baseline','高於同時間 baseline':'above same-time baseline','尚無新鮮量測資料':'No fresh measurement data','等待判定':'Waiting for assessment','全球大量設備同時異常，優先檢查 DC、監控跳板機與主要連線路徑。':'Many devices worldwide are abnormal simultaneously; check the DC, monitoring jump host and main path first.','多數設備異常，疑似區域或國際線路層級問題。':'most devices are abnormal; possible regional or international path issue.','全部設備 Down，疑似 Site WAN、電力或上行問題。':'all devices are Down; possible Site WAN, power or upstream issue.','沒有符合篩選的設備。':'No devices match the filter.','未命名 Site':'Unnamed Site','共':'Total ','台設備':'devices','更新':'Updated','秒自動更新':'s auto-refresh'
});
Object.assign(I18N.ja,{
'路徑門檻與觀測 baseline 均在正常範圍內':'パスしきい値と観測 baseline は正常範囲内です','與觀測 baseline 均在正常範圍內':'と観測 baseline は正常範囲内です','均在正常範圍內':'正常範囲内です','連續':'連続 ','輪':'回','掉包':'パケット損失','持續':'継続',' 分':' 分','本輪':'今回','等待下一輪確認':'次回確認待ち','最近':'直近 ','分鐘掉包':'分間のパケット損失','延遲中位數':'遅延中央値','jitter 中位數':'jitter 中央値','延遲':'遅延','超過':'超過','門檻':'しきい値','偏高，但未達營運告警門檻':'高めですが運用アラートしきい値未満です','嚴重高於同時間 baseline':'同時間帯 baseline を大きく上回ります','高於同時間 baseline':'同時間帯 baseline を上回ります','尚無新鮮量測資料':'新しい測定データがありません','等待判定':'判定待ち','沒有符合篩選的設備。':'絞り込みに一致する機器がありません。','未命名 Site':'未命名 Site','共':'合計 ','台設備':'台','更新':'更新','秒自動更新':'秒自動更新'
});
Object.assign(I18N.ko,{
'路徑門檻與觀測 baseline 均在正常範圍內':'경로 임계값과 관측 baseline이 정상 범위입니다','與觀測 baseline 均在正常範圍內':' 및 관측 baseline이 정상 범위입니다','均在正常範圍內':'정상 범위입니다','連續':'연속 ','輪':'회','掉包':'패킷 손실','持續':'지속',' 分':'분','本輪':'이번 회차','等待下一輪確認':'다음 회차 확인 대기','最近':'최근 ','分鐘掉包':'분 패킷 손실','延遲中位數':'지연 중앙값','jitter 中位數':'jitter 중앙값','延遲':'지연','超過':'초과','門檻':'임계값','偏高，但未達營運告警門檻':'높지만 운영 알림 임계값 미만입니다','嚴重高於同時間 baseline':'동일 시간대 baseline을 크게 초과합니다','高於同時間 baseline':'동일 시간대 baseline을 초과합니다','尚無新鮮量測資料':'최신 측정 데이터 없음','等待判定':'판정 대기','沒有符合篩選的設備。':'필터와 일치하는 장비가 없습니다.','未命名 Site':'이름 없는 Site','共':'총 ','台設備':'대','更新':'업데이트','秒自動更新':'초 자동 새로고침'
});
Object.assign(I18N.en,{'回到頂部':'Back to top','日／夜版主題':'Day / Night theme','夜版（Dark）':'Night (Dark)','日版（Light）':'Day (Light)','後台統一設定；儲存後重新整理頁面生效':'Admin-wide setting; refresh after saving','Path Reference 業者':'Path Reference provider','目前只留 NTT-GIN；之後其它業者再加入':'NTT-GIN only for now; other providers later','目前正常':'Currently normal','效能劣化':'Performance degraded','嚴重劣化／待確認':'Severely degraded / confirming','確認連不到':'Confirmed unreachable','無新鮮量測':'No fresh measurement','共 ':'Total ','台設備｜更新 ':' devices | Updated ','60 秒自動更新':'60s auto-refresh','觀測 Baseline P95':'Observed Baseline P95','同時間 baseline':'Same-time baseline','過去':'past','天':'days','週末':'weekend','工作日':'weekday','前後':'±1h','樣本':'samples','Warning 門檻約':'Warning threshold approx.','Critical 門檻約':'Critical threshold approx.','Baseline 資料尚不足（learning），目前先以 NTT 路徑參考與絕對門檻判定；累積同時間歷史後自動啟用。':'Baseline is still learning; using path reference and absolute thresholds until same-time history accumulates.','平均':'Average','最大':'Max','平均掉包':'Average loss','平均 jitter':'Average jitter','點':'points','此範圍尚無數據':'No data in this range','進行中':'ongoing','此期間沒有 Warning／Critical／Down 事件。':'No Warning/Critical/Down events in this period.','開始':'Start','結束':'End','最高狀態':'Peak state','原因':'Reason'});
Object.assign(I18N.ja,{'回到頂部':'トップへ戻る','日／夜版主題':'昼／夜テーマ','夜版（Dark）':'夜（Dark）','日版（Light）':'昼（Light）','後台統一設定；儲存後重新整理頁面生效':'管理統一設定；保存後に再読み込み','Path Reference 業者':'Path Reference 事業者','目前只留 NTT-GIN；之後其它業者再加入':'現在は NTT-GIN のみ；他事業者は後で追加','目前正常':'現在正常','效能劣化':'性能劣化','嚴重劣化／待確認':'重度劣化／確認中','確認連不到':'接続不可を確認','無新鮮量測':'新しい測定なし','觀測 Baseline P95':'観測 Baseline P95','平均':'平均','最大':'最大','平均掉包':'平均損失','平均 jitter':'平均 jitter','點':'点','此範圍尚無數據':'この範囲にデータなし','進行中':'進行中'});
Object.assign(I18N.ko,{'回到頂部':'맨 위로','日／夜版主題':'주간／야간 테마','夜版（Dark）':'야간（Dark）','日版（Light）':'주간（Light）','後台統一設定；儲存後重新整理頁面生效':'관리자 통합 설정；저장 후 새로고침','Path Reference 業者':'Path Reference 제공업체','目前只留 NTT-GIN；之後其它業者再加入':'현재 NTT-GIN만；다른 제공업체는 추후 추가','目前正常':'현재 정상','效能劣化':'성능 저하','嚴重劣化／待確認':'심각한 저하／확인 중','確認連不到':'연결 불가 확인','無新鮮量測':'최신 측정 없음','觀測 Baseline P95':'관측 Baseline P95','平均':'평균','最大':'최대','平均掉包':'평균 손실','平均 jitter':'평균 jitter','點':'점','此範圍尚無數據':'이 범위에 데이터 없음','進行中':'진행 중'});
function translateText(value){
 if(NM_LANG==='zh-TW'||!value)return value;
 const dict=I18N[NM_LANG]||{};let out=value;
 Object.keys(dict).sort((a,b)=>b.length-a.length).forEach(k=>{out=out.split(k).join(dict[k])});
 return out;
}
function applyI18n(root){
 if(NM_LANG==='zh-TW')return;
 const walker=document.createTreeWalker(root||document.body,NodeFilter.SHOW_TEXT);
 const nodes=[];while(walker.nextNode())nodes.push(walker.currentNode);
 nodes.forEach(n=>{const v=translateText(n.nodeValue);if(v!==n.nodeValue)n.nodeValue=v});
 (root||document).querySelectorAll?.('[placeholder],[title]').forEach(el=>{
  ['placeholder','title'].forEach(a=>{if(el.hasAttribute(a))el.setAttribute(a,translateText(el.getAttribute(a)))});
 });
 document.title=translateText(document.title);
 document.documentElement.lang=NM_LANG;
}
function initLanguageSwitcher(){
 const sel=document.getElementById('langSel');if(!sel)return;
 sel.value=NM_LANG;
 sel.addEventListener('change',()=>{localStorage.setItem('nm_lang',sel.value);location.reload()});
}
document.addEventListener('DOMContentLoaded',()=>{
 initLanguageSwitcher();applyI18n(document.body);
 if(NM_LANG!=='zh-TW'){
  let timer=null;
  new MutationObserver(()=>{clearTimeout(timer);timer=setTimeout(()=>applyI18n(document.body),30)})
   .observe(document.body,{childList:true,subtree:true});
 }
});
</script>
</body></html>"""



EVENTS_HTML = """<!DOCTYPE html><html lang="zh-TW"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Event Log</title>
<style>body{font-family:system-ui;background:#0d1117;color:#e6edf3;margin:24px}a{color:#58a6ff}table{width:100%;border-collapse:collapse;background:#161b22}th,td{padding:8px;border-bottom:1px solid #30363d;text-align:left;vertical-align:top}input,select{background:#0d1117;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:6px}button{background:#1f6feb;color:#fff;border:0;border-radius:6px;padding:7px 10px;cursor:pointer}.muted{color:#8b949e}.open{color:#f85149}.recovering{color:#d29922}.closed{color:#3fb950}</style></head>
<body><p><a href="/">← <span data-i18n="back">回總覽</span></a> <select id="langSel" style="float:right"><option value="zh-TW">繁體中文</option><option value="en">English</option><option value="ja">日本語</option><option value="ko">한국어</option></select></p><h1>Event Log</h1><p class="muted" data-i18n="desc">Down 開案；Up 後穩定 30 分鐘才結案，期間再 Down 合併同一 event 並累計 flap。</p>
<label><span data-i18n="status">狀態</span> <select id="status" onchange="load()"><option value="all" data-i18n="all">全部</option><option value="open">Open</option><option value="recovering">Recovering</option><option value="closed">Closed</option></select></label>
<div id="list" style="margin-top:14px">載入中…</div>
<script>
const I18N={en:{back:'Back to Overview',desc:'Down opens an event; it closes after 30 stable minutes. Flaps merge into the same event.',status:'Status',all:'All',device:'Device / Site',save:'Save'},ja:{back:'概要に戻る',desc:'Downでイベント開始、30分安定後に終了。flapは同じイベントに統合されます。',status:'状態',all:'すべて',device:'機器 / Site',save:'保存'},ko:{back:'개요로 돌아가기',desc:'Down 시 이벤트가 열리고 30분 안정 후 종료됩니다. flap은 같은 이벤트로 병합됩니다.',status:'상태',all:'전체',device:'장비 / Site',save:'저장'}};
const LANG=localStorage.getItem('nm_lang')||'zh-TW';langSel.value=LANG;langSel.onchange=()=>{localStorage.setItem('nm_lang',langSel.value);location.reload()};
function tr(k){return (I18N[LANG]||{})[k]||k}document.querySelectorAll('[data-i18n]').forEach(e=>{if(I18N[LANG]?.[e.dataset.i18n])e.textContent=I18N[LANG][e.dataset.i18n]});
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dt=v=>v?new Date(v*1000).toLocaleString():'—';let me={};
async function load(){me=await(await fetch('/api/me')).json();const rows=await(await fetch('/api/events?status='+status.value)).json();
list.innerHTML='<table><tr><th>ID</th><th>'+tr('device')+'</th><th>Status</th><th>Created</th><th>Closed</th><th>Down / Flap</th><th>Cause</th><th>Ticket</th><th>Count SLA</th><th>Note</th><th></th></tr>'+rows.map(r=>`<tr><td>${r.id}</td><td><a href="/target?id=${r.target_id}">${esc(r.name)}</a><div class="muted">${esc(r.group_site||'')} · ${esc(r.group_region_tag||'')}</div></td><td class="${r.status}">${r.status}</td><td>${dt(r.start_ts)}</td><td>${dt(r.closed_ts)}</td><td>${r.down_minutes} 分 / ${r.flap_count}</td><td><input id="cause-${r.id}" value="${esc(r.cause)}" ${me.role!=='admin'?'disabled':''}></td><td><input id="ticket-${r.id}" value="${esc(r.ticket_number)}" ${me.role!=='admin'?'disabled':''}></td><td><select id="sla-${r.id}" ${me.role!=='admin'?'disabled':''}><option value="1" ${r.count_sla?'selected':''}>Y</option><option value="0" ${!r.count_sla?'selected':''}>N</option></select></td><td><input id="note-${r.id}" value="${esc(r.note)}" ${me.role!=='admin'?'disabled':''}></td><td>${me.role==='admin'?`<button onclick="save(${r.id})">${tr('save')}</button>`:''}</td></tr>`).join('')+'</table>';}
async function save(id){await fetch('/api/events/update',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,cause:document.getElementById('cause-'+id).value,ticket_number:document.getElementById('ticket-'+id).value,count_sla:document.getElementById('sla-'+id).value==='1',note:document.getElementById('note-'+id).value})});load();}
load();setInterval(load,60000);
</script></body></html>"""
LOGIN_HTML = """<!DOCTYPE html><html lang="zh-TW"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>登入 DC–Branch Network Monitor</title><style>body{font-family:system-ui;background:#0d1117;color:#e6edf3;display:grid;place-items:center;min-height:100vh;margin:0}.box{background:#161b22;border:1px solid #30363d;border-radius:14px;padding:28px;width:min(360px,90vw)}input{width:100%;box-sizing:border-box;margin:6px 0 14px;padding:10px;border-radius:8px;border:1px solid #30363d;background:#0d1117;color:#e6edf3}button{width:100%;padding:11px;border:0;border-radius:8px;background:#1f6feb;color:white;font-weight:700;cursor:pointer}</style></head><body><form class="box" method="post" action="/login"><h2>DC–Branch Network Monitor</h2><!--ERR--><label>Username<input name="username" autocomplete="username" required></label><label>Password<input name="password" type="password" autocomplete="current-password" required></label><button>登入</button></form></body></html>"""
_SYNC_LOCK = threading.Lock()


def make_handler(storage, base_cfg):
    username = base_cfg["dashboard"].get("username", "")
    password = base_cfg["dashboard"].get("password", "")
    expected = "Basic " + base64.b64encode(
        f"{username}:{password}".encode()).decode() if password else None

    overview_cache = {}
    overview_lock = threading.Lock()
    def cached_overview(period, mode):
        key = (period, mode); now = time.time()
        with overview_lock:
            item = overview_cache.get(key)
            if item and now - item[0] < 50:
                return item[1]
            if item:
                if not item[2]:
                    item[2] = True
                    def refresh():
                        try:
                            data = storage.overview(period, mode)
                            with overview_lock: overview_cache[key] = [time.time(), data, False]
                        except Exception:
                            with overview_lock:
                                if key in overview_cache: overview_cache[key][2] = False
                    threading.Thread(target=refresh, daemon=True).start()
                return item[1]
        data = storage.overview(period, mode)
        with overview_lock: overview_cache[key] = [time.time(), data, False]
        return data
    def effective_cfg():
        cfg = settings_mod.effective_config(
            base_cfg, storage.get_setting_overrides())
        storage.update_config(cfg)
        return cfg

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _current_user(self):
            cookie = self.headers.get("Cookie", "")
            token = ""
            for part in cookie.split(";"):
                if part.strip().startswith("nm_session="):
                    token = part.strip().split("=", 1)[1]
            session = storage.get_session(token)
            if session: return session
            if expected is None or self.headers.get("Authorization", "") == expected:
                return {"username": username or "admin", "role": "admin"}
            return None
        def _auth_ok(self):
            return self._current_user() is not None

        def _send(self, code, body, content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, data, code=200):
            self._send(code, json.dumps(data, ensure_ascii=False),
                       "application/json; charset=utf-8")

        def _require_auth(self, admin=False):
            user = self._current_user()
            if user and (not admin or user["role"] == "admin"):
                return True
            if user:
                self._json({"error": "需要 Admin 權限"}, 403); return False
            if self.path.startswith("/api/"):
                self._json({"error": "未登入"}, 401)
            else:
                self.send_response(302); self.send_header("Location", "/login"); self.end_headers()
            return False

        def do_GET(self):
            if self.path == "/login":
                self._send(200, LOGIN_HTML); return
            if self.path == "/logout":
                cookie = self.headers.get("Cookie", ""); token = ""
                for part in cookie.split(";"):
                    if part.strip().startswith("nm_session="): token = part.strip().split("=",1)[1]
                storage.delete_session(token)
                self.send_response(302); self.send_header("Location", "/login")
                self.send_header("Set-Cookie", "nm_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"); self.end_headers(); return
            if not self._require_auth(admin=self.path.startswith("/admin") or self.path.startswith("/api/admin/")):
                return
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            cfg = effective_cfg()
            try:
                if parsed.path == "/":
                    self._send(200, INDEX_HTML.replace("__DEFAULT_LANGUAGE__", cfg["dashboard"].get("language", "zh-TW")).replace("__THEME__", cfg["dashboard"].get("theme", "dark")))
                elif parsed.path == "/events":
                    self._send(200, EVENTS_HTML)
                elif parsed.path == "/api/events":
                    self._json(storage.list_incidents(qs.get("status", ["all"])[0]))
                elif parsed.path == "/target":
                    self._send(200, TARGET_HTML.replace("__DEFAULT_LANGUAGE__", cfg["dashboard"].get("language", "zh-TW")).replace("__THEME__", cfg["dashboard"].get("theme", "dark")))
                elif parsed.path == "/admin":
                    self._send(200, ADMIN_HTML.replace("__DEFAULT_LANGUAGE__", cfg["dashboard"].get("language", "zh-TW")).replace("__THEME__", cfg["dashboard"].get("theme", "dark")))
                elif parsed.path == "/api/me":
                    self._json(self._current_user())
                elif parsed.path == "/api/admin/users":
                    self._json(storage.list_users())
                elif parsed.path == "/api/overview":
                    data = dict(cached_overview(
                        qs.get("period", ["day"])[0],
                        qs.get("mode", ["rolling"])[0]))
                    data["web_scheme"] = cfg["dashboard"].get(
                        "device_web_scheme", "https")
                    self._json(data)
                elif parsed.path == "/api/availability":
                    self._json(storage.availability(
                        qs.get("period", ["day"])[0],
                        qs.get("mode", ["rolling"])[0],
                        qs.get("group", ["role"])[0]))
                elif parsed.path == "/api/performance":
                    data = storage.performance(
                        int(qs["id"][0]),
                        qs.get("period", ["day"])[0],
                        qs.get("mode", ["rolling"])[0])
                    if data is None:
                        self._json({"error": "找不到設備"}, 404)
                    else:
                        self._json(data)
                elif parsed.path == "/api/sla":
                    self._json(storage.sla_reference(
                        qs.get("month", [None])[0]))
                elif parsed.path == "/api/device":
                    tid = int(qs["id"][0])
                    target = next(
                        (t for t in storage.list_targets(enabled_only=False)
                         if t["id"] == tid), None)
                    if not target:
                        self._json({"error": "找不到設備"})
                        return
                    site_disp = target.get("group_site", "")
                    if target.get("site_group") and \
                            target["site_group"] != site_disp:
                        site_disp = f"{target['site_group']} / {site_disp}"
                    self._json({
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
                    })
                elif parsed.path == "/api/admin/targets":
                    self._json(storage.list_targets(enabled_only=False))
                elif parsed.path == "/api/admin/settings":
                    self._json(settings_mod.settings_payload(
                        base_cfg, storage.get_setting_overrides()))
                elif parsed.path == "/api/status":
                    # 相容舊版呼叫端。
                    data = storage.overview()
                    self._json({
                        "targets": data["targets"],
                        "threshold": cfg.get("threshold", {}),
                        "performance": cfg.get("performance", {}),
                        "web_scheme": cfg["dashboard"].get(
                            "device_web_scheme", "https"),
                    })
                elif parsed.path == "/api/series":
                    tid = int(qs["id"][0])
                    range_sec = int(qs.get("range", ["86400"])[0])
                    target = next(
                        (t for t in storage.list_targets(enabled_only=False)
                         if t["id"] == tid), None)
                    if not target:
                        self._send(404, "not found", "text/plain")
                        return
                    data = storage.series(tid, range_sec)
                    data["target"] = target
                    self._json(data)
                elif parsed.path == "/api/mini":
                    self._json(storage.mini_series())
                elif parsed.path == "/api/stats":
                    self._json(storage.stats())
                else:
                    self._send(404, "not found", "text/plain")
            except (KeyError, ValueError, IndexError) as exc:
                self._json({"error": f"參數錯誤：{exc}"}, 400)
            except Exception as exc:  # Dashboard 錯誤回 JSON，方便除錯
                self._json({"error": str(exc)}, 500)

        def do_POST(self):
            if self.path == "/login":
                length = int(self.headers.get("Content-Length", 0))
                form = parse_qs(self.rfile.read(length).decode("utf-8"))
                name = form.get("username", [""])[0]; pwd = form.get("password", [""])[0]
                user = storage.authenticate_user(name, pwd)
                if not user and password and name == username and pwd == password:
                    user = {"username": username, "role": "admin"}
                if not user:
                    self._send(401, LOGIN_HTML.replace("<!--ERR-->", "<p style='color:#f85149'>帳號或密碼錯誤</p>")); return
                token = storage.create_session(user["username"], user["role"])
                self.send_response(302); self.send_header("Location", "/")
                self.send_header("Set-Cookie", f"nm_session={token}; Path=/; Max-Age=604800; HttpOnly; SameSite=Lax"); self.end_headers(); return
            if not self._require_auth(admin=self.path.startswith("/api/admin/")):
                return
            parsed = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(
                    self.rfile.read(length).decode("utf-8")) if length else {}
            except (ValueError, UnicodeDecodeError):
                self._json({"error": "bad json"}, 400)
                return
            try:
                if parsed.path == "/api/events/update":
                    if self._current_user()["role"] != "admin":
                        self._json({"error": "需要 Admin 權限"}, 403); return
                    storage.update_incident(int(data["id"]), str(data.get("cause","未知")), str(data.get("ticket_number","")), bool(data.get("count_sla", True)), str(data.get("note","")), self._current_user()["username"])
                    self._json({"ok": True})
                elif parsed.path == "/api/admin/settings":
                    values = settings_mod.validate_settings(
                        data.get("values") or {})
                    # SLA profile 切換時，若使用者未同時改 packet loss，
                    # 套用該 profile 的公開參考值。
                    if "sla.profile" in values and \
                            "sla.packet_loss_pct" not in values:
                        values["sla.packet_loss_pct"] = \
                            settings_mod.PROFILE_PACKET_LOSS[values["sla.profile"]]
                    storage.set_setting_overrides(values)
                    effective_cfg()
                    self._json({"ok": True})
                elif parsed.path == "/api/admin/settings/reset":
                    storage.clear_setting_overrides()
                    effective_cfg()
                    self._json({"ok": True})
                elif parsed.path == "/api/admin/netbox-sync":
                    cfg = effective_cfg()
                    netbox_cfg = cfg.get("netbox") or {}
                    token = str(netbox_cfg.get("token") or "")
                    if not netbox_cfg.get("base_url") or not token or \
                            "填你的" in token:
                        self._json({
                            "error": "請先在 config.json 設定 NetBox base_url 與 token"})
                        return
                    if not _SYNC_LOCK.acquire(blocking=False):
                        self._json({"error": "NetBox 同步進行中，請稍候"})
                        return
                    try:
                        targets = sync_mod.fetch_netbox_targets(
                            netbox_cfg,
                            roles=cfg.get("import", {}).get("roles"))
                        storage.upsert_targets(targets, source="netbox")
                        import time
                        storage.set_setting_overrides({
                            "_runtime.last_netbox_sync_ts": int(time.time())})
                        by_role = Counter(
                            t.get("role") or "未標示 Role" for t in targets)
                        self._json({
                            "ok": True, "total": len(targets),
                            "by_role": dict(sorted(by_role.items()))})
                    except Exception as exc:
                        message = str(exc)
                        # 錯誤訊息不可帶出 token 或內部 base_url。
                        for secret in (token, netbox_cfg.get("base_url")):
                            if secret:
                                message = message.replace(str(secret), "[hidden]")
                        self._json({"error": message})
                    finally:
                        _SYNC_LOCK.release()
                elif parsed.path == "/api/admin/add":
                    name = str(data.get("name", "")).strip()
                    ip = str(data.get("ip", "")).strip().split("/")[0]
                    if not name or not ip:
                        self._json({"error": "名稱和 IP 必填"})
                        return
                    tid = storage.add_manual_target({
                        "name": name, "ip": ip,
                        "group_region_tag": str(
                            data.get("group_region_tag", "")).strip(),
                        "group_site": str(data.get("group_site", "")).strip(),
                        "location": str(data.get("location", "")).strip(),
                        "location_path": str(
                            data.get("location_path", "")).strip()
                            or str(data.get("location", "")).strip(),
                        "device_model": str(
                            data.get("device_model", "")).strip(),
                    })
                    self._json({"ok": True, "id": tid})
                elif parsed.path == "/api/admin/toggle":
                    storage.set_target_enabled(
                        int(data["id"]), bool(data.get("enabled")))
                    self._json({"ok": True})
                elif parsed.path == "/api/admin/performance-toggle":
                    storage.set_target_performance(int(data["id"]), bool(data.get("enabled"))); self._json({"ok": True})
                elif parsed.path == "/api/admin/users":
                    uid = storage.create_user(str(data.get("username","")).strip(), str(data.get("password","")), str(data.get("role","viewer")))
                    self._json({"ok": True, "id": uid})
                elif parsed.path == "/api/admin/users/update":
                    storage.update_user(int(data["id"]), data.get("role"), data.get("enabled"), data.get("password")); self._json({"ok": True})
                elif parsed.path == "/api/admin/users/delete":
                    storage.delete_user(int(data["id"])); self._json({"ok": True})
                elif parsed.path == "/api/admin/delete":
                    storage.delete_target(int(data["id"]))
                    self._json({"ok": True})
                else:
                    self._send(404, "not found", "text/plain")
            except ValueError as exc:
                self._json({"error": str(exc)})
            except Exception as exc:
                self._json({"error": str(exc)}, 500)

    return Handler


def serve(storage, cfg):
    """在背景 thread 啟動 Dashboard，回傳 server 物件。"""
    bind = cfg["dashboard"].get("bind", "0.0.0.0")
    port = cfg["dashboard"].get("port", 8080)
    server = ThreadingHTTPServer((bind, port), make_handler(storage, cfg))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
