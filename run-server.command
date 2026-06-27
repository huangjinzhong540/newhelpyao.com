#!/bin/bash
# 生产模式启动（Mac/Linux）：waitress 多线程，供团队访问。关闭此窗口即停止。
cd "$(dirname "$0")"
echo "==== 供给侧管理看板 · 生产模式启动 ===="
python3 -m pip install -q -r requirements.txt
# 如需 AI 诊断，取消下一行注释并填入你的 Key（或在系统环境变量里设置 DEEPSEEK_API_KEY）
# export DEEPSEEK_API_KEY="sk-你的Key"
export PORT="${PORT:-5050}"
echo "本机访问 http://127.0.0.1:$PORT ；同事访问 http://<本机IP>:$PORT"
python3 serve.py
