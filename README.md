# DC–Branch 網路效能監控工具（Linux 版 v1）

SmokePing 風格的 DC 到各 Branch SD-WAN 設備效能監控：每分鐘 ICMP ping 一輪，
長期趨勢圖（中位數＋min/max 分布帶＋掉包著色），Dashboard 一眼看出異常 Branch。

- 零外部依賴：Python 3 標準函式庫即可，不需 root、不需 pip 安裝
- ICMP 用 datagram socket（`ping_group_range` 放行即可），不可用時自動退回系統 ping
- SQLite 分層彙總：1 分鐘留 14 天、5 分鐘留 90 天、1 小時留 2 年（163 台約 0.8–1.2 GB）
- Target 來源：NetBox API 同步 / NetBox CSV 匯入 / 設定檔手動清單，來源互不覆蓋
- Dashboard 綁 8080，HTTP Basic Auth，圖表內嵌繪製、離線可用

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
| `measure.interval_seconds` | 量測頻率，預設 60 秒一輪 |
| `measure.pings_per_round` | 每輪每台發幾包，預設 5 |
| `measure.tcp_ports` | TCP connect 測試 port 清單，如 `[443, 22]`；空陣列停用 |
| `storage.retention` | 各層保留天數 |
| `netbox.enabled` | API 同步開關；`base_url`、`token` 本機填寫，勿外傳 |
| `threshold` | Dashboard 標黃/標紅門檻（延遲 ms、掉包 %） |
| `manual_targets` | 手動 target 清單（預設空，格式見 `_manual_targets_example`），同步不會覆蓋 |

## 檔案說明

| 檔案 | 用途 |
|---|---|
| `monitor.py` | 主程式：量測迴圈、彙總/清理排程、CLI |
| `engine.py` | 量測引擎：ICMP ping + TCP connect，平行處理 |
| `storage.py` | SQLite 儲存與分層彙總 |
| `sync.py` | NetBox API / CSV / 手動 target 匯入 |
| `dashboard.py` | 網頁總覽與趨勢圖（Basic Auth） |
| `config.example.json` | 設定範例 |

## 備份

資料都在 `monitor.db` 單檔（WAL 模式，另有 `-wal`/`-shm` 暫存檔）。
備份時複製 `monitor.db` 即可；建議定期複製到其他位置保留數份。

## 後續規劃（規格定版）

- M2：WeatherMap 世界地圖首頁（DC 扇出連線依延遲/掉包著色）
- M3：全量 163 台試跑 1–2 週，校準頻率與 Threshold
- M4：SNMP ACL 核准後開啟 WAN utilization（欄位已預留 `throughput_mode`）
