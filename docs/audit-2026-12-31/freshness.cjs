// Run the actual dashboard and stock router without a network, browser or exported data.
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const flush = () => new Promise(resolve => setImmediate(resolve));
const old = "2026-12-08", next = "2026-12-14", stock = "#/stock/TEST";
const detail = asof => ({asof, stocks:{TEST:{name:"Synthetic", current:{}, history:[], graded:[]}}});
const summary = asof => ({
  asof, indexes:[], funnel:{by_index:{}, mispricing:{universe:1, passed_checks:1, scored:1, picks:0}},
  horizons:{mispricing:{counts:{Bullish:0, Bearish:0}, top_bull:[], top_bear:[]}}
});
const node = () => ({
  hidden:true, textContent:"", innerHTML:"", style:{}, classList:{add(){}, remove(){}, toggle(){}},
  addEventListener(){}, removeAttribute(){}, setAttribute(){}, querySelector(){return null;},
  querySelectorAll(){return [];}, closest(){return null;}, getContext(){return {setTransform(){}};}
});

async function boot({hash="#/scan", asof=old, today=next, files={}}={}) {
  const events = {}, elements = {};
  for (const id of ["app","asof","asofbadge","wd","hn","cv","pr","lf","lstage","q","res","f","lstat","weekly"]) elements[id] = node();
  elements.weekly.isConnected = true;
  elements.cv.parentNode = node();
  if (files.chart) {
    const box = node(), plot = elements.plot = node(), table = elements.table = node();
    plot.clientWidth = 375;
    box.isConnected = true;
    box.getAttribute = () => "TEST";
    box.querySelector = s => s === ".cplot" ? plot : s === ".cdata" ? table : node();
    elements.app.querySelector = s => s === ".chartbox" ? box : null;
  }
  const listen = (name, fn) => (events[name] ||= []).push(fn);
  const dispatch = name => (events[name] || []).forEach(fn => fn());
  const location = {hash};
  const defaults = {summary:summary(asof), track:{asof,trading_days:1,min_days:10,graded:[],by_lens:{},calls_logged:0},
    v5:detail(asof), watchdog:{missed:[]}, health:{}};
  const context = vm.createContext({
    location, setInterval:fn=>listen("tick",fn), addEventListener:listen, scrollTo(){}, clearTimeout, performance,
    Date:class extends Date {constructor(...args){super(...(args.length ? args : [today+"T01:00:00Z"]));}},
    matchMedia:()=>({matches:true}), requestAnimationFrame:fn=>fn(1), cancelAnimationFrame(){},
    document:{createElement:node, head:{appendChild:script=>files.failScript?.() ? script.onerror() : script.onload()}, documentElement:node(), addEventListener:listen, querySelectorAll:()=>[], getElementById:id=>elements[id] || null},
    fetch:async url=>{
      const key = url === "data/charts/TEST.json" ? "chart" : /^data\/(\w+)\.json$/.exec(url)[1];
      const value = await (key in files ? files[key]() : defaults[key]);
      return {ok:value !== undefined, json:()=>typeof value === "string" ? JSON.parse(value) : value};
    }
  });
  context.window = context;
  for (const file of ["tickerfile.js","indicators.js","stale.js","answer.js","v5.js","app.js"]) {
    // Stub the canvas replay only. The router, status text, dashboard and stock views run unchanged.
    if (file === "app.js") context.V5.hero = () => null;
    vm.runInContext(fs.readFileSync(path.join(process.argv[2],"site",file),"utf8"), context, {filename:file});
  }
  await flush();
  return {...elements, async go(hash){location.hash=hash;dispatch("hashchange");await flush();},
    tick(day){today=day;dispatch("tick");},
    async resume(day){today=day;dispatch("visibilitychange");await flush();}};
}

const strip = s => String(s).replace(/<[^>]+>/g, "");
(async () => {
  const cases = [
    ["newer gap", {asof:"2026-12-14", today:"2026-12-16", files:{watchdog:()=>({missed:["2026-12-15"]})}}],
    ["older gap", {asof:"2026-12-14", today:"2026-12-15", files:{watchdog:()=>({missed:["2026-12-09"]})}}],
    ["two gaps, 3 days", {asof:"2026-12-14", today:"2026-12-17", files:{watchdog:()=>({missed:["2026-12-15","2026-12-16"]})}}],
    ["two gaps, 5 days", {asof:"2026-12-10", today:"2026-12-15", files:{watchdog:()=>({missed:["2026-12-11","2026-12-14"]})}}],
    ["older+newer gap", {asof:"2026-12-14", today:"2026-12-16", files:{watchdog:()=>({missed:["2026-12-09","2026-12-15"]})}}],
    ["Christmas, Thu->Mon", {asof:"2026-12-24", today:"2026-12-28", files:{watchdog:()=>({missed:[]})}}],
    ["Christmas listed by watchdog", {asof:"2026-12-24", today:"2026-12-28", files:{watchdog:()=>({missed:["2026-12-25"]})}}],
    ["Thanksgiving Wed->Mon", {asof:"2026-11-25", today:"2026-11-30", files:{watchdog:()=>({missed:["2026-11-27"]})}}],
    ["weekend", {asof:"2026-12-18", today:"2026-12-20", files:{watchdog:()=>({missed:["2026-12-19"]})}}],
    ["Mon missed, watchdog 404", {asof:"2026-12-18", today:"2026-12-22", files:{watchdog:()=>undefined}}],
    ["Mon missed, watchdog JSON broken", {asof:"2026-12-18", today:"2026-12-22", files:{watchdog:()=>"{"}}],
    ["Mon missed, watchdog never answers", {asof:"2026-12-18", today:"2026-12-22", files:{watchdog:()=>new Promise(()=>{})}}],
    ["Mon missed, watchdog ok", {asof:"2026-12-18", today:"2026-12-22", files:{watchdog:()=>({missed:["2026-12-21"]})}}],
    ["summary 404", {asof:"2026-12-18", today:"2026-12-22", files:{summary:()=>undefined}}],
  ];
  for (const [name, o] of cases) for (const hash of ["#/scan", "#/stock/TEST"]) {
    const p = await boot({...o, hash});
    console.log(`${name} [${hash}] badge="${strip(p.asofbadge.innerHTML)}" wd=${p.wd.hidden ? "(hidden)" : JSON.stringify(p.wd.textContent)}`);
  }
})();
