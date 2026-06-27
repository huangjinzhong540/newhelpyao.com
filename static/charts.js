// 内置 SVG 图表（零外部依赖，内网/离线均可渲染）
const C_PAL = ["#0176D3","#00A1E0","#032D60","#1B96FF","#57C4F0","#0B5CAB","#04844B","#9D7B3A","#5867E8","#B95EFF"];
function _esc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}
function _short(s,n){s=String(s);return s.length>n?s.slice(0,n-1)+"…":s;}

// 横向柱状图：items=[{name,val}]
function svgBarH(el, items, opts){
  opts=opts||{}; const color=opts.color||C_PAL[0], colors=opts.colors, fmt=opts.fmt||(v=>v.toFixed(0));
  if(!items.length){el.innerHTML='<div class="loading">暂无数据</div>';return;}
  const rowH=opts.rowH||28,W=720,pl=150,pr=opts.pr||78,pt=8,H=pt*2+items.length*rowH,max=Math.max(...items.map(i=>i.val),1),iw=W-pl-pr;
  let g="";
  items.forEach((it,i)=>{const y=pt+i*rowH, w=Math.max(0,iw*it.val/max), fill=colors?colors[i%colors.length]:color;
    const lbl=fmt(it.val)+(it.sub?'  '+it.sub:'');
    g+=`<text x="${pl-8}" y="${y+rowH/2+4}" text-anchor="end" font-size="12" fill="#444">${_esc(_short(it.name,12))}</text>`;
    g+=`<rect x="${pl}" y="${y+4}" width="${w}" height="${rowH-11}" rx="3" fill="${fill}"><title>${_esc(it.name)}: ${fmt(it.val)}${it.sub?'（占部门 '+it.sub+'）':''}</title></rect>`;
    g+=`<text x="${pl+w+6}" y="${y+rowH/2+4}" font-size="11" fill="#666">${lbl}</text>`;});
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`;
}

// 折线图：series=[{label,data,color,fill}]
function svgLine(el, labels, series, opts){
  opts=opts||{}; const fmt=opts.fmt||(v=>v.toFixed(0));
  if(!labels.length){el.innerHTML='<div class="loading">暂无数据</div>';return;}
  const W=720,H=300,pl=60,pr=20,pt=24,pb=40,iw=W-pl-pr,ih=H-pt-pb;
  let max=-Infinity,min=0; series.forEach(d=>d.data.forEach(v=>{max=Math.max(max,v);min=Math.min(min,v);}));
  if(max===min)max=min+1; const rng=max-min;
  const X=i=>pl+(labels.length<=1?iw/2:iw*i/(labels.length-1)), Y=v=>pt+ih*(1-(v-min)/rng);
  let g="";
  for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=max-rng*i/4;
    g+=`<line x1="${pl}" y1="${y}" x2="${W-pr}" y2="${y}" stroke="#EEF1F6"/>`;
    g+=`<text x="${pl-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#999">${fmt(val)}</text>`;}
  labels.forEach((l,i)=>g+=`<text x="${X(i)}" y="${H-14}" text-anchor="middle" font-size="11" fill="#777">${_esc(l)}</text>`);
  let leg="";
  series.forEach(d=>{const pts=d.data.map((v,i)=>`${X(i)},${Y(v)}`).join(" ");
    if(d.fill)g+=`<polygon points="${X(0)},${Y(min)} ${pts} ${X(d.data.length-1)},${Y(min)}" fill="${d.color}" opacity="0.10"/>`;
    g+=`<polyline points="${pts}" fill="none" stroke="${d.color}" stroke-width="2.5"/>`;
    d.data.forEach((v,i)=>g+=`<circle cx="${X(i)}" cy="${Y(v)}" r="3" fill="${d.color}"/>`);
    leg+=`<span style="color:${d.color};font-weight:600;margin-right:14px">● ${_esc(d.label)}</span>`;});
  el.innerHTML=`<div style="font-size:12px;margin-bottom:4px">${leg}</div><svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`;
}

// 价格趋势双轴：价格(左轴·多条线) + 销量(右轴·柱)。lines=[{label,data,color}], bars={label,data,color,fmt}
function svgDualTrend(el, labels, lines, bars, opts){
  opts=opts||{}; const lfmt=opts.lfmt||(v=>v.toFixed(1)), bfmt=(bars&&bars.fmt)||(v=>v);
  if(!labels.length){el.innerHTML='<div class="loading">暂无数据</div>';return;}
  // viewBox 宽度可调：整体图物理更宽，传更大的 W 使等比缩放后高度/字号与小图一致
  const W=opts.w||720,H=300,pl=58,pr=58,pt=30,pb=40,iw=W-pl-pr,ih=H-pt-pb;
  let lmax=-Infinity; lines.forEach(s=>s.data.forEach(v=>{lmax=Math.max(lmax,v);}));
  if(!isFinite(lmax)||lmax<=0)lmax=1; const lmin=0,lrng=lmax-lmin||1;
  const bmax=bars?Math.max(...bars.data,1):1;
  const X=i=>pl+(labels.length<=1?iw/2:iw*i/(labels.length-1));
  const LY=v=>pt+ih*(1-(v-lmin)/lrng), baseY=pt+ih, BY=v=>pt+ih*(1-v/bmax);
  const band=iw/labels.length, bw=Math.min(band*0.5,26);
  let g="";
  for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=lmax-lrng*i/4;
    g+=`<line x1="${pl}" y1="${y}" x2="${W-pr}" y2="${y}" stroke="#EEF1F6"/>`;
    g+=`<text x="${pl-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#999">${lfmt(val)}</text>`;}
  if(bars)for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=bmax-bmax*i/4;
    g+=`<text x="${W-pr+8}" y="${y+4}" text-anchor="start" font-size="11" fill="${bars.color}">${bfmt(val)}</text>`;}
  if(bars)labels.forEach((l,i)=>{const cx=X(i),by=BY(bars.data[i]),h=Math.max(0,baseY-by);
    g+=`<rect x="${cx-bw/2}" y="${by}" width="${bw}" height="${h}" rx="2" fill="${bars.color}" opacity="0.28"><title>${_esc(l)} ${_esc(bars.label)}: ${bfmt(bars.data[i])}</title></rect>`;
    if(bars.data[i]>0)g+=`<text x="${cx}" y="${by-3}" text-anchor="middle" font-size="9" fill="${bars.color}">${bfmt(bars.data[i])}</text>`;});
  labels.forEach((l,i)=>g+=`<text x="${X(i)}" y="${H-14}" text-anchor="middle" font-size="11" fill="#777">${_esc(l)}</text>`);
  lines.forEach((s,si)=>{const pts=s.data.map((v,i)=>`${X(i)},${LY(v)}`).join(" ");
    g+=`<polyline points="${pts}" fill="none" stroke="${s.color}" stroke-width="2.5"/>`;
    s.data.forEach((v,i)=>g+=`<circle cx="${X(i)}" cy="${LY(v)}" r="3" fill="${s.color}"><title>${_esc(labels[i])} ${_esc(s.label)}: ${lfmt(v)}</title></circle>`);
    if(si===0)s.data.forEach((v,i)=>{if(v>0)g+=`<text x="${X(i)}" y="${LY(v)-7}" text-anchor="middle" font-size="9.5" fill="${s.color}">${lfmt(v)}</text>`;});});
  let leg=lines.map(s=>`<span style="color:${s.color};font-weight:600;margin-right:14px">● ${_esc(s.label)}</span>`).join("");
  if(bars)leg+=`<span style="color:${bars.color};font-weight:600">▮ ${_esc(bars.label)}</span>`;
  el.innerHTML=`<div style="font-size:12px;margin-bottom:4px">${leg}</div><svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`;
}

// 双轴：GMV 柱(左) + GM% 线(右)。opts={bars:{data,color,label,fmt}, line:{data,color,label,fmt}|null}
function svgComboBarLine(el, labels, opts){
  if(!labels.length){el.innerHTML='<div class="loading">暂无数据</div>';return;}
  const bars=opts.bars, line=opts.line, bf=bars.fmt||(v=>v), lf=(line&&line.fmt)||(v=>v);
  const W=720,H=224,pl=62,pr=line?56:20,pt=40,pb=34,iw=W-pl-pr,ih=H-pt-pb;
  const bmax=Math.max(...bars.data,1);
  const band=iw/labels.length, bw=Math.min(band*0.5,48);
  const baseY=pt+ih, BY=v=>pt+ih*(1-v/bmax);
  let g="";
  for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=bmax-bmax*i/4;
    g+=`<line x1="${pl}" y1="${y}" x2="${W-pr}" y2="${y}" stroke="#EEF1F6"/>`;
    g+=`<text x="${pl-8}" y="${y+4}" text-anchor="end" font-size="11" fill="#999">${bf(val)}</text>`;}
  // 柱 + 数据标签
  labels.forEach((l,i)=>{const cx=pl+band*i+band/2, by=BY(bars.data[i]), h=Math.max(0,baseY-by);
    g+=`<rect class="cbar" data-i="${i}" x="${cx-bw/2}" y="${by}" width="${bw}" height="${h}" rx="3" fill="${bars.color}"><title>${_esc(l)} ${_esc(bars.label)}: ${bf(bars.data[i])}</title></rect>`;
    g+=`<text x="${cx}" y="${by-5}" text-anchor="middle" font-size="10.5" fill="#54698D">${bf(bars.data[i])}</text>`;
    g+=`<text x="${cx}" y="${H-14}" text-anchor="middle" font-size="11" fill="#777">${_esc(l)}</text>`;});
  let leg=`<span style="color:${bars.color};font-weight:600;margin-right:14px">▮ ${_esc(bars.label)}</span>`;
  if(line){
    let lmin=Math.min(...line.data),lmax=Math.max(...line.data); if(lmax===lmin)lmax=lmin+1;
    const pad=(lmax-lmin)*0.2; lmin-=pad; lmax+=pad; const lr=lmax-lmin;
    const LX=i=>pl+band*i+band/2, LY=v=>pt+ih*(1-(v-lmin)/lr);
    for(let i=0;i<=4;i++){const y=pt+ih*i/4,val=lmax-lr*i/4;
      g+=`<text x="${W-pr+8}" y="${y+4}" text-anchor="start" font-size="11" fill="${line.color}">${lf(val)}</text>`;}
    const pts=line.data.map((v,i)=>`${LX(i)},${LY(v)}`).join(" ");
    g+=`<polyline points="${pts}" fill="none" stroke="${line.color}" stroke-width="2.5"/>`;
    line.data.forEach((v,i)=>{const x=LX(i),y=LY(v); const s=String(lf(v)); const pw=s.length*7+10;
      // 折线数值用“色块+白字”药丸，与柱状数据标签明显区分
      g+=`<rect x="${x-pw/2}" y="${y-23}" width="${pw}" height="16" rx="8" fill="${line.color}"/>`;
      g+=`<text x="${x}" y="${y-11}" text-anchor="middle" font-size="10.5" fill="#fff" font-weight="600">${s}</text>`;
      g+=`<circle class="cpt" data-i="${i}" cx="${x}" cy="${y}" r="3.5" fill="${line.color}" stroke="#fff" stroke-width="1"><title>${_esc(labels[i])} ${_esc(line.label)}: ${s}</title></circle>`;});
    leg+=`<span style="color:${line.color};font-weight:600">● ${_esc(line.label)}</span>`;
  }
  // 透明悬停带（捕获鼠标，置于最上层）
  labels.forEach((l,i)=>{g+=`<rect class="hb" data-i="${i}" x="${pl+band*i}" y="${pt}" width="${band}" height="${ih}" fill="transparent"/>`;});
  el.innerHTML=`<div style="font-size:12px;margin-bottom:2px">${leg}</div>`+
    `<div style="position:relative"><svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`+
    `<div class="chart-tip" style="display:none;position:absolute;pointer-events:none;background:#032D60;color:#fff;font-size:12px;line-height:1.5;padding:6px 9px;border-radius:6px;white-space:nowrap;z-index:5;transform:translate(-50%,-115%)"></div></div>`;
  // 悬停：放大对应点/柱 + 浮层提示
  const svg=el.querySelector("svg"), tip=el.querySelector(".chart-tip");
  const tips=labels.map((l,i)=>{let s=`<b>${_esc(l)}</b><br>${_esc(bars.label)}: ${bf(bars.data[i])}`; if(line)s+=`<br>${_esc(line.label)}: ${lf(line.data[i])}`; return s;});
  el.querySelectorAll(".hb").forEach(b=>{const i=+b.dataset.i;
    b.addEventListener("mousemove",e=>{const rc=svg.getBoundingClientRect();
      tip.innerHTML=tips[i]; tip.style.display="block";
      tip.style.left=(e.clientX-rc.left)+"px"; tip.style.top=(e.clientY-rc.top)+"px";
      const bar=el.querySelector(`.cbar[data-i='${i}']`); if(bar)bar.setAttribute("opacity","0.75");
      const cp=el.querySelector(`.cpt[data-i='${i}']`); if(cp)cp.setAttribute("r","6.5");});
    b.addEventListener("mouseleave",()=>{tip.style.display="none";
      const bar=el.querySelector(`.cbar[data-i='${i}']`); if(bar)bar.setAttribute("opacity","1");
      const cp=el.querySelector(`.cpt[data-i='${i}']`); if(cp)cp.setAttribute("r","3.5");});
  });
}

// 环图：items=[{name,val}]，asPct 显示百分比
function svgDonut(el, items, opts){
  opts=opts||{}; const colors=opts.colors||C_PAL;
  if(!items.length){el.innerHTML='<div class="loading">暂无数据</div>';return;}
  const tot0=items.reduce((a,b)=>a+b.val,0)||1;
  // 引出线模式：扇区外侧用引出线标注名称+占比，取消侧边图例
  if(opts.leaders){
    const W=380,H=320,cx=190,cy=160,r=92,ir=52; let a=-Math.PI/2,g="";
    items.forEach((it,i)=>{const ang=it.val/tot0*2*Math.PI,a2=a+ang,mid=(a+a2)/2;
      const x1=cx+r*Math.cos(a),y1=cy+r*Math.sin(a),x2=cx+r*Math.cos(a2),y2=cy+r*Math.sin(a2);
      const xi1=cx+ir*Math.cos(a),yi1=cy+ir*Math.sin(a),xi2=cx+ir*Math.cos(a2),yi2=cy+ir*Math.sin(a2),big=ang>Math.PI?1:0;
      g+=`<path d="M${x1.toFixed(1)} ${y1.toFixed(1)} A${r} ${r} 0 ${big} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} L${xi2.toFixed(1)} ${yi2.toFixed(1)} A${ir} ${ir} 0 ${big} 0 ${xi1.toFixed(1)} ${yi1.toFixed(1)} Z" fill="${colors[i%colors.length]}"/>`;
      const ox=cx+r*Math.cos(mid),oy=cy+r*Math.sin(mid);
      const ex=cx+(r+14)*Math.cos(mid),ey=cy+(r+14)*Math.sin(mid);
      const right=Math.cos(mid)>=0, tx=right?ex+8:ex-8;
      g+=`<polyline points="${ox.toFixed(1)},${oy.toFixed(1)} ${ex.toFixed(1)},${ey.toFixed(1)} ${tx.toFixed(1)},${ey.toFixed(1)}" fill="none" stroke="#C7CDD6" stroke-width="1"/>`;
      g+=`<text x="${(tx+(right?2:-2)).toFixed(1)}" y="${(ey+3).toFixed(1)}" text-anchor="${right?'start':'end'}" font-size="11" fill="#444">${_esc(_short(it.name,6))} ${(it.val/tot0*100).toFixed(1)}%</text>`;
      a=a2;});
    el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${g}</svg>`; return;
  }
  const tot=tot0,cx=120,cy=120,r=92,ir=54;let a=-Math.PI/2,g="";
  items.forEach((it,i)=>{const ang=it.val/tot*2*Math.PI,a2=a+ang;
    const x1=cx+r*Math.cos(a),y1=cy+r*Math.sin(a),x2=cx+r*Math.cos(a2),y2=cy+r*Math.sin(a2);
    const xi1=cx+ir*Math.cos(a),yi1=cy+ir*Math.sin(a),xi2=cx+ir*Math.cos(a2),yi2=cy+ir*Math.sin(a2),big=ang>Math.PI?1:0;
    g+=`<path d="M${x1.toFixed(1)} ${y1.toFixed(1)} A${r} ${r} 0 ${big} 1 ${x2.toFixed(1)} ${y2.toFixed(1)} L${xi2.toFixed(1)} ${yi2.toFixed(1)} A${ir} ${ir} 0 ${big} 0 ${xi1.toFixed(1)} ${yi1.toFixed(1)} Z" fill="${colors[i%colors.length]}"/>`;a=a2;});
  const leg=items.map((it,i)=>`<div style="font-size:12px;margin:3px 0;white-space:nowrap"><span style="display:inline-block;width:10px;height:10px;background:${colors[i%colors.length]};border-radius:2px;margin-right:6px"></span>${_esc(_short(it.name,8))} <b>${(it.val/tot*100).toFixed(1)}%</b></div>`).join("");
  el.innerHTML=`<div style="display:flex;align-items:center;gap:18px;flex-wrap:wrap"><svg viewBox="0 0 240 240" style="width:210px;height:210px;flex-shrink:0">${g}</svg><div>${leg}</div></div>`;
}
