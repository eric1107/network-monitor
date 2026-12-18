#!/bin/sh
cd "$(dirname "$0")" || exit 1
if [ -f monitor.pid ] && kill -0 "$(cat monitor.pid)" 2>/dev/null; then
    kill "$(cat monitor.pid)"
    echo "已停止（PID $(cat monitor.pid)）"
    rm -f monitor.pid
else
    echo "沒有在執行的程序"
fi
