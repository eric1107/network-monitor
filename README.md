# DC–Branch 網路效能監控工具（Linux 版 v1.8.4）

SmokePing 風格的 DC 到各 Branch SD-WAN 設備效能監控：每分鐘 ICMP ping 一輪，
長期趨勢圖（中位數＋min/max 分布帶＋掉包著色），Dashboard 一眼看出異常 Branch。

- 零外部依賴：Python 3 標準函式庫即可，不需 root、不需 pip 安裝
- ICMP 用 datagram socket（`ping_group_range` 放行即可），不可用時自動退回系統 ping
- SQLite 分層彙總：1 分鐘留 14 天、5 分鐘留 90 天、1 小時留 2 年（163 台約 0.8–1.2 GB）
- Target 來源：NetBox API 同步 / NetBox CSV 匯入 / 設定檔手動清單，來源互不覆蓋
- Dashboard 綁 8080，HTTP Basic Auth，圖表內嵌繪製、離線可用
- Availability：Daily／Weekly／Monthly／Yearly 可用率、Downtime、事件與 Site 服務可用率
- Performance：latency／packet loss／jitter、每台設備 baseline 異常判定與事件原因
- NTT-GIN IP Transit 多軌判定：同區／跨區路徑參考＋觀測 baseline P95＋絕對故障門檻；另有 calendar month SLA Reference（非官方判定）

## 快速開始

```bash
# 1. 把整個資料夾複製到 Linux 跳板機的 home（不要放 /tmp，會被清理）
cd ~/network-monitor

# 2. 建立設定檔，修改 Dashboard 帳密；要用 NetBox 同步再填 token 並 enabled=true
cp config.example.json config.json
vi config.json

# 3. 匯入 target（二選一）
python3 monitor.py --import-csv netbox_devices.csv   # NetBox export CSV
python3 monitor.py --sync                            # NetBox API 同步

# 4. 先跑一輪測試
python3 monitor.py --once
python3 monitor.py --stats

# 5. 正式常駐
./start.sh
# 瀏覽器開 http://<跳板機IP>:8080/ ，輸入 config.json 的帳密

# 6. 重開機自動啟動（不用 root）
crontab -e
# 加入一行：
# @reboot cd ~/network-monitor && ./start.sh
```

### 沒有 crontab 權限時：登入自動啟動

公司主機若鎖 crontab（`crontab -e` 無權限），改把下面這段加進 `~/.bashrc`
（shell 是 zsh 就加進 `~/.zshrc`，`echo $SHELL` 可確認）。
之後每次 SSH 登入會檢查監控程序，不在就自動啟動；程序還在跑不會重複啟動。

```bash
cat >> ~/.bashrc <<'EOF'

# network-monitor 自動啟動檢查
if [ -d "$HOME/network-monitor" ]; then
    if [ ! -f "$HOME/network-monitor/monitor.pid" ] || ! kill -0 "$(cat "$HOME/network-monitor/monitor.pid" 2>/dev/null)" 2>/dev/null; then
        (cd "$HOME/network-monitor" && ./start.sh >/dev/null 2>&1)
    fi
fi
EOF
```

驗證：登出再登入，`ps aux | grep monitor.py` 或直接開 Dashboard。

停止：`./stop.sh`；看 log：`tail -f monitor.log`

## 設定重點（config.json）

| 項目 | 說明 |
|---|---|
| `dashboard.port` | 預設 8080；`username`/`password` 必改 |
| `dashboard.device_web_scheme` | 設備 web 連線 icon 用 `https`（預設）或 `http` |
| `measure.interval_seconds` | 量測頻率，預設 60 秒一輪 |
| `measure.pings_per_round` | 每輪每台發幾包，預設 5 |
| `measure.tcp_ports` | TCP connect 測試 port 清單，如 `[443, 22]`；空陣列停用 |
| `storage.retention` | 各層保留天數 |
| `netbox.enabled` / `sync_interval_minutes` | API 同步開關與間隔；可在後台調整，`base_url`、`token` 只留 config.json |
| `import.roles` | NetBox 同步 Role；可在後台調整 |
| `performance` | Rolling、loss／latency／jitter 與 baseline 判定門檻；可在後台調整 |
| `sla` | NTT-GIN SLA Reference profile 與門檻；可在後台調整 |
| `threshold` | 舊版相容欄位；latency 門檻由 `performance` 接手 |
| `manual_targets` | 手動 target 清單（預設空，格式見 `_manual_targets_example`），同步不會覆蓋 |

## 檔案說明

| 檔案 | 用途 |
|---|---|
| `monitor.py` | 主程式：量測迴圈、彙總/清理排程、CLI |
| `engine.py` | 量測引擎：ICMP ping + TCP connect，平行處理 |
| `storage.py` | SQLite 儲存與分層彙總 |
| `sync.py` | NetBox API / CSV / 手動 target 匯入 |
| `dashboard.py` | Availability／Performance／SLA Reference／後台設定（Basic Auth） |
| `settings.py` | 後台非敏感設定白名單、驗證與覆寫優先序 |
| `Availability-Performance規格-v1.8.md` | v1.8 規格與 NTT-GIN SLA 對照說明 |
| `config.example.json` | 設定範例 |

## 備份

資料都在 `monitor.db` 單檔（WAL 模式，另有 `-wal`/`-shm` 暫存檔）。
備份時複製 `monitor.db` 即可；建議定期複製到其他位置保留數份。

## Site / Location 階層（v1.6）

比照 NetBox 階層把完整資訊存進資料庫：Region 完整路徑（如 `APAC / Taiwan`）、
Site Group / Site、Location 完整路徑（如 `NTC - Office Building / NTC.MER.02F`）與 Rack。
Location 是每一間機房的名稱，之後與溫控整合時用它對房間。

- NetBox sync 會多抓 regions / sites / locations 三個清單組路徑（唯讀 token 即可；
  抓不到時退回只存名稱，不影響 sync）。
- CSV 匯入讀 Region / Site Group / Location / Rack 欄位（Location 只有名稱、無父層）。
- 總覽：Catalog → Site 列（顯示 Site Group / Site 與 Region 路徑）→ Location 列（機房，
  紅黃綠燈）→ 設備；無 Location 的設備直接列在 Site 下。
- 後台管理可依 Location 篩選，新增自訂設備可填 Location。
- 舊資料庫啟動時自動補欄位；更新後跑一次 `--sync`（或重新匯入 CSV）即補齊既有設備的階層資訊。

## 設備詳細快取與直連 icon（v1.7）

- sync / CSV 匯入時一併把詳細資料存進資料庫（Role、製造商、序號、Asset Tag、Tags、
  狀態、備註、IPv6、Rack U 位/面、NetBox 最後更新時間）；點 hostname 後的 NetBox icon
  直接讀本機快取顯示，不再每次即時打 NetBox API，彈窗秒開。資料新鮮度以最近一次
  sync / 匯入為準；更新 v1.7 後跑一次 `--sync`（或重新匯入 CSV）補齊快取。
- hostname 後新增兩個直連 icon（所有設備都有）：地球 icon 以瀏覽器開
  `https://<IP>`（新分頁；設備只支援 http 時在 config 設
  `dashboard.device_web_scheme` 為 `http`）；終端機 icon 開 `ssh://<IP>`，
  需跳板機作業系統/瀏覽器已註冊 ssh 處理程式（如 PuTTY / Windows Terminal），
  未註冊時點了沒反應屬正常，改手動 `ssh <IP>`。
- 後台新增自訂設備時填的 Location 現在會正確存入（v1.6 表單有欄位但未寫入）。

## 後續規劃（規格定版）

- M2：WeatherMap 世界地圖首頁（DC 扇出連線依延遲/掉包著色）
- M3：全量 163 台試跑 1–2 週，校準頻率與 Threshold
- M4：SNMP ACL 核准後開啟 WAN utilization（欄位已預留 `throughput_mode`）


## Availability／Performance 與後台設定（v1.8）

- 首頁上方為目前 Up／Warning／Critical／Down／No data 與所選期間 Availability；
  左側依設備類型、右側依全球區域顯示 100% 堆疊條，點色段或 KPI 可篩選下方
  Site → Location（機房）→ 設備清單。
- Daily／Weekly／Monthly／Yearly 可切換 Rolling（最近期間）或 Calendar
  （本日／本週／本月／本年）。Availability 報表可依設備類型、區域、Site、
  Location 或設備分組。
- 點設備進入 Performance 頁：latency／loss／jitter 摘要、baseline、事件原因，
  以及 3 小時／30 小時／10 天／400 天趨勢圖。異常判定同時看絕對門檻、
  最近 5 分鐘滾動資料與每台設備同時間 baseline。
- NTT-GIN SLA Reference 以 calendar month 計算平均 latency、packet loss、
  average jitter、jitter 超限比例與超過 15 分鐘的 Down 事件。參考公開頁面：
  https://www.gin.ntt.net/support-center/service-level-agreements-slas/our-global-ip-network/
  本工具量測 DC 到設備的 ICMP 路徑，不等同 NTT backbone／VLink 官方量測，
  不能直接作為 SLA breach 判定；實際服務類型、endpoint 與合約條款以合約為準。
- 後台「⚙ 後台管理與設定」可調整 NetBox 排程同步開關、同步間隔、verify TLS、
  同步 Role、量測參數、Performance 門檻、SLA Reference 與資料保留，並可立即同步。
  後台覆寫值存於 `monitor.db`、優先於 `config.json`，下一輪生效、不需重啟；
  可一鍵清除覆寫回到 `config.json`。NetBox `base_url`、token 與 Dashboard 帳密
  不顯示在後台、也不存入 DB，仍只放本機 `config.json`。
- 更新 v1.8：覆蓋程式檔（新增 `settings.py` 與規格檔），保留 `config.json` 與
  `monitor.db`，重啟即可；舊 DB 會自動補欄位並回填尚在保留期內的 Availability。
  也可手動執行 `python3 monitor.py --backfill-availability`。

- v1.8.1：確認服務為 NTT-GIN IP Transit 後，延遲判定改為多軌比較。NTT 路徑參考
  APAC/CHINA 95ms、EMEA 285ms、AMER 130ms，端到端量測另加 headroom：
  Warning `max(cap×1.10, cap+20ms)`、Critical `max(cap×1.25, cap+50ms)`
  （台北→歐洲約 314/356ms）；同時與每台設備 28 天同時間 baseline P95 比較，
  原因欄標明觸發軌道。後台可調整來源區域與倍數/增量。
- v1.8.2：介面語言可切換繁體中文／English／日本語／한국어。每頁右上角可即時切換個人語言（存在瀏覽器）；後台「資料保留與顯示」可設定新瀏覽器的預設顯示語言。設備名稱、Site/Location 與 NetBox 原始資料不翻譯。
- v1.8.3：Dashboard 版面改為 KPI＋Availability 類型/區域堆疊條＋Performance 風險來源＋需要關注清單＋Site/Location/設備樹；移除 Dashboard 上的 NTT-GIN SLA 比較分頁與顯示，路徑門檻只作內部判定來源標籤。
- v1.8.4：啟動順序改為 Dashboard 先 listen，Availability 回填與 NetBox 同步移到背景執行，baseline 改批次預載快取，mini 圖不阻塞首屏，避免升級後第一次啟動因回填/同步耗時而連不上或一直載入中。
- v1.8.4 實測修正：分項 Availability 大字成績、Performance Risk 只算真正 Warning/Critical、KPI 點擊跳到設備清單＋Back to top、Availability Report 改名 Availability List、Device 圖 Baseline median/P95 與門檻虛線、後台統一日/夜主題、Path Reference 只留 NTT-GIN IP Transit、Admin Monitored Devices Region tabs、動態文字翻譯補齊。
- v1.8.5：Site Performance 熱力格、Performance Yes/No 欄位、本地 User 管理（Admin/Viewer，config.json 帳密為 bootstrap admin）、Overview 快取避免啟動 Loading。
