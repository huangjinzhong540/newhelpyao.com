# -*- coding: utf-8 -*-
"""生成单文件离线预览：看板预览.html
数据、样式、SVG图表全部内嵌，双击即可打开，无需服务、无需联网。
模块：总览KPI / 产品名称分析 / 生产厂商分析 / 供应商分析 / 收货省份分析 / 价格监控看板。
"""
import os

BASE = os.path.dirname(os.path.abspath(__file__))
CSS = open(os.path.join(BASE, "static", "style.css"), encoding="utf-8").read()
DATA = open("/tmp/records.json", encoding="utf-8").read()

JS = r"""
const DATA = __DATA__;
const PALETTE=["#0176D3","#00A1E0","#032D60","#1B96FF","#57C4F0","#0B5CAB","#04844B","#9D7B3A","#5867E8","#B95EFF"];
const USERS={
 admin:{name:"黄锦中（管理员）",role:"管理员 · 全部数据/全部字段",scope:{},margin:true,upload:true},
 south_mgr:{name:"华南供给部经理",role:"部门负责人 · 仅华南",scope:{dept:["华南供给部"]},margin:true},
 buyer_chen:{name:"陈志强（采购员）",role:"采购员 · 仅本人业务",scope:{buyer:["陈志强"]},margin:true},
 east_analyst:{name:"华东分析岗（无毛利权限）",role:"分析岗 · 华东 · 隐藏毛利",scope:{dept:["华东供给部"]},margin:false},
 gd_lead:{name:"广东区域负责人",role:"区域负责人 · 仅广东省",scope:{prov:["广东"]},margin:true},
};
const DIM={pname:["产品名称分析","按产品名称拆解 GMV、单价与毛利表现"],
 mfr:["生产厂商分析","按生产厂商(MP)拆解经营结构与排名"],
 sup:["供应商分析","按供应商拆解贡献与盈利能力"],
 prov:["收货省份分析","按收货省份拆解区域分布"]};
let CUR="admin", TAB="overview", DIMK="pname", FIL={};

const fM=v=>v==null?"—":Math.abs(v)>=1e8?(v/1e8).toFixed(2)+" 亿":Math.abs(v)>=1e4?(v/1e4).toFixed(1)+" 万":(+v).toFixed(0);
const fP=v=>v==null?"—":(v*100).toFixed(1)+"%";
const fI=v=>(v==null?0:v).toLocaleString("zh-CN");

function scoped(){const sc=USERS[CUR].scope;return DATA.filter(r=>{
  if(sc.dept&&!sc.dept.includes(r.dept))return false;
  if(sc.buyer&&!sc.buyer.includes(r.buyer))return false;
  if(sc.prov&&!sc.prov.includes(r.prov))return false;return true;});}
function filtered(){let d=scoped();for(const k in FIL){if(FIL[k])d=d.filter(r=>String(r[k])===String(FIL[k]));}return d;}
function agg(rows,key){const m={};rows.forEach(r=>{const k=r[key];(m[k]=m[k]||{name:k,gmv:0,rev:0,gp:0,cust:0,qty:0});
  m[k].gmv+=r.gmv;m[k].rev+=r.rev;m[k].gp+=r.gp;m[k].cust+=r.cust;m[k].qty+=r.qty;});
  return Object.values(m).map(x=>({...x,mr:x.rev?x.gp/x.rev:0,up:x.qty?x.gmv/x.qty:0})).sort((a,b)=>b.gmv-a.gmv);}
function sumKpi(rows){const k={gmv:0,rev:0,gp:0,cust:0,qty:0,reb:0};
  rows.forEach(r=>{k.gmv+=r.gmv;k.rev+=r.rev;k.gp+=r.gp;k.cust+=r.cust;k.qty+=r.qty;k.reb+=r.reb;});
  k.mr=k.rev?k.gp/k.rev:0;return k;}
function series(rows,key){const m={};rows.forEach(r=>{const k=r[key];(m[k]=m[k]||{gmv:0,rev:0,gp:0,cust:0});
  m[k].gmv+=r.gmv;m[k].rev+=r.rev;m[k].gp+=r.gp;m[k].cust+=r.cust;});
  const ks=Object.keys(m).sort((a,b)=>a-b);
  return {labels:ks.map(k=>k+"月"),gmv:ks.map(k=>m[k].gmv),rev:ks.map(k=>m[k].rev),gp:ks.map(k=>m[k].gp),
    mr:ks.map(k=>m[k].rev?m[k].gp/m[k].rev:0)};}

/* ---------- SVG 图表（纯手写，无依赖） ---------- */
function svgLine(s,sets,fmt){
  const W=720,H=300,pl=58,pr=20,pt=22,pb=40,iw=W-pl-pr,ih=H-pt-pb;
  let max=-Infinity,min=0;sets.forEach(d=>d.data.forEach(v=>{max=Math.max(max,v);min=Math.min(min,v);}));
  if(max===min)max=min+1;const rng=max-min;
  const X=i=>pl+(s.labels.length<=1?iw/2:iw*i/(s.labels.length-1)),Y=v=>pt+ih*(1-(v-min)/rng);
  let g="";for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=max-rng*i/4;
    g+=`<line x1="${pl}" y1="${y}" x2="${W-pr}" y2="${y}" stroke="#EEF1F6"/>`;
    g+=`<text x="${pl-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#999">${fmt?fmt(val):fM(val)}</text>`;}
  s.labels.forEach((l,i)=>g+=`<text x="${X(i)}" y="${H-14}" text-anchor="middle" font-size="11" fill="#777">${l}</text>`);
  let leg="";sets.forEach(d=>{const pts=d.data.map((v,i)=>`${X(i)},${Y(v)}`).join(" ");
    if(d.fill)g+=`<polygon points="${X(0)},${Y(min)} ${pts} ${X(d.data.length-1)},${Y(min)}" fill="${d.color}" opacity="0.10"/>`;
    g+=`<polyline points="${pts}" fill="none" stroke="${d.color}" stroke-width="2.5"/>`;
    d.data.forEach((v,i)=>g+=`<circle cx="${X(i)}" cy="${Y(v)}" r="3" fill="${d.color}"/>`);
    leg+=`<span style="color:${d.color};font-weight:600;margin-right:14px">● ${d.label}</span>`;});
  return `<div style="font-size:12px;margin-bottom:4px">${leg}</div><svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`;
}
function svgBarH(items,color,fmt){
  const rowH=28,W=720,pl=140,pr=72,pt=8,H=pt*2+items.length*rowH,max=Math.max(...items.map(i=>i.val),1),iw=W-pl-pr;
  let g="";items.forEach((it,i)=>{const y=pt+i*rowH,w=iw*it.val/max;
    const nm=it.name.length>12?it.name.slice(0,11)+'…':it.name;
    g+=`<text x="${pl-8}" y="${y+rowH/2+4}" text-anchor="end" font-size="12" fill="#444">${nm}</text>`;
    g+=`<rect x="${pl}" y="${y+4}" width="${w}" height="${rowH-11}" rx="3" fill="${color}"/>`;
    g+=`<text x="${pl+w+6}" y="${y+rowH/2+4}" font-size="11" fill="#666">${fmt?fmt(it.val):fM(it.val)}</text>`;});
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`;
}
function svgDonut(items,colors){
  const tot=items.reduce((a,b)=>a+b.gmv,0)||1,cx=120,cy=120,r=90,ir=52;let a=-Math.PI/2,g="";
  items.forEach((it,i)=>{const ang=it.gmv/tot*2*Math.PI,a2=a+ang;
    const x1=cx+r*Math.cos(a),y1=cy+r*Math.sin(a),x2=cx+r*Math.cos(a2),y2=cy+r*Math.sin(a2);
    const xi1=cx+ir*Math.cos(a),yi1=cy+ir*Math.sin(a),xi2=cx+ir*Math.cos(a2),yi2=cy+ir*Math.sin(a2),big=ang>Math.PI?1:0;
    g+=`<path d="M${x1} ${y1} A${r} ${r} 0 ${big} 1 ${x2} ${y2} L${xi2} ${yi2} A${ir} ${ir} 0 ${big} 0 ${xi1} ${yi1} Z" fill="${colors[i%colors.length]}"/>`;a=a2;});
  let leg=items.map((it,i)=>`<div style="font-size:12px;margin:3px 0"><span style="display:inline-block;width:10px;height:10px;background:${colors[i%colors.length]};border-radius:2px;margin-right:6px"></span>${it.name} <b>${(it.gmv/tot*100).toFixed(1)}%</b></div>`).join("");
  return `<div style="display:flex;align-items:center;gap:18px;flex-wrap:wrap"><svg viewBox="0 0 240 240" style="width:200px;height:200px">${g}</svg><div>${leg}</div></div>`;
}
function tbl(rows,cm,ranked,price){
  let h=`<table class="tbl"><thead><tr>${ranked?'<th>#</th>':''}<th>名称</th><th class="num">GMV</th><th class="num">Revenue</th>${price?'<th class="num">平均单价</th>':''}${cm?'<th class="num">毛利额</th><th class="num">毛利率</th>':''}<th class="num">顾客数</th><th class="num">销量</th></tr></thead><tbody>`;
  h+=rows.map((r,i)=>`<tr>${ranked?`<td><span class="rank ${i<3?'top':''}">${i+1}</span></td>`:''}<td>${r.name}</td><td class="num">${fM(r.gmv)}</td><td class="num">${fM(r.rev)}</td>${price?`<td class="num">${r.up.toFixed(2)}</td>`:''}${cm?`<td class="num">${fM(r.gp)}</td><td class="num ${r.mr<0?'neg':'pos'}">${fP(r.mr)}</td>`:''}<td class="num">${fI(r.cust)}</td><td class="num">${fI(r.qty)}</td></tr>`).join("");
  return h+"</tbody></table>";
}

/* ---------- 渲染 ---------- */
function render(){
  const u=USERS[CUR],cm=u.margin,d=filtered();
  const sc=u.scope;let st=[];if(sc.dept)st.push("部门:"+sc.dept);if(sc.buyer)st.push("采购员:"+sc.buyer);if(sc.prov)st.push("省份:"+sc.prov);
  document.getElementById("scopeBadge").textContent="数据范围 "+(st.length?st.join(" · "):"全部");
  const mb=document.getElementById("marginBadge");mb.textContent="毛利权限 "+(cm?"✓":"✗");mb.className="badge"+(cm?"":" warn");
  document.getElementById("lockNote").classList.toggle("hidden",cm);
  document.getElementById("uploadBtn").style.display=u.upload?"":"none";
  let html="";
  if(TAB==="overview"){
    const k=sumKpi(d);
    const cards=[["GMV",fM(k.gmv),"元"],["Revenue",fM(k.rev),"元"],
      cm?["GAAP毛利额(去税)",fM(k.gp),"元"]:["GAAP毛利额(去税)",null],
      cm?["毛利率",fP(k.mr),""]:["毛利率",null],["顾客数",fI(k.cust),""],["销量",fI(k.qty),""]];
    html+=`<div class="page-head"><div><h2>总览 KPI</h2><div class="desc">核心经营指标与结构分布</div></div></div><div class="kpis">`;
    html+=cards.map(c=>c[1]==null?`<div class="kpi locked"><div class="label">${c[0]}</div><div class="val">🔒 无权限</div></div>`:`<div class="kpi"><div class="label">${c[0]}</div><div class="val">${c[1]}<span class="unit">${c[2]}</span></div></div>`).join("")+`</div>`;
    const sm=series(d,"m");const sets=[{label:"GMV",data:sm.gmv,color:PALETTE[0],fill:true},{label:"Revenue",data:sm.rev,color:PALETTE[1]}];
    if(cm)sets.push({label:"毛利额",data:sm.gp,color:PALETTE[6]});
    html+=`<div class="grid g32"><div class="panel"><h3><span class="bar"></span>月度走势</h3>${svgLine(sm,sets)}</div>
      <div class="panel"><h3><span class="bar"></span>业务模式分布（GMV）</h3>${svgDonut(agg(d,"biz"),PALETTE)}</div></div>`;
    html+=`<div class="panel" style="margin-top:16px"><h3><span class="bar"></span>各 BU 经营概览</h3><div class="tbl-wrap">${tbl(agg(d,"bu"),cm)}</div></div>`;
  }
  else if(TAB==="analysis"){
    const meta=DIM[DIMK],rows=agg(d,DIMK),top=rows.slice(0,12);
    const byPrice=[...top].sort((a,b)=>b.up-a.up).slice(0,12);
    html+=`<div class="page-head"><div><h2>${meta[0]}</h2><div class="desc">${meta[1]}</div></div></div>`;
    html+=`<div class="grid two"><div class="panel"><h3><span class="bar"></span>GMV 排名 TOP</h3>${svgBarH(top.map(x=>({name:x.name,val:x.gmv})),PALETTE[0])}</div>
      <div class="panel"><h3><span class="bar"></span>平均单价 TOP</h3>${svgBarH(byPrice.map(x=>({name:x.name,val:x.up})),PALETTE[1],v=>v.toFixed(0)+"元")}</div></div>`;
    html+=`<div class="panel" style="margin-top:16px"><h3><span class="bar"></span>明细排名</h3><div class="tbl-wrap">${tbl(rows.slice(0,50),cm,true,true)}</div></div>`;
  }
  else if(TAB==="price"){
    const k=sumKpi(d),qty=k.qty,avg=qty?k.gmv/qty:0,sku=new Set(d.map(r=>r.pname)).size,ratio=k.gmv?k.reb/k.gmv:0;
    const cards=[["整体平均单价",avg.toFixed(2)+" 元"],["在售 SKU 数",fI(sku)],["使用返利金额",fM(k.reb)+" 元"],["返利占 GMV 比",fP(ratio)]];
    html+=`<div class="page-head"><div><h2>价格监控看板</h2><div class="desc">单价水平、月度走势与价格波动预警（单价 = GMV / 销量）</div></div></div><div class="kpis">`;
    html+=cards.map(c=>`<div class="kpi"><div class="label">${c[0]}</div><div class="val" style="font-size:21px">${c[1]}</div></div>`).join("")+`</div>`;
    const pr=agg(d,"pname"),top=pr.slice(0,12);
    const sm=series(d,"m");const upTrend={labels:sm.labels,_up:[]};
    // 月度平均单价
    const mm={};d.forEach(r=>{(mm[r.m]=mm[r.m]||{g:0,q:0});mm[r.m].g+=r.gmv;mm[r.m].q+=r.qty;});
    const mk=Object.keys(mm).sort((a,b)=>a-b);
    const upS={labels:mk.map(x=>x+"月"),up:mk.map(x=>mm[x].q?mm[x].g/mm[x].q:0)};
    html+=`<div class="grid two"><div class="panel"><h3><span class="bar"></span>各产品平均单价 TOP</h3>${svgBarH(top.map(x=>({name:x.name,val:x.up})),PALETTE[0],v=>v.toFixed(0)+"元")}</div>
      <div class="panel"><h3><span class="bar"></span>月度平均单价走势</h3>${svgLine(upS,[{label:"平均单价",data:upS.up,color:PALETTE[1],fill:true}],v=>v.toFixed(0)+"元")}</div></div>`;
    // 价格波动预警
    const pm={};d.forEach(r=>{const key=r.pname+"|"+r.m;(pm[key]=pm[key]||{p:r.pname,m:r.m,g:0,q:0});pm[key].g+=r.gmv;pm[key].q+=r.qty;});
    const byp={};Object.values(pm).forEach(x=>{(byp[x.p]=byp[x.p]||[]).push({m:x.m,up:x.q?x.g/x.q:0});});
    let alerts=[];for(const p in byp){const a=byp[p].sort((x,y)=>x.m-y.m);if(a.length<2)continue;
      const last=a[a.length-1],prev=a[a.length-2];if(prev.up<=0)continue;
      alerts.push({name:p,prev:prev.up,last:last.up,chg:(last.up-prev.up)/prev.up});}
    alerts.sort((a,b)=>Math.abs(b.chg)-Math.abs(a.chg));alerts=alerts.slice(0,12);
    let t=`<table class="tbl"><thead><tr><th>产品名称</th><th class="num">上月单价</th><th class="num">最近单价</th><th class="num">环比变化</th><th>状态</th></tr></thead><tbody>`;
    t+=alerts.map(a=>{const up=a.chg>=0,big=Math.abs(a.chg)>=0.15;
      return `<tr><td>${a.name}</td><td class="num">${a.prev.toFixed(2)}</td><td class="num">${a.last.toFixed(2)}</td><td class="num ${up?'neg':'pos'}">${up?'▲':'▼'} ${fP(Math.abs(a.chg))}</td><td>${big?`<span class="pill ${up?'warn':'ok'}">${up?'涨幅预警':'降幅明显'}</span>`:'<span class="pill">正常</span>'}</td></tr>`;}).join("");
    html+=`<div class="panel" style="margin-top:16px"><h3><span class="bar"></span>价格波动预警（最近月环比变化最大）</h3><div class="tbl-wrap">${t}</tbody></table></div></div>`;
  }
  document.getElementById("content").innerHTML=html;
}
function buildFilters(){
  const host=document.getElementById("filters");host.innerHTML="";const base=scoped();
  const opt=(key,label)=>{const vals=[...new Set(base.map(r=>r[key]))].sort();if(vals.length<=1)return;
    const s=document.createElement("select");s.innerHTML=`<option value="">${label}（全部）</option>`+vals.map(v=>`<option ${FIL[key]==v?'selected':''}>${v}</option>`).join("");
    s.onchange=()=>{FIL[key]=s.value;render();};host.appendChild(s);};
  opt("dept","供给部门");opt("prov","收货省份");opt("buyer","采购员");opt("bu","BU");opt("biz","业务模式");
  const c=document.createElement("span");c.className="clear";c.textContent="清除筛选";
  c.onclick=()=>{FIL={};buildFilters();render();};host.appendChild(c);
}
function init(){
  const sw=document.getElementById("idSwitch");
  sw.innerHTML=Object.entries(USERS).map(([k,v])=>`<option value="${k}">${v.name}</option>`).join("");
  sw.value=CUR;sw.onchange=()=>{CUR=sw.value;FIL={};buildFilters();render();};
  document.querySelectorAll(".nav-item").forEach(n=>n.onclick=()=>{
    document.querySelectorAll(".nav-item").forEach(x=>x.classList.remove("active"));n.classList.add("active");
    TAB=n.dataset.tab;if(n.dataset.dim)DIMK=n.dataset.dim;render();});
  document.getElementById("uploadBtn").onclick=()=>alert("演示版（离线单文件）不支持上传。\n如需上传 Excel 更新数据，请运行完整服务版：双击 run.command。");
  buildFilters();render();
}
init();
"""

JS = JS.replace("__DATA__", DATA)

HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>供给侧管理看板 · 离线预览</title>
<style>
__CSS__
.chart-box{height:auto}
.preview-tag{position:fixed;right:14px;bottom:12px;background:#032D60;color:#fff;font-size:11px;
  padding:5px 11px;border-radius:20px;opacity:.85;z-index:99}
</style></head>
<body>
<div class="topbar">
  <div class="logo">供给侧管理看板<span class="dot"> ●</span></div>
  <div class="spacer"></div>
  <div class="user">
    <span id="scopeBadge" class="badge"></span>
    <span id="marginBadge" class="badge"></span>
    <span>当前身份：</span>
    <select class="id-switch" id="idSwitch" title="切换演示身份"></select>
    <button class="icon-btn" id="uploadBtn">⬆ 上传数据</button>
  </div>
</div>
<div class="layout">
  <div class="side">
    <div class="grp">业务模块</div>
    <div class="nav-item active" data-tab="overview"><span class="ic">📊</span>总览 KPI</div>
    <div class="nav-item" data-tab="analysis" data-dim="pname"><span class="ic">📦</span>产品名称分析</div>
    <div class="nav-item" data-tab="analysis" data-dim="mfr"><span class="ic">🏭</span>生产厂商分析</div>
    <div class="nav-item" data-tab="analysis" data-dim="sup"><span class="ic">🤝</span>供应商分析</div>
    <div class="nav-item" data-tab="analysis" data-dim="prov"><span class="ic">🗺️</span>收货省份分析</div>
    <div class="nav-item" data-tab="price"><span class="ic">💰</span>价格监控看板</div>
  </div>
  <div class="main">
    <div class="filters" id="filters"></div>
    <div id="lockNote" class="lock-note hidden">🔒 当前身份无“毛利额 / 毛利率”查看权限，相关指标已按权限隐藏。</div>
    <div id="content"></div>
  </div>
</div>
<div class="preview-tag">离线预览版 · 模拟数据</div>
<script>
__JS__
</script>
</body></html>
"""

out = HTML.replace("__CSS__", CSS).replace("__JS__", JS)
path = os.path.join(BASE, "看板预览.html")
open(path, "w", encoding="utf-8").write(out)
print("已生成", path, "|", round(len(out) / 1024), "KB")
