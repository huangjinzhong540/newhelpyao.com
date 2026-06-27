// 供给侧管理看板 —— 前端逻辑（多选联动筛选 + 内置SVG图表）
const PALETTE = ["#0176D3","#00A1E0","#032D60","#1B96FF","#57C4F0","#0B5CAB","#04844B","#9D7B3A","#5867E8","#B95EFF"];
// 高对比度分类色板（用于收货省份，使各省颜色差异明显）
const PROV_PAL = ["#0176D3","#E8710A","#04844B","#D6336C","#7048E8","#0CA678","#F59F00","#E03131","#1098AD","#9C36B5"];
const DIM_META = {
  product:{title:"产品名称分析",desc:"按产品名称拆解 GMV、单价与毛利表现"},
  manufacturer:{title:"生产厂商分析",desc:"按生产厂商(MP)拆解经营结构与排名"},
  supplier:{title:"供应商分析",desc:"按供应商拆解贡献与盈利能力"},
  province:{title:"收货省份分析",desc:"按收货省份拆解区域分布"},
};
const FILTER_DEFS = [
  ["dept","供给部门"],["buyer","采购员姓名"],["biz_mode","业务模式"],
  ["jbp","JBP模式"],["product","产品名称"],["manufacturer","生产厂商"],
];
const LEVEL_LABEL = {red:"红色预警",orange:"橙色预警",yellow:"黄色预警",green:"正常"};
let ME=null, CURRENT_TAB="overview", CURRENT_DIM="product";
let FILTER_OPTS={}, SEL={}, APPLIED={};
const COMBO={};

const fmtMoney=v=>{if(v==null)return"—";if(Math.abs(v)>=1e8)return(v/1e8).toFixed(2)+" 亿";if(Math.abs(v)>=1e4)return(v/1e4).toFixed(1)+" 万";return(+v).toFixed(0);};
const fmtPct=v=>v==null?"—":(v*100).toFixed(1)+"%";
const fmtPct2=v=>v==null?"—":(v*100).toFixed(2)+"%";
const fmtInt=v=>(v==null?0:v).toLocaleString("zh-CN");
const fmtQty=v=>Math.abs(v)>=1e4?(v/1e4).toFixed(1)+"万":String(Math.round(v));
// 指标列级权限：用户 fields 未包含的指标列在前端隐藏（非指标列恒显示）
const METRIC_KEYS=new Set(["gmv","revenue","gross_profit","margin_rate","sales_qty","asp","customers","sku"]);
function fieldOn(k){return !ME||!ME.fields||!METRIC_KEYS.has(k)||ME.fields.includes(k);}
async function api(p){const r=await fetch(p);if(r.status===401){location.href="/static/login.html";return null;}return r.json();}

async function init(){
  ME=await api("/api/me"); if(!ME)return;
  const sw=document.getElementById("idSwitch");
  ME.demo_accounts.forEach(a=>{const o=document.createElement("option");o.value=a.username;o.textContent=a.name;sw.appendChild(o);});
  const CUR=ME.username||ME.demo_accounts.find(a=>a.name===ME.name)?.username||"";
  sw.value=CUR;
  sw.onchange=async()=>{const u=sw.value; if(u===CUR)return;
    const nm=sw.options[sw.selectedIndex]?sw.options[sw.selectedIndex].text:u;
    const p=prompt("切换到「"+nm+"」需要输入该账号的登录密码：");
    if(p==null){sw.value=CUR;return;}   // 取消则还原
    const r=await fetch("/api/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({username:u,password:p})});
    let j={}; try{j=await r.json();}catch(_){}
    if(r.ok&&j.ok){location.reload();}else{alert("密码错误，切换失败");sw.value=CUR;}};
  const scope=ME.scope;let st=[];
  if(scope.dept)st.push("部门:"+scope.dept.join("/"));
  if(scope.buyer)st.push("采购员:"+scope.buyer.join("/"));
  if(scope.province)st.push("省份:"+scope.province.join("/"));
  document.getElementById("scopeBadge").textContent=st.length?"数据范围 "+st.join(" · "):"数据范围 全部";
  const mb=document.getElementById("marginBadge");
  if(ME.can_view_margin){mb.textContent="毛利权限 ✓";}
  else{mb.textContent="毛利权限 ✗";mb.classList.add("warn");document.getElementById("lockNote").classList.remove("hidden");}
  if(!ME.can_upload)document.getElementById("uploadBtn").classList.add("hidden");
  buildFilters(); await refreshOptions(); bindNav();
  document.getElementById("btnQuery").onclick=applyQuery;
  document.getElementById("btnReset").onclick=resetQuery;
  document.addEventListener("click",e=>{if(!e.target.closest(".combo")&&!e.target.closest(".pnl-combo"))closeAllLists();});
  await buildSidebar();
  const ab=document.getElementById("adminBtn");
  if(ab){ if(ME.can_admin){ab.onclick=openAdmin;} else {ab.style.display="none";} }
  buildAiBox();
  loadOverview();
}

// ---------- 多选联动筛选 ----------
function buildFilters(){
  const host=document.getElementById("filters"); host.innerHTML="";
  FILTER_DEFS.forEach(([key,label])=>{
    SEL[key]=SEL[key]||[];
    const wrap=document.createElement("div"); wrap.className="combo"; wrap.dataset.key=key;
    wrap.innerHTML=`<label>${label}</label><div class="combo-field"><span class="chips"></span><input class="combo-input" placeholder="全部" autocomplete="off"></div><div class="combo-list hidden"></div>`;
    const field=wrap.querySelector(".combo-field"), input=wrap.querySelector(".combo-input"),
          chips=wrap.querySelector(".chips"), list=wrap.querySelector(".combo-list");
    COMBO[key]={wrap,field,input,chips,list};
    field.onclick=e=>{if(e.target.closest(".chip-x"))return; input.focus(); openList(key);};
    input.addEventListener("focus",()=>openList(key));
    input.addEventListener("input",()=>renderList(key));
    host.appendChild(wrap);
  });
}
async function refreshOptions(){ return _refreshOptions(); }
async function _refreshOptions(){
  const res=await fetch("/api/filter-options",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sel:SEL})});
  if(res.status===401){location.href="/static/login.html";return;}
  FILTER_OPTS=await res.json();
  // 修剪已选中但因上游变化而失效的值
  FILTER_DEFS.forEach(([key])=>{const set=new Set((FILTER_OPTS[key]||[]).map(String));
    SEL[key]=(SEL[key]||[]).filter(v=>set.has(String(v))); renderChips(key);});
}
function openList(key){closeAllLists(); renderList(key); COMBO[key].list.classList.remove("hidden");}
function closeAllLists(){document.querySelectorAll(".combo-list").forEach(l=>l.classList.add("hidden"));}
function renderChips(key){
  const sel=SEL[key]||[], c=COMBO[key].chips, inp=COMBO[key].input;
  c.innerHTML=sel.map(v=>`<span class="chip">${v}<span class="chip-x" data-v="${String(v).replace(/"/g,'&quot;')}">×</span></span>`).join("");
  inp.placeholder=sel.length?"":"全部";
  c.querySelectorAll(".chip-x").forEach(x=>x.onclick=ev=>{ev.stopPropagation();toggle(key,x.dataset.v);});
}
function renderList(key){
  const inp=COMBO[key].input, list=COMBO[key].list, sel=new Set((SEL[key]||[]).map(String));
  const q=(inp.value||"").trim().toLowerCase();
  let opts=FILTER_OPTS[key]||[]; if(q)opts=opts.filter(o=>String(o).toLowerCase().includes(q));
  const shown=opts.slice(0,50);
  let h=shown.map(o=>{const on=sel.has(String(o));
    return `<div class="opt ${on?'on':''}" data-v="${String(o).replace(/"/g,'&quot;')}"><i class="ckbox"></i><span class="opt-t">${o}</span></div>`;}).join("");
  if(!shown.length)h=`<div class="more">无匹配项</div>`;
  else if(opts.length>50)h+=`<div class="more">共 ${opts.length} 项，继续输入以缩小范围…</div>`;
  list.innerHTML=h;
  list.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();toggle(key,el.dataset.v);});
}
async function toggle(key,v){
  const arr=SEL[key]||(SEL[key]=[]); const i=arr.indexOf(v);
  if(i>=0)arr.splice(i,1); else arr.push(v);
  renderChips(key); await _refreshOptions();   // 联动刷新下游；下拉保持打开以便连续勾选
  if(!COMBO[key].list.classList.contains("hidden")) renderList(key);
}
function applyQuery(){
  APPLIED={}; FILTER_DEFS.forEach(([k])=>{if(SEL[k]&&SEL[k].length)APPLIED[k]=[...SEL[k]];});
  closeAllLists(); reloadCurrent();
}
async function resetQuery(){
  FILTER_DEFS.forEach(([k])=>{SEL[k]=[]; COMBO[k].input.value="";});
  APPLIED={}; await _refreshOptions(); closeAllLists(); reloadCurrent();
}
// 切换左侧模块时只重置顶部搜索栏（不跨模块同步）；右侧筛选栏保持不变
function resetTopFilters(){
  FILTER_DEFS.forEach(([k])=>{SEL[k]=[]; if(COMBO[k])COMBO[k].input.value=""; delete APPLIED[k]; renderChips(k);});
  closeAllLists(); _refreshOptions();
}
function qs(extra){
  const p=new URLSearchParams();
  for(const k in APPLIED){const v=APPLIED[k];
    if(Array.isArray(v))v.forEach(x=>p.append(k,x));
    else if(v!=null&&v!=="")p.set(k,v);}
  if(extra)for(const k in extra)p.set(k,extra[k]);
  const s=p.toString(); return s?("?"+s):"";
}

// ---------- 右侧筛选栏 ----------
let SIDE_OPTS=null;
async function buildSidebar(){
  SIDE_OPTS=await api("/api/side-options"); if(!SIDE_OPTS)return;
  const df=document.getElementById("dateFrom"), dt=document.getElementById("dateTo");
  if(SIDE_OPTS.month_min){df.min=dt.min=SIDE_OPTS.month_min; df.max=dt.max=SIDE_OPTS.month_max;}
  const chk=(g,v)=>`<label class="rb-check"><input type="checkbox" data-g="${g}" value="${String(v).replace(/"/g,'&quot;')}">${v}</label>`;
  document.getElementById("rbZones").innerHTML=Object.keys(SIDE_OPTS.war_zones).map(z=>chk("z",z)).join("");
  document.getElementById("rbProv").innerHTML=SIDE_OPTS.provinces.map(p=>chk("p",p)).join("");
  document.getElementById("rbCust").innerHTML=Object.keys(SIDE_OPTS.customer_types).map(c=>chk("c",c)).join("");
  document.getElementById("rbSub").innerHTML=SIDE_OPTS.buyer_types.map(s=>chk("s",s)).join("");
  // 战区 → 省份：勾选战区自动勾选其省份（取消则取消）
  document.querySelectorAll("#rbZones input[data-g='z']").forEach(z=>z.addEventListener("change",()=>{
    (SIDE_OPTS.war_zones[z.value]||[]).forEach(p=>{const pe=provInput(p); if(pe)pe.checked=z.checked;});
  }));
  // 省份 → 战区：某战区省份全部勾选时自动勾选该战区
  document.querySelectorAll("#rbProv input[data-g='p']").forEach(p=>p.addEventListener("change",syncZonesFromProv));
  // 客户属性 → 客户细分类型：勾选客户属性自动勾选其细分（取消则取消）
  document.querySelectorAll("#rbCust input[data-g='c']").forEach(c=>c.addEventListener("change",()=>{
    (SIDE_OPTS.customer_types[c.value]||[]).forEach(s=>{const se=subInput(s); if(se)se.checked=c.checked;});
  }));
  // 客户细分类型 → 客户属性：某属性的细分全部勾选时自动勾选该属性
  document.querySelectorAll("#rbSub input[data-g='s']").forEach(s=>s.addEventListener("change",syncCustFromSub));
  document.getElementById("sideQuery").onclick=sideQuery;
  document.getElementById("sideReset").onclick=sideReset;
}
function sideChecked(g){return [...document.querySelectorAll(`#rightbar input[data-g='${g}']:checked`)].map(i=>i.value);}
function provInput(p){return [...document.querySelectorAll("#rbProv input[data-g='p']")].find(i=>i.value===p);}
function syncZonesFromProv(){
  const checked=new Set(sideChecked("p"));
  document.querySelectorAll("#rbZones input[data-g='z']").forEach(z=>{
    const provs=SIDE_OPTS.war_zones[z.value]||[];
    z.checked = provs.length>0 && provs.every(p=>checked.has(p));
  });
}
function subInput(s){return [...document.querySelectorAll("#rbSub input[data-g='s']")].find(i=>i.value===s);}
function syncCustFromSub(){
  const checked=new Set(sideChecked("s"));
  document.querySelectorAll("#rbCust input[data-g='c']").forEach(c=>{
    const subs=SIDE_OPTS.customer_types[c.value]||[];
    c.checked = subs.length>0 && subs.every(s=>checked.has(s));
  });
}
function sideQuery(){
  const provSet=new Set(sideChecked("p"));
  sideChecked("z").forEach(z=>(SIDE_OPTS.war_zones[z]||[]).forEach(p=>provSet.add(p)));
  const btSet=new Set(sideChecked("s"));
  sideChecked("c").forEach(c=>(SIDE_OPTS.customer_types[c]||[]).forEach(b=>btSet.add(b)));
  const df=document.getElementById("dateFrom").value, dt=document.getElementById("dateTo").value;
  if(provSet.size)APPLIED.province=[...provSet]; else delete APPLIED.province;
  if(btSet.size)APPLIED.buyer_type=[...btSet]; else delete APPLIED.buyer_type;
  if(df)APPLIED.month_from=df; else delete APPLIED.month_from;
  if(dt)APPLIED.month_to=dt; else delete APPLIED.month_to;
  reloadCurrent();
}
function sideReset(){
  document.querySelectorAll("#rightbar input[type=checkbox]").forEach(i=>i.checked=false);
  document.getElementById("dateFrom").value=""; document.getElementById("dateTo").value="";
  ["province","buyer_type","month_from","month_to"].forEach(k=>delete APPLIED[k]);
  reloadCurrent();
}
// ---------- 管理员：用户与权限 ----------
let ADMIN_FIELDS=[], ADMIN_LABELS={};
function openAdmin(){document.getElementById("adminModal").classList.remove("hidden");loadAdmin();}
function closeAdmin(){document.getElementById("adminModal").classList.add("hidden");}
async function loadAdmin(){
  const msg=document.getElementById("adminMsg"); msg.textContent="";
  const d=await api("/api/admin/users"); if(!d)return;
  if(d.error){document.getElementById("adminTable").innerHTML='<div class="loading">'+d.error+'</div>';return;}
  ADMIN_FIELDS=d.field_keys||[]; ADMIN_LABELS=d.field_labels||{};
  renderAdminTable(d.users||[]);
}
function _av(v){return (v==null?'':String(v)).replace(/"/g,'&quot;');}
function adminRow(u){
  u=u||{}; const fset=new Set(u.fields||ADMIN_FIELDS);
  const inp=(k,v,w)=>`<td><input data-k="${k}" value="${_av(v)}" style="width:${w||84}px;padding:4px 6px;border:1px solid #C9C9C9;border-radius:5px;font-size:12px"></td>`;
  const chk=(k,on)=>`<td class="num"><input type="checkbox" data-k="${k}" ${on?'checked':''}></td>`;
  const fc=ADMIN_FIELDS.map(k=>chk("f_"+k,fset.has(k))).join("");
  return `<tr class="urow">${inp("username",u.username,86)}${inp("name",u.name,86)}${inp("password",u.password,76)}${inp("role",u.role,150)}${inp("dept",u.dept,84)}${inp("buyer",u.buyer,84)}${inp("province",u.province,72)}${fc}${chk("can_upload",u.can_upload)}${chk("can_admin",u.can_admin)}<td><span class="adel" style="color:#BA0517;cursor:pointer;font-size:12px">删除</span></td></tr>`;
}
function renderAdminTable(users){
  const fcols=ADMIN_FIELDS.map(k=>`<th class="num">${ADMIN_LABELS[k]||k}</th>`).join("");
  let h=`<table class="tbl admin-tbl"><thead><tr><th>用户名</th><th>姓名</th><th>密码</th><th>角色说明</th><th>供给部门</th><th>采购员</th><th>收货省份</th>${fcols}<th class="num">可上传</th><th class="num">可管理</th><th></th></tr></thead><tbody>`;
  h+=users.map(adminRow).join("")+`</tbody></table>`;
  document.getElementById("adminTable").innerHTML=h;
  bindAdminDel();
}
function bindAdminDel(){document.querySelectorAll("#adminTable .adel").forEach(s=>s.onclick=()=>s.closest("tr").remove());}
function adminAddUser(){
  const tb=document.querySelector("#adminTable tbody"); if(!tb)return;
  const tmp=document.createElement("tbody"); tmp.innerHTML=adminRow({fields:[...ADMIN_FIELDS]});
  tb.appendChild(tmp.firstElementChild); bindAdminDel();
}
async function saveAdmin(){
  const rows=[...document.querySelectorAll("#adminTable tr.urow")].map(tr=>{
    const o={fields:[]};
    tr.querySelectorAll("input").forEach(inp=>{const k=inp.dataset.k;
      if(inp.type==="checkbox"){ if(k.startsWith("f_")){if(inp.checked)o.fields.push(k.slice(2));} else o[k]=inp.checked; }
      else o[k]=inp.value;});
    return o;});
  const msg=document.getElementById("adminMsg"); msg.textContent="保存中…"; msg.style.color="#54698D";
  try{
    const r=await fetch("/api/admin/users",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({users:rows})});
    let j={}; try{j=await r.json();}catch(_){}
    if(r.ok&&j.ok){
      msg.innerHTML='<span style="color:#2E844A">✓ 已保存并锁定（共 '+j.count+' 个用户）。涉及当前账号的权限改动将在刷新后生效。</span>';
      document.querySelectorAll("#adminTable input").forEach(i=>i.disabled=true);
      document.querySelectorAll("#adminTable .adel").forEach(s=>s.style.display="none");
    }else{msg.innerHTML='<span style="color:#BA0517">✗ '+((j.error||"保存失败")+"").replace(/</g,"&lt;")+'</span>';}
  }catch(e){msg.innerHTML='<span style="color:#BA0517">✗ 网络错误：'+esc(String(e))+'</span>';}
}

// ---------- 导航 ----------
function bindNav(){
  document.querySelectorAll(".nav-item").forEach(n=>{
    n.onclick=()=>{
      document.querySelectorAll(".nav-item").forEach(x=>x.classList.remove("active"));n.classList.add("active");
      CURRENT_TAB=n.dataset.tab; if(n.dataset.dim)CURRENT_DIM=n.dataset.dim;
      ["overview","analysis","price","pnl","inventory"].forEach(t=>document.getElementById("tab-"+t).classList.toggle("hidden",t!==CURRENT_TAB));
      const indep=(CURRENT_TAB==="pnl"||CURRENT_TAB==="inventory");
      const fb=document.querySelector(".filterbar"); if(fb)fb.style.display=indep?"none":"";
      const rb=document.getElementById("rightbar"); if(rb)rb.style.display=(CURRENT_TAB==="inventory")?"none":"";
      resetTopFilters();   // 顶部搜索栏在模块间不同步，切换即重置
      reloadCurrent();
    };
  });
}
function reloadCurrent(){({overview:loadOverview,analysis:()=>loadAnalysis(CURRENT_DIM),price:loadPrice,pnl:loadPnl,inventory:loadInventory})[CURRENT_TAB]();}

// ---------- 总览 KPI ----------
async function loadOverview(){
  const d=await api("/api/overview"+qs()); if(!d)return; const cm=d.can_margin;
  // 1) 部门汇总：每个部门一张卡片，卡内按业务类别(自营备货/JBP3.0/JBP1.0/MP[/其它]/TOTAL)分行
  if(!d.summary.length){
    document.getElementById("ovSummary").innerHTML='<div class="panel"><div class="loading">暂无数据（请调整筛选条件）</div></div>';
  }else{
    const COLS=[["sales_qty","销量",r=>fmtInt(r.qty)],["gmv","GMV",r=>fmtMoney(r.gmv)],["revenue","Rev",r=>fmtMoney(r.revenue)]];
    if(cm)COLS.push(["gross_profit","GM",r=>fmtMoney(r.gm)],["margin_rate","GM%",r=>fmtPct2(r.gm_rate)]);
    COLS.push(["asp","ASP",r=>(r.asp||0).toFixed(2)],["sku","动销SKU",r=>fmtInt(r.sku)]);
    const cols=COLS.filter(c=>fieldOn(c[0]));
    const cards=d.summary.map((b,i)=>{
      const head=`<th>${b.name}</th>`+cols.map(c=>`<th class="num">${c[1]}</th>`).join("");
      const body=(b.rows||[]).map(r=>`<tr class="${r.cat==='TOTAL'?'total':''}"><td>${r.cat}</td>`+
        cols.map(c=>`<td class="num ${(c[0]==='margin_rate'&&r.gm_rate<0)?'neg':''}">${c[2](r)}</td>`).join("")+`</tr>`).join("");
      return `<div class="panel sum-c${i%3}"><table class="tbl"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
    }).join("");
    document.getElementById("ovSummary").innerHTML='<div class="cat-summary">'+cards+'</div>';
  }

  // 2) 月度趋势：左 GMV柱+GM%线；右 销量柱+ASP线
  svgComboBarLine(document.getElementById("ovTrend"), d.trend.labels, {
    bars:{data:d.trend.gmv,color:"#0176D3",label:"GMV",fmt:fmtMoney},
    line:(cm&&d.trend.gm_rate)?{data:d.trend.gm_rate.map(x=>x*100),color:"#DD7A01",label:"GM%",fmt:v=>v.toFixed(1)+"%"}:null});
  svgComboBarLine(document.getElementById("ovTrend2"), d.trend.labels, {
    bars:{data:d.trend.qty,color:"#04844B",label:"销量",fmt:fmtQty},
    line:{data:d.trend.asp,color:"#DD7A01",label:"ASP",fmt:v=>v.toFixed(1)+"元"}});

  // 3) 收货省份：饼图 + 横向柱（同一面板）
  const prov=d.province_top10.map(p=>({name:p.name,val:p.gmv}));
  svgDonut(document.getElementById("ovProvPie"), prov, {colors:PROV_PAL,leaders:true});
  svgBarH(document.getElementById("ovProvBar"), prov, {colors:PROV_PAL,fmt:fmtMoney,rowH:38});

  // 3b) GM TOP15（产品）
  const gel=document.getElementById("ovGold");
  if(!cm){ gel.innerHTML='<div class="loading">🔒 无毛利权限，GM 不可见</div>'; }
  else if(!d.gold_top15||!d.gold_top15.length){ gel.innerHTML='<div class="loading">暂无数据</div>'; }
  else{
    let gh=`<table class="tbl gold-table"><thead><tr><th>#</th><th class="gw-prod">产品名称</th><th class="gw-dept">供给部门</th><th class="gw-buyer">采购员</th><th class="num">销量</th><th class="num">GMV</th><th class="num">GM</th><th class="num">GM%</th><th class="num">ASP</th></tr></thead><tbody>`;
    gh+=d.gold_top15.map((r,i)=>`<tr><td><span class="rank ${i<3?'top':''}">${i+1}</span></td><td class="gw-prod">${r.product}</td><td class="gw-dept">${r.dept}</td><td class="gw-buyer">${r.buyer}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.gmv)}</td><td class="num">${fmtMoney(r.gm)}</td><td class="num">${fmtPct(r.gm_rate)}</td><td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
    gel.innerHTML=gh+"</tbody></table>";
  }

  // 4) 价格监控
  document.getElementById("ovPmNote").innerHTML=
    `近一周：${(d.recent_weeks||[]).join(" / ")||"—"} ｜ 价格差异 = 近一周价格 ÷ ASP − 1（升序）｜ `+
    `<span class="pill green">&lt;1%</span> <span class="pill yellow">1~3%</span> <span class="pill orange">3~5%</span> <span class="pill red">&gt;5%</span>`;
  PM_EL_PRICE="ovPrice"; PM_EL_CNT="ovPmCounts";
  PM_ROWS=d.price_monitor||[]; PM_COUNTS=d.level_counts||{red:0,orange:0,yellow:0,green:0}; PM_CM=cm;
  PM_FILTER=null; PM_FILT={product:new Set(),manufacturer:new Set(),dept:new Set(),buyer:new Set()};
  renderPmCounts(); renderPmTable();
}

// 价格监控：计数按钮 + 点击筛选 + 列头搜索多选
let PM_ROWS=[], PM_COUNTS={}, PM_FILTER=null, PM_CM=false;
let PM_FILT={product:new Set(),manufacturer:new Set(),dept:new Set(),buyer:new Set()};
let PM_EL_PRICE="ovPrice", PM_EL_CNT="ovPmCounts";   // 渲染目标(总览/价格选项卡共用)
function renderPmCounts(){
  const order=[["green","绿色"],["yellow","黄色"],["orange","橙色"],["red","红色"]];
  const total=(PM_COUNTS.green||0)+(PM_COUNTS.yellow||0)+(PM_COUNTS.orange||0)+(PM_COUNTS.red||0);
  let h=order.map(([lv,nm])=>`<span class="pm-chip ${lv} ${PM_FILTER===lv?'active':''}" data-lv="${lv}">${nm} <b>${PM_COUNTS[lv]||0}</b></span>`).join("");
  h+=`<span class="pm-chip allc ${!PM_FILTER?'active':''}" data-lv="">全部 <b>${total}</b></span>`;
  const host=document.getElementById(PM_EL_CNT); host.innerHTML=h;
  host.querySelectorAll(".pm-chip").forEach(c=>c.onclick=()=>{
    PM_FILTER=c.dataset.lv||null; renderPmCounts(); renderPmTable();
    document.getElementById(PM_EL_PRICE).scrollIntoView({behavior:"smooth",block:"nearest"});
  });
}
function pmFiltered(){
  let rows=PM_FILTER?PM_ROWS.filter(r=>r.level===PM_FILTER):PM_ROWS;
  ["product","manufacturer","dept","buyer"].forEach(c=>{
    if(PM_FILT[c]&&PM_FILT[c].size)rows=rows.filter(r=>PM_FILT[c].has(r[c]));
  });
  return rows;
}
function pmColf(col,label){const n=PM_FILT[col].size;return `${label} <span class="colf ${n?'on':''}" data-col="${col}">▾${n?'('+n+')':''}</span>`;}
function renderPmTable(){
  const cm=PM_CM;
  let h=`<table class="tbl pm-table"><thead><tr><th class="cw-prod">${pmColf('product','产品名称')}</th><th class="cw-mfr">${pmColf('manufacturer','生产厂商')}</th><th class="cw-dept">${pmColf('dept','供给部门')}</th><th class="cw-buyer">${pmColf('buyer','采购员')}</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th><th class="num">近一周价格</th><th class="num">价格差异</th><th>预警</th></tr></thead><tbody id="${PM_EL_PRICE}Body"></tbody></table>`;
  document.getElementById(PM_EL_PRICE).innerHTML=h;
  renderPmBody();
  document.querySelectorAll("#"+PM_EL_PRICE+" .colf").forEach(s=>s.onclick=ev=>{ev.stopPropagation();openColFilter(s.dataset.col,s);});
}
function renderPmBody(){
  const cm=PM_CM, rows=pmFiltered();
  let b=rows.map(r=>{const up=r.diff>=0;
    return `<tr><td class="wrap cw-prod">${r.product}</td><td class="wrap cw-mfr">${r.manufacturer}</td><td class="cw-dept">${r.dept}</td><td class="cw-buyer">${r.buyer}</td>
      <td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gm)}</td><td class="num">${fmtPct(r.gm_rate)}</td>`:''}
      <td class="num">${r.asp.toFixed(2)}</td><td class="num">${r.recent?r.recent.toFixed(2):'无'}</td>
      <td class="num ${up?'neg':'pos'}">${r.recent?(up?'▲':'▼')+' '+fmtPct(Math.abs(r.diff)):'—'}</td>
      <td><span class="pill ${r.level}">${LEVEL_LABEL[r.level]}</span></td></tr>`;}).join("");
  if(!rows.length)b=`<tr><td colspan="12" class="loading">该筛选下暂无数据</td></tr>`;
  document.getElementById(PM_EL_PRICE+"Body").innerHTML=b;
}
function pmUpdateCaret(col){const s=document.querySelector(`#${PM_EL_PRICE} .colf[data-col='${col}']`);if(!s)return;const n=PM_FILT[col].size;s.className="colf"+(n?" on":"");s.innerHTML="▾"+(n?"("+n+")":"");}
function closeColFilter(){const d=document.getElementById("pmdrop");if(d)d.remove();}
function openColFilter(col,anchor){
  closeColFilter();
  const vals=[...new Set(PM_ROWS.map(r=>r[col]))].sort();
  const drop=document.createElement("div");drop.id="pmdrop";drop.className="combo-list pmdrop";
  const rc=anchor.getBoundingClientRect();
  drop.style.position="absolute";drop.style.left=(window.scrollX+rc.left)+"px";drop.style.top=(window.scrollY+rc.bottom+4)+"px";drop.style.width="270px";
  drop.innerHTML=`<div style="padding:6px 8px;border-bottom:1px solid #EEF1F6"><input class="pmsearch" placeholder="搜索并多选…" style="width:100%;padding:6px 8px;border:1px solid #C9C9C9;border-radius:6px;font-size:13px"></div><div class="pmopts" style="max-height:240px;overflow:auto"></div><div style="padding:6px 10px;text-align:right;border-top:1px solid #EEF1F6"><span class="pmclear" style="color:#0176D3;cursor:pointer;font-size:12px">清除本列筛选</span></div>`;
  document.body.appendChild(drop);
  const inp=drop.querySelector(".pmsearch");
  const draw=()=>{const q=inp.value.trim().toLowerCase();let o=vals;if(q)o=o.filter(v=>String(v).toLowerCase().includes(q));
    drop.querySelector(".pmopts").innerHTML=o.slice(0,80).map(v=>{const on=PM_FILT[col].has(v);return `<div class="opt ${on?'on':''}" data-v="${String(v).replace(/"/g,'&quot;')}">${on?'✓ ':''}${v}</div>`;}).join("")+(o.length>80?`<div class="more">共 ${o.length} 项，继续输入缩小范围…</div>`:"");
    drop.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();const v=el.dataset.v;PM_FILT[col].has(v)?PM_FILT[col].delete(v):PM_FILT[col].add(v);draw();renderPmBody();pmUpdateCaret(col);});
  };
  inp.addEventListener("input",draw);inp.addEventListener("click",e=>e.stopPropagation());
  drop.querySelector(".pmclear").onclick=ev=>{ev.stopPropagation();PM_FILT[col].clear();draw();renderPmBody();pmUpdateCaret(col);};
  drop.addEventListener("click",e=>e.stopPropagation());
  draw(); inp.focus();
  setTimeout(()=>document.addEventListener("click",closeColFilter,{once:true}),0);
}

// ---------- 维度分析（通用 · 可筛选表格引擎） ----------
// 通用可筛选表格：列头下拉(小方框多选) + 级联映射 + 可排序 + 可点击行联动
function Tbl(elId){
  const st={el:elId,rows:[],cols:[],f:{},sortKey:"gmv",sortDir:"desc",rank:true,maxh:360,onRow:null,selKey:null,sel:null,extra:null,onChange:null};
  const fcols=()=>st.cols.filter(c=>c.filter).map(c=>c.key);
  st.set=function(o){st.sel=null;st.onChange=null;Object.assign(st,o);st.f={};fcols().forEach(k=>st.f[k]=new Set());st.render();
    const nw=document.getElementById(st.el).querySelector(".tbl-wrap");if(nw)nw.scrollTop=0;};   // 换数据回到顶部
  st._base=function(except){let rs=st.rows.filter(r=>fcols().every(k=>{if(k===except)return true;const s=st.f[k];return !s.size||s.has(r[k]);}));if(st.extra)rs=rs.filter(st.extra);return rs;};
  st.view=function(){let rs=st._base();if(st.sortKey)rs=[...rs].sort((a,b)=>((a[st.sortKey]||0)-(b[st.sortKey]||0))*(st.sortDir==="asc"?1:-1));return rs;};
  st.render=function(){
    const rows=st.view();
    const th=st.cols.map(c=>{const lab=c.filter?`${c.label} <span class="colf ${st.f[c.key].size?'on':''}" data-k="${c.key}">▾${st.f[c.key].size?'('+st.f[c.key].size+')':''}</span>`:c.label;return `<th class="${c.num?'num':''}">${lab}</th>`;}).join("");
    let h=`<div class="tbl-wrap" style="max-height:${st.maxh}px"><table class="tbl prod-detail"><thead><tr>${st.rank?'<th>#</th>':''}${th}</tr></thead><tbody>`;
    if(!rows.length)h+=`<tr><td colspan="${st.cols.length+(st.rank?1:0)}" class="loading">该筛选下暂无数据</td></tr>`;
    else h+=rows.map((r,i)=>{const sel=st.selKey&&st.sel!=null&&r[st.selKey]===st.sel;
      const tds=st.cols.map(c=>{let v=c.fmt?c.fmt(r[c.key],r):(r[c.key]==null?'':r[c.key]);
        if(c.w)v=`<div class="cellw" style="max-width:${c.w}px">${v}</div>`;
        return `<td class="${c.num?'num':''} ${c.wrap?'wrap':''} ${c.cls?c.cls(r):''}">${v}</td>`;}).join("");
      return `<tr class="${st.onRow?'crow':''}${sel?' sel':''}" data-i="${i}">${st.rank?`<td><span class="rank ${i<3?'top':''}">${i+1}</span></td>`:''}${tds}</tr>`;}).join("");
    const host=document.getElementById(st.el);
    const prevw=host.querySelector(".tbl-wrap"); const sc=prevw?prevw.scrollTop:0;   // 保留滚动位置
    host.innerHTML=h+"</tbody></table></div>";
    const neww=host.querySelector(".tbl-wrap"); if(neww&&sc)neww.scrollTop=sc;
    host.querySelectorAll(".colf").forEach(s=>s.onclick=ev=>{ev.stopPropagation();st.openDrop(s.dataset.k,s);});
    if(st.onRow)host.querySelectorAll("tr.crow").forEach(tr=>tr.onclick=()=>st.onRow(rows[+tr.dataset.i]));
  };
  st.openDrop=function(col,anchor){
    closeProdDrop();
    const vals=[...new Set(st._base(col).map(r=>r[col]))].filter(v=>v!=null&&v!=="").sort();
    const drop=document.createElement("div");drop.id="proddrop";drop.className="combo-list pmdrop";
    const rc=anchor.getBoundingClientRect();
    drop.style.position="absolute";drop.style.left=(window.scrollX+rc.left)+"px";drop.style.top=(window.scrollY+rc.bottom+4)+"px";drop.style.width="270px";
    drop.innerHTML=`<div style="padding:6px 8px;border-bottom:1px solid #EEF1F6"><input class="pmsearch" placeholder="搜索并多选…" style="width:100%;padding:6px 8px;border:1px solid #C9C9C9;border-radius:6px;font-size:13px"></div><div class="pmopts" style="max-height:240px;overflow:auto"></div><div style="padding:6px 10px;text-align:right;border-top:1px solid #EEF1F6"><span class="pmclear" style="color:#0176D3;cursor:pointer;font-size:12px">清除本列筛选</span></div>`;
    document.body.appendChild(drop);
    const inp=drop.querySelector(".pmsearch");
    const draw=()=>{const q=inp.value.trim().toLowerCase();let o=vals;if(q)o=o.filter(v=>String(v).toLowerCase().includes(q));
      drop.querySelector(".pmopts").innerHTML=o.slice(0,80).map(v=>{const on=st.f[col].has(v);return `<div class="opt ${on?'on':''}" data-v="${String(v).replace(/"/g,'&quot;')}"><i class="ckbox"></i><span class="opt-t">${v}</span></div>`;}).join("")+(o.length>80?`<div class="more">共 ${o.length} 项，继续输入缩小范围…</div>`:"");
      drop.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();const v=el.dataset.v;st.f[col].has(v)?st.f[col].delete(v):st.f[col].add(v);draw();st.render();if(st.onChange)st.onChange();});};
    inp.addEventListener("input",draw);inp.addEventListener("click",e=>e.stopPropagation());
    drop.querySelector(".pmclear").onclick=ev=>{ev.stopPropagation();st.f[col].clear();draw();st.render();if(st.onChange)st.onChange();};
    drop.addEventListener("click",e=>e.stopPropagation());
    draw();inp.focus();setTimeout(()=>document.addEventListener("click",closeProdDrop,{once:true}),0);
  };
  return st;
}
function aggProdMfr(rows){const m={};rows.forEach(r=>{const k=r.product+""+r.manufacturer;
  const a=m[k]||(m[k]={product:r.product,manufacturer:r.manufacturer,sales_qty:0,gmv:0,gross_profit:0,revenue:0});
  a.sales_qty+=r.sales_qty;a.gmv+=r.gmv;a.gross_profit+=(r.gross_profit||0);a.revenue+=(r.revenue||0);});
  return Object.values(m).map(a=>({...a,margin_rate:a.revenue?a.gross_profit/a.revenue:0,asp:a.sales_qty?a.gmv/a.sales_qty:0}));}
const AN_L=Tbl("anGmv"), AN_R=Tbl("anPrice"), AN_D=Tbl("anTable");

async function loadAnalysis(dim){
  const m=DIM_META[dim]; document.getElementById("anTitle").textContent=m.title; document.getElementById("anDesc").textContent=m.desc;
  const d=await api("/api/analysis"+qs({dim})); if(!d)return; const cm=ME.can_view_margin;
  const t1=document.getElementById("anGmvTitle"),t2=document.getElementById("anPriceTitle");
  const CT={
    product:{key:"product",label:"产品名称",wrap:true,filter:true},
    manufacturer:{key:"manufacturer",label:"生产厂商",wrap:true,filter:true},
    supplier:{key:"supplier",label:"供应商名称",wrap:true,filter:true},
    dept:{key:"dept",label:"供给部门",filter:true},
    buyer:{key:"buyer",label:"采购员",filter:true},
  };
  const num=(withShare,withCust,withRev)=>{const c=[{key:"sales_qty",label:"销量",num:true,fmt:fmtInt},{key:"gmv",label:"GMV",num:true,fmt:fmtMoney}];
    if(withRev)c.push({key:"revenue",label:"Rev",num:true,fmt:fmtMoney});
    if(cm)c.push({key:"gross_profit",label:"GM",num:true,fmt:fmtMoney},{key:"margin_rate",label:"GM%",num:true,fmt:fmtPct,cls:r=>r.margin_rate<0?"neg":"pos"});
    if(withShare)c.push({key:"gmv_share",label:"GMV占比(部门)",num:true,fmt:fmtPct});
    if(withCust)c.push({key:"customers",label:"顾客数",num:true,fmt:fmtInt});
    c.push({key:"asp",label:"ASP",num:true,fmt:v=>(v||0).toFixed(2)});return c.filter(col=>fieldOn(col.key));};

  if(dim==="product"){
    t1.textContent="产品明细（GMV 降序）"; t2.textContent="产品明细（GMV 升序）";
    CT.product.w=200; CT.manufacturer.w=180;   // 产品/厂商列定宽换行(约3/4)，其余自适应
    const cols=[CT.product,CT.manufacturer,CT.dept,CT.buyer,...num(false,false)];
    AN_L.set({rows:d.detail||[],cols,sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    AN_R.set({rows:d.detail||[],cols,sortKey:"gmv",sortDir:"asc",onRow:null,selKey:null,extra:null});
    AN_D.set({rows:d.detail||[],cols:[CT.product,CT.manufacturer,CT.dept,CT.buyer,...num(true,true)],sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    return;
  }
  if(dim==="manufacturer"){
    t1.textContent="生产厂商 × 供给部门（GMV降序）";
    CT.manufacturer.w=150; CT.product.w=200;   // 厂商列(左)、产品列(右)定宽换行(约2/3)，其余自适应
    const rcols=[CT.product,CT.dept,CT.buyer,...num(false,false)];
    const setRight=async()=>{
      t2.textContent=AN_L.sel?`产品明细 · ${AN_L.sel}（GMV降序）`:"产品明细（点击左侧厂商联动 · GMV降序）";
      if(!AN_L.sel){AN_R.set({rows:d.detail||[],cols:rcols,sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});return;}
      document.getElementById("anPrice").innerHTML='<div class="loading">加载中…</div>';
      const dd=await api("/api/drill"+qs({col:"manufacturer",val:AN_L.sel}));
      AN_R.set({rows:(dd&&dd.rows)||[],cols:rcols,sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    };
    const syncL=()=>{const ents=[...new Set(AN_L.view().map(r=>r.manufacturer))];
      if(AN_L.sel&&!ents.includes(AN_L.sel))AN_L.sel=null;
      if(ents.length===1)AN_L.sel=ents[0];
      AN_L.render();setRight();};
    AN_L.set({rows:d.mfr_dept||[],cols:[CT.manufacturer,CT.dept,...num(false,false)],sortKey:"gmv",sortDir:"desc",
      selKey:"manufacturer",extra:null,onChange:syncL,
      onRow:r=>{AN_L.sel=(AN_L.sel===r.manufacturer)?null:r.manufacturer;AN_L.render();setRight();}});
    setRight();
    AN_D.set({rows:d.detail||[],cols:[CT.product,CT.manufacturer,CT.dept,CT.buyer,...num(true,true,true)],sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    return;
  }
  if(dim==="supplier"){
    t1.textContent="供应商排名（GMV降序）";
    CT.product.w=190; CT.manufacturer.w=170; CT.supplier.w=160;   // 产品/厂商/供应商列定宽换行(约2/3)，其余自适应
    const supL={key:"supplier",label:"供应商",wrap:true,filter:true,w:160};
    const rcols=[CT.product,CT.manufacturer,...num(false,false)];
    const setRight=async()=>{
      t2.textContent=AN_L.sel?`产品明细 · ${AN_L.sel}（GMV降序）`:"产品明细（点击左侧供应商联动 · GMV降序）";
      if(!AN_L.sel){AN_R.set({rows:aggProdMfr(d.detail||[]),cols:rcols,sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});return;}
      document.getElementById("anPrice").innerHTML='<div class="loading">加载中…</div>';
      const dd=await api("/api/drill"+qs({col:"supplier_name",val:AN_L.sel}));
      AN_R.set({rows:(dd&&dd.rows)||[],cols:rcols,sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    };
    const syncL=()=>{const ents=[...new Set(AN_L.view().map(r=>r.supplier))];
      if(AN_L.sel&&!ents.includes(AN_L.sel))AN_L.sel=null;
      if(ents.length===1)AN_L.sel=ents[0];
      AN_L.render();setRight();};
    AN_L.set({rows:d.sup_left||[],cols:[supL,...num(false,false)],sortKey:"gmv",sortDir:"desc",
      selKey:"supplier",extra:null,onChange:syncL,
      onRow:r=>{AN_L.sel=(AN_L.sel===r.supplier)?null:r.supplier;AN_L.render();setRight();}});
    setRight();
    AN_D.set({rows:d.detail||[],cols:[CT.product,CT.manufacturer,CT.supplier,CT.dept,CT.buyer,...num(false,false)],sortKey:"gmv",sortDir:"desc",onRow:null,selKey:null,extra:null});
    return;
  }
  // 收货省份等其它维度：保留原柱图
  t1.textContent="GMV 排名 TOP"; t2.textContent="平均单价 TOP";
  svgBarH(document.getElementById("anGmv"), d.top.map(x=>({name:x.name,val:x.gmv})), {color:PALETTE[0],fmt:fmtMoney});
  const byPrice=[...d.top].sort((a,b)=>b.unit_price-a.unit_price).slice(0,12);
  svgBarH(document.getElementById("anPrice"), byPrice.map(x=>({name:x.name,val:x.unit_price})), {color:PALETTE[1],fmt:v=>v.toFixed(0)+"元"});
  document.getElementById("anTable").innerHTML=tableHTML(d.ranking,cm,true,true);
}
// 生产厂商分析：左表(厂商×部门) 点击联动 右表(该厂商产品明细)
let MFR_DEPT=[], MFR_PRODUCTS=[], MFR_CM=false, MFR_SEL=null;
function renderMfrLeft(){
  const cm=MFR_CM, rows=MFR_DEPT;
  if(!rows.length){document.getElementById("anGmv").innerHTML='<div class="loading">暂无数据</div>';return;}
  let h=`<div class="tbl-wrap" style="max-height:360px"><table class="tbl prod-detail mfr-left"><thead><tr><th>生产厂商</th><th>供给部门</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr class="mfr-row${MFR_SEL===r.manufacturer?' sel':''}" data-m="${String(r.manufacturer).replace(/"/g,'&quot;')}"><td class="wrap">${r.manufacturer}</td><td>${r.dept}</td><td class="num">${fmtInt(r.sales_qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anGmv").innerHTML=h+"</tbody></table></div>";
  document.querySelectorAll("#anGmv .mfr-row").forEach(tr=>tr.onclick=()=>{
    MFR_SEL=(MFR_SEL===tr.dataset.m)?null:tr.dataset.m; renderMfrLeft(); renderMfrRight();});
}
function renderMfrRight(){
  const cm=MFR_CM;
  let rows=MFR_SEL?MFR_PRODUCTS.filter(r=>r.manufacturer===MFR_SEL):MFR_PRODUCTS;
  rows=[...rows].sort((a,b)=>b.gmv-a.gmv);
  const cap=document.getElementById("anPriceTitle");
  if(cap)cap.textContent=MFR_SEL?`产品明细 · ${MFR_SEL}（GMV降序）`:"产品明细（点击左侧厂商联动 · GMV降序）";
  if(!rows.length){document.getElementById("anPrice").innerHTML='<div class="loading">暂无数据</div>';return;}
  let h=`<div class="tbl-wrap" style="max-height:360px"><table class="tbl prod-detail"><thead><tr><th>产品名称</th><th>供给部门</th><th>采购员</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td class="wrap">${r.product}</td><td>${r.dept}</td><td>${r.buyer}</td><td class="num">${fmtInt(r.sales_qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anPrice").innerHTML=h+"</tbody></table></div>";
}

// 供应商分析：左表(供应商) 点击联动 右表(该供应商产品×厂商明细)
let SUP_LEFT=[],SUP_DETAIL=[],SUP_CM=false,SUP_SEL=null;
function renderSupLeft(){
  const cm=SUP_CM, rows=SUP_LEFT;
  if(!rows.length){document.getElementById("anGmv").innerHTML='<div class="loading">暂无数据</div>';return;}
  let h=`<div class="tbl-wrap" style="max-height:360px"><table class="tbl prod-detail mfr-left"><thead><tr><th>供应商</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr class="mfr-row${SUP_SEL===r.supplier?' sel':''}" data-m="${String(r.supplier).replace(/"/g,'&quot;')}"><td class="wrap">${r.supplier}</td><td class="num">${fmtInt(r.sales_qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anGmv").innerHTML=h+"</tbody></table></div>";
  document.querySelectorAll("#anGmv .mfr-row").forEach(tr=>tr.onclick=()=>{
    SUP_SEL=(SUP_SEL===tr.dataset.m)?null:tr.dataset.m; renderSupLeft(); renderSupRight();});
}
function renderSupRight(){
  const cm=SUP_CM;
  const src=SUP_SEL?SUP_DETAIL.filter(r=>r.supplier===SUP_SEL):SUP_DETAIL;
  const m={};   // 按 产品+厂商 聚合
  src.forEach(r=>{const k=r.product+""+r.manufacturer;
    const a=m[k]||(m[k]={product:r.product,manufacturer:r.manufacturer,qty:0,gmv:0,gp:0,rev:0});
    a.qty+=r.sales_qty;a.gmv+=r.gmv;a.gp+=(r.gross_profit||0);a.rev+=(r.revenue||0);});
  const rows=Object.values(m).sort((a,b)=>b.gmv-a.gmv);
  const cap=document.getElementById("anPriceTitle");
  if(cap)cap.textContent=SUP_SEL?`产品明细 · ${SUP_SEL}（GMV降序）`:"产品明细（点击左侧供应商联动 · GMV降序）";
  if(!rows.length){document.getElementById("anPrice").innerHTML='<div class="loading">暂无数据</div>';return;}
  let h=`<div class="tbl-wrap" style="max-height:360px"><table class="tbl prod-detail"><thead><tr><th>产品名称</th><th>生产厂商</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td class="wrap">${r.product}</td><td class="wrap">${r.manufacturer}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gp)}</td><td class="num ${r.rev&&r.gp/r.rev<0?'neg':'pos'}">${fmtPct(r.rev?r.gp/r.rev:0)}</td>`:''}<td class="num">${(r.qty?r.gmv/r.qty:0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anPrice").innerHTML=h+"</tbody></table></div>";
}
// 供应商明细排名：5列级联筛选（产品/厂商/供应商/部门/采购员）
let SUP_TBL=[], SUP_F={};
const SUP_COLS=[["product","产品名称"],["manufacturer","生产厂商"],["supplier","供应商名称"],["dept","供给部门"],["buyer","采购员"]];
function loadSupDetail(rows,cm){SUP_TBL=rows;SUP_CM=cm;SUP_F={};SUP_COLS.forEach(c=>SUP_F[c[0]]=new Set());renderSupDetail();}
function supFiltered(except){return SUP_TBL.filter(r=>SUP_COLS.every(([c])=>{if(c===except)return true;const s=SUP_F[c];return !s.size||s.has(r[c]);}));}
function supColOptions(col){return [...new Set(supFiltered(col).map(r=>r[col]))].filter(v=>v!=null&&v!=="").sort();}
function renderSupDetail(){
  const cm=SUP_CM, rows=supFiltered();
  const cf=(col,label)=>{const n=SUP_F[col].size;return `${label} <span class="colf ${n?'on':''}" data-scol="${col}">▾${n?'('+n+')':''}</span>`;};
  let h=`<table class="tbl prod-detail"><thead><tr><th>#</th><th>${cf('product','产品名称')}</th><th>${cf('manufacturer','生产厂商')}</th><th>${cf('supplier','供应商名称')}</th><th>${cf('dept','供给部门')}</th><th>${cf('buyer','采购员')}</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">ASP</th></tr></thead><tbody>`;
  if(!rows.length)h+=`<tr><td colspan="${cm?11:9}" class="loading">该筛选下暂无数据</td></tr>`;
  else h+=rows.map((r,i)=>`<tr><td><span class="rank ${i<3?'top':''}">${i+1}</span></td><td class="wrap">${r.product}</td><td class="wrap">${r.manufacturer}</td><td class="wrap">${r.supplier}</td><td>${r.dept}</td><td>${r.buyer}</td><td class="num">${fmtInt(r.sales_qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anTable").innerHTML=h+"</tbody></table>";
  document.querySelectorAll("#anTable .colf").forEach(s=>s.onclick=ev=>{ev.stopPropagation();openSupColFilter(s.dataset.scol,s);});
}
function openSupColFilter(col,anchor){
  closeProdDrop();
  const vals=supColOptions(col);
  const drop=document.createElement("div");drop.id="proddrop";drop.className="combo-list pmdrop";
  const rc=anchor.getBoundingClientRect();
  drop.style.position="absolute";drop.style.left=(window.scrollX+rc.left)+"px";drop.style.top=(window.scrollY+rc.bottom+4)+"px";drop.style.width="270px";
  drop.innerHTML=`<div style="padding:6px 8px;border-bottom:1px solid #EEF1F6"><input class="pmsearch" placeholder="搜索并多选…" style="width:100%;padding:6px 8px;border:1px solid #C9C9C9;border-radius:6px;font-size:13px"></div><div class="pmopts" style="max-height:240px;overflow:auto"></div><div style="padding:6px 10px;text-align:right;border-top:1px solid #EEF1F6"><span class="pmclear" style="color:#0176D3;cursor:pointer;font-size:12px">清除本列筛选</span></div>`;
  document.body.appendChild(drop);
  const inp=drop.querySelector(".pmsearch");
  const draw=()=>{const q=inp.value.trim().toLowerCase();let o=vals;if(q)o=o.filter(v=>String(v).toLowerCase().includes(q));
    drop.querySelector(".pmopts").innerHTML=o.slice(0,80).map(v=>{const on=SUP_F[col].has(v);return `<div class="opt ${on?'on':''}" data-v="${String(v).replace(/"/g,'&quot;')}"><i class="ckbox"></i><span class="opt-t">${v}</span></div>`;}).join("")+(o.length>80?`<div class="more">共 ${o.length} 项，继续输入缩小范围…</div>`:"");
    drop.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();const v=el.dataset.v;SUP_F[col].has(v)?SUP_F[col].delete(v):SUP_F[col].add(v);draw();renderSupDetail();});};
  inp.addEventListener("input",draw);inp.addEventListener("click",e=>e.stopPropagation());
  drop.querySelector(".pmclear").onclick=ev=>{ev.stopPropagation();SUP_F[col].clear();draw();renderSupDetail();};
  drop.addEventListener("click",e=>e.stopPropagation());
  draw();inp.focus();
  setTimeout(()=>document.addEventListener("click",closeProdDrop,{once:true}),0);
}

// 明细排名：列头级联筛选（产品/厂商/部门/采购员，互相映射收窄）
let PROD_DETAIL=[], PROD_CM=false;
let PROD_F={product:new Set(),manufacturer:new Set(),dept:new Set(),buyer:new Set()};
const PROD_COLS=[["product","产品名称"],["manufacturer","生产厂商"],["dept","供给部门"],["buyer","采购员"]];
function prodFiltered(except){
  return PROD_DETAIL.filter(r=>PROD_COLS.every(([c])=>{
    if(c===except)return true;
    const s=PROD_F[c]; return !s.size||s.has(r[c]);
  }));
}
function prodColOptions(col){   // 选项来自“其它列已筛选后”的行 → 级联映射
  return [...new Set(prodFiltered(col).map(r=>r[col]))].filter(v=>v!=null&&v!=="").sort();
}
function renderProdDetail(){
  const cm=PROD_CM, rows=prodFiltered();
  const cf=(col,label)=>{const n=PROD_F[col].size;return `${label} <span class="colf ${n?'on':''}" data-pcol="${col}">▾${n?'('+n+')':''}</span>`;};
  let h=`<table class="tbl prod-detail"><thead><tr><th>#</th><th>${cf('product','产品名称')}</th><th>${cf('manufacturer','生产厂商')}</th><th>${cf('dept','供给部门')}</th><th>${cf('buyer','采购员')}</th><th class="num">销量</th><th class="num">GMV</th>${cm?'<th class="num">GM</th><th class="num">GM%</th>':''}<th class="num">GMV占比(部门)</th><th class="num">顾客数</th><th class="num">ASP</th></tr></thead><tbody>`;
  if(!rows.length)h+=`<tr><td colspan="${cm?12:10}" class="loading">该筛选下暂无数据</td></tr>`;
  else h+=rows.map((r,i)=>`<tr><td><span class="rank ${i<3?'top':''}">${i+1}</span></td><td class="wrap">${r.product}</td><td class="wrap">${r.manufacturer}</td><td>${r.dept}</td><td>${r.buyer}</td><td class="num">${fmtInt(r.sales_qty)}</td><td class="num">${fmtMoney(r.gmv)}</td>${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${fmtPct(r.gmv_share)}</td><td class="num">${fmtInt(r.customers)}</td><td class="num">${(r.asp||0).toFixed(2)}</td></tr>`).join("");
  document.getElementById("anTable").innerHTML=h+"</tbody></table>";
  document.querySelectorAll("#anTable .colf").forEach(s=>s.onclick=ev=>{ev.stopPropagation();openProdColFilter(s.dataset.pcol,s);});
}
function closeProdDrop(){const d=document.getElementById("proddrop");if(d)d.remove();}
function openProdColFilter(col,anchor){
  closeProdDrop();
  const vals=prodColOptions(col);
  const drop=document.createElement("div");drop.id="proddrop";drop.className="combo-list pmdrop";
  const rc=anchor.getBoundingClientRect();
  drop.style.position="absolute";drop.style.left=(window.scrollX+rc.left)+"px";drop.style.top=(window.scrollY+rc.bottom+4)+"px";drop.style.width="270px";
  drop.innerHTML=`<div style="padding:6px 8px;border-bottom:1px solid #EEF1F6"><input class="pmsearch" placeholder="搜索并多选…" style="width:100%;padding:6px 8px;border:1px solid #C9C9C9;border-radius:6px;font-size:13px"></div><div class="pmopts" style="max-height:240px;overflow:auto"></div><div style="padding:6px 10px;text-align:right;border-top:1px solid #EEF1F6"><span class="pmclear" style="color:#0176D3;cursor:pointer;font-size:12px">清除本列筛选</span></div>`;
  document.body.appendChild(drop);
  const inp=drop.querySelector(".pmsearch");
  const draw=()=>{const q=inp.value.trim().toLowerCase();let o=vals;if(q)o=o.filter(v=>String(v).toLowerCase().includes(q));
    drop.querySelector(".pmopts").innerHTML=o.slice(0,80).map(v=>{const on=PROD_F[col].has(v);return `<div class="opt ${on?'on':''}" data-v="${String(v).replace(/"/g,'&quot;')}"><i class="ckbox"></i><span class="opt-t">${v}</span></div>`;}).join("")+(o.length>80?`<div class="more">共 ${o.length} 项，继续输入缩小范围…</div>`:"");
    drop.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();const v=el.dataset.v;PROD_F[col].has(v)?PROD_F[col].delete(v):PROD_F[col].add(v);draw();renderProdDetail();});
  };
  inp.addEventListener("input",draw);inp.addEventListener("click",e=>e.stopPropagation());
  drop.querySelector(".pmclear").onclick=ev=>{ev.stopPropagation();PROD_F[col].clear();draw();renderProdDetail();};
  drop.addEventListener("click",e=>e.stopPropagation());
  draw();inp.focus();
  setTimeout(()=>document.addEventListener("click",closeProdDrop,{once:true}),0);
}

// ---------- PNL 财务分析：ASP区间 × 采购维度 ----------
let PNL_DATA=null, PNL_SEL=new Set(), PNL_DEPT="", PNL_BUYER="", PNL_DIM=1;
let PNL_DET={dept:"",buyer:"",band:""}, PNL_DET_STATUS="", PNL2_DEPT="", PNL2_BUYER="";
const PNL_STATUSES=["低毛利","中毛利","重点品","核心品","高毛品"];
const PNL_ST_CLASS={"低毛利":"st-low","中毛利":"st-mid","重点品":"st-key","核心品":"st-core","高毛品":"st-high"};
// GM% 分级：<3% 低毛利 / 3~6% 中毛利 / 6~10% 重点品 / 10~15% 核心品 / ≥15% 高毛品
function pnlStatus(r){r=r||0;
  if(r<0.03)return["st-low","低毛利"]; if(r<0.06)return["st-mid","中毛利"];
  if(r<0.10)return["st-key","重点品"]; if(r<0.15)return["st-core","核心品"]; return["st-high","高毛品"];}
function pnlDetFiltered(det){return det.filter(r=>
  (!PNL_DET.dept||r.dept===PNL_DET.dept)&&(!PNL_DET.buyer||r.buyer===PNL_DET.buyer)&&
  (!PNL_DET.band||r.band===PNL_DET.band)&&
  (!PNL_DET_STATUS||(PNL_DATA.can_margin&&pnlStatus(r.gm_rate)[1]===PNL_DET_STATUS)));}
function openPickDrop(values,current,anchor,onSelect){
  closeColFilter();
  const drop=document.createElement("div");drop.id="pmdrop";drop.className="combo-list pmdrop";
  const rc=anchor.getBoundingClientRect();
  drop.style.position="absolute";drop.style.left=(window.scrollX+rc.left)+"px";drop.style.top=(window.scrollY+rc.bottom+4)+"px";drop.style.width="200px";
  drop.innerHTML=`<div style="padding:6px 8px;border-bottom:1px solid #EEF1F6"><input class="pmsearch" placeholder="搜索…" style="width:100%;padding:6px 8px;border:1px solid #C9C9C9;border-radius:6px;font-size:13px"></div><div class="pmopts" style="max-height:240px;overflow:auto"></div>`;
  document.body.appendChild(drop);
  const inp=drop.querySelector(".pmsearch");
  const draw=()=>{const q=inp.value.trim().toLowerCase();const o=values.filter(v=>!q||String(v).toLowerCase().includes(q));
    drop.querySelector(".pmopts").innerHTML=`<div class="opt" data-v="">全部</div>`+o.slice(0,80).map(v=>`<div class="opt ${current===v?'on':''}" data-v="${String(v).replace(/"/g,'&quot;')}">${v}</div>`).join("");
    drop.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();const val=el.dataset.v;closeColFilter();onSelect(val);});};
  inp.addEventListener("input",draw);inp.addEventListener("click",e=>e.stopPropagation());drop.addEventListener("click",e=>e.stopPropagation());
  draw();inp.focus();
  setTimeout(()=>document.addEventListener("click",closeColFilter,{once:true}),0);
}
function openPnlDrop(col,anchor){
  const vals=[...new Set((PNL_DATA.detail||[]).map(r=>r[col]))].sort();
  openPickDrop(vals, PNL_DET[col], anchor, v=>{PNL_DET[col]=v; renderPnl();});
}
function pnlUrl(){const q=qs();const p=new URLSearchParams();
  if(PNL_DEPT)p.set("dept_sel",PNL_DEPT); if(PNL_BUYER)p.set("buyer_sel",PNL_BUYER);
  const e=p.toString(); return "/api/pnl"+q+(e?(q?"&":"?")+e:"");}
// 单选搜索式下拉
function makeSingleCombo(elId,options,value,placeholder,onChange){
  const host=document.getElementById(elId);
  host.innerHTML=`<input class="combo-input" placeholder="${placeholder}" autocomplete="off"><div class="combo-list hidden"></div>`;
  const inp=host.querySelector(".combo-input"), list=host.querySelector(".combo-list"); inp.value=value||"";
  const draw=()=>{const q=(inp.value||"").trim().toLowerCase();
    const opts=options.filter(o=>!q||String(o).toLowerCase().includes(q));
    let h=`<div class="opt" data-v="">${placeholder}</div>`+opts.slice(0,80).map(o=>`<div class="opt ${String(o)===value?'on':''}" data-v="${String(o).replace(/"/g,'&quot;')}">${o}</div>`).join("");
    if(opts.length>80)h+=`<div class="more">仅显示前80项，继续输入…</div>`;
    list.innerHTML=h;
    list.querySelectorAll(".opt").forEach(el=>el.onclick=ev=>{ev.stopPropagation();inp.value=el.dataset.v;list.classList.add("hidden");onChange(el.dataset.v);});
  };
  inp.addEventListener("focus",()=>{draw();list.classList.remove("hidden");});
  inp.addEventListener("input",draw);
}
async function loadPnl(){
  const d=await api(pnlUrl()); if(!d)return; PNL_DATA=d;
  const order=d.band_order||[];
  if(PNL_SEL.size===0) order.forEach(n=>PNL_SEL.add(n));   // 默认全选
  // 供给部门 + 采购员（级联搜索式下拉）
  makeSingleCombo("pnlDept", d.depts||[], PNL_DEPT, "全部部门", v=>{PNL_DEPT=v; PNL_BUYER=""; loadPnl();});
  makeSingleCombo("pnlBuyer", d.buyers||[], PNL_BUYER, "全部采购员", v=>{PNL_BUYER=v; loadPnl();});
  // ASP阶段按钮
  const bh=document.getElementById("pnlBands");
  bh.innerHTML=order.map(n=>`<span class="pnl-band ${PNL_SEL.has(n)?'on':''}" data-n="${n}">${n}</span>`).join("");
  bh.querySelectorAll(".pnl-band").forEach(el=>el.onclick=()=>{const n=el.dataset.n;
    PNL_SEL.has(n)?PNL_SEL.delete(n):PNL_SEL.add(n); if(!PNL_SEL.size)PNL_SEL.add(n); renderPnl();});
  // 维度切换
  document.querySelectorAll(".pnl-tab").forEach(t=>t.onclick=()=>{
    PNL_DIM=+t.dataset.d;
    document.querySelectorAll(".pnl-tab").forEach(x=>x.classList.toggle("active",x===t));
    document.getElementById("pnlD1").classList.toggle("hidden",PNL_DIM!==1);
    document.getElementById("pnlD2").classList.toggle("hidden",PNL_DIM!==2);
    renderPnl();});
  renderPnl();
}
function renderPnl(){
  const d=PNL_DATA; if(!d)return; const cm=d.can_margin;
  if(PNL_DIM===2){ // 维度二矩阵：列头(供给部门/采购员)搜索式下拉 + ASP区间（GMV万元 + GM%）
    const order=d.band_order||[];
    const sub=v=>cm?`<div style="font-size:11px;color:#54698D">${fmtPct(v)}</div>`:'';
    const depts=[...new Set(d.dim2.map(r=>r.dept))].sort();
    const rows=d.dim2.filter(r=>(!PNL2_DEPT||r.dept===PNL2_DEPT)&&(!PNL2_BUYER||r.buyer===PNL2_BUYER));
    const cf=(c,v,label)=>`${label} <span class="colf ${v?'on':''}" data-c2="${c}">▾${v?'·'+v:''}</span>`;
    let h=`<table class="tbl pnl-matrix"><thead><tr><th>${cf('dept',PNL2_DEPT,'供给部门')}</th><th>${cf('buyer',PNL2_BUYER,'采购员')}</th>${order.map(n=>`<th class="num">${n}</th>`).join("")}<th class="num">合计</th></tr></thead><tbody>`;
    h+=rows.map(r=>`<tr><td>${r.dept}</td><td>${r.buyer}</td>${r.vals.map((v,i)=>`<td class="num">${(v/1e4).toFixed(0)}${cm?sub(r.gm_rate[i]):''}</td>`).join("")}<td class="num"><b>${(r.total/1e4).toFixed(0)}</b>${cm?sub(r.total_gm_rate):''}</td></tr>`).join("");
    if(!rows.length)h+=`<tr><td colspan="9" class="loading">暂无数据</td></tr>`;
    const mEl=document.getElementById("pnlMatrix"); mEl.innerHTML=h+"</tbody></table>";
    mEl.querySelector('[data-c2="dept"]').onclick=ev=>{ev.stopPropagation();openPickDrop(depts,PNL2_DEPT,ev.currentTarget,v=>{PNL2_DEPT=v;PNL2_BUYER="";renderPnl();});};
    const buyersOpt=d.dim2.filter(r=>!PNL2_DEPT||r.dept===PNL2_DEPT).map(r=>r.buyer).sort();
    mEl.querySelector('[data-c2="buyer"]').onclick=ev=>{ev.stopPropagation();openPickDrop(buyersOpt,PNL2_BUYER,ev.currentTarget,v=>{PNL2_BUYER=v;renderPnl();});};
    return;
  }
  const bands=(d.bands||[]).filter(b=>PNL_SEL.has(b.name));
  const tg=bands.reduce((s,b)=>s+b.gmv,0);
  const trev=cm?bands.reduce((s,b)=>s+(b.revenue||0),0):0;
  const tgm=cm?bands.reduce((s,b)=>s+(b.gm||0),0):0;
  const mil=v=>"¥"+(v/1e6).toFixed(0)+" 百万";
  // KPI：说明移到标题后，橙色；高度更紧凑
  const cards=[["总 GMV","全选区间合计",mil(tg)]];
  if(cm)cards.push(["总 GM","毛利润合计",mil(tgm)],["综合 GM%","加权平均毛利率",fmtPct(trev?tgm/trev:0)]);
  document.getElementById("pnlKpis").innerHTML=cards.map(c=>`<div class="kpi"><div class="label">${c[0]} <span style="color:#DD7A01">（${c[1]}）</span></div><div class="val">${c[2]}</div></div>`).join("");
  const labels=bands.map(b=>b.name);
  // 各ASP区间：GMV(柱,主轴) + GM(线,副轴)
  svgComboBarLine(document.getElementById("pnlBar"), labels, {
    bars:{data:bands.map(b=>b.gmv),color:"#1B96FF",label:"GMV",fmt:fmtMoney},
    line:cm?{data:bands.map(b=>b.gm||0),color:"#DD7A01",label:"GM",fmt:fmtMoney}:null});
  // 各ASP区间：销量(柱,主轴) + GM%(线,副轴)
  svgComboBarLine(document.getElementById("pnlLine"), labels, {
    bars:{data:bands.map(b=>b.qty),color:"#04844B",label:"销量",fmt:fmtQty},
    line:cm?{data:bands.map(b=>(b.gm_rate||0)*100),color:"#DD7A01",label:"GM%",fmt:v=>v.toFixed(1)+"%"}:null});
  // 状态色卡（点击筛选 / 跳转）
  const leg=document.getElementById("pnlLegend");
  if(cm){
    leg.innerHTML=PNL_STATUSES.map(s=>`<span class="stb ${PNL_ST_CLASS[s]} ${PNL_DET_STATUS===s?'active':''}" data-s="${s}">${s}</span>`).join("")+`<span class="stb stb-all ${!PNL_DET_STATUS?'active':''}" data-s="">全部</span>`;
    leg.querySelectorAll(".stb").forEach(el=>el.onclick=()=>{PNL_DET_STATUS=el.dataset.s||""; renderPnl();
      document.getElementById("pnlTable").scrollIntoView({behavior:"smooth",block:"nearest"});});
  } else leg.innerHTML="";
  // 明细：供给部门 × 采购员 × ASP区间（列头搜索式下拉 + 区间/状态筛选）
  const det=pnlDetFiltered((d.detail||[]).filter(r=>PNL_SEL.has(r.band)));
  const cf=(col,label)=>{const v=PNL_DET[col];return `${label} <span class="colf ${v?'on':''}" data-col="${col}">▾${v?'·'+v:''}</span>`;};
  let h=`<table class="tbl pnl-detail"><thead><tr><th>${cf('dept','供给部门')}</th><th>${cf('buyer','采购员')}</th><th>${cf('band','ASP区间')}</th><th class="num">销量</th><th class="num">销量占比</th><th class="num">GMV（万元）</th><th class="num">GMV占比</th>${cm?'<th class="num">GM（万元）</th><th class="num">GM%</th>':''}<th class="num">ASP</th>${cm?'<th>状态</th>':''}</tr></thead><tbody>`;
  h+=det.map(r=>{const st=cm?pnlStatus(r.gm_rate||0):null;
    return `<tr><td>${r.dept}</td><td>${r.buyer}</td><td>${r.band}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtPct(r.qty_share)}</td><td class="num">${(r.gmv/1e4).toFixed(0)}</td><td class="num">${fmtPct(r.gmv_share)}</td>${cm?`<td class="num">${(r.gm/1e4).toFixed(0)}</td><td class="num">${fmtPct(r.gm_rate)}</td>`:''}<td class="num">${(r.asp||0).toFixed(2)}</td>${cm?`<td><span class="stb ${st[0]}">${st[1]}</span></td>`:''}</tr>`;}).join("");
  if(!det.length)h+=`<tr><td colspan="11" class="loading">暂无数据</td></tr>`;
  document.getElementById("pnlTable").innerHTML=h+"</tbody></table>";
  document.querySelectorAll("#pnlTable .colf").forEach(s=>s.onclick=ev=>{ev.stopPropagation();openPnlDrop(s.dataset.col,s);});
  // 同步 ASP 阶段按钮高亮
  document.querySelectorAll("#pnlBands .pnl-band").forEach(el=>el.classList.toggle("on",PNL_SEL.has(el.dataset.n)));
}

// ---------- 价格监控看板（选项卡，按前缀渲染） ----------
const loadPrice=()=>loadPriceInto("pr");
async function loadPriceInto(p){
  const d=await api("/api/price"+qs()); if(!d)return; const cm=d.can_margin, k=d.kpi;
  // 关键 KPI：动销SKU数 / 总销量 / 总GMV / 总GM / GM% / ASP
  const cardsDef=[["gmv","总GMV",fmtMoney(k.gmv)+" 元"]];
  if(cm)cardsDef.push(["gross_profit","总GM",fmtMoney(k.gm)+" 元"],["margin_rate","GM%",fmtPct2(k.gm_rate)]);
  cardsDef.push(["sales_qty","总销量",fmtInt(k.qty)],["asp","ASP",(k.asp||0).toFixed(2)+" 元"],["sku","动销SKU数",fmtInt(k.sku_count)]);
  const cards=cardsDef.filter(c=>fieldOn(c[0])).map(c=>[c[1],c[2]]);
  const KC=["#0176D3","#00A1E0","#04844B","#DD7A01","#5867E8","#D6336C"];
  document.getElementById(p+"Kpis").innerHTML=cards.map((c,i)=>{const col=KC[i%KC.length];
    return `<div class="kpi" style="border-left-color:${col}"><div class="label">${c[0]}</div><div class="val" style="font-size:16px;color:${col}">${c[1]}</div></div>`;}).join("");
  // 分层销售趋势：左 GMV柱+GM%线；右 销量柱+ASP线
  const t=d.tiers;
  svgComboBarLine(document.getElementById(p+"TierGmv"), t.labels, {
    bars:{data:t.gmv,color:"#0176D3",label:"GMV",fmt:fmtMoney},
    line:(cm&&t.gm_rate)?{data:t.gm_rate.map(x=>x*100),color:"#DD7A01",label:"GM%",fmt:v=>v.toFixed(1)+"%"}:null});
  svgComboBarLine(document.getElementById(p+"TierQty"), t.labels, {
    bars:{data:t.qty,color:"#04844B",label:"销量",fmt:fmtQty},
    line:{data:t.asp,color:"#DD7A01",label:"ASP",fmt:v=>v.toFixed(1)+"元"}});
  // 价格监控面板（复用总览同款）
  PM_EL_PRICE=p+"Price"; PM_EL_CNT=p+"PmCounts";
  document.getElementById(p+"PmNote").innerHTML=
    `近一周：${(d.recent_weeks||[]).join(" / ")||"—"} ｜ 价格差异 = 近一周价格 ÷ ASP − 1（升序）｜ `+
    `<span class="pill green">&lt;1%</span> <span class="pill yellow">1~3%</span> <span class="pill orange">3~5%</span> <span class="pill red">&gt;5%</span>`;
  PM_ROWS=d.price_monitor||[]; PM_COUNTS=d.level_counts||{red:0,orange:0,yellow:0,green:0}; PM_CM=cm;
  PM_FILTER=null; PM_FILT={product:new Set(),manufacturer:new Set(),dept:new Set(),buyer:new Set()};
  renderPmCounts(); renderPmTable();
  // 价格(左轴·线 今年/去年) + 销量(右轴·柱 今年) 双轴趋势：整体(近20周·仅产品口径) / 集采二部 / 二部地采(近10周)
  const pt=d.price_trend;
  if(pt){
    const dual=(el,blk,lc,w)=>svgDualTrend(document.getElementById(el),blk.labels,
      [{label:"价格 今年",data:blk.price.this,color:lc},{label:"价格 去年同期",data:blk.price.last,color:"#9AA4B2"}],
      {label:"销量 今年",data:blk.qty.this,color:"#1B96FF",fmt:fmtQty},{lfmt:v=>v.toFixed(1)+"元",w:w});
    dual(p+"TrendOverall",pt.overall,"#0176D3",1480);   // 整体图物理更宽，用更大viewBox使尺寸与小图一致
    dual(p+"TrendJicai",pt.jicai,"#04844B");
    dual(p+"TrendDicai",pt.dicai,"#DD7A01");
  }
}

// ---------- 通用表格（分析模块用） ----------
function tableHTML(rows,cm,ranked,price){
  const head=`<table class="tbl"><thead><tr>${ranked?'<th>#</th>':''}<th>名称</th><th class="num">GMV</th><th class="num">Revenue</th>${price?'<th class="num">平均单价</th>':''}${cm?'<th class="num">毛利额</th><th class="num">毛利率</th>':''}<th class="num">顾客数</th><th class="num">销量</th></tr></thead><tbody>`;
  const body=rows.map((r,i)=>`<tr>${ranked?`<td><span class="rank ${i<3?'top':''}">${i+1}</span></td>`:''}<td>${r.name}</td><td class="num">${fmtMoney(r.gmv)}</td><td class="num">${fmtMoney(r.revenue)}</td>${price?`<td class="num">${(r.unit_price||0).toFixed(2)}</td>`:''}${cm?`<td class="num">${fmtMoney(r.gross_profit)}</td><td class="num ${r.margin_rate<0?'neg':'pos'}">${fmtPct(r.margin_rate)}</td>`:''}<td class="num">${fmtInt(r.customers)}</td><td class="num">${fmtInt(r.sales_qty)}</td></tr>`).join("");
  return head+body+"</tbody></table>";
}

// ---------- 上传（带进度条 + 错误提示） ----------
function openUpload(){document.getElementById("uploadModal").classList.remove("hidden");document.getElementById("upMsg").textContent="";renderImportLog("upHistory","records");}
function closeUpload(){document.getElementById("uploadModal").classList.add("hidden");}
let UP_POLL=null, UP_PREFIX="";
function renderProg(elId,p){
  const el=document.getElementById(elId); if(!el)return;
  const pct=Math.max(0,Math.min(100,p.pct||0));
  const cnt=p.total?` （${(p.rows||0).toLocaleString()}/${p.total.toLocaleString()} 行）`:"";
  el.innerHTML=`<div style="font-size:12px;color:#54698D;margin-bottom:5px">${UP_PREFIX}${p.stage||"处理中"} ${pct}%${cnt}</div>`+
    `<div style="height:9px;background:#EEF1F6;border-radius:5px;overflow:hidden"><div style="height:100%;width:${pct}%;background:var(--sf-blue);transition:width .3s"></div></div>`;
  el.style.color="";
}
function startUpPoll(elId,prefix){
  stopUpPoll(); UP_PREFIX=prefix||"";
  UP_POLL=setInterval(async()=>{
    try{const r=await fetch("/api/upload-progress");if(!r.ok)return;const p=await r.json();renderProg(elId,p);}catch(_){}
  },400);
}
function stopUpPoll(){if(UP_POLL){clearInterval(UP_POLL);UP_POLL=null;}}
// 导入记录渲染
async function renderImportLog(elId,table){
  const el=document.getElementById(elId); if(!el)return;
  el.innerHTML='<div style="color:#999">加载导入记录…</div>';
  try{
    const j=await (await fetch("/api/import-log?table="+table)).json(); const log=j.log||[];
    if(!log.length){el.innerHTML='<div style="color:#999">暂无导入记录</div>';return;}
    let h='<div style="font-weight:600;margin-bottom:3px">已导入文件记录（最近）</div><table class="imp-tbl"><thead><tr><th>文件名</th><th>时间</th><th class="num">大小</th><th class="num">行数</th><th>方式</th></tr></thead><tbody>';
    h+=log.slice(0,50).map(r=>`<tr><td class="wrap">${(r.filename||"").replace(/</g,"&lt;")}</td><td>${r.uploaded_at||""}</td><td class="num">${((r.size||0)/1e6).toFixed(1)}MB</td><td class="num">${(r.rows_added||0).toLocaleString()}</td><td>${r.mode==="replace"?"覆盖":"追加"}</td></tr>`).join("");
    el.innerHTML=h+'</tbody></table>';
  }catch(_){el.innerHTML='<div style="color:#999">导入记录读取失败</div>';}
}
// 统一上传执行：支持一次多个文件；覆盖模式下仅第1个文件覆盖，其余自动追加；同名文件导入前核实
async function runUpload(url,fileId,modeName,msgId,tableName,onOk){
  const files=[...document.getElementById(fileId).files]; const msg=document.getElementById(msgId);
  if(!files.length){msg.textContent="请先选择文件";msg.style.color="#BA0517";return;}
  const mode=(document.querySelector(`input[name=${modeName}]:checked`)||{}).value||"append";
  if(mode==="replace"&&!confirm(`覆盖导入会先清空现有数据且不可恢复。\n将依次导入 ${files.length} 个文件（第1个覆盖，其余追加）。确定继续？`))return;
  // 同名文件查重：已导入过的弹窗核实
  let prev={};
  try{const lg=await (await fetch("/api/import-log?table="+tableName)).json();(lg.log||[]).forEach(r=>{prev[(r.filename||"").toLowerCase()]=r;});}catch(_){}
  const up=[];
  for(const f of files){
    const r=prev[(f.name||"").toLowerCase()];
    if(r && !confirm(`⚠ 文件「${f.name}」之前已导入过：\n时间 ${r.uploaded_at}，大小 ${((r.size||0)/1e6).toFixed(1)}MB，方式 ${r.mode==="replace"?"覆盖":"追加"}。\n\n确认仍要再次导入吗？（重复导入可能造成数据翻倍）`)) continue;
    up.push(f);
  }
  if(!up.length){msg.innerHTML='<span style="color:#54698D">已取消：没有需要导入的新文件。</span>';return;}
  let lastJson=null;
  for(let i=0;i<up.length;i++){
    const f=up[i]; const fmode=(mode==="replace"&&i===0)?"replace":"append";
    const pre=up.length>1?`文件 ${i+1}/${up.length}（${f.name}）· `:"";
    renderProg(msgId,{stage:"上传中",pct:1}); startUpPoll(msgId,pre);
    const fd=new FormData();fd.append("file",f);fd.append("mode",fmode);
    try{
      const r=await fetch(url,{method:"POST",body:fd}); stopUpPoll();
      const txt=await r.text(); let j={}; try{j=JSON.parse(txt);}catch(_){}
      if(r.ok&&j.ok){ lastJson=j;
        msg.innerHTML=`<span style="color:#2E844A">✓ 已导入 ${i+1}/${files.length} 个文件（${f.name}，本次 ${(j.added||0).toLocaleString()} 行，累计 ${(j.total||0).toLocaleString()} 行）…</span>`;
      }else{
        let detail=j.error||(txt?txt.slice(0,400):"")||`HTTP ${r.status}`;
        if(r.status===404)detail="接口不存在（后端未重启？请彻底关闭 run.command 再重启）";
        if(r.status===413)detail="文件超过大小限制";
        msg.innerHTML=`<span style="color:#BA0517">✗ 第 ${i+1} 个文件（${f.name}）导入失败（HTTP ${r.status}）：${String(detail).replace(/</g,"&lt;")}</span>`;
        return;   // 出错即停，避免后续把坏数据接进去
      }
    }catch(e){stopUpPoll();msg.innerHTML=`<span style="color:#BA0517">✗ 第 ${i+1} 个文件上传中断（大文件解析时服务可能崩溃）：${String(e).replace(/</g,"&lt;")}</span>`;return;}
  }
  msg.innerHTML=`<span style="color:#2E844A">✓ 全部 ${files.length} 个文件导入完成，当前共 ${((lastJson||{}).total||0).toLocaleString()} 行，正在刷新…</span>`;
  onOk&&onOk(lastJson||{});
}
function doUpload(){runUpload("/api/upload","upFile","upMode","upMsg","records",()=>setTimeout(()=>location.reload(),1500));}
// ---------- 库存风险分析（独立） ----------
let INV_OPTS=null;
async function loadInventory(){
  if(!INV_OPTS){
    INV_OPTS=await api("/api/inv-filter-options"); if(!INV_OPTS)return;
    const fill=(id,arr)=>{const s=document.getElementById(id);
      s.innerHTML='<option value="">全部</option>'+(arr||[]).map(v=>`<option value="${String(v).replace(/"/g,'&quot;')}">${v}</option>`).join("");};
    fill("invWhse",INV_OPTS.whse);fill("invDept",INV_OPTS.dept);fill("invSupplier",INV_OPTS.supplier);
    document.getElementById("invQuery").onclick=loadInventory;
    document.getElementById("invReset").onclick=()=>{["invWhse","invDept","invSupplier"].forEach(i=>document.getElementById(i).value="");loadInventory();};
    document.getElementById("invUploadBtn").onclick=openInvUpload;
    if(!ME.can_upload)document.getElementById("invUploadBtn").style.display="none";
    document.getElementById("invAiBtn").onclick=runInvAi;
  }
  const f=invFilters(),p=new URLSearchParams();
  for(const k in f)p.set(k,f[k]);
  const q=p.toString();
  const d=await api("/api/inventory"+(q?"?"+q:"")); if(!d)return;
  renderInventory(d);
}
function invFilters(){const f={};
  const w=document.getElementById("invWhse").value,d=document.getElementById("invDept").value,s=document.getElementById("invSupplier").value;
  if(w)f.whse=w;if(d)f.dept=d;if(s)f.supplier=s;return f;}
const INV_BAND_CLASS={"已过期":"red","90天内到期":"red","180天内到期":"orange","365天内到期":"yellow","一年以上":"green"};
function renderInventory(d){
  const empties=["invBands","invByWhse","invNear","invAging","invBySupplier","invByCat","invTurn","invStockout"];
  if(!d.ready){document.getElementById("invKpis").innerHTML='<div class="panel"><div class="loading">暂无库存数据，请点「⬆ 上传库存」导入。</div></div>';
    empties.forEach(i=>document.getElementById(i).innerHTML="");document.getElementById("invTurnNote").textContent="";return;}
  const k=d.kpi,amt=k.amt||1,tk=d.turn_kpi||{};
  const KC=["#0176D3","#BA0517","#E8710A","#7048E8","#DD7A01","#1098AD","#0CA678","#9D7B3A"];
  const cards=[
    ["总库存金额",fmtMoney(k.amt)+" 元",""],
    ["过期金额",fmtMoney(k.expired_amt)+" 元",fmtPct(k.expired_amt/amt)],
    [`近效期金额(≤${d.near_days}天)`,fmtMoney(k.near_amt)+" 元",fmtPct(k.near_amt/amt)],
    ["呆滞金额",fmtMoney(tk.dull_amt)+" 元",(tk.dull_cnt||0)+" 个SKU"],
    [`超储金额(周转>${d.overstock_days}天)`,fmtMoney(tk.over_amt)+" 元",(tk.over_cnt||0)+" 个SKU"],
    [`库存不足(周转<${d.understock_days}天)`,(tk.under_cnt||0)+" 个SKU",""],
    ["缺货",(tk.stockout_cnt||0)+" 个SKU","有销无库存"],
    ["坏品",fmtInt(k.bad_qty)+" 件",k.bad_rows+" 行"],
  ];
  document.getElementById("invKpis").innerHTML=cards.map((c,i)=>{const col=KC[i%KC.length];
    return `<div class="kpi" style="border-left-color:${col}"><div class="label">${c[0]}</div><div class="val" style="font-size:20px;color:${col}">${c[1]}</div>${c[2]?`<div class="desc" style="font-size:12px;color:${col}">${c[2]}</div>`:''}</div>`;}).join("");
  const bands=d.bands.filter(b=>b.amt>0);
  svgBarH(document.getElementById("invBands"),bands.map(b=>({name:b.name,val:b.amt})),
    {colors:["#BA0517","#E8710A","#DD7A01","#9D7B3A","#0CA678"],fmt:fmtMoney,rowH:38});
  document.getElementById("invByWhse").innerHTML=invDimTable(d.by_whse,"仓库");
  document.getElementById("invBySupplier").innerHTML=invDimTable(d.by_supplier,"供应商");
  document.getElementById("invByCat").innerHTML=invDimTable(d.by_cat,"二级分类");
  document.getElementById("invNear").innerHTML=invNearTable(d.near_detail);
  document.getElementById("invAging").innerHTML=invAgingTable(d.aging_detail);
  document.getElementById("invTurnNote").textContent=`近三月：${(d.turn_months||[]).join(" / ")||"—"} ｜ 周转天数 = 当前库存 ÷ 近三月日均销量（分析主码+采购员关联销售看板）`;
  document.getElementById("invTurn").innerHTML=invTurnTable(d.turn_rows);
  document.getElementById("invStockout").innerHTML=invStockoutTable(d.stockout);
}
const INV_ST_CLASS={"呆滞":"red","超储":"orange","库存不足":"yellow","正常":"green"};
function invTurnTable(rows){
  if(!rows||!rows.length)return '<div class="loading">暂无周转风险数据</div>';
  let h=`<table class="tbl"><thead><tr><th>状态</th><th>产品名称</th><th>采购员</th><th>仓库</th><th class="num">当前库存</th><th class="num">库存金额</th><th class="num">近三月月均销</th><th class="num">周转天数</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td><span class="pill ${INV_ST_CLASS[r.status]||'green'}">${r.status}</span></td><td class="wrap">${r.product}</td><td>${r.buyer}</td><td>${r.whse||''}</td><td class="num">${fmtInt(r.inv_qty)}</td><td class="num">${fmtMoney(r.amt)}</td><td class="num">${r.avg3m}</td><td class="num">${r.doi==null?'无动销':r.doi+'天'}</td></tr>`).join("");
  return h+"</tbody></table>";
}
function invStockoutTable(rows){
  if(!rows||!rows.length)return '<div class="loading">无缺货（近三月有销售且当前无库存）记录</div>';
  let h=`<table class="tbl"><thead><tr><th>产品名称</th><th>采购员</th><th class="num">近三月月均销量</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td class="wrap">${r.product}</td><td>${r.buyer}</td><td class="num">${r.avg3m}</td></tr>`).join("");
  return h+"</tbody></table>";
}
function invDimTable(rows,label){
  if(!rows||!rows.length)return '<div class="loading">暂无数据</div>';
  let h=`<table class="tbl"><thead><tr><th>${label}</th><th class="num">库存金额</th><th class="num">数量</th><th class="num">近效期金额</th><th class="num">近效期占比</th><th class="num">长库龄金额</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td class="wrap">${r.name}</td><td class="num">${fmtMoney(r.amt)}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.near_amt)}</td><td class="num">${fmtPct(r.amt?r.near_amt/r.amt:0)}</td><td class="num">${fmtMoney(r.aging_amt)}</td></tr>`).join("");
  return h+"</tbody></table>";
}
function invNearTable(rows){
  if(!rows||!rows.length)return '<div class="loading">无近效期（一年内到期）库存</div>';
  let h=`<table class="tbl"><thead><tr><th>仓库</th><th>产品名称</th><th>批号</th><th>供应商</th><th>责任采购</th><th class="num">库存量</th><th class="num">库存金额</th><th class="num">距效期(天)</th><th>效期档</th><th>过期时间</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td>${r.whse}</td><td class="wrap">${r.product}</td><td>${r.batch}</td><td class="wrap">${r.supplier}</td><td>${r.buyer}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.inv_amount)}</td><td class="num">${Math.round(r.days_to_expiry)}</td><td><span class="pill ${INV_BAND_CLASS[r.band]||'green'}">${r.band}</span></td><td>${r.expire_date||''}</td></tr>`).join("");
  return h+"</tbody></table>";
}
function invAgingTable(rows){
  if(!rows||!rows.length)return '<div class="loading">无长库龄库存</div>';
  let h=`<table class="tbl"><thead><tr><th>仓库</th><th>产品名称</th><th>批号</th><th>供应商</th><th>责任采购</th><th class="num">库存量</th><th class="num">库存金额</th><th class="num">入库天数</th><th class="num">距效期(天)</th></tr></thead><tbody>`;
  h+=rows.map(r=>`<tr><td>${r.whse}</td><td class="wrap">${r.product}</td><td>${r.batch}</td><td class="wrap">${r.supplier}</td><td>${r.buyer}</td><td class="num">${fmtInt(r.qty)}</td><td class="num">${fmtMoney(r.inv_amount)}</td><td class="num">${Math.round(r.days_in)}</td><td class="num">${Math.round(r.days_to_expiry)}</td></tr>`).join("");
  return h+"</tbody></table>";
}
function openInvUpload(){document.getElementById("invUploadModal").classList.remove("hidden");document.getElementById("invUpMsg").textContent="";renderImportLog("invUpHistory","inventory");}
function closeInvUpload(){document.getElementById("invUploadModal").classList.add("hidden");}
function doInvUpload(){runUpload("/api/inv-upload","invUpFile","invUpMode","invUpMsg","inventory",()=>{
  INV_OPTS=null;setTimeout(()=>{closeInvUpload();loadInventory();},1500);});}
async function runInvAi(){
  const btn=document.getElementById("invAiBtn");btn.disabled=true;
  const q="请对当前库存做全面风险诊断：近效期/过期、呆滞与长库龄、仓库/供应商/品类风险，给出处置优先级与建议。";
  openAiModal(q);
  try{await aiFetchStream("/api/inv-ai-analyze",{question:q,filters:invFilters()});}
  catch(e){setAiAnswer('<div class="ai-err">⚠ 网络错误：'+esc(String(e))+'</div>');}
  finally{btn.disabled=false;}
}

// ---------- AI 分析诊断 ----------
const AI_PRESETS=[
  {t:"毛利诊断",mode:"margin",q:"请严格基于【当前数据范围】所示的筛选条件做毛利诊断（不要超出该范围；若已筛选供给部门/业务模式/采购员，则只分析该条件下的数据），依次覆盖：1）该范围整体毛利、分供给部门毛利、毛利趋势与ASP水平；2）采购员维度毛利最好与最差（各前3名）、趋势与ASP；3）生产厂商维度毛利最好与最差（各前3名）、趋势与ASP；4）产品名称维度代表性产品毛利最好与最差（各前3名）、趋势与ASP；5）战区维度（替代仓维度）毛利最好与最差、趋势与ASP；6）综合给出机会点、风险点、重点关注事项与合理化建议。"},
  {t:"价格异常排查",q:"近一周价格相对累计ASP出现明显偏离（红/橙预警）的品种有哪些？可能存在什么风险，应如何处置？"},
  {t:"增长结构分析",q:"GMV与毛利的结构和月度趋势如何？增长主要来自哪里，有哪些方向值得加大投入或需要警惕？"},
  {t:"集中度与依赖",q:"GMV与毛利向头部产品、省份的集中度如何？是否存在过度依赖风险？给出分散或强化的建议。"},
];
function buildAiBox(){
  const box=document.getElementById("aiBox"); if(!box)return;
  if(ME && ME.ai_enabled===false){
    document.getElementById("aiHint").innerHTML="⚠ 尚未配置 AI 密钥。请在 config.py 的 AI_CONFIG 填入 DeepSeek Key 后重启。";
    document.getElementById("aiRun").disabled=true;
  }
  document.getElementById("aiPresets").innerHTML=AI_PRESETS.map((p,i)=>`<button class="ai-preset" data-i="${i}">${p.t}</button>`).join("");
  document.querySelectorAll("#aiPresets .ai-preset").forEach(b=>b.onclick=()=>{
    const p=AI_PRESETS[+b.dataset.i]; document.getElementById("aiInput").value=p.q; runAi(p.q,p.mode);});
  document.getElementById("aiRun").onclick=()=>runAi(document.getElementById("aiInput").value);
}
function esc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function mdToHtml(md){
  const lines=String(md||"").replace(/\r/g,"").split("\n"); let html="",i=0;
  let secN=-1,secOpen=false;
  const openSec=()=>{if(secOpen)html+="</div>";secN++;html+='<div class="ai-sec ai-sec'+(secN%6)+'">';secOpen=true;};
  const inline=t=>esc(t).replace(/\*\*(.+?)\*\*/g,"<strong>$1</strong>").replace(/`([^`]+)`/g,"<code>$1</code>");
  while(i<lines.length){
    const ln=lines[i];
    if(/^\s*\|.*\|\s*$/.test(ln)&&i+1<lines.length&&/^\s*\|[\s:|-]+\|\s*$/.test(lines[i+1])){
      const head=ln.trim().slice(1,-1).split("|").map(s=>s.trim()); i+=2; const rows=[];
      while(i<lines.length&&/^\s*\|.*\|\s*$/.test(lines[i])){rows.push(lines[i].trim().slice(1,-1).split("|").map(s=>s.trim()));i++;}
      html+="<table><thead><tr>"+head.map(h=>"<th>"+inline(h)+"</th>").join("")+"</tr></thead><tbody>"+
        rows.map(r=>"<tr>"+r.map(c=>"<td>"+inline(c)+"</td>").join("")+"</tr>").join("")+"</tbody></table>"; continue;}
    let m;
    if(m=ln.match(/^(#{1,4})\s+(.*)$/)){const lv=Math.min(m[1].length+1,4);if(lv<=3)openSec();html+="<h"+lv+">"+inline(m[2])+"</h"+lv+">";i++;continue;}
    if(/^\s*[-*]\s+/.test(ln)){const it=[];while(i<lines.length&&/^\s*[-*]\s+/.test(lines[i])){it.push(lines[i].replace(/^\s*[-*]\s+/,""));i++;}html+="<ul>"+it.map(t=>"<li>"+inline(t)+"</li>").join("")+"</ul>";continue;}
    if(/^\s*\d+\.\s+/.test(ln)){const it=[];while(i<lines.length&&/^\s*\d+\.\s+/.test(lines[i])){it.push(lines[i].replace(/^\s*\d+\.\s+/,""));i++;}html+="<ol>"+it.map(t=>"<li>"+inline(t)+"</li>").join("")+"</ol>";continue;}
    if(ln.trim()===""){i++;continue;}
    const para=[ln];i++;
    while(i<lines.length&&lines[i].trim()!==""&&!/^(#{1,4})\s|^\s*[-*]\s|^\s*\d+\.\s|^\s*\|.*\|\s*$/.test(lines[i])){para.push(lines[i]);i++;}
    html+="<p>"+para.map(inline).join("<br>")+"</p>";
  }
  if(secOpen)html+="</div>";
  return html;
}
function openAiModal(question){
  document.getElementById("aiModalQ").textContent="问题："+question;
  document.getElementById("aiModalScope").textContent="";
  document.getElementById("aiModalBody").innerHTML='<div class="loading">🤖 AI 正在分析…结果会边生成边显示（约几秒开始出现）</div>';
  document.getElementById("aiModal").classList.remove("hidden");
}
function setAiAnswer(html,scope){
  if(scope!==undefined)document.getElementById("aiModalScope").textContent=scope?("数据范围 · "+scope):"";
  document.getElementById("aiModalBody").innerHTML=html;
}
function closeAiModal(){document.getElementById("aiModal").classList.add("hidden");}
// 流式读取 SSE：边收边渲染，结果秒级开始呈现
async function streamAi(r){
  const reader=r.body.getReader(), dec=new TextDecoder(); let buf="",text="",scope="";
  const flush=()=>setAiAnswer(text?mdToHtml(text):'<div class="loading">🤖 正在生成…</div>',scope);
  while(true){
    const {done,value}=await reader.read(); if(done)break;
    buf+=dec.decode(value,{stream:true});
    let idx;
    while((idx=buf.indexOf("\n\n"))>=0){
      const chunk=buf.slice(0,idx); buf=buf.slice(idx+2);
      const li=chunk.indexOf("data:"); if(li<0)continue;
      const data=chunk.slice(li+5).trim();
      if(data==="[DONE]"){flush();return;}
      try{const j=JSON.parse(data);
        if(j.scope!==undefined)scope=j.scope;
        if(j.error){setAiAnswer('<div class="ai-err">⚠ '+String(j.error).replace(/</g,"&lt;")+'</div>',scope);return;}
        if(j.delta)text+=j.delta;
      }catch(_){}
    }
    flush();
  }
  flush();
}
async function aiFetchStream(url,payload){
  const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  const ct=(r.headers.get("content-type")||"");
  if(!r.ok||!ct.includes("event-stream")){
    let j={}; try{j=await r.json();}catch(_){}
    setAiAnswer('<div class="ai-err">⚠ '+(j.error||("请求失败 HTTP "+r.status)).replace(/</g,"&lt;")+'</div>',j.scope);
    return;
  }
  await streamAi(r);
}
async function runAi(question,mode){
  question=(question||"").trim();
  if(!question){alert("请输入分析问题，或点击上方的预设诊断");return;}
  const btn=document.getElementById("aiRun"); btn.disabled=true;
  openAiModal(question);
  try{await aiFetchStream("/api/ai-analyze",{question,filters:APPLIED,mode:mode||""});}
  catch(e){setAiAnswer('<div class="ai-err">⚠ 网络错误：'+esc(String(e))+'</div>');}
  finally{btn.disabled=false;}
}

async function logout(){await fetch("/api/logout",{method:"POST"});location.href="/static/login.html";}
init();
