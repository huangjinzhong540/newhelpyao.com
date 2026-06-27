#!/bin/bash
# macOS 一键启动（双击运行）。首次运行会自动安装依赖。
cd "$(dirname "$0")"
echo "==== 供给侧管理看板 启动中 ===="
python3 -m pip install -q -r requirements.txt 2>/dev/null
if [ ! -f data/sample.xlsx ]; then python3 gen_data.py; fi
echo "正在打开浏览器： http://127.0.0.1:5050"
echo "（关闭此窗口即停止服务）"
# 后台等待服务起来后自动打开浏览器，避免直接双击 HTML 导致无样式
( sleep 2; open "http://127.0.0.1:5050" ) &
python3 app.py
