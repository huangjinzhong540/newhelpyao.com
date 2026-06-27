# 供给侧管理看板 · 服务器部署说明（团队共享）

全员访问同一地址、共享同一份数据。要点：**单进程多线程**（适配 DuckDB 单写入限制），用 `serve.py`（waitress）启动。

---

## 一、准备
1. 选一台**长期开机**的机器作服务器（公司内网服务器 / 一台常开电脑 / 云主机均可），装好 **Python 3.10+**。
2. 把整个 `supply-dashboard` 文件夹拷到服务器（含 `data/` 里的示例与库存样例）。
3. 在文件夹内安装依赖：
   ```
   python3 -m pip install -r requirements.txt
   ```
4. （可选）配置 AI 诊断密钥：设环境变量 `DEEPSEEK_API_KEY=sk-xxxx`，或在 `config.py` 的 `AI_CONFIG` 填入。

## 二、启动
- 手动：`python3 serve.py`（默认端口 5050，可用 `PORT=8080 python3 serve.py` 改端口）。
- 或双击 `run-server.command`（Mac/Linux）/ `run-server.bat`（Windows）。
- 同事浏览器访问： `http://<服务器IP>:5050`（端口 5050 需在防火墙放行）。

## 三、设成"开机自启 / 常驻"（推荐，关掉窗口也不停）

### Linux（systemd）
新建 `/etc/systemd/system/dashboard.service`：
```
[Unit]
Description=Supply Dashboard
After=network.target
[Service]
WorkingDirectory=/opt/supply-dashboard
Environment=PORT=5050
Environment=DEEPSEEK_API_KEY=sk-你的Key
ExecStart=/usr/bin/python3 serve.py
Restart=always
User=www-data
[Install]
WantedBy=multi-user.target
```
然后：`sudo systemctl enable --now dashboard` ；查看日志 `journalctl -u dashboard -f`。

### Windows（任务计划/NSSM）
- 简单：把 `run-server.bat` 加到"任务计划程序 → 创建任务 → 触发器：登录/开机时 → 操作：启动 run-server.bat"。
- 更稳：用 NSSM 把 `python serve.py` 注册成 Windows 服务（开机自启、崩溃自拉起）。

### Mac（launchd）
用 launchd 写一个 plist 指向 `serve.py`，设 `KeepAlive=true`、`RunAtLoad=true`。

## 四、登录与权限
- 首次默认管理员：**admin / admin**（请登录后在「⚙ 管理员」里立即改密码、新增同事账号、分配数据范围与可见指标列）。
- 用户保存在 `data/users.json`（持久化）。**忘记/锁死**时删掉它再重启即可恢复默认 admin/admin。

## 五、数据
- 数据都在服务器的 `data/dashboard.duckdb`（供给侧）和库存表里，**全员共享同一份**。
- 管理员在网页「⬆ 上传数据 / 上传库存」导入，所有人立即看到更新。
- 备份：定期复制 `data/` 目录即可（含 `dashboard.duckdb`、`users.json`）。

## 六、容量与性能
- waitress 多线程单进程，几十人并发只读分析没问题（查询秒级，DuckDB 查询释放 GIL）。
- 大文件导入建议用 **CSV**（比 xlsx 快约 10 倍、省内存）；单个 Excel 上限约 104 万行，超出拆多文件用「追加」。

## 七、安全提示（内网工具）
- 密码目前以明文存于 `users.json`（内部工具够用）；如需更高安全，建议加 HTTPS（前置 nginx）并限制访问来源。
- 建议把服务器端口仅对公司内网开放，不要直接暴露公网。
