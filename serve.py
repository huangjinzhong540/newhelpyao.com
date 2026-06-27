# -*- coding: utf-8 -*-
"""生产部署入口（供团队共享访问）。

用 waitress 多线程、单进程提供服务：
- 单进程 → 适配 DuckDB「同一时间只允许一个进程写」的限制（不能用 gunicorn -w 多进程）。
- 多线程 + DuckDB 查询时释放 GIL → 可支撑数十人并发只读分析。

启动：
    python serve.py
可用环境变量：
    PORT            监听端口（默认 5050）
    THREADS         线程数（默认 24）
    DEEPSEEK_API_KEY  AI 诊断用的 DeepSeek 密钥
"""
import os
from app import app, ensure_data, ensure_inventory

# 首次/换库时载入占位数据，保证服务起来就有内容（管理员可再覆盖导入真实数据）
ensure_data()
ensure_inventory()

if __name__ == "__main__":
    from waitress import serve
    port = int(os.environ.get("PORT", "5050"))
    threads = int(os.environ.get("THREADS", "24"))
    print(f"供给侧管理看板（生产模式）已启动：http://0.0.0.0:{port}  线程数={threads}")
    print("同事在浏览器访问： http://<本服务器IP>:%d" % port)
    # max_request_body_size 放大到 3GB，便于大文件导入
    serve(app, host="0.0.0.0", port=port, threads=threads,
          max_request_body_size=3 * 1024 * 1024 * 1024)
