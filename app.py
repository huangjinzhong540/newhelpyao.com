# -*- coding: utf-8 -*-
"""供给侧管理看板 —— 后端服务 (Flask + DuckDB)
职责：数据入库、聚合计算、行级/字段级权限、Excel 上传、向前端提供 API。
DuckDB 为嵌入式列式分析引擎：聚合下推、查询时释放 GIL（真并行），支撑百万行/数十并发。
"""
import os
import json
import threading
from datetime import datetime
import urllib.request
import urllib.error
import pandas as pd
import numpy as np
import duckdb
from flask import Flask, request, session, jsonify, send_from_directory, redirect, Response

from config import (COLUMN_MAP, NUMERIC_FIELDS, MARGIN_FIELDS, USERS as SEED_USERS,
                    PRICE_ALERT, RECENT_WEEKS, WAR_ZONES, CUSTOMER_TYPES, AI_CONFIG,
                    INV_COLUMN_MAP, INV_NUMERIC, INV_DATE, INV_TEXT, INV_CONFIG,
                    FIELD_KEYS, FIELD_LABELS)

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
# DuckDB 列式分析引擎（嵌入式单文件，无需独立服务）。
# 可用环境变量 DASHBOARD_DUCKDB 指定到本地可写目录。
DUCK_PATH = os.environ.get("DASHBOARD_DUCKDB", os.path.join(DATA_DIR, "dashboard.duckdb"))
SAMPLE_XLSX = os.path.join(DATA_DIR, "sample.xlsx")
# 默认数据源（仅首次/换库时用作占位，用户上传真实数据后即被覆盖）。
# 使用新结构(25列)的示例数据；旧版 测试数据.xlsx 结构已不兼容，不再作为默认。
DEFAULT_XLSX = next((p for p in [os.path.join(DATA_DIR, "示例数据.xlsx"), SAMPLE_XLSX]
                     if os.path.exists(p)), SAMPLE_XLSX)
os.makedirs(DATA_DIR, exist_ok=True)

# ---------------------------- 用户与权限（持久化到 data/users.json） ----------------------------
USERS_FILE = os.path.join(DATA_DIR, "users.json")


def _seed_user(u):
    """把 config 里的种子用户补全 fields/can_admin 等新字段。"""
    u = dict(u)
    if "fields" not in u:
        # 默认给全部指标列；无毛利权限的去掉 GM/GM%
        flds = list(FIELD_KEYS)
        if not u.get("can_view_margin", True):
            flds = [f for f in flds if f not in ("gross_profit", "margin_rate")]
        u["fields"] = flds
    u.setdefault("can_admin", bool(u.get("can_upload")))   # 种子里可上传者视为管理员
    u.setdefault("can_upload", False)
    u.setdefault("scope", {"dept": None, "buyer": None, "province": None})
    u.setdefault("role", "")
    u["can_view_margin"] = ("gross_profit" in u["fields"]) or ("margin_rate" in u["fields"])
    return u


def load_users():
    """从 users.json 读取；不存在则用 config 种子初始化并落盘。"""
    try:
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data:
                return {k: _seed_user(v) for k, v in data.items()}
    except Exception as e:
        print("[users] 读取失败，使用种子：", e)
    seeded = {k: _seed_user(v) for k, v in SEED_USERS.items()}
    save_users(seeded)
    return seeded


def save_users(users):
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(users, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("[users] 保存失败：", e)


USERS = load_users()


def _mlabel(m):
    """月份标签：'2026-01'->'1月'；12->'12月'。"""
    s = str(m)
    if "-" in s:
        return s.split("-")[-1].lstrip("0").rjust(1, "0") + "月"
    try:
        return f"{int(float(s))}月"
    except (ValueError, TypeError):
        return s

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.secret_key = "supply-dashboard-demo-secret-2026"
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0  # 禁用静态缓存，避免旧前端被缓存
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024 * 1024  # 允许最大 3GB 上传（大数据导入）
try:
    app.json.sort_keys = False   # 保留 dict 顺序（战区/客户类型按 config 顺序输出）
except Exception:
    app.config["JSON_SORT_KEYS"] = False


@app.after_request
def _no_cache(resp):
    if request.path == "/" or request.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp


# 数据库结构版本：入库逻辑变化时 +1，启动会自动重建旧库
SCHEMA_VERSION = "5"
INV_SCHEMA_VERSION = "2"   # 库存表结构版本（独立于 records；v2 增加 分析主码 用于关联销售）
INV_DEFAULT_XLSX = os.path.join(DATA_DIR, "库存样例.xlsx")

# 单个全局 DuckDB 连接；每次查询用 .cursor() 取线程安全游标（DuckDB 查询时释放 GIL，可真并行）
_DUCK = None
_DLOCK = threading.Lock()


def duck():
    global _DUCK
    if _DUCK is None:
        with _DLOCK:
            if _DUCK is None:
                _DUCK = duckdb.connect(DUCK_PATH)
                # 小内存服务器(如4G)上限制 DuckDB 资源，避免 OOM；可用环境变量覆盖
                mem = os.environ.get("DUCKDB_MEM", "2GB")
                thr = os.environ.get("DUCKDB_THREADS", "2")
                for stmt in (f"SET memory_limit='{mem}'", f"SET threads={int(thr)}",
                             f"SET temp_directory='{os.path.join(DATA_DIR, 'duck_tmp')}'"):
                    try:
                        _DUCK.execute(stmt)
                    except Exception:
                        pass
    return _DUCK


def gmpct(gp, rev):
    """GM% = GM/Revenue；当 Revenue 与 GM 同时为负时，强制取负值。"""
    if not rev:
        return 0.0
    r = gp / rev
    return -abs(r) if (gp < 0 and rev < 0) else r


def qall(sql, params=()):
    cur = duck().cursor()
    cur.execute(sql, list(params))
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def qone(sql, params=()):
    cur = duck().cursor()
    cur.execute(sql, list(params))
    row = cur.fetchone()
    if not row:
        return None
    return dict(zip([d[0] for d in cur.description], row))


# ---------------------------- 数据入库 ----------------------------
# 上传进度（前端轮询 /api/upload-progress 实时显示）
UP_PROG = {"active": False, "stage": "", "rows": 0, "total": 0, "pct": 0,
           "done": False, "error": "", "added": 0, "total_rows": 0, "table": ""}


def _prog_reset(table):
    UP_PROG.update(active=True, stage="准备中", rows=0, total=0, pct=0,
                   done=False, error="", added=0, total_rows=0, table=table)


def _ensure_import_log():
    duck().execute("CREATE TABLE IF NOT EXISTS import_log (table_name VARCHAR, filename VARCHAR, "
                   "size BIGINT, rows_added BIGINT, total_rows BIGINT, mode VARCHAR, uploaded_at VARCHAR)")


def _log_import(table_name, filename, size, added, total, mode):
    _ensure_import_log()
    duck().execute("INSERT INTO import_log VALUES (?,?,?,?,?,?,?)",
                   [table_name, filename or "", int(size or 0), int(added or 0), int(total or 0),
                    mode, datetime.now().strftime("%Y-%m-%d %H:%M:%S")])


def _read_xlsx_progress(path):
    """openpyxl 流式读取 Excel -> DataFrame，并实时更新读取进度（占总进度 0~80%）。"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    total = (ws.max_row or 1) - 1
    UP_PROG.update(stage="读取Excel", total=max(total, 0), rows=0, pct=0)
    it = ws.iter_rows(values_only=True)
    header = list(next(it))
    data = []
    for i, r in enumerate(it, 1):
        data.append(r)
        if i % 5000 == 0:
            UP_PROG.update(rows=i, pct=int(i / total * 80) if total else 0)
    wb.close()
    UP_PROG.update(rows=max(total, len(data)), pct=80, stage="写入数据库")
    return pd.DataFrame(data, columns=header)


def _read_csv(path):
    """CSV 快速读取（C 解析器，远快于 xlsx、低内存），自动兼容 UTF-8/GBK 编码。"""
    last = None
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            return pd.read_csv(path, encoding=enc, dtype=str)
        except UnicodeDecodeError as e:
            last = e
            continue
    raise last or ValueError("CSV 解析失败")


def _read_table_progress(path):
    """根据扩展名选择解析器：.csv 走快速 C 解析；.xlsx 走带进度的流式解析。"""
    if path.lower().endswith(".csv"):
        UP_PROG.update(stage="读取CSV", total=0, rows=0, pct=15)
        df = _read_csv(path)
        UP_PROG.update(stage="写入数据库", pct=80, rows=len(df), total=len(df))
        return df
    return _read_xlsx_progress(path)


def _norm_dim(v):
    """维度列空值统一为“无”，其余转干净字符串。"""
    if pd.isna(v):
        return "无"
    s = str(v).strip()
    return s if s else "无"


def ingest_excel(path, mode="replace"):
    """读取 Excel -> 标准化列名 -> 写入 DuckDB 的 records 表。
    mode='replace' 覆盖（初始化用）；mode='append' 追加（上传累积用）。"""
    df = _read_table_progress(path)
    missing = [c for c in COLUMN_MAP if c not in df.columns]
    if missing:
        raise ValueError(f"上传文件缺少必要列：{missing}")
    df = df[list(COLUMN_MAP.keys())].rename(columns=COLUMN_MAP)
    for f in NUMERIC_FIELDS:
        df[f] = pd.to_numeric(df[f], errors="coerce").fillna(0)
    # JBP模式 原始为浮点(1.0/3.0/NaN)，规整为干净字符串便于筛选展示
    df["jbp"] = df["jbp"].apply(lambda v: "" if pd.isna(v) else str(int(float(v)))
                                if str(v).replace(".", "").isdigit() else str(v))
    # 按业务模式补空值（数值已 fillna(0)）：
    #   供给部门/采购员 用部门级填充；其余文本列用“X-无”填充。未知业务模式回退“无”。
    bm = df["biz_mode"].astype(str).str.strip()
    dbfill = np.select([bm == "MP", bm == "自营JBP", bm == "自营备货"],
                       ["MP", "JBP1.0", "自营备货1.0"], default="无")
    otfill = np.select([bm == "MP", bm == "自营JBP", bm == "自营备货"],
                       ["MP-无", "JBP1.0-无", "自营备货-无"], default="无")
    DB_COLS = {"dept", "buyer"}
    for c in [x for x in df.columns if x not in NUMERIC_FIELDS]:
        s = df[c].astype(str).str.strip()
        empty = df[c].isna() | (s == "") | (s.str.lower() == "nan")
        df[c] = np.where(empty, (dbfill if c in DB_COLS else otfill), s)
    con = duck()
    con.register("df_in", df)
    if mode == "replace":
        con.execute("CREATE OR REPLACE TABLE records AS SELECT * FROM df_in")
    else:  # append
        con.execute("CREATE TABLE IF NOT EXISTS records AS SELECT * FROM df_in WHERE 1=0")
        con.execute("INSERT INTO records SELECT * FROM df_in")
    con.unregister("df_in")
    con.execute("CREATE TABLE IF NOT EXISTS meta (k VARCHAR, v VARCHAR)")
    con.execute("DELETE FROM meta WHERE k='schema'")
    con.execute("INSERT INTO meta VALUES ('schema', ?)", [SCHEMA_VERSION])
    total = con.execute("SELECT count(*) FROM records").fetchone()[0]
    return len(df), total


def _db_ready():
    """DB 存在且 records 表有数据、结构版本匹配才算就绪。"""
    try:
        con = duck()
        t = con.execute("SELECT count(*) FROM information_schema.tables "
                        "WHERE table_name='records'").fetchone()[0]
        if not t:
            return False
        cnt = con.execute("SELECT count(*) FROM records").fetchone()[0]
        ver = ""
        try:
            row = con.execute("SELECT v FROM meta WHERE k='schema'").fetchone()
            ver = row[0] if row else ""
        except Exception:
            ver = ""
        return cnt > 0 and ver == SCHEMA_VERSION
    except Exception:
        return False


def ensure_data():
    if not _db_ready():
        if not os.path.exists(DEFAULT_XLSX):
            raise RuntimeError("缺少数据文件，请先运行 python gen_data.py 或放入 data/测试数据.xlsx")
        n, _ = ingest_excel(DEFAULT_XLSX, mode="replace")
        print(f"[init] 已载入数据 {n} 行 (来源: {os.path.basename(DEFAULT_XLSX)})")


# ---------------------------- 库存数据入库（独立表 inventory） ----------------------------
def ingest_inventory(path, mode="replace"):
    """读取库存 Excel/CSV -> 写入独立表 inventory（与 records 完全隔离）。"""
    df = _read_table_progress(path)
    df = df.loc[:, ~df.columns.duplicated()]          # “库存金额”重复列，保留首个
    missing = [c for c in INV_COLUMN_MAP if c not in df.columns]
    if missing:
        raise ValueError(f"库存文件缺少必要列：{missing}")
    df = df[list(INV_COLUMN_MAP.keys())].rename(columns=INV_COLUMN_MAP)
    for f in INV_NUMERIC:
        df[f] = pd.to_numeric(df[f], errors="coerce").fillna(0)
    for f in INV_DATE:
        df[f] = pd.to_datetime(df[f], errors="coerce").dt.strftime("%Y-%m-%d").fillna("")
    for c in INV_TEXT:
        df[c] = df[c].apply(_norm_dim)
    con = duck()
    con.register("inv_in", df)
    if mode == "replace":
        con.execute("CREATE OR REPLACE TABLE inventory AS SELECT * FROM inv_in")
    else:
        con.execute("CREATE TABLE IF NOT EXISTS inventory AS SELECT * FROM inv_in WHERE 1=0")
        con.execute("INSERT INTO inventory SELECT * FROM inv_in")
    con.unregister("inv_in")
    con.execute("CREATE TABLE IF NOT EXISTS meta (k VARCHAR, v VARCHAR)")
    con.execute("DELETE FROM meta WHERE k='inv_schema'")
    con.execute("INSERT INTO meta VALUES ('inv_schema', ?)", [INV_SCHEMA_VERSION])
    total = con.execute("SELECT count(*) FROM inventory").fetchone()[0]
    return len(df), total


def _inv_ready():
    try:
        con = duck()
        t = con.execute("SELECT count(*) FROM information_schema.tables "
                        "WHERE table_name='inventory'").fetchone()[0]
        if not t:
            return False
        cnt = con.execute("SELECT count(*) FROM inventory").fetchone()[0]
        row = con.execute("SELECT v FROM meta WHERE k='inv_schema'").fetchone()
        return cnt > 0 and bool(row) and row[0] == INV_SCHEMA_VERSION
    except Exception:
        return False


def ensure_inventory():
    if not _inv_ready() and os.path.exists(INV_DEFAULT_XLSX):
        n, _ = ingest_inventory(INV_DEFAULT_XLSX, mode="replace")
        print(f"[init] 已载入库存数据 {n} 行 (来源: {os.path.basename(INV_DEFAULT_XLSX)})")


# ---------------------------- 权限 ----------------------------
def current_user():
    u = session.get("user")
    return USERS.get(u) if u else None


def need_login():
    return jsonify({"error": "未登录"}), 401


# ---------------------------- SQL 聚合层（计算下推 DuckDB） ----------------------------
def _in(col, vals, params):
    params.extend([str(v) for v in vals])
    return f"{col} IN ({','.join(['?'] * len(vals))})"


def wand(where, cond):
    """把额外条件并入已有 WHERE（处理有无 WHERE 的情况）。"""
    return where + (" AND " if where else " WHERE ") + cond


def scope_clauses(user):
    """行级权限 -> SQL 条件。返回 (clauses[list], params[list])。"""
    clauses, params = [], []
    sc = user["scope"]
    for k in ("dept", "buyer", "province"):
        if sc.get(k):
            clauses.append(_in(k, sc[k], params))
    return clauses, params


FILTER_KEYS = ["dept", "province", "buyer", "biz_mode", "jbp", "buyer_type",
               "product", "manufacturer", "supplier_name", "cat1", "cat2", "cat3",
               "quarter", "month"]


def build_where(user):
    """行级权限 + 顶部/右侧筛选（多选 + 日期范围）-> (where_sql, params)。"""
    clauses, params = scope_clauses(user)
    for key in FILTER_KEYS:
        vals = request.args.getlist(key)
        if vals:
            clauses.append(_in(key, vals, params))
    mf, mt = request.args.get("month_from"), request.args.get("month_to")
    if mf:
        clauses.append("month >= ?"); params.append(mf[:7])
    if mt:
        clauses.append("month <= ?"); params.append(mt[:7])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def build_where_except(user, exclude):
    """行级权限 + 顶部/右侧筛选，但忽略 exclude 中的筛选键（如部门/采购员/业务模式）。"""
    clauses, params = scope_clauses(user)
    for key in FILTER_KEYS:
        if key in exclude:
            continue
        vals = request.args.getlist(key)
        if vals:
            clauses.append(_in(key, vals, params))
    mf, mt = request.args.get("month_from"), request.args.get("month_to")
    if mf:
        clauses.append("month >= ?"); params.append(mf[:7])
    if mt:
        clauses.append("month <= ?"); params.append(mt[:7])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def build_where_dict(user, filters):
    """与 build_where 同逻辑，但筛选来自传入 dict（供 POST 接口/AI 使用）。"""
    clauses, params = scope_clauses(user)
    filters = filters or {}
    for key in FILTER_KEYS:
        vals = filters.get(key)
        if vals:
            if not isinstance(vals, list):
                vals = [vals]
            clauses.append(_in(key, vals, params))
    mf, mt = filters.get("month_from"), filters.get("month_to")
    if mf:
        clauses.append("month >= ?"); params.append(str(mf)[:7])
    if mt:
        clauses.append("month <= ?"); params.append(str(mt)[:7])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


AGG = ("SUM(gmv) gmv, SUM(revenue) revenue, SUM(gross_profit) gross_profit, "
       "SUM(customers) customers, SUM(sales_qty) sales_qty")


# ---------------------------- 路由：页面 ----------------------------
@app.route("/")
def index():
    if not current_user():
        return redirect("/static/login.html")
    return send_from_directory("static", "index.html")


# ---------------------------- 路由：鉴权 ----------------------------
@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json(force=True)
    u, p = data.get("username", ""), data.get("password", "")
    user = USERS.get(u)
    if not user or user["password"] != p:
        return jsonify({"error": "用户名或密码错误"}), 401
    session["user"] = u
    return jsonify({"ok": True})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.pop("user", None)
    return jsonify({"ok": True})


@app.route("/api/me")
def me():
    user = current_user()
    if not user:
        return need_login()
    return jsonify({
        "username": session.get("user"),
        "name": user["name"], "role": user["role"],
        "can_view_margin": user["can_view_margin"],
        "can_upload": user["can_upload"],
        "can_admin": bool(user.get("can_admin")),
        "fields": user.get("fields", list(FIELD_KEYS)),
        "ai_enabled": bool(AI_CONFIG.get("api_key")),
        "scope": user["scope"],
        "demo_accounts": [
            {"username": k, "name": v["name"], "role": v["role"]}
            for k, v in USERS.items()
        ],
    })


def _scope_str(v):
    """scope 列表 -> 逗号字符串（None/空=全部）。"""
    return "" if not v else "，".join(v)


def _scope_list(s):
    """逗号/中文逗号字符串 -> 列表；空=None(全部)。"""
    if not s:
        return None
    parts = [x.strip() for x in str(s).replace("，", ",").split(",") if x.strip()]
    return parts or None


@app.route("/api/admin/users")
def admin_users():
    user = current_user()
    if not user:
        return need_login()
    if not user.get("can_admin"):
        return jsonify({"error": "无管理员权限"}), 403
    rows = []
    for uname, u in USERS.items():
        sc = u.get("scope") or {}
        rows.append({
            "username": uname, "name": u.get("name", ""), "password": u.get("password", ""),
            "role": u.get("role", ""), "can_upload": bool(u.get("can_upload")),
            "can_admin": bool(u.get("can_admin")),
            "dept": _scope_str(sc.get("dept")), "buyer": _scope_str(sc.get("buyer")),
            "province": _scope_str(sc.get("province")),
            "fields": u.get("fields", list(FIELD_KEYS)),
        })
    return jsonify({"users": rows, "field_keys": FIELD_KEYS, "field_labels": FIELD_LABELS})


@app.route("/api/admin/users", methods=["POST"])
def admin_users_save():
    user = current_user()
    if not user:
        return need_login()
    if not user.get("can_admin"):
        return jsonify({"error": "无管理员权限"}), 403
    body = request.get_json(silent=True) or {}
    rows = body.get("users") or []
    newu = {}
    for r in rows:
        uname = (r.get("username") or "").strip()
        pwd = (r.get("password") or "").strip()
        if not uname or not pwd:
            return jsonify({"error": f"用户「{uname or '(空)'}」缺少用户名或密码"}), 400
        if uname in newu:
            return jsonify({"error": f"用户名重复：{uname}"}), 400
        flds = [f for f in (r.get("fields") or []) if f in FIELD_KEYS]
        newu[uname] = _seed_user({
            "username": uname, "password": pwd, "name": (r.get("name") or uname).strip(),
            "role": (r.get("role") or "").strip(),
            "can_upload": bool(r.get("can_upload")), "can_admin": bool(r.get("can_admin")),
            "fields": flds,
            "scope": {"dept": _scope_list(r.get("dept")), "buyer": _scope_list(r.get("buyer")),
                      "province": _scope_list(r.get("province"))},
        })
    if not any(u.get("can_admin") for u in newu.values()):
        return jsonify({"error": "至少要保留一个『可管理(管理员)』账号，否则将无法再进入管理"}), 400
    global USERS
    USERS = newu
    save_users(USERS)
    return jsonify({"ok": True, "count": len(USERS)})


# ---------------------------- 路由：数据 API ----------------------------
# 顶部筛选链（递进顺序）：每个维度的可选项受其“前序”维度已选值约束
FILTER_CHAIN = [
    ("dept", "dept"), ("buyer", "buyer"), ("biz_mode", "biz_mode"),
    ("jbp", "jbp"), ("product", "product"), ("manufacturer", "manufacturer"),
]


@app.route("/api/filter-options", methods=["POST"])
def filter_options():
    """逐级联动：返回每个筛选维度在“前序已选值”约束下的可选项。"""
    user = current_user()
    if not user:
        return need_login()
    sel = (request.get_json(silent=True) or {}).get("sel", {}) or {}
    clauses, params = scope_clauses(user)
    out = {}
    for key, col in FILTER_CHAIN:
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = qall(f"SELECT DISTINCT {col} AS v FROM records{where}", params)
        out[key] = sorted([r["v"] for r in rows if r["v"] is not None and str(r["v"]) != ""])
        vals = sel.get(key) or []
        if vals:
            clauses = clauses + [_in(col, vals, params)]   # params 同步增长
    return jsonify(out)


@app.route("/api/side-options")
def side_options():
    """右侧筛选栏选项：战区、省份、客户类型、客户细分类型、日期范围。"""
    user = current_user()
    if not user:
        return need_login()
    clauses, params = scope_clauses(user)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    provs = set(r["v"] for r in qall(f"SELECT DISTINCT province v FROM records{where}", params) if r["v"])
    months = sorted(r["v"] for r in qall(f"SELECT DISTINCT month v FROM records{where}", params) if r["v"])
    # 仅返回当前权限范围内存在的省份/客户细分
    war = {z: [p for p in ps if p in provs] for z, ps in WAR_ZONES.items()}
    war = {z: ps for z, ps in war.items() if ps}
    bt = set(r["v"] for r in qall(f"SELECT DISTINCT buyer_type v FROM records{where}", params) if r["v"])
    for members in CUSTOMER_TYPES.values():   # 含映射里声明但数据暂无的细分类型(如“批零一体”)
        bt |= set(members)
    return jsonify({
        "provinces": sorted(provs),
        "buyer_types": sorted(bt),
        "war_zones": war,
        "customer_types": CUSTOMER_TYPES,
        "month_min": (months[0] + "-01") if months else "",
        "month_max": (months[-1] + "-28") if months else "",
    })


def _week_num(w):
    """'2026-W7' -> 7，用于周排序与近N周筛选。"""
    s = str(w)
    if "W" in s:
        try:
            return int(s.split("W")[-1])
        except ValueError:
            return -1
    return -1


def _alert_level(diff):
    """根据价格差异绝对值返回预警级别。"""
    a = abs(diff)
    if a > PRICE_ALERT["red"]:
        return "red"
    if a > PRICE_ALERT["orange"]:
        return "orange"
    if a > PRICE_ALERT["yellow"]:
        return "yellow"
    return "green"


def _recent_weeks(where, params, n=RECENT_WEEKS):
    """取筛选范围内最近 n 个有销量的周（按周序号）。"""
    rows = qall(f"SELECT DISTINCT week w FROM records{where}", params)
    weeks = sorted((r["w"] for r in rows if r["w"]), key=_week_num)
    return weeks[-n:]


def _price_monitor(where, params, cm):
    """价格监控：SQL 按 产品×厂商×部门×采购员 聚合，计算近一周价/价格差异/预警。
    返回 (rows_top, level_counts, recent_weeks)。每色取偏离最大100条，按价格差异升序。"""
    counts0 = {"red": 0, "orange": 0, "yellow": 0, "green": 0}
    recent_weeks = _recent_weeks(where, params)
    # 一次 GROUP BY 同时算累计 + 近一周（条件聚合），省一次百万行扫描
    rcond = ""
    rparams = []
    if recent_weeks:
        ph = ",".join(["?"] * len(recent_weeks))
        rcond = (f", SUM(CASE WHEN week IN ({ph}) THEN gmv ELSE 0 END) rgmv"
                 f", SUM(CASE WHEN week IN ({ph}) THEN sales_qty ELSE 0 END) rqty")
        rparams = recent_weeks + recent_weeks
    g = qall(f"SELECT product, manufacturer, dept, buyer, SUM(sales_qty) qty, SUM(gmv) gmv, "
             f"SUM(revenue) rev, SUM(gross_profit) gp{rcond} FROM records{where} "
             f"GROUP BY product, manufacturer, dept, buyer", rparams + params)
    if not g:
        return [], counts0, []
    rows = []
    for r in g:
        qty = int(r["qty"] or 0); gmv = float(r["gmv"] or 0)
        rev = float(r["rev"] or 0); gp = float(r["gp"] or 0)
        asp = (gmv / qty) if qty else 0.0
        rqty = r.get("rqty") or 0
        recent = (r["rgmv"] / rqty) if rqty else None   # 近一周无销售=None(显示"无")
        diff = (recent / asp - 1) if (asp and recent) else 0.0
        item = {"product": r["product"], "manufacturer": r["manufacturer"],
                "dept": r["dept"], "buyer": r["buyer"], "qty": qty,
                "gmv": gmv, "asp": asp, "recent": recent,
                "diff": diff, "level": _alert_level(diff) if recent else "green"}
        if cm:
            item["gm"] = gp
            item["gm_rate"] = gmpct(gp, rev)
        rows.append(item)
    level_counts = {"red": 0, "orange": 0, "yellow": 0, "green": 0}
    by_level = {"red": [], "orange": [], "yellow": [], "green": []}
    for r in rows:
        level_counts[r["level"]] += 1
        by_level[r["level"]].append(r)
    top = []
    for lv, lst in by_level.items():
        lst.sort(key=lambda x: (abs(x["diff"]), x["gmv"]), reverse=True)
        top.extend(lst[:100])
    top.sort(key=lambda x: x["diff"])
    return top, level_counts, [str(w) for w in recent_weeks]


@app.route("/api/overview")
def overview():
    user = current_user()
    if not user:
        return need_login()
    cm = user["can_view_margin"]
    where, params = build_where(user)
    # 权限范围内的全部部门 = 固定的卡片集合（不随顶部/侧栏筛选增减，只更新数据）
    sclauses, sparams = scope_clauses(user)
    swhere = (" WHERE " + " AND ".join(sclauses)) if sclauses else ""
    all_depts = [r["v"] for r in qall(f"SELECT DISTINCT dept v FROM records{swhere}", sparams) if r["v"]]
    if not all_depts:
        return jsonify({"summary": [], "trend": {"labels": [], "gmv": [], "gm_rate": []},
                        "province_top10": [], "gold_top15": [], "price_monitor": [],
                        "level_counts": {"red": 0, "orange": 0, "yellow": 0, "green": 0},
                        "can_margin": cm, "recent_weeks": []})
    # 部门聚合（按当前筛选）；含动销SKU
    drows = qall(f"SELECT dept, SUM(gmv) gmv, SUM(revenue) revenue, SUM(gross_profit) gross_profit, "
                 f"SUM(sales_qty) qty, COUNT(DISTINCT product) sku FROM records{where} GROUP BY dept", params)
    dmap = {r["dept"]: r for r in drows}
    total = {k: sum(float(r[k] or 0) for r in drows) for k in ("gmv", "revenue", "gross_profit", "qty")}
    tot_sku = int((qone(f"SELECT COUNT(DISTINCT product) sku FROM records{where}", params) or {}).get("sku") or 0)

    # 1) 部门汇总：每个部门一张卡片，卡内按业务类别(自营备货/JBP3.0/JBP1.0/MP[/其它]/TOTAL)分行
    cat_sql = ("CASE WHEN biz_mode='MP' THEN 'MP' WHEN biz_mode='自营备货' THEN '自营备货' "
               "WHEN biz_mode='自营JBP' AND jbp='1' THEN 'JBP1.0' "
               "WHEN biz_mode='自营JBP' AND jbp='3' THEN 'JBP3.0' ELSE '其它' END")
    dc = qall(f"SELECT dept, {cat_sql} cat, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
              f"SUM(sales_qty) qty, COUNT(DISTINCT product) sku FROM records{where} GROUP BY dept, {cat_sql}", params)
    oc = qall(f"SELECT {cat_sql} cat, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
              f"SUM(sales_qty) qty, COUNT(DISTINCT product) sku FROM records{where} GROUP BY {cat_sql}", params)
    dcat = {}
    for r in dc:
        dcat.setdefault(r["dept"], {})[r["cat"]] = r
    ocat = {r["cat"]: r for r in oc}
    CAT_DISP = ["自营备货", "JBP3.0", "JBP1.0", "MP"]

    def metric_row(cat, r):
        gmv = float(r.get("gmv") or 0); rev = float(r.get("rev") or r.get("revenue") or 0)
        gp = float(r.get("gp") or r.get("gross_profit") or 0); qty = int(r.get("qty") or 0); sku = int(r.get("sku") or 0)
        row = {"cat": cat, "qty": qty, "gmv": gmv, "revenue": rev, "sku": sku, "asp": (gmv / qty) if qty else 0.0}
        if cm:
            row["gm"] = gp; row["gm_rate"] = gmpct(gp, rev)
        return row

    def block(name, catmap, totalrow):
        cats = CAT_DISP + (["其它"] if catmap.get("其它") else [])
        rows = [metric_row(c, catmap.get(c) or {}) for c in cats]
        rows.append(metric_row("TOTAL", totalrow))
        return {"name": name, "rows": rows}

    ordered = sorted(all_depts, key=lambda nm: float((dmap.get(nm) or {}).get("gmv") or 0), reverse=True)
    overall_total = {"gmv": total["gmv"], "rev": total["revenue"], "gp": total["gross_profit"],
                     "qty": total["qty"], "sku": tot_sku}
    summary = [block("部门汇总", ocat, overall_total)] + [block(nm, dcat.get(nm, {}), dmap.get(nm) or {}) for nm in ordered]

    # 2) 月度趋势：GMV/GM%/销量/ASP
    tg = qall(f"SELECT month, SUM(gmv) gmv, SUM(revenue) revenue, SUM(gross_profit) gross_profit, "
              f"SUM(sales_qty) qty FROM records{where} GROUP BY month ORDER BY month", params)
    trend = {"labels": [_mlabel(r["month"]) for r in tg],
             "gmv": [float(r["gmv"] or 0) for r in tg],
             "qty": [int(r["qty"] or 0) for r in tg],
             "asp": [float((r["gmv"] or 0) / r["qty"]) if r["qty"] else 0.0 for r in tg]}
    if cm:
        trend["gm_rate"] = [gmpct(float(r["gross_profit"] or 0), float(r["revenue"] or 0)) for r in tg]

    # 3) 收货省份 GMV 占比 TOP10
    pv = qall(f"SELECT province, SUM(gmv) gmv FROM records{where} GROUP BY province ORDER BY gmv DESC LIMIT 10", params)
    tot_gmv = float(total["gmv"]) or 1.0
    province_top10 = [{"name": r["province"], "gmv": float(r["gmv"] or 0),
                       "share": float((r["gmv"] or 0) / tot_gmv)} for r in pv]

    # 3b) GM TOP15 产品（仅有毛利权限）
    gold_top15 = []
    if cm:
        gg = qall(f"SELECT product, dept, buyer, SUM(gross_profit) gm, SUM(gmv) gmv, "
                  f"SUM(revenue) rev, SUM(sales_qty) qty FROM records{where} "
                  f"GROUP BY product, dept, buyer ORDER BY gm DESC LIMIT 15", params)
        gold_top15 = [{"product": r["product"], "dept": r["dept"], "buyer": r["buyer"],
                       "gm": float(r["gm"] or 0), "gmv": float(r["gmv"] or 0), "qty": int(r["qty"] or 0),
                       "gm_rate": gmpct(float(r["gm"] or 0), float(r["rev"] or 0)),
                       "asp": float((r["gmv"] or 0) / r["qty"]) if r["qty"] else 0.0} for r in gg]

    # 4) 价格监控（共用计算）
    top, level_counts, recent_weeks = _price_monitor(where, params, cm)
    return jsonify({"summary": summary, "trend": trend, "province_top10": province_top10,
                    "gold_top15": gold_top15, "price_monitor": top, "level_counts": level_counts,
                    "can_margin": cm, "recent_weeks": recent_weeks})


ANALYSIS_DIMS = {
    "product": "product",            # 产品名称分析
    "manufacturer": "manufacturer",  # 生产厂商分析
    "supplier": "supplier_name",     # 供应商分析
    "province": "province",          # 收货省份分析
}


@app.route("/api/analysis")
def analysis():
    """维度分析（产品/厂商/供应商/省份通用）。"""
    user = current_user()
    if not user:
        return need_login()
    dim = request.args.get("dim", "product")
    col = ANALYSIS_DIMS.get(dim)
    if not col:
        return jsonify({"error": "未知维度"}), 400
    cm = user["can_view_margin"]
    where, params = build_where(user)
    g = qall(f"SELECT {col} AS name, {AGG} FROM records{where} GROUP BY {col} ORDER BY gmv DESC", params)
    rows = []
    for r in g:
        gmv = float(r["gmv"] or 0); qty = int(r["sales_qty"] or 0)
        rev = float(r["revenue"] or 0); gp = float(r["gross_profit"] or 0)
        item = {"name": r["name"], "gmv": gmv, "revenue": rev,
                "customers": int(r["customers"] or 0), "sales_qty": qty,
                "unit_price": (gmv / qty) if qty else 0.0}
        if cm:
            item["gross_profit"] = gp
            item["margin_rate"] = gmpct(gp, rev)
        rows.append(item)
    out = {"dim": dim, "count": len(rows), "top": rows[:12], "ranking": rows[:50]}

    # 产品 / 厂商分析：明细按 产品×厂商×部门×采购员 展开（GMV占比=该行GMV/该部门总GMV）
    if dim in ("product", "manufacturer"):
        dts = {r["dept"]: float(r["gmv"] or 0)
               for r in qall(f"SELECT dept, SUM(gmv) gmv FROM records{where} GROUP BY dept", params)}
        draw = qall(f"SELECT product, manufacturer, dept, buyer, SUM(gmv) gmv, SUM(revenue) rev, "
                    f"SUM(gross_profit) gp, SUM(sales_qty) qty, SUM(customers) cust FROM records{where} "
                    f"GROUP BY product, manufacturer, dept, buyer", params)
        detail, prod_dept = [], {}
        for r in draw:
            gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
            dt = dts.get(r["dept"], 0.0)
            it = {"product": r["product"], "manufacturer": r["manufacturer"], "dept": r["dept"],
                  "buyer": r["buyer"], "sales_qty": qty, "gmv": gmv, "revenue": rev,
                  "gmv_share": (gmv / dt) if dt else 0.0,
                  "customers": int(r["cust"] or 0), "asp": (gmv / qty) if qty else 0.0}
            if cm:
                it["gross_profit"] = gp
                it["margin_rate"] = gmpct(gp, rev)
            detail.append(it)
            d = prod_dept.setdefault(r["product"], {}); d[r["dept"]] = d.get(r["dept"], 0.0) + gmv
        detail.sort(key=lambda x: x["gmv"], reverse=True)
        out["detail"] = detail[:500]
        if dim == "product":
            plist = []
            for r in rows:   # rows 已按 GMV 降序
                pd = prod_dept.get(r["name"]) or {}
                dom = max(pd, key=pd.get) if pd else None
                dt = dts.get(dom, 0.0)
                plist.append({"name": r["name"], "gmv": r["gmv"], "share": (r["gmv"] / dt) if dt else 0.0})
            out["prod_top"] = plist[:12]
            out["prod_bottom"] = sorted(plist, key=lambda x: x["gmv"])[:12]
        if dim == "manufacturer":
            # 左表：生产厂商 × 供给部门（ASP=该部门该厂商全部产品的累计GMV/累计销量）
            md = qall(f"SELECT manufacturer, dept, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                      f"SUM(sales_qty) qty FROM records{where} GROUP BY manufacturer, dept ORDER BY gmv DESC", params)
            mfr_dept = []
            for r in md:
                gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
                row = {"manufacturer": r["manufacturer"], "dept": r["dept"], "sales_qty": qty,
                       "gmv": gmv, "asp": (gmv / qty) if qty else 0.0}
                if cm:
                    row["gross_profit"] = gp
                    row["margin_rate"] = gmpct(gp, rev)
                mfr_dept.append(row)
            out["mfr_dept"] = mfr_dept

    # 供应商分析：左表(供应商) + 明细(产品×厂商×供应商×部门×采购员)
    if dim == "supplier":
        sl = qall(f"SELECT supplier_name, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                  f"SUM(sales_qty) qty FROM records{where} GROUP BY supplier_name ORDER BY gmv DESC", params)
        sup_left = []
        for r in sl:
            gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
            row = {"supplier": r["supplier_name"], "sales_qty": qty, "gmv": gmv, "asp": (gmv / qty) if qty else 0.0}
            if cm:
                row["gross_profit"] = gp
                row["margin_rate"] = gmpct(gp, rev)
            sup_left.append(row)
        out["sup_left"] = sup_left
        sd = qall(f"SELECT product, manufacturer, supplier_name, dept, buyer, SUM(gmv) gmv, SUM(revenue) rev, "
                  f"SUM(gross_profit) gp, SUM(sales_qty) qty FROM records{where} "
                  f"GROUP BY product, manufacturer, supplier_name, dept, buyer", params)
        sdetail = []
        for r in sd:
            gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
            it = {"product": r["product"], "manufacturer": r["manufacturer"], "supplier": r["supplier_name"],
                  "dept": r["dept"], "buyer": r["buyer"], "sales_qty": qty, "gmv": gmv, "revenue": rev,
                  "asp": (gmv / qty) if qty else 0.0}
            if cm:
                it["gross_profit"] = gp
                it["margin_rate"] = gmpct(gp, rev)
            sdetail.append(it)
        sdetail.sort(key=lambda x: x["gmv"], reverse=True)
        out["detail"] = sdetail[:600]
    return jsonify(out)


@app.route("/api/drill")
def drill():
    """厂商/供应商联动右表：取单个实体的全部产品明细（不封顶，保证与左表汇总一致）。"""
    user = current_user()
    if not user:
        return need_login()
    cm = user["can_view_margin"]
    col = request.args.get("col"); val = request.args.get("val", "")
    if col not in ("manufacturer", "supplier_name"):
        return jsonify({"error": "未知维度"}), 400
    where, params = build_where(user)
    w = wand(where, f"{col}=?"); p = params + [val]
    rows = []
    if col == "manufacturer":   # 产品 × 部门 × 采购员
        g = qall(f"SELECT product, dept, buyer, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                 f"SUM(sales_qty) qty FROM records{w} GROUP BY product, dept, buyer ORDER BY gmv DESC", p)
        for r in g:
            gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
            it = {"product": r["product"], "dept": r["dept"], "buyer": r["buyer"], "sales_qty": qty,
                  "gmv": gmv, "asp": (gmv / qty) if qty else 0.0}
            if cm:
                it["gross_profit"] = gp; it["margin_rate"] = gmpct(gp, rev)
            rows.append(it)
    else:   # 供应商：产品 × 厂商
        g = qall(f"SELECT product, manufacturer, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                 f"SUM(sales_qty) qty FROM records{w} GROUP BY product, manufacturer ORDER BY gmv DESC", p)
        for r in g:
            gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
            it = {"product": r["product"], "manufacturer": r["manufacturer"], "sales_qty": qty,
                  "gmv": gmv, "asp": (gmv / qty) if qty else 0.0}
            if cm:
                it["gross_profit"] = gp; it["margin_rate"] = gmpct(gp, rev)
            rows.append(it)
    return jsonify({"rows": rows})


# 价格监控分层（按产品 GMV 排名分桶）
PRICE_TIERS = [(0, 100, "TOP100"), (100, 300, "TOP100-300"), (300, 500, "TOP300-500"),
               (500, 800, "TOP500-800"), (800, 10000, "TOP800-10000")]


@app.route("/api/price")
def price():
    """价格监控看板：关键KPI、分层销售趋势、价格预警（与总览共用）。"""
    user = current_user()
    if not user:
        return need_login()
    cm = user["can_view_margin"]
    where, params = build_where(user)
    tot = qone(f"SELECT SUM(gmv) gmv, SUM(revenue) revenue, SUM(gross_profit) gp, "
               f"SUM(sales_qty) qty, COUNT(DISTINCT product) sku FROM records{where}", params)
    gmv = float(tot["gmv"] or 0); rev = float(tot["revenue"] or 0)
    gp = float(tot["gp"] or 0); qty = int(tot["qty"] or 0)
    kpi = {"sku_count": int(tot["sku"] or 0), "qty": qty, "gmv": gmv,
           "asp": (gmv / qty) if qty else 0.0}
    if cm:
        kpi["gm"] = gp
        kpi["gm_rate"] = gmpct(gp, rev)

    # KPI 按业务类别拆分（总计 + MP / 自营备货 / JBP1.0 / JBP3.0）
    cat_sql = ("CASE WHEN biz_mode='MP' THEN 'MP' "
               "WHEN biz_mode='自营备货' THEN '自营备货' "
               "WHEN biz_mode='自营JBP' AND jbp='1' THEN 'JBP1.0' "
               "WHEN biz_mode='自营JBP' AND jbp='3' THEN 'JBP3.0' ELSE '其它' END")
    crow = {r["cat"]: r for r in qall(
        f"SELECT {cat_sql} cat, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
        f"SUM(sales_qty) qty, COUNT(DISTINCT product) sku FROM records{where} GROUP BY {cat_sql}", params)}

    def catrow(name, r):
        g = float(r["gmv"] or 0); rv = float(r["rev"] or 0); p = float(r["gp"] or 0); q = int(r["qty"] or 0)
        row = {"name": name, "qty": q, "gmv": g, "revenue": rv, "sku": int(r["sku"] or 0),
               "asp": (g / q) if q else 0.0}
        if cm:
            row["gm"] = p; row["gm_rate"] = gmpct(p, rv)
        return row

    kpi_breakdown = [catrow("总计", {"gmv": gmv, "rev": rev, "gp": gp, "qty": qty, "sku": tot["sku"]})]
    for nm in ["MP", "自营备货", "JBP1.0", "JBP3.0", "其它"]:
        if crow.get(nm):
            kpi_breakdown.append(catrow(nm, crow[nm]))

    # 分层趋势：按产品 GMV 排名分桶（SQL 取产品级聚合，Python 按名次切片）
    prod = qall(f"SELECT product, SUM(gmv) gmv, SUM(revenue) revenue, SUM(gross_profit) gross_profit, "
                f"SUM(sales_qty) qty FROM records{where} GROUP BY product ORDER BY gmv DESC", params)
    labels, t_gmv, t_qty, t_asp, t_gmr = [], [], [], [], []
    for lo, hi, name in PRICE_TIERS:
        seg = prod[lo:hi]
        sg = sum(x["gmv"] or 0 for x in seg); sr = sum(x["revenue"] or 0 for x in seg)
        sgp = sum(x["gross_profit"] or 0 for x in seg); sq = sum(x["qty"] or 0 for x in seg)
        labels.append(name); t_gmv.append(float(sg)); t_qty.append(int(sq))
        t_asp.append((sg / sq) if sq else 0.0)
        t_gmr.append(gmpct(sgp, sr))
    tiers = {"labels": labels, "gmv": t_gmv, "qty": t_qty, "asp": t_asp}
    if cm:
        tiers["gm_rate"] = t_gmr

    top, level_counts, recent_weeks = _price_monitor(where, params, cm)

    # 价格趋势：近 10 周平均单价。整体口径=仅按所选产品（排除部门/采购员/业务模式/JBP），
    # 下方两图固定为 集采二部 / 二部地采（只有一个部门经营时另一个为0）。
    pwhere, pparams = build_where_except(user, {"dept", "buyer", "biz_mode", "jbp"})
    wk20 = _recent_weeks(pwhere, pparams, 20)   # 整体：近20周
    wk10 = wk20[-10:]                            # 部门：近10周

    def wseries(weeks, extra=None):
        """返回 (asp_list, qty_list)，按给定周顺序；无销售=0。"""
        if not weeks:
            return [], []
        ph = ",".join(["?"] * len(weeks))
        w2 = wand(pwhere, f"week IN ({ph})"); p2 = pparams + weeks
        if extra:
            w2 = wand(w2, extra[0]); p2 = p2 + extra[1]
        rows = qall(f"SELECT week, SUM(gmv) g, SUM(sales_qty) q FROM records{w2} GROUP BY week", p2)
        m = {r["week"]: (float(r["g"] or 0), int(r["q"] or 0)) for r in rows}
        asp = [(m[w][0] / m[w][1]) if (w in m and m[w][1]) else 0.0 for w in weeks]
        qty = [m[w][1] if w in m else 0 for w in weeks]
        return asp, qty

    def lastyr(a):    # 数据无2025年，按今年×0.9占位；上传含2025数据后改真实同期
        return [round(v * 0.9, 2) for v in a]

    def lastyrq(a):
        return [int(round(v * 0.9)) for v in a]

    def block(weeks, extra=None):
        asp, qty = wseries(weeks, extra)
        return {"labels": ["W" + str(_week_num(w)) for w in weeks],
                "price": {"this": asp, "last": lastyr(asp)},
                "qty": {"this": qty, "last": lastyrq(qty)}}
    price_trend = {"overall": block(wk20),
                   "jicai": block(wk10, ("dept=?", ["集采二部"])),
                   "dicai": block(wk10, ("dept=?", ["二部地采"]))}

    return jsonify({"kpi": kpi, "kpi_breakdown": kpi_breakdown, "tiers": tiers, "price_monitor": top,
                    "level_counts": level_counts, "recent_weeks": recent_weeks,
                    "price_trend": price_trend, "can_margin": cm})


ASP_BANDS = [(0, 5, "0-5元"), (5, 10, "5-10元"), (10, 15, "10-15元"),
             (15, 30, "15-30元"), (30, 50, "30-50元"), (50, float("inf"), "50元以上")]


def _asp_band(a):
    for lo, hi, name in ASP_BANDS:
        if lo <= a < hi:
            return name
    return ASP_BANDS[-1][2]


@app.route("/api/pnl")
def pnl():
    """PNL 财务分析：ASP区间 × 采购维度 的 GMV/GM/GM% 报表。"""
    user = current_user()
    if not user:
        return need_login()
    cm = user["can_view_margin"]
    where, params = build_where(user)
    order = [b[2] for b in ASP_BANDS]
    depts = sorted(r["v"] for r in qall(f"SELECT DISTINCT dept v FROM records{where}", params) if r["v"])
    dept_sel = request.args.get("dept_sel")
    buyer_sel = request.args.get("buyer_sel")
    # 采购员选项随供给部门级联
    bw, bp = (wand(where, "dept=?"), params + [dept_sel]) if dept_sel else (where, params)
    buyers = sorted(r["v"] for r in qall(f"SELECT DISTINCT buyer v FROM records{bw}", bp) if r["v"])
    # 维度一过滤：where + 供给部门 + 采购员
    w1, p1 = where, list(params)
    if dept_sel:
        w1 = wand(w1, "dept=?"); p1 = p1 + [dept_sel]
    if buyer_sel:
        w1 = wand(w1, "buyer=?"); p1 = p1 + [buyer_sel]

    # 维度二聚合（buyer×dept×product，over where）——同时推导产品级 ASP 区间，省一次全表扫描
    d2 = qall(f"SELECT buyer, dept, product, SUM(gmv) gmv, SUM(gross_profit) gm, "
              f"SUM(revenue) rev, SUM(sales_qty) qty FROM records{where} "
              f"GROUP BY buyer, dept, product", params)
    if not d2:
        return jsonify({"depts": depts, "buyers": buyers, "bands": [], "band_order": order,
                        "dim2": [], "detail": [], "can_margin": cm})
    pacc = {}
    for r in d2:
        a = pacc.setdefault(r["product"], [0.0, 0]); a[0] += r["gmv"] or 0; a[1] += int(r["qty"] or 0)
    band_map = {p: _asp_band(a[0] / a[1] if a[1] else 0) for p, a in pacc.items()}

    # 维度一明细聚合（dept×buyer×product，over w1）——同时推导分区间 bands，省一次全表扫描
    dr = qall(f"SELECT dept, buyer, product, SUM(gmv) gmv, SUM(gross_profit) gm, SUM(revenue) rev, "
              f"SUM(sales_qty) qty FROM records{w1} GROUP BY dept, buyer, product", p1)
    agg = {n: [0.0, 0.0, 0.0, 0] for n in order}   # gmv, rev, gp, qty
    for r in dr:
        b = band_map.get(r["product"])
        if b not in agg:
            continue
        a = agg[b]; a[0] += r["gmv"] or 0; a[1] += r["rev"] or 0; a[2] += r["gm"] or 0; a[3] += int(r["qty"] or 0)
    bands = []
    for n in order:
        a = agg[n]
        row = {"name": n, "gmv": a[0], "qty": a[3], "asp": (a[0] / a[3]) if a[3] else 0.0}
        if cm:
            row["gm"] = a[2]; row["revenue"] = a[1]; row["gm_rate"] = gmpct(a[2], a[1])
        bands.append(row)

    # 维度二：采购员 × ASP区间（按 band 累加）
    by_buyer, buyer_dept = {}, {}
    for r in d2:
        b = band_map.get(r["product"])
        if b is None:
            continue
        c = by_buyer.setdefault(r["buyer"], {}).setdefault(b, [0.0, 0.0, 0.0])
        c[0] += r["gmv"] or 0; c[1] += r["gm"] or 0; c[2] += r["rev"] or 0
        buyer_dept[r["buyer"]] = r["dept"]
    dim2 = []
    for b, m in by_buyer.items():
        gmv = [m.get(n, [0, 0, 0])[0] for n in order]
        gm = [m.get(n, [0, 0, 0])[1] for n in order]
        rev = [m.get(n, [0, 0, 0])[2] for n in order]
        row = {"buyer": b, "dept": buyer_dept.get(b, ""), "vals": gmv, "total": sum(gmv)}
        if cm:
            row["gm"] = gm
            row["gm_rate"] = [gmpct(gm[i], rev[i]) for i in range(len(order))]
            row["total_gm_rate"] = gmpct(sum(gm), sum(rev))
        dim2.append(row)
    dim2.sort(key=lambda x: x["total"], reverse=True)

    # 维度一明细：复用上面已取的 dr（dept×buyer×product），按 band 汇总
    detmap, btot = {}, {}
    for r in dr:
        b = band_map.get(r["product"])
        if b is None:
            continue
        a = detmap.setdefault((r["dept"], r["buyer"], b), [0.0, 0.0, 0.0, 0])
        a[0] += r["gmv"] or 0; a[1] += r["gm"] or 0; a[2] += r["rev"] or 0; a[3] += int(r["qty"] or 0)
        t = btot.setdefault(r["buyer"], [0.0, 0]); t[0] += r["gmv"] or 0; t[1] += int(r["qty"] or 0)
    detail = []
    for (dept, buyer, band), a in detmap.items():
        bg, bq = btot.get(buyer, [0, 0])
        row = {"dept": dept, "buyer": buyer, "band": band, "qty": a[3], "gmv": a[0],
               "asp": (a[0] / a[3]) if a[3] else 0.0,
               "gmv_share": (a[0] / bg) if bg else 0.0,
               "qty_share": (a[3] / bq) if bq else 0.0}
        if cm:
            row["gm"] = a[1]; row["gm_rate"] = gmpct(a[1], a[2])
        detail.append(row)
    detail.sort(key=lambda x: x["gmv"], reverse=True)

    return jsonify({"depts": depts, "buyers": buyers, "bands": bands,
                    "band_order": order, "dim2": dim2, "detail": detail, "can_margin": cm})


# ---------------------------- AI 分析诊断（DeepSeek） ----------------------------
def _m(v):
    """金额简洁格式（亿/万）。"""
    v = float(v or 0)
    if abs(v) >= 1e8:
        return f"{v/1e8:.2f}亿"
    if abs(v) >= 1e4:
        return f"{v/1e4:.1f}万"
    return f"{v:.0f}"


SCOPE_LABELS = {"dept": "供给部门", "province": "收货省份", "buyer": "采购员", "bu": "BU",
                "biz_mode": "业务模式", "jbp": "JBP", "buyer_type": "客户细分", "product": "产品",
                "manufacturer": "生产厂商", "supplier_name": "供应商", "quarter": "季", "month": "月"}


def _ai_digest(user, filters, cm):
    """把当前筛选 + 权限范围内的数据，压成一段紧凑的中文经营摘要，喂给大模型。"""
    where, params = build_where_dict(user, filters)
    L = []
    tot = qone(f"SELECT SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, SUM(sales_qty) qty, "
               f"SUM(customers) cust, COUNT(DISTINCT product) sku FROM records{where}", params)
    gmv = float(tot["gmv"] or 0); rev = float(tot["rev"] or 0); gp = float(tot["gp"] or 0)
    qty = int(tot["qty"] or 0); asp = gmv / qty if qty else 0
    L.append("## 整体指标")
    base = f"GMV={_m(gmv)}，销量={qty}，ASP={asp:.2f}，动销SKU={int(tot['sku'] or 0)}，顾客数={int(tot['cust'] or 0)}"
    if cm:
        base += f"，GM={_m(gp)}，GM%={(gmpct(gp, rev)*100):.2f}%"
    L.append(base)

    dr = qall(f"SELECT dept, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, SUM(sales_qty) qty "
              f"FROM records{where} GROUP BY dept ORDER BY gmv DESC", params)
    if dr:
        L.append("## 各供给部门")
        for r in dr:
            g = float(r["gmv"] or 0); rv = float(r["rev"] or 0); p = float(r["gp"] or 0); q = int(r["qty"] or 0)
            s = f"- {r['dept']}：GMV={_m(g)}，ASP={(g/q if q else 0):.2f}"
            if cm:
                s += f"，GM%={(gmpct(p, rv)*100):.2f}%"
            L.append(s)

    tg = qall(f"SELECT month, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, SUM(sales_qty) qty "
              f"FROM records{where} GROUP BY month ORDER BY month", params)
    if tg:
        L.append("## 月度趋势")
        for r in tg:
            g = float(r["gmv"] or 0); rv = float(r["rev"] or 0); p = float(r["gp"] or 0); q = int(r["qty"] or 0)
            s = f"- {r['month']}：GMV={_m(g)}，ASP={(g/q if q else 0):.2f}"
            if cm:
                s += f"，GM%={(gmpct(p, rv)*100):.2f}%"
            L.append(s)

    pr = qall(f"SELECT product, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, SUM(sales_qty) qty "
              f"FROM records{where} GROUP BY product ORDER BY gmv DESC LIMIT 12", params)
    if pr:
        L.append("## GMV TOP 产品")
        for r in pr:
            g = float(r["gmv"] or 0); rv = float(r["rev"] or 0); p = float(r["gp"] or 0); q = int(r["qty"] or 0)
            s = f"- {r['product']}：GMV={_m(g)}，ASP={(g/q if q else 0):.2f}"
            if cm:
                s += f"，GM%={(gmpct(p, rv)*100):.2f}%"
            L.append(s)

    pv = qall(f"SELECT province, SUM(gmv) gmv FROM records{where} GROUP BY province ORDER BY gmv DESC LIMIT 10", params)
    if pv:
        L.append("## 收货省份 TOP")
        L.append("，".join(f"{r['province']}={_m(r['gmv'])}" for r in pv))

    top, counts, weeks = _price_monitor(where, params, cm)
    L.append("## 价格预警（近一周价 vs 累计ASP）")
    L.append(f"近一周={('/'.join(weeks) or '—')}；红={counts['red']}，橙={counts['orange']}，"
             f"黄={counts['yellow']}，绿={counts['green']}")
    alerts = [r for r in top if r["level"] in ("red", "orange")][:12]
    for r in alerts:
        tag = "红" if r["level"] == "red" else "橙"
        rec = f"{r['recent']:.2f}" if r["recent"] else "无"
        L.append(f"- [{tag}] {r['product']}/{r['manufacturer']} {r['dept']}/{r['buyer']}："
                 f"ASP={r['asp']:.2f}，近一周={rec}，偏离={r['diff']*100:.1f}%")

    # 数据范围描述
    parts = []
    for k, lab in SCOPE_LABELS.items():
        v = (filters or {}).get(k)
        if v:
            if not isinstance(v, list):
                v = [v]
            parts.append(f"{lab}:{'/'.join(map(str, v))}")
    if (filters or {}).get("month_from") or (filters or {}).get("month_to"):
        parts.append(f"日期:{filters.get('month_from', '')}~{filters.get('month_to', '')}")
    sc = user["scope"]; perm = []
    if sc.get("dept"):
        perm.append("部门=" + "/".join(sc["dept"]))
    if sc.get("buyer"):
        perm.append("采购员=" + "/".join(sc["buyer"]))
    if sc.get("province"):
        perm.append("省份=" + "/".join(sc["province"]))
    scope_desc = ("筛选：" + ("；".join(parts) if parts else "全部")
                  + " ｜ 权限范围：" + ("；".join(perm) if perm else "全部")
                  + ("" if cm else " ｜ 无毛利权限"))
    return "\n".join(L), scope_desc


# ---- 毛利诊断专用：多维度（部门/采购员/厂商/产品/战区）最好最差 + 趋势 + ASP ----
def _scope_desc(user, filters, cm):
    parts = []
    for k, lab in SCOPE_LABELS.items():
        v = (filters or {}).get(k)
        if v:
            if not isinstance(v, list):
                v = [v]
            parts.append(f"{lab}:{'/'.join(map(str, v))}")
    if (filters or {}).get("month_from") or (filters or {}).get("month_to"):
        parts.append(f"日期:{(filters or {}).get('month_from', '')}~{(filters or {}).get('month_to', '')}")
    sc = user["scope"]; perm = []
    if sc.get("dept"):
        perm.append("部门=" + "/".join(sc["dept"]))
    if sc.get("buyer"):
        perm.append("采购员=" + "/".join(sc["buyer"]))
    if sc.get("province"):
        perm.append("省份=" + "/".join(sc["province"]))
    return ("筛选：" + ("；".join(parts) if parts else "全部")
            + " ｜ 权限范围：" + ("；".join(perm) if perm else "全部")
            + ("" if cm else " ｜ 无毛利权限"))


def _fmt_items(items, cm):
    out = []
    for x in items:
        s = f"- {x['k']}：GMV={_m(x['gmv'])}，ASP={x['asp']:.2f}"
        if cm:
            s += f"，GM={_m(x['gp'])}，GM%={x['gmr']*100:.2f}%"
        out.append(s)
    return out


def _trend_lines(where, params, cm, cond=None, cparams=None, n=12):
    w, p = where, list(params)
    if cond:
        w = wand(w, cond); p = p + (cparams or [])
    rows = qall(f"SELECT month, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                f"SUM(sales_qty) qty FROM records{w} GROUP BY month ORDER BY month", p)
    out = []
    for r in rows[-n:]:
        gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0); qty = int(r["qty"] or 0)
        seg = f"{r['month']}(ASP={(gmv/qty if qty else 0):.2f}"
        if cm:
            seg += f",GM%={(gmpct(float(r['gp'] or 0), rev)*100):.1f}%"
        out.append(seg + ")")
    return "；".join(out) if out else "无"


def _margin_groups(where, params, gexpr, cm, rep_share=0.01, topn=5):
    """按 gexpr 聚合，剔除长尾(<rep_share)后按毛利率(无权限则按GMV)排序，返回 (全部, 最好topn, 最差topn)。"""
    rows = qall(f"SELECT {gexpr} AS k, SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, "
                f"SUM(sales_qty) qty FROM records{where} GROUP BY {gexpr}", params)
    items, tot = [], 0.0
    for r in rows:
        if r["k"] is None or str(r["k"]) == "":
            continue
        gmv = float(r["gmv"] or 0); rev = float(r["rev"] or 0)
        gp = float(r["gp"] or 0); qty = int(r["qty"] or 0)
        items.append({"k": r["k"], "gmv": gmv, "rev": rev, "gp": gp, "qty": qty,
                      "gmr": gmpct(gp, rev), "asp": (gmv/qty if qty else 0.0)})
        tot += gmv
    rep = [x for x in items if x["gmv"] >= tot*rep_share] or items
    keyf = (lambda x: x["gmr"]) if cm else (lambda x: x["gmv"])
    rep.sort(key=keyf, reverse=True)
    best = rep[:topn]
    worst = list(reversed(rep[-topn:])) if rep else []
    return items, best, worst


def _dim_block(title, where, params, col, cm):
    items, best, worst = _margin_groups(where, params, col, cm, topn=3)   # 最好/最差各取前3名
    metric = "毛利率" if cm else "GMV"
    # 该维度只剩 1 个对象（如已筛选采购员）：仅分析该对象，不做最好/最差对比
    if len(items) <= 1:
        out = [f"## {title}"]
        if items:
            out += _fmt_items(items, cm)
            out.append(f"  {items[0]['k']} 月度趋势：" + _trend_lines(where, params, cm, col + "=?", [items[0]["k"]]))
        else:
            out.append("（该范围无数据）")
        return out
    out = [f"## {title}", f"{metric}最好（前3名·代表性）："]
    out += ["  " + ln for ln in _fmt_items(best, cm)]
    out.append(f"{metric}最差（前3名·代表性）：")
    out += ["  " + ln for ln in _fmt_items(worst, cm)]
    if best:
        out.append(f"  最好 {best[0]['k']} 月度趋势：" + _trend_lines(where, params, cm, col + "=?", [best[0]["k"]]))
    if worst:
        out.append(f"  最差 {worst[0]['k']} 月度趋势：" + _trend_lines(where, params, cm, col + "=?", [worst[0]["k"]]))
    return out


def _zone_case_sql():
    """把 收货省份 按 WAR_ZONES 映射成战区的 CASE 表达式（替代仓维度）。"""
    whens = []
    for zone, provs in WAR_ZONES.items():
        if not provs:
            continue
        plist = ",".join("'" + str(p).replace("'", "''") + "'" for p in provs)
        whens.append(f"WHEN province IN ({plist}) THEN '" + str(zone).replace("'", "''") + "'")
    return "CASE " + " ".join(whens) + " ELSE '其他' END"


def _zone_trend(where, params, cm, zone):
    provs = WAR_ZONES.get(zone) or []
    if not provs:
        return "无"
    ph = ",".join(["?"] * len(provs))
    return _trend_lines(where, params, cm, f"province IN ({ph})", list(provs))


def _margin_digest(user, filters, cm):
    where, params = build_where_dict(user, filters)
    L = []
    tot = qone(f"SELECT SUM(gmv) gmv, SUM(revenue) rev, SUM(gross_profit) gp, SUM(sales_qty) qty, "
               f"COUNT(DISTINCT product) sku FROM records{where}", params)
    gmv = float(tot["gmv"] or 0); rev = float(tot["rev"] or 0)
    gp = float(tot["gp"] or 0); qty = int(tot["qty"] or 0)
    L.append("## 一、整体")
    s = f"GMV={_m(gmv)}，销量={qty}，ASP={(gmv/qty if qty else 0):.2f}，动销SKU={int(tot['sku'] or 0)}"
    if cm:
        s += f"，GM={_m(gp)}，GM%={(gmpct(gp, rev)*100):.2f}%"
    L.append(s)
    L.append("整体月度趋势：" + _trend_lines(where, params, cm))
    # 二、供给部门（全部 + 各部门趋势）
    items, _b, _w = _margin_groups(where, params, "dept", cm, rep_share=0.0, topn=99)
    items.sort(key=lambda x: x["gmv"], reverse=True)
    L.append("## 二、供给部门")
    L += _fmt_items(items, cm)
    for x in items:
        L.append(f"  {x['k']} 月度趋势：" + _trend_lines(where, params, cm, "dept=?", [x["k"]]))
    # 三/四/五：采购员 / 生产厂商 / 产品（最好最差 + 代表性 + 趋势）
    L += _dim_block("三、采购员维度", where, params, "buyer", cm)
    L += _dim_block("四、生产厂商维度", where, params, "manufacturer", cm)
    L += _dim_block("五、产品名称维度（代表性产品）", where, params, "product", cm)
    # 六、战区维度（替代仓维度）
    zitems, _zb, _zw = _margin_groups(where, params, _zone_case_sql(), cm, rep_share=0.0, topn=99)
    zitems.sort(key=lambda x: x["gmv"], reverse=True)
    L.append("## 六、战区维度（替代仓维度）")
    L += _fmt_items(zitems, cm)
    rankz = sorted([z for z in zitems if z["k"] != "其他"],
                   key=(lambda x: x["gmr"] if cm else x["gmv"]), reverse=True)
    if rankz:
        L.append(f"  毛利最好战区 {rankz[0]['k']} 月度趋势：" + _zone_trend(where, params, cm, rankz[0]["k"]))
        L.append(f"  毛利最差战区 {rankz[-1]['k']} 月度趋势：" + _zone_trend(where, params, cm, rankz[-1]["k"]))
    return "\n".join(L), _scope_desc(user, filters, cm)


def _call_deepseek_stream(sys_prompt, user_prompt):
    """流式调用 DeepSeek，逐段产出文本（SSE）。"""
    url = AI_CONFIG["base_url"].rstrip("/") + "/chat/completions"
    payload = {"model": AI_CONFIG["model"], "temperature": 0.3, "stream": True,
               "messages": [{"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_prompt}]}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + AI_CONFIG["api_key"])
    resp = urllib.request.urlopen(req, timeout=AI_CONFIG.get("timeout", 90))
    for raw in resp:
        line = raw.decode("utf-8", "ignore").strip()
        if not line or not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            j = json.loads(data)
            delta = (j.get("choices") or [{}])[0].get("delta", {}).get("content", "")
            if delta:
                yield delta
        except Exception:
            continue


def _sse_stream(sys_prompt, user_prompt, scope_desc):
    """把流式文本包装成 SSE，先发 scope，再逐段发 delta，最后 [DONE]。"""
    yield "data: " + json.dumps({"scope": scope_desc}, ensure_ascii=False) + "\n\n"
    try:
        for d in _call_deepseek_stream(sys_prompt, user_prompt):
            yield "data: " + json.dumps({"delta": d}, ensure_ascii=False) + "\n\n"
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:200]
        yield "data: " + json.dumps({"error": f"大模型接口返回 {e.code}：{detail}"}, ensure_ascii=False) + "\n\n"
    except Exception as e:
        yield "data: " + json.dumps({"error": f"调用大模型失败：{e}"}, ensure_ascii=False) + "\n\n"
    yield "data: [DONE]\n\n"


def _call_deepseek(sys_prompt, user_prompt):
    url = AI_CONFIG["base_url"].rstrip("/") + "/chat/completions"
    payload = {"model": AI_CONFIG["model"], "temperature": 0.3, "stream": False,
               "messages": [{"role": "system", "content": sys_prompt},
                            {"role": "user", "content": user_prompt}]}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + AI_CONFIG["api_key"])
    with urllib.request.urlopen(req, timeout=AI_CONFIG.get("timeout", 90)) as resp:
        j = json.loads(resp.read().decode("utf-8"))
    return j["choices"][0]["message"]["content"]


AI_SYS_PROMPT = (
    "你是一名资深的医药供给侧业务分析师，服务于医药流通企业的采购与供给团队。"
    "请基于给定的结构化经营数据，做出专业、量化、可执行的分析与诊断。要求："
    "1) 全程用中文；2) 先给核心结论，再给数据依据；3) 多引用具体数字、占比与对比；"
    "4) 主动指出风险、异常与下滑点，并给出可落地的改进建议；"
    "5) 用 Markdown 分节组织（建议：核心结论 / 关键发现 / 风险诊断 / 行动建议）；"
    "6) 严禁编造数据中不存在的数字；数据缺失时明确说明；"
    "7) 行文精炼、直击重点，避免冗长铺陈与重复。"
)


@app.route("/api/ai-analyze", methods=["POST"])
def ai_analyze():
    user = current_user()
    if not user:
        return need_login()
    if not AI_CONFIG.get("api_key"):
        return jsonify({"error": "尚未配置 DeepSeek API Key。请在 config.py 的 AI_CONFIG 中填入 api_key"
                                 "（或设置环境变量 DEEPSEEK_API_KEY），保存后重启 run.command。"}), 400
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "").strip()
    if not question:
        return jsonify({"error": "请输入分析问题"}), 400
    cm = user["can_view_margin"]
    mode = (body.get("mode") or "").strip()
    if mode == "margin":
        digest, scope_desc = _margin_digest(user, body.get("filters") or {}, cm)
    else:
        digest, scope_desc = _ai_digest(user, body.get("filters") or {}, cm)
    user_prompt = (f"【当前数据范围】{scope_desc}\n\n【经营数据摘要】\n{digest}\n\n"
                   f"【分析问题】{question}\n\n请基于以上真实数据进行分析与诊断。")
    return Response(_sse_stream(AI_SYS_PROMPT, user_prompt, scope_desc), mimetype="text/event-stream")


# ---------------------------- 库存风险分析（独立） ----------------------------
INV_FILTER_KEYS = ["whse", "dept", "supplier", "buyer", "cat2"]
INV_BAND_SQL = ("CASE WHEN days_to_expiry<=0 THEN '已过期' "
                "WHEN days_to_expiry<=90 THEN '90天内到期' "
                "WHEN days_to_expiry<=180 THEN '180天内到期' "
                "WHEN days_to_expiry<=365 THEN '365天内到期' ELSE '一年以上' END")
INV_BANDS = ["已过期", "90天内到期", "180天内到期", "365天内到期", "一年以上"]


def inv_scope_clauses(user):
    """库存行级权限：按 供给部门 / 责任采购(buyer)。库存表无省份，省份权限不适用。"""
    clauses, params = [], []
    sc = user["scope"]
    if sc.get("dept"):
        clauses.append(_in("dept", sc["dept"], params))
    if sc.get("buyer"):
        clauses.append(_in("buyer", sc["buyer"], params))
    return clauses, params


def inv_where(user, filters):
    clauses, params = inv_scope_clauses(user)
    filters = filters or {}
    for k in INV_FILTER_KEYS:
        v = filters.get(k)
        if v:
            if not isinstance(v, list):
                v = [v]
            clauses.append(_in(k, v, params))
    band = filters.get("band")
    if band:
        clauses.append(f"{INV_BAND_SQL} = ?"); params.append(band)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def _inv_kpi(where, params):
    near = INV_CONFIG["near_expiry_days"]; aging = INV_CONFIG["aging_days"]
    return qone(
        f"SELECT COUNT(*) rows, COUNT(DISTINCT product) prods, SUM(inv_amount) amt, SUM(qty) qty, "
        f"SUM(CASE WHEN days_to_expiry<=0 THEN inv_amount ELSE 0 END) expired_amt, "
        f"SUM(CASE WHEN days_to_expiry>0 AND days_to_expiry<=? THEN inv_amount ELSE 0 END) near_amt, "
        f"SUM(CASE WHEN days_in>? THEN inv_amount ELSE 0 END) aging_amt, "
        f"SUM(qty_bad) bad_qty, SUM(CASE WHEN qty_bad>0 THEN 1 ELSE 0 END) bad_rows "
        f"FROM inventory{where}", [near, aging] + params) or {}


def _inv_dim(where, params, col, near, aging, limit=None):
    lim = f" LIMIT {limit}" if limit else ""
    rows = qall(f"SELECT {col} AS name, SUM(inv_amount) amt, SUM(qty) qty, "
                f"SUM(CASE WHEN days_to_expiry<=? THEN inv_amount ELSE 0 END) near_amt, "
                f"SUM(CASE WHEN days_in>? THEN inv_amount ELSE 0 END) aging_amt "
                f"FROM inventory{where} GROUP BY {col} ORDER BY amt DESC{lim}", [near, aging] + params)
    return [{"name": r["name"], "amt": float(r["amt"] or 0), "qty": int(r["qty"] or 0),
             "near_amt": float(r["near_amt"] or 0), "aging_amt": float(r["aging_amt"] or 0)} for r in rows]


def _recent_months(n):
    rows = qall("SELECT DISTINCT month m FROM records ORDER BY m DESC LIMIT ?", [n])
    return [r["m"] for r in rows if r["m"]]


def _inv_turnover(user, where, params):
    """周转风险：库存(分析主码+采购员) 关联 销售看板近三月平均销量，计算周转天数与状态。
    呆滞=近三月无销且有库存；超储=周转>overstock；库存不足=周转<understock；缺货=有销售但无库存。"""
    months = _recent_months(INV_CONFIG.get("recent_months", 3))
    over = INV_CONFIG.get("overstock_days", 60); under = INV_CONFIG.get("understock_days", 7)
    if not months:
        return {"months": [], "rows": [], "stockout": [], "kpi": {}, "overstock": over, "understock": under}
    days = len(months) * 30.0
    ph = ",".join(["?"] * len(months))
    # 近三月销量（按 分析主码+采购员）；join 限定在库存范围内，无需额外权限过滤
    vel = {(r["analysis_code"], r["buyer"]): float(r["q"] or 0) for r in qall(
        f"SELECT analysis_code, buyer, SUM(sales_qty) q FROM records WHERE month IN ({ph}) "
        f"GROUP BY analysis_code, buyer", months)}
    inv = qall(f"SELECT analysis_code, buyer, ANY_VALUE(product) product, ANY_VALUE(whse) whse, "
               f"SUM(qty) qty, SUM(inv_amount) amt FROM inventory{where} "
               f"GROUP BY analysis_code, buyer", params)
    rows = []
    for r in inv:
        key = (r["analysis_code"], r["buyer"]); q3 = vel.get(key, 0.0)
        daily = q3 / days; inv_qty = int(r["qty"] or 0); amt = float(r["amt"] or 0)
        doi = (inv_qty / daily) if daily > 0 else None
        if q3 <= 0:
            status = "呆滞"
        elif doi is not None and doi < under:
            status = "库存不足"
        elif doi is not None and doi > over:
            status = "超储"
        else:
            status = "正常"
        rows.append({"code": r["analysis_code"], "buyer": r["buyer"], "product": r["product"],
                     "whse": r["whse"], "inv_qty": inv_qty, "amt": amt, "avg3m": round(q3 / len(months), 1),
                     "daily": round(daily, 2), "doi": (round(doi, 1) if doi is not None else None),
                     "status": status})
    # 缺货：近三月有销售但当前无库存（按用户的销售权限范围）
    sc, scp = scope_clauses(user)
    conds = sc + [f"month IN ({ph})"]
    sw = " WHERE " + " AND ".join(conds)
    sold = qall(f"SELECT analysis_code, buyer, ANY_VALUE(product) product, SUM(sales_qty) q "
                f"FROM records{sw} GROUP BY analysis_code, buyer", scp + months)
    inv_keys = set((r["analysis_code"], r["buyer"]) for r in inv)
    stockout = [{"code": r["analysis_code"], "buyer": r["buyer"], "product": r["product"],
                 "avg3m": round(float(r["q"] or 0) / len(months), 1)}
                for r in sold if float(r["q"] or 0) > 0 and (r["analysis_code"], r["buyer"]) not in inv_keys]
    stockout.sort(key=lambda x: x["avg3m"], reverse=True)
    kpi = {
        "dull_amt": sum(x["amt"] for x in rows if x["status"] == "呆滞"),
        "dull_cnt": sum(1 for x in rows if x["status"] == "呆滞"),
        "over_amt": sum(x["amt"] for x in rows if x["status"] == "超储"),
        "over_cnt": sum(1 for x in rows if x["status"] == "超储"),
        "under_cnt": sum(1 for x in rows if x["status"] == "库存不足"),
        "stockout_cnt": len(stockout),
    }
    return {"months": months, "rows": rows, "stockout": stockout, "kpi": kpi,
            "overstock": over, "understock": under}


@app.route("/api/inv-filter-options")
def inv_filter_options():
    user = current_user()
    if not user:
        return need_login()
    if not _inv_ready():
        return jsonify({"whse": [], "dept": [], "supplier": []})
    where, params = inv_where(user, {})
    def distinct(col):
        return sorted(r["v"] for r in qall(f"SELECT DISTINCT {col} v FROM inventory{where}", params) if r["v"])
    return jsonify({"whse": distinct("whse"), "dept": distinct("dept"), "supplier": distinct("supplier")})


@app.route("/api/inventory")
def inventory():
    user = current_user()
    if not user:
        return need_login()
    if not _inv_ready():
        return jsonify({"ready": False})
    filters = {k: request.args.getlist(k) for k in INV_FILTER_KEYS}
    filters = {k: v for k, v in filters.items() if v}
    if request.args.get("band"):
        filters["band"] = request.args.get("band")
    where, params = inv_where(user, filters)
    near = INV_CONFIG["near_expiry_days"]; aging = INV_CONFIG["aging_days"]
    k = _inv_kpi(where, params)
    kpi = {"amt": float(k.get("amt") or 0), "rows": int(k.get("rows") or 0),
           "prods": int(k.get("prods") or 0), "qty": int(k.get("qty") or 0),
           "expired_amt": float(k.get("expired_amt") or 0), "near_amt": float(k.get("near_amt") or 0),
           "aging_amt": float(k.get("aging_amt") or 0), "bad_qty": int(k.get("bad_qty") or 0),
           "bad_rows": int(k.get("bad_rows") or 0)}
    # 效期分档
    braw = {r["b"]: r for r in qall(f"SELECT {INV_BAND_SQL} b, SUM(inv_amount) amt, COUNT(*) rows "
                                    f"FROM inventory{where} GROUP BY {INV_BAND_SQL}", params)}
    bands = [{"name": b, "amt": float((braw.get(b) or {}).get("amt") or 0),
              "rows": int((braw.get(b) or {}).get("rows") or 0)} for b in INV_BANDS]
    by_whse = _inv_dim(where, params, "whse", near, aging)
    by_supplier = _inv_dim(where, params, "supplier", near, aging, limit=15)
    by_cat = _inv_dim(where, params, "cat2", near, aging, limit=15)
    near_detail = [dict(r) for r in qall(
        f"SELECT whse,product,batch,supplier,dept,buyer,qty,inv_amount,days_to_expiry,expire_date,"
        f"{INV_BAND_SQL} band FROM inventory{wand(where, 'days_to_expiry<=365')} "
        f"ORDER BY days_to_expiry ASC LIMIT 80", params)]
    aging_detail = [dict(r) for r in qall(
        f"SELECT whse,product,batch,supplier,dept,buyer,qty,inv_amount,days_in,days_to_expiry "
        f"FROM inventory{wand(where, 'days_in>?')} ORDER BY days_in DESC LIMIT 80", params + [aging])]
    turn = _inv_turnover(user, where, params)
    # 周转明细：按状态优先级(呆滞>超储>库存不足)与金额排序，取前80
    prio = {"呆滞": 0, "超储": 1, "库存不足": 2, "正常": 3}
    turn_rows = sorted(turn["rows"], key=lambda x: (prio.get(x["status"], 9), -x["amt"]))[:80]
    return jsonify({"ready": True, "kpi": kpi, "bands": bands, "by_whse": by_whse,
                    "by_supplier": by_supplier, "by_cat": by_cat, "near_detail": near_detail,
                    "aging_detail": aging_detail, "near_days": near, "aging_days": aging,
                    "turn_kpi": turn["kpi"], "turn_rows": turn_rows, "stockout": turn["stockout"][:80],
                    "turn_months": turn["months"], "overstock_days": turn["overstock"],
                    "understock_days": turn["understock"]})


@app.route("/api/inv-upload", methods=["POST"])
def inv_upload():
    user = current_user()
    if not user:
        return need_login()
    if not user["can_upload"]:
        return jsonify({"error": "无上传权限（仅管理员）"}), 403
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "未收到文件"}), 400
    mode = request.form.get("mode", "append")
    if mode not in ("append", "replace"):
        mode = "append"
    ext = ".csv" if (f.filename or "").lower().endswith(".csv") else ".xlsx"
    tmp = os.path.join(DATA_DIR, "_inv_upload" + ext)
    f.save(tmp)
    _prog_reset("inventory")
    try:
        added, total = ingest_inventory(tmp, mode=mode)
    except Exception as e:
        UP_PROG.update(active=False, done=True, error=str(e))
        return jsonify({"error": str(e)}), 400
    UP_PROG.update(active=False, done=True, pct=100, stage="完成", added=added, total_rows=total)
    try:
        _log_import("inventory", f.filename, os.path.getsize(tmp), added, total, mode)
    except Exception:
        pass
    return jsonify({"ok": True, "added": added, "total": total, "mode": mode})


@app.route("/api/upload-progress")
def upload_progress():
    user = current_user()
    if not user:
        return need_login()
    return jsonify(UP_PROG)


@app.route("/api/import-log")
def import_log_api():
    user = current_user()
    if not user:
        return need_login()
    try:
        _ensure_import_log()
        t = request.args.get("table")
        where, params = ("", [])
        if t:
            where, params = (" WHERE table_name=?", [t])
        rows = qall("SELECT table_name, filename, size, rows_added, total_rows, mode, uploaded_at "
                    f"FROM import_log{where} ORDER BY uploaded_at DESC", params)
    except Exception:
        rows = []
    return jsonify({"log": rows})


def _inv_scope_desc(user, filters):
    parts = []
    lab = {"whse": "仓库", "dept": "供给部门", "supplier": "供应商", "buyer": "责任采购", "cat2": "品类", "band": "效期档"}
    for k, name in lab.items():
        v = (filters or {}).get(k)
        if v:
            if not isinstance(v, list):
                v = [v]
            parts.append(f"{name}:{'/'.join(map(str, v))}")
    sc = user["scope"]; perm = []
    if sc.get("dept"):
        perm.append("部门=" + "/".join(sc["dept"]))
    if sc.get("buyer"):
        perm.append("责任采购=" + "/".join(sc["buyer"]))
    return ("筛选：" + ("；".join(parts) if parts else "全部")
            + " ｜ 权限范围：" + ("；".join(perm) if perm else "全部"))


def _inv_digest(user, filters):
    where, params = inv_where(user, filters)
    near = INV_CONFIG["near_expiry_days"]; aging = INV_CONFIG["aging_days"]
    k = _inv_kpi(where, params)
    amt = float(k.get("amt") or 0) or 1.0
    L = ["## 库存总览"]
    L.append(f"总库存金额={_m(k.get('amt'))}，批次行数={int(k.get('rows') or 0)}，SKU数={int(k.get('prods') or 0)}，"
             f"库存数量={int(k.get('qty') or 0)}")
    L.append(f"过期金额={_m(k.get('expired_amt'))}({float(k.get('expired_amt') or 0)/amt*100:.1f}%)，"
             f"近效期(≤{near}天)金额={_m(k.get('near_amt'))}({float(k.get('near_amt') or 0)/amt*100:.1f}%)，"
             f"长库龄(>{aging}天)金额={_m(k.get('aging_amt'))}({float(k.get('aging_amt') or 0)/amt*100:.1f}%)，"
             f"坏品行数={int(k.get('bad_rows') or 0)}/坏品数量={int(k.get('bad_qty') or 0)}")
    braw = {r["b"]: r for r in qall(f"SELECT {INV_BAND_SQL} b, SUM(inv_amount) amt, COUNT(*) rows "
                                    f"FROM inventory{where} GROUP BY {INV_BAND_SQL}", params)}
    L.append("## 效期分档金额")
    for b in INV_BANDS:
        r = braw.get(b)
        L.append(f"- {b}：{_m((r or {}).get('amt'))}（{int((r or {}).get('rows') or 0)}行）")
    for col, title in [("whse", "## 各仓库风险"), ("supplier", "## 供应商风险 TOP"), ("cat2", "## 品类风险 TOP")]:
        rows = _inv_dim(where, params, col, near, aging, limit=None if col == "whse" else 10)
        L.append(title)
        for r in rows:
            L.append(f"- {r['name']}：库存金额={_m(r['amt'])}，近效期金额={_m(r['near_amt'])}"
                     f"({r['near_amt']/r['amt']*100 if r['amt'] else 0:.0f}%)，"
                     f"长库龄金额={_m(r['aging_amt'])}({r['aging_amt']/r['amt']*100 if r['amt'] else 0:.0f}%)")
    nd = qall(f"SELECT whse,product,batch,supplier,buyer,inv_amount,days_to_expiry "
              f"FROM inventory{wand(where, 'days_to_expiry<=365')} ORDER BY days_to_expiry ASC LIMIT 15", params)
    if nd:
        L.append("## 近效期 TOP 批次")
        for r in nd:
            L.append(f"- {r['product']}/{r['batch']} {r['whse']} {r['supplier']}：距效期{int(r['days_to_expiry'])}天，"
                     f"金额={_m(r['inv_amount'])}")
    ag = qall(f"SELECT whse,product,batch,buyer,inv_amount,days_in "
              f"FROM inventory{wand(where, 'days_in>?')} ORDER BY days_in DESC LIMIT 15", params + [aging])
    if ag:
        L.append("## 长库龄 TOP 批次")
        for r in ag:
            L.append(f"- {r['product']}/{r['batch']} {r['whse']}：库龄{int(r['days_in'])}天，金额={_m(r['inv_amount'])}")
    # 周转风险（关联近三月销量）
    turn = _inv_turnover(user, where, params)
    tk = turn.get("kpi", {})
    if turn.get("months"):
        L.append(f"## 周转风险（近三月：{'/'.join(turn['months'])}；超储>{turn['overstock']}天，库存不足<{turn['understock']}天）")
        L.append(f"呆滞金额={_m(tk.get('dull_amt'))}（{int(tk.get('dull_cnt') or 0)}个SKU），"
                 f"超储金额={_m(tk.get('over_amt'))}（{int(tk.get('over_cnt') or 0)}个），"
                 f"库存不足={int(tk.get('under_cnt') or 0)}个SKU，缺货={int(tk.get('stockout_cnt') or 0)}个SKU")
        prio = {"呆滞": 0, "超储": 1, "库存不足": 2}
        risky = sorted([r for r in turn["rows"] if r["status"] != "正常"],
                       key=lambda x: (prio.get(x["status"], 9), -x["amt"]))[:15]
        for r in risky:
            doi = f"{r['doi']}天" if r["doi"] is not None else "无动销"
            L.append(f"- [{r['status']}] {r['product']}（{r['buyer']}）：库存{r['inv_qty']}，金额={_m(r['amt'])}，"
                     f"近三月月均销{r['avg3m']}，周转{doi}")
        for r in turn["stockout"][:10]:
            L.append(f"- [缺货] {r['product']}（{r['buyer']}）：近三月月均销{r['avg3m']}，当前无库存")
    return "\n".join(L), _inv_scope_desc(user, filters)


INV_AI_SYS = (
    "你是一名医药库存风险管理专家，服务于医药流通企业的供给与仓储团队。"
    "请基于给定的库存快照数据，做专业、量化、可执行的风险诊断。重点关注："
    "近效期/过期、呆滞与长库龄、周转、坏品。要求：1) 全程中文；2) 先给核心结论再给依据；"
    "3) 多用具体金额、占比、天数；4) 指出高风险仓库/供应商/品类/批次，并给出可落地的处置建议"
    "（调拨、促销动销、退货、报损、补货节奏调整等）；"
    "5) 用 Markdown 分节（核心结论 / 近效期与过期 / 周转与呆滞超储 / 缺货与补货 / 仓库与供应商风险 / 行动建议）；"
    "6) 严禁编造数据中不存在的数字。说明：周转天数=当前库存÷近三月日均销量（按分析主码+采购员关联销售看板得到），"
    "呆滞=近三月无销售且有库存，超储=周转过长，库存不足=周转过短，缺货=有近三月销售但当前无库存。"
)


@app.route("/api/inv-ai-analyze", methods=["POST"])
def inv_ai_analyze():
    user = current_user()
    if not user:
        return need_login()
    if not AI_CONFIG.get("api_key"):
        return jsonify({"error": "尚未配置 DeepSeek API Key。请在 config.py 的 AI_CONFIG 填入 api_key 后重启。"}), 400
    if not _inv_ready():
        return jsonify({"error": "暂无库存数据，请先上传库存表。"}), 400
    body = request.get_json(silent=True) or {}
    question = (body.get("question") or "请对当前库存做全面的风险诊断，并给出处置优先级与建议。").strip()
    digest, scope_desc = _inv_digest(user, body.get("filters") or {})
    user_prompt = (f"【当前库存范围】{scope_desc}\n\n【库存风险数据摘要】\n{digest}\n\n"
                   f"【分析问题】{question}\n\n请基于以上真实库存数据进行风险诊断。")
    return Response(_sse_stream(INV_AI_SYS, user_prompt, scope_desc), mimetype="text/event-stream")


@app.route("/api/upload", methods=["POST"])
def upload():
    user = current_user()
    if not user:
        return need_login()
    if not user["can_upload"]:
        return jsonify({"error": "无上传权限（仅管理员）"}), 403
    f = request.files.get("file")
    if not f:
        return jsonify({"error": "未收到文件"}), 400
    mode = request.form.get("mode", "append")          # append=追加累积 / replace=先清空再导入
    if mode not in ("append", "replace"):
        mode = "append"
    ext = ".csv" if (f.filename or "").lower().endswith(".csv") else ".xlsx"
    tmp = os.path.join(DATA_DIR, "_upload" + ext)
    f.save(tmp)
    _prog_reset("records")
    try:
        added, total = ingest_excel(tmp, mode=mode)
    except Exception as e:
        UP_PROG.update(active=False, done=True, error=str(e))
        return jsonify({"error": str(e)}), 400
    UP_PROG.update(active=False, done=True, pct=100, stage="完成", added=added, total_rows=total)
    try:
        _log_import("records", f.filename, os.path.getsize(tmp), added, total, mode)
    except Exception:
        pass
    return jsonify({"ok": True, "added": added, "total": total, "mode": mode})


if __name__ == "__main__":
    ensure_data()
    ensure_inventory()
    # 默认 5050（避开 macOS AirPlay 占用的 5000）；可用环境变量 PORT 覆盖
    port = int(os.environ.get("PORT", "5050"))
    print(f"供给侧管理看板已启动: http://127.0.0.1:{port}")
    # threaded=True：多线程处理并发请求（配合每线程常驻只读连接），支撑数十人同时使用
    # host 0.0.0.0 可让局域网其他电脑访问（设环境变量 LAN=1 开启）
    host = "0.0.0.0" if os.environ.get("LAN") == "1" else "127.0.0.1"
    app.run(host=host, port=port, debug=False, threaded=True)
