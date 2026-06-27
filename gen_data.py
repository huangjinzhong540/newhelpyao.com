# -*- coding: utf-8 -*-
"""生成符合24列结构的模拟数据 -> data/sample.xlsx
列结构与用户提供的表头完全一致，便于上传真实表时一键替换。
"""
import random
import os
import pandas as pd

random.seed(42)

OUT_DIR = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(OUT_DIR, exist_ok=True)

COLUMNS = [
    "出库-年", "出库-季", "出库-月", "出库-周", "业务模式", "标品主码", "BU",
    "采购商细分类型", "产品名称", "生产厂商_MP", "收货省份", "供应商ID",
    "供应商名称", "供给部门", "采购员姓名", "是否金标品", "JBP模式", "分析主码",
    "GMV", "Revenue", "GAAP毛利额(去税)", "顾客数", "销量", "使用返利余额金额",
]

业务模式 = ["自营", "POP", "FBP", "SOPL"]
BU = ["食品BU", "美妆BU", "家清BU", "母婴BU", "酒水BU"]
采购商细分 = ["大型连锁", "区域连锁", "单体门店", "电商", "批发商"]
厂商 = ["蒙牛", "伊利", "宝洁", "联合利华", "雀巢", "可口可乐", "农夫山泉", "海天", "金龙鱼", "立白"]
省份 = ["广东", "江苏", "浙江", "山东", "河南", "四川", "湖北", "河北", "福建", "湖南", "安徽", "北京", "上海"]
供给部门 = ["华南供给部", "华东供给部", "华北供给部", "华中供给部", "西南供给部"]
部门省份映射 = {
    "华南供给部": ["广东", "福建", "湖南"],
    "华东供给部": ["江苏", "浙江", "上海", "安徽"],
    "华北供给部": ["山东", "河北", "北京"],
    "华中供给部": ["河南", "湖北"],
    "西南供给部": ["四川"],
}
采购员 = {
    "华南供给部": ["陈志强", "林小婷"],
    "华东供给部": ["王建国", "周敏"],
    "华北供给部": ["李伟", "赵雪"],
    "华中供给部": ["刘洋"],
    "西南供给部": ["黄强"],
}
供应商名 = [f"{c}供应链有限公司" for c in
          ["鼎盛", "嘉禾", "万和", "天成", "百盛", "华润", "中粮", "正大", "新希望", "光明",
           "双汇", "三全", "思念", "汇源", "康师傅", "统一", "好丽友", "达利", "盼盼", "旺旺"]]
产品名 = ["纯牛奶250ml*24", "洗衣液3kg", "薯片大包装", "矿泉水550ml*24", "酱油1.8L",
        "食用油5L", "婴儿纸尿裤L码", "面膜10片装", "洗发水750ml", "饼干礼盒",
        "方便面整箱", "果汁1L*12", "啤酒330ml*24", "巧克力礼盒", "卫生纸18卷"]

rows = []
for _ in range(4000):
    dept = random.choice(供给部门)
    prov = random.choice(部门省份映射[dept])
    buyer = random.choice(采购员[dept])
    year = 2026
    quarter = random.randint(1, 2)
    month = random.choice([1, 2, 3] if quarter == 1 else [4, 5])
    week = random.randint((month - 1) * 4 + 1, month * 4)
    gmv = round(random.uniform(5000, 800000), 2)
    margin_rate = random.uniform(-0.02, 0.18)
    revenue = round(gmv * random.uniform(0.85, 0.99), 2)
    gross = round(revenue * margin_rate, 2)
    rows.append([
        year, f"Q{quarter}", month, f"W{week}", random.choice(业务模式),
        f"SP{random.randint(100000,999999)}", random.choice(BU),
        random.choice(采购商细分), random.choice(产品名), random.choice(厂商),
        prov, f"SUP{random.randint(1000,9999)}", random.choice(供应商名),
        dept, buyer, random.choice(["是", "否"]), random.choice(["JBP", "非JBP"]),
        f"AN{random.randint(10000,99999)}", gmv, revenue, gross,
        random.randint(1, 500), random.randint(10, 5000),
        round(random.uniform(0, 20000), 2),
    ])

df = pd.DataFrame(rows, columns=COLUMNS)
path = os.path.join(OUT_DIR, "sample.xlsx")
df.to_excel(path, index=False)
print(f"已生成 {len(df)} 行 -> {path}")
