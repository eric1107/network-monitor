# network-monitor 版次紀錄

時間為 Asia/Taipei（UTC+8），以該版 zip 交付時間為準；GitHub commit 為 2026-12-18 19:24–19:26 補推歷史版次時建立，commit 時間與版次交付時間不同，以本表為準。

| 版次 | 交付時間 | Commit | 說明 |
|---|---|---|---|
| v1 | 2026-12-17 11:05 | `78a03e9` | 第一版：ICMP datagram socket 量測引擎（system ping fallback）、TCP 連線計時、SQLite 三層彙總（1 分鐘/5 分鐘/1 小時）、NetBox API sync、CSV 匯入、手動 target、8080 Dashboard（Basic Auth）與趨勢圖 |
| v1.1 | 2026-12-17 13:52 | `d0a9909` | 修正範例手動 target 會變成永久異常設備：`manual_targets` 預設改空、舊範例自動停用、Dashboard 密碼仍為範例值時警告 |
| v1.2 | 2026-12-17 20:31 | `0927782` | 匯入 Role 可設定（`import.roles`），預設 SD-WAN Router / Core Router / Collapsed Core Router，CSV 匯入與 NetBox sync 共用；修正 Core switch 匯不進來的問題 |
| v1.3 | 2026-12-17 20:40 | `438ee8d` | Dashboard 改 Site 樹狀列：一個 Site 一行、紅黃綠燈（全斷/部分斷/全通）、點擊展開設備、異常 Site 置頂、60 秒自動 reload 保留展開狀態 |
| v1.3.1 | 2026-12-17 21:12 | `a2c613b` | 程式同 v1.3；README 新增「沒有 crontab 權限時：登入自動啟動」段落（`.bashrc` 檢查 pid 後 nohup 啟動） |
| v1.4 | 2026-12-18 16:56 | `b7db5b6` | SmokePing 風格圖表：總覽展開列加每台設備 3 小時小圖（點擊開大圖）；大圖改四種時間尺規同頁（3 小時/30 小時/10 天/400 天）、軸標籤放大、loss 色階；大圖白底、網頁維持暗色 |
| v1.4.1 | 2026-12-18 18:31 | `56ee055` | NetBox v2 token（`nbt_` 開頭）自動改用 Bearer 認證、token 去空白、HTTP 錯誤顯示 NetBox 回應內容 |
| v1.4.2 | 2026-12-18 18:58 | `7e4b930` | `--sync` 與 CSV 匯入完成訊息改依 Role 分開計數，不再寫死「SD-WAN target」 |
| v1.5 | 2026-12-18 19:19 | `26fe2f8` | 三項：NetBox sync 後自動去重（同名同 IP 的 CSV 副本停用）；NetBox 設備 hostname 後加圖示，點擊同頁彈窗即時查 NetBox 詳細資料；新增 `/admin` 後台管理（啟用/停用/刪除、新增自定義 Catalog/Site/設備） |

| v1.5.1 | 2026-12-18 19:42 | `5a204c4` | NetBox 詳細彈窗的 Region/Site/Location/Rack 改顯示完整資訊，比照 NetBox 畫面：Region 父層路徑（如 APAC / Taiwan）、Site Group / Site、父 Location / Location、Rack (U位 / Front)；需額外抓 sites/regions/locations API，抓不到時退回原本名稱 |

| v1.6 | 2026-12-18 19:52 | `2c70fa8` | Site/Location 階層整合（為未來溫控整合準備，Location=機房名）：sync 多抓 regions/sites/locations 組完整路徑存入 DB（Region 路徑、Site Group、Location 名稱與完整路徑、Rack），CSV 匯入同步支援；總覽改 Catalog → Site → Location（機房列，紅黃綠燈）→ 設備三層樹狀；後台加 Region/Location/Rack 欄位、Location 篩選與新增表單欄位；舊 DB 自動補欄位，更新後跑一次 --sync 補齊 |

| v1.7 | 2026-12-19 早上 | `849ced1` | 設備詳細資料改讀同步快取：sync/CSV 匯入一併存 Role、製造商、序號、Asset Tag、Tags、狀態、備註、IPv6、Rack U 位/面與 NetBox 最後更新時間，彈窗不再即時打 NetBox API、秒開（更新後跑一次 --sync 補齊）；hostname 後加 web（https，config `dashboard.device_web_scheme` 可改 http）與 ssh 直連 icon；修正後台新增自訂設備 Location 未寫入 |

| v1.8 | 2026-12-20 22:55 | `1ef89c1` | Availability／Performance：首頁 KPI 與依設備類型／區域堆疊條（點選篩選）、Daily／Weekly／Monthly／Yearly Rolling 與 Calendar 可用率、Site 服務可用率、Downtime／incident、設備 Performance 頁（latency／loss／jitter、baseline、事件原因、異常時段圖）、NTT-GIN SLA Reference（calendar month）；後台新增 NetBox 同步間隔／開關／Role／立即同步與量測、門檻、SLA、保留設定（覆寫存 DB、下一輪生效，token/base_url/帳密仍只留 config.json）；舊 DB 自動遷移與 Availability 回填 |

| v1.8.1 | 2026-12-20 23:02 | `ba59f47` | NTT-GIN IP Transit 多軌延遲判定：同區／跨區路徑參考（APAC/CHINA 95ms、EMEA 285ms、AMER 130ms）加端到端 headroom（Warning max(cap×1.10,cap+20ms)、Critical max(cap×1.25,cap+50ms)，台北→歐洲約 314/356ms），與每台設備 28 天同時間觀測 baseline P95 及絕對故障門檻並行比較；原因標明觸發軌道，設備頁顯示多軌倍率，後台可調來源區域與倍數/增量 |

| v1.8.2 | 2026-12-20 23:07 | `72bbf8d` | 介面語言切換：總覽／設備／後台每頁右上角可切換繁體中文、English、日本語、한국어（個人偏好存在瀏覽器）；後台可設定新瀏覽器預設顯示語言；標題、功能選項、後台欄位與主要動態文字同步翻譯，設備/Site/Location/NetBox 原始資料保留原文 |

| v1.8.3 | 2026-12-20 23:59 | `8869de2` | Dashboard 版面：新增 Performance 風險來源面板（Baseline／路徑延遲／Loss-Jitter／Down／No data）與需要關注清單（異常置頂、目前延遲、Baseline P95 倍率、觸發來源、持續時間）；移除 Dashboard 上 NTT-GIN SLA 比較分頁與顯示 |

| v1.8.9 | 2026-12-21 12:15 | `b7d1a07` | 修復 filterChip 缺失造成 innerHTML null、Daily 載入中斷、KPI 點擊不捲動、設備清單不顯示；Back to top 移至最右；Event Log 補建既有 Down 事件並加中英日韓語言切換 |
| v1.8.8 | 2026-12-21 12:03 | `d9c2317` | Log 自動輪替：執行中 monitor.log 超過 10MB 只留尾端 2MB；start.sh 啟動時封存舊 log 並保留最近 7 份 |
| v1.8.7 | 2026-12-21 12:00 | `b286804` | Event Log：Down 開案、Up 後穩定 30 分鐘結案、期間 flap 合併同一 event；Cause／Ticket Number／Count SLA Y-N／Note 人工編輯（Admin），Viewer 唯讀 |
| v1.8.6 | 2026-12-21 11:50 | `d3aff60` | 參考中華電信 EyeSee WAN dashboard：新增高延遲 Top 10／高 Loss Top 10 排行（只看 Performance=Yes 設備，點設備進 Performance 頁）；SNMP 開通後可換成頻寬使用率排行 |
| v1.8.5 | 2026-12-21 11:47 | `65085b0` | Overview stale-while-revalidate 快取、啟動維護延後、Back to top 移至最右；Performance 欄位（SD-WAN/Core/Collapsed 預設 Yes、其它 No、後台逐台覆寫且 sync 不覆蓋）與 Site Performance 熱力格取代 Risk/Needs Attention；本地 User 管理 Admin/Viewer、登入 session、config bootstrap admin |
| v1.8.4 | 2026-12-21 10:22 | `4f6c6e7` | 啟動加速：Dashboard 先啟動 listen，Availability 回填與 NetBox 同步改背景執行並記錄耗時；baseline 改批次預載快取、mini 圖不阻塞首屏、Tree 動態原因文字四語翻譯補齊；分項 Availability 大字成績、Risk 計數修正、KPI 跳轉＋Back to top、Availability List 改名、Baseline/門檻虛線、後台日夜主題、Path Reference 只留 NTT-GIN、Admin Region tabs，修正移除 SLA 分頁後 showView 仍引用 view-sla 的 JS 錯誤 |

## 備註

- 2026-12-18 19:24 先單獨推了 v1.5（commit `6afc30d`），隨後依版次順序補推 v1→v1.5 重建歷史，最新內容以 `26fe2f8`（v1.5）為準。
- 之後每個新版次：更新本表（版次、交付時間、說明）後再推 GitHub，commit message 帶版次與簡短說明。
- 2026-12-18 19:36 加入 `.gitignore`：排除 `config.json`（含 NetBox token 與 Dashboard 密碼）、`*.db`、log 與 `__pycache__`，防止推版時誤推本機設定與資料。
