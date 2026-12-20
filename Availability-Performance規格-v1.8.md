# network-monitor v1.8 — Availability／Performance 規格

- 日期：2026-12-20
- 狀態：v1.8 實作規格；門檻為可設定預設值，上線後以實際資料校準
- 適用環境：Linux 跳板機、Python 標準函式庫、SQLite、8080 Dashboard
- 主要連線參考：主要 DC 使用 NTT Global IP Network（NTT-GIN）服務；本規格參考其公開 SLA 定義，但不取代公司與 NTT 的合約條款

## 1. 目標

v1.8 將監控分成兩個主要功能：

1. **Availability（可用率）**
   - 首頁顯示目前 Up／Warning／Critical／Down／No data。
   - 依設備類型與全球區域顯示堆疊條，點選色段或數字篩選設備。
   - 保存 Daily／Weekly／Monthly／Yearly 可用率、Downtime、中斷次數與最長中斷。
2. **Performance（效能）**
   - 點設備進入效能頁，查看 latency、packet loss、jitter 與歷史趨勢。
   - 同時用絕對門檻、每台設備自己的 baseline、持續時間與群體關聯判斷正常／異常。
   - 顯示異常原因，不只顯示顏色。

非目標：

- v1.8 不發送通知。
- 不以本工具的 ICMP 結果直接宣稱 NTT SLA breach；NTT SLA 的量測點、路徑與合約範圍不同。
- SNMP WAN utilization、throughput 與 WeatherMap 仍為後續階段。

## 2. 名詞與狀態模型

### 2.1 每分鐘量測狀態

每台啟用設備、每一分鐘只能有一個狀態：

| 狀態 | 意義 | 首頁顏色 |
|---|---|---|
| `up` | 連得到，且效能未超過 Warning 條件 | 綠 |
| `warning` | 連得到，但延遲、掉包、jitter 或 baseline 偏離已達警告 | 黃 |
| `critical` | 連得到，但效能嚴重劣化；或剛發生 100% 掉包、尚未確認 Down | 橘 |
| `down` | 連續量測確認完全連不到 | 紅 |
| `nodata` | 應量測但沒有有效樣本，或最新樣本已過期 | 灰 |

首頁可將 Warning 與 Critical 合併顯示為「告警」，但資料庫與報表必須分開保存，避免嚴重劣化被一般警告稀釋。

### 2.2 狀態轉換

- `down`：連續 2 輪 100% 掉包後進入；第一輪先記 `critical`。
- Down 恢復：至少 1 輪有回應後離開 Down，再依當輪效能判定 Up／Warning／Critical；事件結束時間以第一輪恢復為準。
- Warning／Critical：使用最近 5 分鐘滾動資料與持續條件，避免單一 spike 造成閃爍。
- 恢復遲滯（hysteresis）：離開 Warning／Critical 的門檻應低於進入門檻，或要求連續 3 分鐘回到正常；v1.8 先以滾動窗與持續條件實作。
- `nodata`：最新樣本超過 3 個量測週期仍未更新時，Dashboard 顯示 No data；監控程式停機期間不把設備算成 Down。

## 3. 量測資料

### 3.1 每輪量測

預設每 60 秒一輪。每台設備保存：

- sent／received
- packet loss %
- latency median／min／max／avg／p95（ms）
- jitter：同一輪相鄰成功 RTT 的絕對差平均（ms）
- max jitter：同一輪相鄰成功 RTT 的最大絕對差（ms）
- TCP connect time（有設定 port 時）
- state 與 state_reason

目前預設每輪 5 包。5 包時單輪掉 1 包即 20%，因此掉包判定必須使用最近 5 分鐘合計封包，不可只看單輪百分比。後續可評估提高至每輪 10 包；240 台、每分鐘 10 包平均為每秒 40 包。

### 3.2 保存層級

沿用現有分層：

| 資料 | 預設保留 |
|---|---:|
| 1 分鐘樣本 | 14 天 |
| 5 分鐘彙總 | 90 天 |
| 1 小時彙總 | 730 天 |
| 每日 Availability 彙總 | 長期保留 |
| Performance 事件 | 長期保留 |

每日彙總以 240 台估算為每年 87,600 列，容量很小；Weekly／Monthly／Yearly 由每日彙總再計算，不需另存重複資料。

## 4. Availability 規格

### 4.1 計算公式

```text
measured_minutes = up + warning + critical + down
Availability % = (up + warning + critical) / measured_minutes × 100
Healthy %      = up / measured_minutes × 100
Degraded %     = (warning + critical) / measured_minutes × 100
Downtime       = down minutes
```

- Warning／Critical 仍連得到，所以計入 Availability，但不計入 Healthy。
- No data 不進分母；同時顯示資料完整率，避免監控停機被藏起來。
- 資料完整率以「實際量測分鐘／該期間設備應量測分鐘」計算；設備新增、停用或刪除前後的期間不應假裝有完整資料。

### 4.2 期間定義

Dashboard 提供：

- **Daily**：最近 24 小時
- **Weekly**：最近 7 天
- **Monthly**：最近 30 天
- **Yearly**：最近 365 天

報表另支援 calendar period：

- Calendar day
- ISO week
- Calendar month
- Calendar year

NTT SLA 對照一律使用 calendar month，不使用最近 30 天代替。

### 4.3 分組計算

可依下列維度彙總：

- 全部設備
- 設備類型／Role：SD-WAN Router、Core Router、Collapsed Core Router、Others
- 區域：APAC、CHINA、EMEA、AMER、Cloud、Others
- Site
- Location（機房）
- 單一設備

群組 Availability 必須以「設備分鐘」加權：先加總群組內所有設備的 Up／Warning／Critical／Down 分鐘，再套公式；不可把每台百分比直接平均。

### 4.4 Site Service Availability

設備可用率與 Site 服務可用率分開：

- **Device Availability**：單台設備是否連得到。
- **Site Service Availability**：同一 Site 任一受監控設備連得到，該分鐘即視為 Site 服務可用。
- 若 Site 全部設備 Down，該分鐘才是 Site Down。
- 若 Site 有設備 Warning／Critical、但至少一台 Up，Site 顯示 Degraded，不直接判定 Branch 中斷。

這可正確反映雙 Edge 架構：一台 Edge 故障時設備可用率下降，但 Branch 服務可能仍可用。

### 4.5 中斷事件

- 連續 Down 分鐘合併為一個 incident。
- 記錄開始、結束、持續分鐘、設備、Site、Location、區域與原因。
- 報表顯示 incident count、總 Downtime、最長一次 Downtime。
- 另標記持續超過 15 分鐘的事件，作為 NTT-GIN Network Outage 定義的內部對照；但本工具量到的是 DC 到設備的 ICMP 路徑，不等同 NTT backbone／VLink outage。

### 4.6 舊資料回填

- 1 分鐘原始資料尚在保留期內時，可依 v1.8 規則重算狀態並回填每日彙總，標記 `quality=exact`。
- 超過 1 分鐘保留期、只剩 5 分鐘或 1 小時彙總時，只能近似回填，標記 `quality=approx`。
- 近似資料不可覆蓋已存在的 exact 每日彙總。

## 5. Performance 判定

Performance 使用三層判定：絕對門檻、設備 baseline、趨勢與群體關聯。

### 5.1 第一層：絕對門檻

以下為 v1.8 初始預設，全部可由 config 調整：

| 指標 | Warning | Critical | 說明 |
|---|---:|---:|---|
| 最近 5 分鐘 packet loss | ≥5% | ≥20% | 以合計 sent／received 計算 |
| 最近 5 分鐘 latency median | ≥300 ms | ≥600 ms | 沿用現有全域上限 |
| 最近 5 分鐘 jitter median | ≥30 ms | ≥75 ms | 內部營運門檻，非 NTT SLA |
| 100% packet loss | 第 1 輪 Critical | 連續 2 輪 Down | 避免單輪誤判 |

絕對門檻的目的，是抓明顯故障與 SLA 風險；它不能取代 baseline。台灣本地設備由 5 ms 升到 80 ms，雖未達 300 ms，仍應由 baseline 抓出。

### 5.2 第二層：每台設備 Baseline

Baseline 以每台設備自己的歷史為準：

- 使用過去 28 天的 5 分鐘彙總。
- 排除最近 24 小時，避免正在發生的異常污染 baseline。
- 依相同小時前後 1 小時、工作日／週末分開。
- 保存 baseline median 與 P95。
- 資料不足時顯示 `learning`，只用絕對門檻，不假裝已有 baseline。

延遲 baseline 異常條件：

```text
rolling_5min_median > max(baseline_p95 × 1.5, baseline_median + 30 ms)
```

且最近 5 個 1 分鐘樣本中至少 3 個超過同一門檻，才進入 Warning。

嚴重 baseline 偏離：

```text
rolling_5min_median > max(baseline_p95 × 2.0, baseline_median + 100 ms)
```

符合持續條件時進入 Critical。

路由切換造成延遲階梯式墊高時，事件分類為 `step_change`。穩定後 baseline 隨 28 天窗逐步適應；不可讓一次永久路由變化造成無限期 Warning。後續可加入人工「接受新 baseline」操作。

### 5.3 第三層：趨勢與群體關聯

- 比較最近 24 小時／7 天 latency P95、loss、Warning 分鐘與上一期。
- 記錄 flap count：狀態在短時間內反覆切換的次數。
- 同一 Site 全部異常：提示 Site／WAN／電力層級問題。
- 同一區域大量異常：提示區域或國際線路問題。
- 全球大量同時異常：優先提示 DC、監控跳板機或監控路徑問題，不把所有設備都歸咎於 Branch。
- 單一 Edge 異常、Sibling 正常：提示單台設備或單條線路。

群體關聯只產生提示與事件分類，不擅自改寫單台設備的原始狀態。

### 5.4 Performance 事件

Warning／Critical／Down 連續期間合併為事件，記錄：

- 開始／結束時間與持續分鐘
- 最高狀態
- 主要原因：loss、latency、jitter、baseline、down、nodata
- peak latency、peak loss、peak jitter
- baseline median／P95（若有）
- 人類可讀說明，例如：「延遲 186 ms，高於同時間 baseline P95 92 ms，已持續 15 分鐘」

### 5.5 ICMP 限制

ICMP 可能受設備 control plane 限速或 CPU 忙碌影響，ping loss 不必然等於 forwarding loss。判定說明應保留此限制；後續以 TCP connect、同 Site sibling、SNMP interface counter 交叉確認。

## 6. NTT-GIN SLA 參考

### 6.1 公開 SLA 重點

NTT-GIN 公開 Backbone SLA 的主要定義：

- **Availability**：目標為 100% 無 Network Outage。
- **Network Outage**：連續超過 15 分鐘無流量可通過。
- **Latency**：calendar month 平均 round-trip latency，依路徑區域設上限：
  - North America：50 ms
  - Trans-Atlantic：90 ms（Terms & Conditions 頁；摘要頁曾顯示 80 ms，以合約為準）
  - Trans-Pacific：130 ms
  - Asia to Europe：285 ms
  - Asia：95 ms
  - Europe：35 ms
- **Packet Loss**：calendar month 平均 ≤0.1%（Backbone／VLink Asia）。
- **Average Jitter**：calendar month 平均 ≤250 µs（0.25 ms）。
- **Maximum Jitter**：超過 10 ms 的時間不超過 calendar month 的 0.1%。
- NTT 平均約每 5 分鐘在其 Selected POP 量測；量測路徑不必然等於客戶封包實際路徑，也不包含其他網路。

Global Virtual Link 的公開 SLA 則為 packet loss ≤0.3%，latency 依兩個 endpoint 地理位置另定。公司實際購買的服務類型、endpoint、local loop 與合約版本會影響適用條款，v1.8 必須把 SLA profile 做成可設定，不可寫死成合約結論。

參考來源（查閱日：2026-12-20）：

- NTT-GIN Our Global IP Network SLA（艾瑞克提供）：https://www.gin.ntt.net/support-center/service-level-agreements-slas/our-global-ip-network/
- NTT-GIN Terms & Conditions：https://www.gin.ntt.net/support-center/service-level-agreements-slas/terms-conditions/
- NTT-GIN Global Virtual Link SLA：https://www.gin.ntt.net/support-center/service-level-agreements-slas/global-virtual-link/
- NTT-GIN VLink (Asia) SLA：https://www.gin.ntt.net/support-center/service-level-agreements-slas/vlink-asia/

### 6.2 本工具如何對照

本工具量測的是「監控跳板機／DC 路徑到 Branch 設備」的端到端 ICMP，包含 DC LAN、SD-WAN、access circuit、Branch LAN 與設備回應時間；NTT SLA 量測的是其 backbone Selected POP 或 VLink endpoint。兩者不可直接畫等號。

v1.8 提供 **SLA Reference／Risk** 檢視：

- Calendar month 平均 latency 與所選路徑上限比較。
- Calendar month packet loss 以總 lost／總 sent 計算，與 0.1% 或 0.3% profile 比較。
- Calendar month average jitter 與 0.25 ms 比較。
- jitter >10 ms 的樣本時間比例與 0.1% 比較。
- 超過 15 分鐘的 Down incident 清單。
- 顯示「內部量測對照，非 NTT 官方 SLA 判定」。

由於本工具每分鐘只發少量 ICMP，jitter 統計與 NTT 官方量測方法不同；0.25 ms average jitter 尤其不能用目前 5 包／分鐘的 ICMP 直接宣稱達標或違約，只能作趨勢參考。

### 6.3 路徑分類

每台設備可設定 `sla_latency_ms` 覆寫值；未設定時依區域套用參考值：

| 區域 | 參考路徑 | 預設 latency 上限 |
|---|---|---:|
| APAC／CHINA | Asia | 95 ms |
| EMEA | Asia to Europe | 285 ms |
| AMER | Trans-Pacific | 130 ms |
| Cloud／Others | 未分類 | 不判定 |

此對照假設主要 DC 在亞洲；若 DC 位置或 NTT endpoint 不同，必須在 config 調整。VLink Asia 另有城市對城市表，例如 Taiwan–Hong Kong 35 ms、Taiwan–Singapore 75 ms、Taiwan–Tokyo 45 ms；若公司服務是 VLink，應改用實際 endpoint 對照表。

## 7. Dashboard 規格

### 7.1 首頁 Availability

- 標題、功能選單、後台管理連結、最後更新時間。
- 全域 KPI：總設備、Up、Warning、Critical、Down、No data。
- 期間切換：Daily／Weekly／Monthly／Yearly。
- 左側：依設備類型 100% 堆疊條。
- 右側：依全球區域 100% 堆疊條。
- 每列顯示目前台數、期間 Availability %、Downtime。
- 點 KPI、色段或列，篩選下方清單；顯示可清除的 filter chip。
- 群體異常提示列：Site／Region／Global 同時異常時顯示可能層級。
- 下方保留 Site 一行、展開 Location（機房）、再展開設備的樹狀列；異常置頂。
- 設備列顯示狀態、原因、latency、loss、jitter、最近 3 小時小圖、NetBox 詳細 icon、web／ssh 直連 icon。

### 7.2 設備 Performance 頁

- 設備基本資料：Region／Site／Location／Rack／Role／型號。
- 目前狀態與原因、狀態持續時間。
- Daily／Weekly／Monthly／Yearly 摘要：Availability、Healthy、Downtime、incident count。
- Latency 平均／P50／P95／最大、loss 平均／最大、jitter 平均／P95。
- Baseline median／P95 與目前偏離倍數。
- SmokePing 風格圖：3 小時／30 小時／10 天／400 天，保留白底大圖。
- 圖上標示 baseline 正常帶、Warning／Critical 門檻、異常時段。
- 最近 Performance 事件清單與原因。

### 7.3 Availability 報表

- 依期間顯示全部、區域、設備類型、Site、設備排名。
- 可看最差 Availability、最長 Downtime、最多 incident。
- Calendar month 另顯示 NTT-GIN SLA Reference 對照。
- 後續可加 CSV 匯出；v1.8 API 先回傳結構化 JSON。

## 8. 資料模型與 API

### 8.1 新增／擴充資料表

`samples_1min` 新增：

- `p95_ms`
- `jitter_ms`
- `max_jitter_ms`
- `state`
- `state_reason`

新增 `availability_daily`：

- `target_id`, `day`
- `measured_minutes`, `up_minutes`, `warning_minutes`, `critical_minutes`, `down_minutes`, `nodata_minutes`
- `sent_packets`, `received_packets`
- `latency_sum_ms`, `latency_samples`, `jitter_sum_ms`, `jitter_samples`
- `jitter_over_10ms_minutes`
- `incident_count`, `longest_down_minutes`
- `quality`：`exact`／`approx`

新增 `site_availability_daily`：

- `site_key`, `region_tag`, `site`, `day`
- `measured_minutes`, `up_minutes`, `degraded_minutes`, `down_minutes`
- `quality`

新增 `performance_events`：

- `target_id`, `start_ts`, `end_ts`, `peak_state`, `reason`
- `peak_latency_ms`, `peak_loss_pct`, `peak_jitter_ms`
- `baseline_median_ms`, `baseline_p95_ms`
- `message`

Baseline 可由 `agg_5min` 即時計算並快取；不要求 v1.8 另建永久 baseline 表。

### 8.2 API

- `GET /api/overview?period=day|week|month|year`
  - 目前狀態總計、依 Role／Region 堆疊條資料、期間 Availability、群體異常提示、設備清單。
- `GET /api/availability?period=day|week|month|year&group=role|region|site|location|target`
  - 分組 Availability、Healthy、Downtime、incident 統計。
- `GET /api/performance?id=<target_id>&period=day|week|month|year`
  - 單台摘要、baseline、事件與上一期比較。
- `GET /api/series?id=<target_id>&range=<seconds>`
  - 既有趨勢資料，新增 state／jitter／baseline 參考值。
- `GET /api/sla?month=YYYY-MM`
  - Calendar month NTT-GIN SLA Reference 對照。

所有 API 沿用 Basic Auth；不回傳 NetBox token、Dashboard 密碼或 config 敏感值。

### 8.3 Config

新增 `performance` 與 `sla` 區塊，舊 config 缺少時使用預設值，不要求使用者重建 config.json：

```json
{
  "performance": {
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
    "baseline_crit_delta_ms": 100
  },
  "sla": {
    "profile": "ntt_gin_backbone_reference",
    "packet_loss_pct": 0.1,
    "average_jitter_ms": 0.25,
    "maximum_jitter_ms": 10,
    "maximum_jitter_exceed_pct": 0.1,
    "outage_minutes": 15,
    "latency_by_region_ms": {
      "APAC": 95,
      "CHINA": 95,
      "EMEA": 285,
      "AMER": 130
    }
  }
}
```

既有 `threshold` 保留相容；若新 `performance` 未設定，latency 門檻可由舊 `threshold` 繼承。

## 9. 驗收條件

1. 舊 DB 啟動後自動補欄位與新表，不需刪除 `monitor.db`，`config.json` 不被覆蓋。
2. 模擬正常、Warning、Critical、連續 Down、恢復、No data，狀態與原因正確。
3. Daily／Weekly／Monthly／Yearly Availability 公式與設備分鐘加權正確。
4. 雙 Edge 一台 Down、一台 Up 時，Device Availability 下降，但 Site Service Availability 不算 Down。
5. 本地設備 latency 由 baseline 5 ms 升至 80 ms 且持續時，能以 baseline 原因標 Warning；單一 spike 不誤報。
6. 首頁 Role／Region 堆疊條台數加總等於啟用設備總數，點色段能篩選正確設備。
7. 設備頁顯示 latency／loss／jitter、baseline、事件與四種時間尺規圖。
8. Calendar month SLA Reference 正確計算平均 latency、總 packet loss、average jitter、jitter 超限比例與 >15 分鐘 incident，並標示非官方判定。
9. 程式維持 Python 標準函式庫、離線可用、無 root 部署；更新只需覆蓋程式檔並重啟，保留 `config.json` 與 `monitor.db`。
10. 每版更新 CHANGELOG 並推 GitHub；敏感 config、DB、log 不進 repo。

## 10. 待艾瑞克確認

1. NTT-GIN 實際服務類型：IP Transit／Backbone、VLink (Asia)，或 Global Virtual Link？這決定 packet loss 用 0.1% 或 0.3%，以及 latency 用區域上限或城市對照表。
2. 主要 DC 的 NTT endpoint 城市；用來建立正確的 latency 對照。
3. Daily／Weekly／Monthly／Yearly 首頁預設用 rolling period，或 calendar period。
4. Warning／Critical 是否在首頁分開顯示，或合併成「告警」。
5. 每輪 ping 是否由 5 包提高到 10 包，以改善 loss／jitter 統計。

## 11. v1.8.1 補充：NTT-GIN IP Transit 多軌比較

艾瑞克於 2026-12-20 確認公司服務為 **NTT-GIN IP Transit**。判定目的不是只做月 SLA 報表，而是把 NTT 同區／跨區路徑數字當成全球網路的營運參考，再與每台設備自己的觀測 baseline 並行比較。

### 11.1 三軌

1. **NTT 路徑參考軌**
   - 來源區域預設 APAC（台北／主要 DC）。
   - APAC／CHINA：Intra Asia 95 ms。
   - EMEA：Asia to Europe 285 ms。
   - AMER：Trans-Pacific 130 ms。
   - Cloud／Others：無路徑對照，退回全域門檻。
   - 本工具是端到端 ICMP，包含 access circuit、SD-WAN 與 Branch overhead，因此不直接以 NTT cap 當告警線：
     - Warning：`max(cap × 1.10, cap + 20 ms)`
     - Critical：`max(cap × 1.25, cap + 50 ms)`
   - 例：台北→歐洲 cap 285 ms，Warning 約 314 ms，Critical 約 356 ms；持續超過約 350 ms 即視為明顯異常。
   - APAC 例：cap 95 ms，Warning 115 ms，Critical 145 ms。
   - AMER 例：cap 130 ms，Warning 150 ms，Critical 180 ms。
2. **觀測 Baseline 軌**
   - 每台設備過去 28 天、同時間、同工作日／週末的 median／P95。
   - Warning：`max(P95 × 1.5, median + 30 ms)`。
   - Critical：`max(P95 × 2.0, median + 100 ms)`。
3. **絕對故障軌**
   - Down、packet loss、jitter 與 600 ms 硬上限。

### 11.2 合併規則

- 任一軌達 Critical 且持續條件成立，設備為 Critical。
- 任一軌達 Warning 且持續條件成立，設備為 Warning。
- NTT Warning 另要求目前延遲高於 baseline P95（無 baseline 時不要求），避免某條路徑因 access overhead 長期穩定高於 cap 時永久 Warning；但超過 NTT Critical 門檻仍直接 Critical。
- 目前延遲高於 NTT cap、但未達 Warning 門檻時，狀態可為 Up，原因欄顯示「高於 NTT 參考上限」的風險提示。
- 原因欄以 `[NTT路徑參考]`、`[觀測Baseline]`、`[絕對門檻]` 標明是哪一軌觸發。
- 設備 Performance 頁同時顯示目前延遲、NTT cap／倍率／Warning／Critical，以及 baseline P95／倍率／Warning／Critical。
- 後台可調整來源區域、NTT Warning／Critical 倍數與最小增量；IP Transit packet loss 參考值為 0.1%。
