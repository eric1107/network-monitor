#!/bin/sh
# 啟動監控（背景常駐，登出不中斷）。重複執行會先擋下已在跑的程序。
cd "$(dirname "$0")" || exit 1
if [ -f monitor.pid ] && kill -0 "$(cat monitor.pid)" 2>/dev/null; then
    echo "已在執行中（PID $(cat monitor.pid)）"
    exit 0
fi
# 啟動時輪替舊 log，保留最近 7 份。
if [ -f monitor.log ]; then
    mv monitor.log "monitor.log.$(date +%Y%m%d%H%M%S)"
    ls -t monitor.log.* 2>/dev/null | tail -n +8 | xargs -r rm -f
fi
nohup python3 monitor.py >> monitor.log 2>&1 &
echo $! > monitor.pid
echo "已啟動（PID $!），Dashboard: http://$(hostname -I 2>/dev/null | awk '{print $1}'):8080/"
echo "log: tail -f monitor.log"
