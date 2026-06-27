# -*- coding: utf-8 -*-
"""服务器本地导入：把大文件先放到服务器上，直接入库，避免经浏览器/慢带宽上传。
（适合 1Mbit 带宽：先 scp/CloudShell 把文件传到服务器，再在服务器跑本脚本）

用法：
  python import_cli.py records   覆盖  /路径/1月.csv [/路径/2月.csv ...]
  python import_cli.py records   追加  /路径/3月.csv
  python import_cli.py inventory 覆盖  /路径/库存.xlsx
说明：多文件时，第一个按指定模式(覆盖/追加)，其余自动追加。
"""
import sys
import os
from app import ingest_excel, ingest_inventory, _log_import


def main():
    if len(sys.argv) < 4:
        print("用法: python import_cli.py [records|inventory] [覆盖|追加] 文件1 [文件2 ...]")
        return
    table = sys.argv[1]
    mode = "replace" if sys.argv[2] in ("覆盖", "replace") else "append"
    files = sys.argv[3:]
    fn = ingest_inventory if table == "inventory" else ingest_excel
    for i, p in enumerate(files):
        if not os.path.exists(p):
            print(f"[跳过] 文件不存在：{p}")
            continue
        m = mode if i == 0 else "append"
        added, total = fn(p, mode=m)
        try:
            _log_import(table, os.path.basename(p), os.path.getsize(p), added, total, m)
        except Exception:
            pass
        print(f"[{i + 1}/{len(files)}] {os.path.basename(p)} -> "
              f"{'覆盖' if m == 'replace' else '追加'}，本次 {added:,} 行，累计 {total:,} 行")
    print("导入完成。")


if __name__ == "__main__":
    main()
