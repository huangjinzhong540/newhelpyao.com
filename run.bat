@echo off
chcp 65001 >nul
cd /d %~dp0
echo ==== 供给侧管理看板 启动中 ====
python -m pip install -q -r requirements.txt
if not exist data\sample.xlsx python gen_data.py
echo 启动后请用浏览器打开： http://127.0.0.1:5050
python app.py
pause
