@echo off
chcp 65001 >nul
cd /d %~dp0
echo ==== 供给侧管理看板 · 生产模式启动 ====
python -m pip install -q -r requirements.txt
rem 如需 AI 诊断，取消下一行注释并填入你的 Key
rem set DEEPSEEK_API_KEY=sk-你的Key
if "%PORT%"=="" set PORT=5050
echo 本机访问 http://127.0.0.1:%PORT% ；同事访问 http://本机IP:%PORT%
python serve.py
pause
