







# -*- coding: utf-8 -*-
import os

# ============ AI 分析诊断（DeepSeek，OpenAI 兼容接口）============
# 用法：把你的 DeepSeek API Key 填到下面 api_key 的引号里（形如 "sk-xxxx"），
#       或设置环境变量 DEEPSEEK_API_KEY。填好后重启 run.command 即生效。
AI_CONFIG = {
    "base_url": os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
    "api_key": os.environ.get("DEEPSEEK_API_KEY", "YOUR_DEEPSEEK_API_KEY"),   # ← 在这两个引号中间填入你的 Key
    "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
    "timeout": 90,   # 秒；分析较复杂时给足时间
}

"""列映射 与 用户权限配置。

权限模型（按需求）：
- 行级权限：供给部门 / 采购员姓名 / 收货省份（None 表示不限制 = 全部）
- 字段级权限：can_view_margin 控制是否可见 毛利额 / 毛利率
管理员（admin）= 所有人，全字段、全数据、可上传。
"""

# Excel 表头 -> 内部英文字段名（2026-06 起新结构：去掉 BU/是否金标品/使用返利余额金额，
# 新增 产品编码 与 大/中/小分类）
COLUMN_MAP = {
    "出库-年": "year", "出库-季": "quarter", "出库-月": "month", "出库-周": "week",
    "业务模式": "biz_mode", "标品主码": "sku", "采购商细分类型": "buyer_type",
    "产品编码": "product_code", "产品名称": "product", "生产厂商_MP": "manufacturer",
    "收货省份": "province", "供应商ID": "supplier_id", "供应商名称": "supplier_name",
    "供给部门": "dept", "采购员姓名": "buyer",
    "大分类": "cat1", "中分类": "cat2", "小分类": "cat3",
    "JBP模式": "jbp", "分析主码": "analysis_code", "GMV": "gmv", "Revenue": "revenue",
    "GAAP毛利额(去税)": "gross_profit", "顾客数": "customers", "销量": "sales_qty",
}

NUMERIC_FIELDS = ["gmv", "revenue", "gross_profit", "customers", "sales_qty"]

# ============ 库存风险分析（独立表，独立上传）============
# 库存 Excel 表头 -> 内部字段（仅取分析所需列；“库存金额”在源表出现两次，入库时自动去重保留首个）
INV_COLUMN_MAP = {
    "仓库名称": "whse", "批号": "batch", "产品编码": "pcode", "产品名称": "product",
    "一级分类": "cat1", "二级分类": "cat2", "过期时间": "expire_date",
    "供货价": "supply_price", "入库日期": "inbound_date", "生产日期": "prod_date",
    "供应商名称": "supplier", "销售类型": "sale_type", "专项类型": "special_type",
    "供给部门": "dept", "责任采购": "buyer", "标品主码": "sku", "分析主码": "analysis_code",
    "库存金额": "inv_amount", "剩余坏品": "qty_bad", "剩余正品": "qty_good",
    "库存合计": "qty", "入库天数": "days_in", "有效期天数": "days_to_expiry",
    "入库时间超90天": "over90", "是否双90": "d90", "效期时间段": "expiry_band",
}
INV_NUMERIC = ["supply_price", "inv_amount", "qty_bad", "qty_good", "qty", "days_in", "days_to_expiry"]
INV_DATE = ["expire_date", "inbound_date", "prod_date"]
INV_TEXT = ["whse", "batch", "pcode", "product", "cat1", "cat2", "supplier", "sale_type",
            "special_type", "dept", "buyer", "sku", "analysis_code", "over90", "d90", "expiry_band"]
# 风险阈值（可调）：
#  near_expiry_days 近效期=距效期≤N天；aging_days 长库龄=入库天数>N天
#  周转风险用「分析主码+采购员」关联销售看板近 recent_months 月平均销量计算：
#  overstock_days 超储=周转>N天；understock_days 库存不足=周转<N天；近三月无销且有库存=呆滞；库存为0/无库存=缺货
INV_CONFIG = {"near_expiry_days": 180, "aging_days": 90,
              "recent_months": 3, "overstock_days": 60, "understock_days": 7}

# 受保护字段（无权限时从返回中剔除）
MARGIN_FIELDS = ["gross_profit", "margin_rate"]

# 战区 -> 省份 映射（右侧筛选用；可按实际业务调整）
WAR_ZONES = {
    "华东战区": ["浙江", "江西", "安徽", "上海"],
    "华南战区": ["广东", "广西", "海南", "福建"],
    "西南战区": ["云南", "贵州", "四川", "重庆", "西藏"],
    "西北战区": ["陕西", "甘肃", "青海", "宁夏", "新疆"],
    "东北战区": ["黑龙江", "吉林", "辽宁", "内蒙古"],
    "华北战区": ["江苏", "山东", "山西", "河南"],
    "京冀战区": ["北京", "天津", "河北"],
    "两湖战区": ["湖南", "湖北"],
}

# 客户属性 -> 采购商细分类型 映射（右侧筛选用；可按实际业务调整）
CUSTOMER_TYPES = {
    "单体诊所": ["个体诊所", "公立医疗机构", "非公立医疗机构", "单体药店", "连锁特许经营"],
    "连锁总店": ["连锁总店"],
    "批发客户": ["批发企业"],
    "批零一体": ["批零一体"],   # 与客户细分类型“批零一体”映射（数据中暂无，待上传）
}

# 价格预警阈值：价格差异 = 近3周平均价 / ASP - 1，按绝对偏离度分级
# 绿 <1% ｜ 黄 1%~3% ｜ 橙 3%~5% ｜ 红 >5%
PRICE_ALERT = {"yellow": 0.01, "orange": 0.03, "red": 0.05}
# 近 N 周用于计算“近一周价格”
RECENT_WEEKS = 1

# 可按用户授权的“指标列”（管理员可逐列勾选）。key=内部字段，label=显示名。
FIELD_KEYS = ["gmv", "revenue", "gross_profit", "margin_rate", "sales_qty", "asp", "customers", "sku"]
FIELD_LABELS = {"gmv": "GMV", "revenue": "Rev", "gross_profit": "GM", "margin_rate": "GM%",
                "sales_qty": "销量", "asp": "ASP", "customers": "顾客数", "sku": "动销SKU"}

# ---- 演示用户。汇报时可在右上角“切换身份”实时演示不同权限。----
USERS = {
    "admin": {
        "password": "admin",
        "name": "黄锦中（管理员）",
        "role": "管理员 · 全部数据/全部字段",
        "scope": {"dept": None, "buyer": None, "province": None},
        "can_view_margin": True,
        "can_upload": True,
    },
    "south_mgr": {
        "password": "123456",
        "name": "集采二部经理",
        "role": "部门负责人 · 仅集采二部数据",
        "scope": {"dept": ["集采二部"], "buyer": None, "province": None},
        "can_view_margin": True,
        "can_upload": False,
    },
    "buyer_chen": {
        "password": "123456",
        "name": "贾贝（采购员）",
        "role": "采购员 · 仅本人业务",
        "scope": {"dept": None, "buyer": ["贾贝"], "province": None},
        "can_view_margin": True,
        "can_upload": False,
    },
    "east_analyst": {
        "password": "123456",
        "name": "二部地采分析岗（无毛利权限）",
        "role": "分析岗 · 二部地采 · 隐藏毛利",
        "scope": {"dept": ["二部地采"], "buyer": None, "province": None},
        "can_view_margin": False,
        "can_upload": False,
    },
    "gd_lead": {
        "password": "123456",
        "name": "广东区域负责人",
        "role": "区域负责人 · 仅广东省",
        "scope": {"dept": None, "buyer": None, "province": ["广东"]},
        "can_view_margin": True,
        "can_upload": False,
    },
}
