// 诊断：用 DOM 垫片 + 真实 fetch 驱动 app.js init()，捕获运行时异常
const fs = require("fs");
const BASE = "http://127.0.0.1:5000";
let COOKIE = "";

function fakeEl() {
  const subs = {};
  const el = {
    _html: "", style: {}, dataset: {}, value: "", files: [],
    onclick: null, onchange: null, placeholder: "",
    classList: { _s: new Set(), add(c){this._s.add(c)}, remove(c){this._s.delete(c)},
      toggle(c,f){f?this._s.add(c):this._s.delete(c)}, contains(c){return this._s.has(c)} },
    set textContent(v){this._t=v}, get textContent(){return this._t},
    set innerHTML(v){this._html=v}, get innerHTML(){return this._html},
    appendChild(){}, addEventListener(){}, focus(){},
    querySelector(sel){ return subs[sel] || (subs[sel]=fakeEl()); },
    querySelectorAll(){ return []; },
  };
  return el;
}
const byId = {};
const NAV = [["overview",null],["analysis","product"],["analysis","manufacturer"],["analysis","supplier"],["analysis","province"],["price",null]]
  .map(([t,d])=>{const e=fakeEl();e.dataset.tab=t;if(d)e.dataset.dim=d;return e;});

global.document = {
  getElementById(id){ return byId[id] || (byId[id]=fakeEl()); },
  createElement(){ return fakeEl(); },
  querySelectorAll(sel){ if(sel===".nav-item") return NAV; return []; },
  addEventListener(){},
};
global.location = { set href(v){ console.log("  [redirect ->]", v); } , href:"" };
global.window = global;

const NATIVE = globalThis.fetch;
global.fetch = async (url, opts) => {
  const u = url.startsWith("http") ? url : BASE + url;
  opts = opts || {};
  opts.headers = Object.assign({}, opts.headers, COOKIE ? { Cookie: COOKIE } : {});
  const r = await NATIVE(u, opts);
  const sc = r.headers.get("set-cookie");
  if (sc) COOKIE = sc.split(";")[0];
  return r;
};

(async () => {
  // 先登录拿 cookie
  const lr = await fetch("/api/login", { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify({username:"admin",password:"admin"}) });
  console.log("login:", lr.status);

  process.on("unhandledRejection", e => console.log("✗ UNHANDLED:", e && e.stack || e));
  const calls = [];
  const realFetch = global.fetch;
  global.fetch = async (url, opts) => { calls.push((opts&&opts.method||"GET")+" "+url); return realFetch(url, opts); };

  try {
    eval(fs.readFileSync("static/charts.js","utf8"));
    eval(fs.readFileSync("static/app.js","utf8"));
    await new Promise(r=>setTimeout(r, 4000)); // 等 init 内的异步链
  } catch(e){ console.log("✗ THROW:", e && e.stack || e); }

  console.log("\n调用过的接口:", calls);
  console.log("ovSummary 是否有内容:", (byId["ovSummary"]?._html||"").length, "字符");
  console.log("ovTrend 是否有内容:", (byId["ovTrend"]?._html||"").length, "字符");
  console.log("ovPrice 是否有内容:", (byId["ovPrice"]?._html||"").length, "字符");
  console.log("NAV[1].onclick 是否绑定:", typeof NAV[1].onclick);
  process.exit(0);
})();
