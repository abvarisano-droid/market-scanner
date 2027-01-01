// Run the actual dashboard and stock router without a network, browser or exported data.
const test = require("node:test");
const assert = require("node:assert/strict");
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
  for (const id of ["app","asof","asofbadge","wd","hn","cv","pr","lf","lstage","q","tl","res","f","lstat","weekly"]) elements[id] = node();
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
    vm.runInContext(fs.readFileSync(path.join(__dirname,"../site",file),"utf8"), context, {filename:file});
  }
  await flush();
  return {...elements, async go(hash){location.hash=hash;dispatch("hashchange");await flush();},
    tick(day){today=day;dispatch("tick");},
    async resume(day){today=day;dispatch("visibilitychange");await flush();}};
}

test("delayed history, failed watchdog and next-day recovery on both routes", async () => {
  for (const hash of ["#/scan", stock]) {
    let finish;
    const pending = new Promise(resolve => {finish=resolve;});
    const page = await boot({hash, today:"2026-12-13", files:{watchdog:()=>pending}});
    assert.match(page.app.innerHTML, hash === stock ? /Synthetic/ : /stocks in/);
    assert.match(page.wd.textContent, /5 days old.*delayed/);
    finish({missed:["2026-12-09",old,"2026-12-12",null]});
    await flush();
    assert.match(page.wd.textContent,/delayed\. Scan missed on 2026-12-09\.$/);
    for (const value of [undefined, "{", {missed:"bad"}]) {
      const failed = await boot({hash,files:{watchdog:()=>value}});
      assert.match(failed.wd.textContent,/delayed\.$/);
    }
    const fresh = await boot({hash,asof:next,files:{watchdog:()=>({missed:["2026-12-09",next]})}});
    assert.match(fresh.app.innerHTML, hash === stock ? /Synthetic/ : /stocks in/);
    assert.match(fresh.wd.textContent,/0 days old\. Scan missed on 2026-12-09\.$/);
    assert.equal((await boot({hash,asof:next})).wd.hidden,true);
  }
});

test("a missed-scan warning and a Fresh badge never stand side by side", async () => {
  // Owner check 2026-12-31: the newest scan was 0 days old, the watchdog listed a missed day, and the badge said "Fresh".
  for (const hash of ["#/scan", stock]) {
    const p = await boot({hash, asof:next, files:{watchdog:()=>({missed:["2026-12-09"]})}});
    assert.match(p.wd.textContent, /Scan missed on 2026-12-09\.$/);
    assert.doesNotMatch(p.asofbadge.innerHTML, /Fresh/);
    assert.match(p.asofbadge.innerHTML, /Earlier scan missed on 2026-12-09/);
    const ok = await boot({hash, asof:next});
    assert.equal(ok.wd.hidden, true);
    assert.match(ok.asofbadge.innerHTML, /Fresh/);
  }
});

test("a watchdog file that does not load never gives a Fresh badge", async () => {
  // Audit 2026-12-31: with no watchdog.json a missed Monday (Fri scan, Tue page) still showed "Fresh".
  for (const hash of ["#/scan", stock]) {
    for (const value of [undefined, "{", {missed:"bad"}, ()=>{throw new Error("offline");}]) {
      const p = await boot({hash, asof:next, files:{watchdog:typeof value === "function" ? value : ()=>value}});
      assert.doesNotMatch(p.asofbadge.innerHTML, /Fresh/);
      assert.match(p.asofbadge.innerHTML, /Missed-scan check could not be read/);
    }
    const waiting = await boot({hash, asof:next, files:{watchdog:()=>new Promise(()=>{})}});
    assert.doesNotMatch(waiting.asofbadge.innerHTML, /Fresh/);
    assert.match(waiting.asofbadge.innerHTML, /Checking for missed scans/);
  }
});

test("an unavailable track record cannot block the scan or its delay warning", async () => {
  for (const track of [()=>new Promise(()=>{}), ()=>undefined, ()=>"{"]) {
    const p = await boot({files:{track}});
    assert.match(p.wd.textContent,/delayed/);
    assert.match(p.app.innerHTML,/stocks in/);
    await p.go(stock);
    assert.match(p.app.innerHTML,/Synthetic/);
  }
});

test("invalid or future summaries never label a scan as current", async () => {
  for (const asof of ["2026-02-29","2026-12-15",[old],null]) {
    const p = await boot({asof});
    assert.match(p.app.innerHTML,/Scan data .*unavailable/);
    assert.equal(p.asof.textContent,"");
  }
});

test("detail retries without reload after errors, malformed exports or a mixed scan date", async () => {
  for (const bad of [undefined,"{",{},detail(old),{asof:next,stocks:[]},{asof:next,stocks:{TEST:{}}}]) {
    let calls = 0;
    const p = await boot({asof:next,hash:stock,files:{v5:()=>++calls===1 ? bad : detail(next)}});
    assert.match(p.app.innerHTML,/Stock data .*unavailable/);
    await p.go("#/scan");
    await p.go(stock);
    assert.match(p.app.innerHTML,/Synthetic/);
    assert.equal(calls,2);
  }
});

test("late detail failure cannot overwrite the dashboard", async () => {
  let finish;
  const pending = new Promise(resolve => {finish=resolve;});
  const p = await boot({hash:stock,files:{v5:()=>pending}});
  await p.go("#/scan");
  finish(undefined);
  await flush();
  assert.match(p.app.innerHTML,/stocks in/);
});

test("an open tab updates scan age on return after UTC midnight", async () => {
  const p = await boot({today:"2026-12-12",files:{watchdog:()=>({missed:["2026-12-09"]})}});
  assert.match(p.wd.textContent,/4 days old/);
  await p.resume("2026-12-13");
  assert.match(p.wd.textContent,/5 days old.*delayed.*2026-12-09/);
});

test("the landing dashboard and stock page reject broken summaries and recover on reload", async () => {
  for (const hash of ["",stock]) {
    for (const broken of [undefined, "{", null]) {
      const p = await boot({hash, files:{summary:()=>broken}});
      assert.match(p.app.innerHTML,/Scan data .*unavailable/);
    }
    const p = await boot({hash,asof:next});
    assert.match(p.app.innerHTML,hash ? /Synthetic/ : /Today at a glance/);
    assert.match(p.asofbadge.innerHTML,/2026-12-14/);
  }
});

test("track errors stay on the track page and retry on return", async () => {
  let attempts = 0;
  const track = () => ++attempts === 1 ? {asof:old} :
    {asof:next,trading_days:1,min_days:10,graded:[],by_lens:{},calls_logged:0,pending:0};
  const p = await boot({hash:"#/track",asof:next,files:{track}});
  assert.match(p.app.textContent,/Track record unavailable/);
  await p.go(stock);
  await p.go("#/track");
  assert.match(p.app.innerHTML,/Graded calls/);
});

if (process.argv[2]) test("watchdog reports flow from missed days to a newer scan", async () => {
  const [late, recovered] = JSON.parse(process.argv[2]);
  for (const hash of ["#/scan",stock]) {
    for (const report of [late,recovered]) {
      const p = await boot({hash, asof:report.last_scan, today:report.checked_at.slice(0,10), files:{watchdog:()=>report}});
      assert.equal(p.wd.textContent.includes("delayed"),report === late);
      assert.match(p.wd.textContent,/Scans missed on 2026-12-09, 2026-12-10, 2026-12-11\.$/);
      assert.match(p.app.innerHTML,hash === stock ? /Synthetic/ : /stocks in/);
    }
  }
});

test("a broken chart can be retried on the same detail page", async () => {
  const d = detail(next);
  d.stocks.TEST.chart = true;
  const chart = {t:"TEST", asof:next, d0:old, x:[0,6], ix:[0,1], dc:[8,9], last:9,
    c:[8,9], o:[7,8], h:[9,10], l:[6,7], v:[1,1], daily_from:0};
  for (const bad of [undefined, "{", {}, {...chart,t:"OTHER"}]) {
    let calls = 0;
    const p = await boot({hash:stock, asof:next, files:{v5:()=>d, chart:()=>++calls===1 ? bad : chart}});
    assert.match(p.plot.innerHTML,/could not be loaded/);
    await p.go("#/scan");
    await p.go(stock);
    assert.equal(calls,2);
    assert.match(p.plot.innerHTML,/<svg .*TEST price from/);
    assert.match(p.table.innerHTML,/TEST month-end/);
  }
  let attempts = 0;
  const p = await boot({hash:stock, asof:next, files:{
    v5:()=>d, chart:()=>chart, failScript:()=>++attempts===1
  }});
  assert.match(p.plot.innerHTML,/could not be loaded/);
  await p.go("#/scan");
  await p.go(stock);
  assert.match(p.plot.innerHTML,/<svg .*TEST price from/);
});

test("a late track failure cannot undo a newer successful retry", async () => {
  let finish, count = 0;
  const pending = new Promise(resolve => {finish=resolve;});
  const track = () => ++count === 1 ? pending :
    {asof:next,trading_days:1,min_days:10,graded:[],by_lens:{},calls_logged:0,pending:0};
  const p = await boot({hash:"#/track",asof:next,files:{track}});
  await p.go(stock);
  await p.go("#/track");
  assert.match(p.app.innerHTML,/Graded calls/);
  finish(undefined);
  await flush();
  assert.doesNotMatch(p.app.textContent,/unavailable/);
});

test("the badge ages across UTC midnight while scores keep their date", async () => {
  const p = await boot({today:"2026-12-12"});
  const cell = {dataset:{day:old}}, status = {};
  p.app.querySelectorAll = selector => selector === "[data-score-status]" ? [status] :
    selector === ".score-date[data-day]" ? [cell] : [];
  await p.resume("2026-12-12");
  assert.match(p.asofbadge.innerHTML, /Fresh/);
  assert.match(cell.outerHTML, /^<span class="score-date"[^>]*><time>2026-12-08<\/time><\/span>$/);
  assert.equal(status.textContent, undefined);
  p.tick("2026-12-13");
  assert.match(cell.outerHTML, /^<span class="score-date stale"[^>]*><time>2026-12-08<\/time><\/span>$/);
  assert.equal(status.textContent, undefined);
  assert.match(p.asofbadge.innerHTML, /Stale/);
});

test("direct Track overlaps the summary request but waits for matching dates", async () => {
  let resolveSummary, requests = 0;
  const delayed = new Promise(resolve => {resolveSummary = resolve;});
  const track = () => { requests++; return {asof:old}; };
  const page = await boot({hash:"#/track", files:{summary:()=>delayed, track}});
  assert.equal(requests, 1);
  assert.doesNotMatch(page.app.innerHTML, /Graded calls/);
  resolveSummary(summary(next));
  await flush();
  assert.match(page.app.textContent, /Track record unavailable/);
  assert.equal(requests, 1);
  await boot({hash:"#/scan", files:{track}});
  assert.equal(requests, 1);
});

test("interrupted or empty input cannot get a fresh badge, but zero picks are valid", async () => {
  const valid = summary(next), base = valid.funnel.mispricing;
  for (const input of [()=>Promise.reject(new Error("interrupted")), ()=>({asof:next}),
      ()=>({...valid, lookup_n:0}), ()=>({...valid, funnel:{...valid.funnel,
        mispricing:{...base, universe:0, passed_checks:0, scored:0}}}),
      ()=>({...valid, funnel:{...valid.funnel,mispricing:{...base,with_data:0}}}),
      ()=>({...valid, funnel:{...valid.funnel,mispricing:{...base,scored:0}}}),
      ()=>({...valid, horizons:{mispricing:{...valid.horizons.mispricing,top_bull:[{}]}}}),
      ()=>({...valid, horizons:{mispricing:{}}})]) {
    const p = await boot({files:{summary:input}});
    assert.doesNotMatch(p.asofbadge.innerHTML, /Fresh/);
    assert.match(p.app.innerHTML, /Scan data .*unavailable/);
  }
  const p = await boot({asof:next});
  assert.match(p.asofbadge.innerHTML,/Fresh/);
  assert.match(p.app.innerHTML,/0 setups out/);
});

test("dropped and reduced baskets report coverage without inventing missing counts", async () => {
  const data = {...summary(next), dropped_baskets:[{name:"Small",date:next}],
    universe_fallbacks:[{name:"Saved",count:12,date:next,source:"cache"},
      {name:"Backup",date:next,source:"builtin"}]};
  for (const hash of ["", "#/scan"]) {
    const p = await boot({hash,files:{summary:()=>data}});
    assert.match(p.app.innerHTML,/Small had no usable stocks[^<]*1 stock/);
    assert.match(p.app.innerHTML,/Saved live list unavailable[^<]*12 stocks/);
    assert.match(p.app.innerHTML,/Backup live list unavailable[^<]*count unknown/);
  }
});

test("an empty ticker file is unavailable and retryable", async () => {
  for (const lookup of [{}, [], "bad"]) {
    const p = await boot({hash:"#/lookup",asof:next,files:{latest:()=>({asof:next,lookup})}});
    assert.match(p.app.innerHTML,/Lookup .*unavailable/);
  }
});

test("opposing signals retain their own reasons, input date and expected review", async () => {
  const d = detail(next), s = d.stocks.TEST;
  s.price_date = old;
  s.current = {short_term:{label:"Bullish",reasons:["Above 20-day average"]},
    swing:{label:"Bearish",reasons:["Below 200-day average"]}};
  s.history = [{date:old,call:"Bullish",lens:"short_term",next_evaluation:"2026-12-16"}];
  const p = await boot({hash:stock, asof:next, files:{v5:()=>d}});
  const cards = p.app.innerHTML.split('<div class="hz">');
  assert.match(cards[2], /Short-term.*Bullish.*Above 20-day average/);
  assert.match(cards[3], /Swing.*Bearish.*Below 200-day average/);
  assert.doesNotMatch(cards[2], /Below 200/);
  for (const card of cards.slice(2)) assert.match(card, /Price input.*2026-12-08/);
  assert.match(p.app.innerHTML,/Next evaluation .*2026-12-16/);
});

test("an export from before input dates existed shows no unknown-date warning", async () => {
  const d = detail(next);
  d.stocks.TEST.current = {short_term:{label:"Bullish",reasons:["Above 20-day average"]}};
  const p = await boot({hash:stock, asof:next, files:{v5:()=>d}});
  assert.match(p.app.innerHTML, /Above 20-day average/);
  assert.doesNotMatch(p.app.innerHTML, /date unknown/);
  const q = await boot({hash:"#/lookup/TEST", asof:next, files:{latest:()=>({asof:next,lookup:{TEST:{n:"Synthetic",c:8}}})}});
  assert.match(q.res.innerHTML, /Scan close 12-14 8/);
  const r = await boot({hash:"#/lookup/TEST", asof:next, files:{latest:()=>({asof:next,lookup:{TEST:{n:"Synthetic",c:8,price_date:null}}})}});
  assert.match(r.res.innerHTML, /Scan close date unknown/);
});

test("price chart describes moves and supplies a table even with no yearly change", async () => {
  const d = detail(next);
  d.stocks.TEST.chart = true;
  for (const [last,word] of [[9,"Up"],[7,"Down"],[8,"Flat"]]) {
    const chart = {t:"TEST",asof:next,d0:old,x:[0,6],ix:[0,1],dc:[8,last],last,
      c:[8,last],o:[7,8],h:[9,10],l:[6,7],v:[1,1],daily_from:0};
    const p = await boot({hash:stock,asof:next,files:{v5:()=>d,chart:()=>chart}});
    assert.match(p.plot.innerHTML,new RegExp('role="img" aria-label="TEST price from [^"]*'+word+' from 8'));
    assert.match(p.table.innerHTML,/TEST month-end.*Dec 2026/);
  }
});

test("valuation reasons identify the fundamentals snapshot separately from the close", async () => {
  const d = detail(next), s = d.stocks.TEST;
  s.price_date = next;
  s.current = {mispricing:{label:"Bullish",reasons:["Cheap vs peers"],fund_date:old}};
  const p = await boot({hash:stock, asof:next, files:{v5:()=>d}});
  assert.match(p.app.innerHTML,/Fundamentals fetched.*2026-12-08.*Cheap vs peers/);
});

test("a delayed lookup cannot replace a more recent choice", async () => {
  let finish, attempts = 0;
  const late = new Promise(resolve => {finish=resolve;});
  const latest = () => ++attempts === 1 ? late : {asof:next,lookup:{NEW:{n:"New"}}};
  const p = await boot({hash:"#/lookup/OLD",asof:next,files:{latest}});
  await p.go("#/lookup/NEW");
  assert.match(p.res.innerHTML, /NEW/);
  finish(undefined);
  await flush();
  assert.match(p.app.innerHTML, /id="res"/);
  assert.match(p.res.innerHTML, /NEW/);
});

test("a failed first lookup cannot undo a retry for the same symbol", async () => {
  let finish, attempts = 0;
  const late = new Promise(resolve => {finish=resolve;});
  const latest = () => ++attempts === 1 ? late : {asof:next,lookup:{TEST:{n:"Synthetic"}}};
  const hash = "#/lookup/TEST";
  const p = await boot({hash,asof:next,files:{latest}});
  await p.go("#/scan");
  await p.go(hash);
  assert.match(p.res.innerHTML, /Synthetic/);
  finish(undefined);
  await flush();
  assert.match(p.app.innerHTML, /id="res"/);
});

const record = extra => ({asof:next,trading_days:39,min_days:60,note:"Early.",graded:[],by_lens:{},calls_logged:1,pending:0,
  log:{verified:true,rows:1},...extra});

test("a week whose graded calls are all repeats says so instead of a rate", async () => {
  const call = {date:"2026-12-07",lens:"swing",call:"Bullish"}, v5 = detail(next);
  Object.assign(v5.stocks.TEST, {history:[call], graded:[{...call,window:5,excess:.04,hit:true,counted:false}]});
  const p = await boot({hash:"#/track",asof:next,files:{track:()=>record({round_trip_pct:.3}),v5:()=>v5}});
  assert.match(p.weekly.innerHTML,/2026-12-07<\/th><td>No new bets<\/td><td>n\/a</);
  assert.doesNotMatch(p.weekly.innerHTML,/NaN|0 of 0/);
});

test("a track file from before the cost rule leaves the cost out", async () => {
  const bare = await boot({hash:"#/track",asof:next,files:{track:()=>record()}});
  assert.match(bare.app.innerHTML,/How calls are graded/);
  assert.doesNotMatch(bare.app.innerHTML,/undefined/);
  const full = await boot({hash:"#/track",asof:next,files:{track:()=>record({round_trip_pct:.3})}});
  assert.match(full.app.innerHTML,/by more than 0\.3 point/);
  const method = {universe:{live:[],baskets:{},index_levels:1,benchmark:"SPY",russell:{source:"x",min_equities:1}},
    funnel:{min_dollar_vol:1},mispricing:{weights_pct:{},value:[],quality:[]},
    technical:{short_weights_pct:{},swing_weights_pct:{}},grading:{windows:[5,20,60],min_days:60},longterm:{rules:[]}};
  const how = await boot({hash:"#/how",asof:next,files:{method:()=>method}});
  assert.match(how.app.innerHTML,/How calls are graded/);
  assert.doesNotMatch(how.app.innerHTML,/undefined point/);
});

test("every held window shows its ticker, reason and since when, and could-not-grade counts on its own", async () => {
  const held = [5, 20, 60].map(w => ({ticker:"BAD"+w,date:"2026-11-24",lens:"swing",window:w,reason:"bad price data on 2026-11-27",since:"2026-12-02"}));
  const ungradable = [{ticker:"VOID",date:"2026-11-02",lens:"swing",window:5,state:"could not be graded: bad price data on 2026-11-04"}];
  const p = await boot({hash:"#/track",asof:next,files:{track:()=>record({held,ungradable,hold_sessions:10,calls_logged:5,pending:3,could_not_grade:1,graded:[]})}});
  for (const w of [5, 20, 60]) assert.match(p.app.innerHTML, new RegExp("BAD" + w + ", " + w + " day window of the 2026-11-24 call: bad price data on 2026-11-27, held since 2026-12-02"));
  assert.match(p.app.innerHTML, /3 grades are held for a price problem, for at most 10 sessions/);
  assert.match(p.app.innerHTML, /VOID, 5 day window of the 2026-11-02 call: could not be graded: bad price data on 2026-11-04/);
  assert.match(p.app.innerHTML, /5 calls logged, 1 graded, 1 could not be graded/);
});

test("stopped stocks, waiting calls and the correction are told in plain words", async () => {
  const swing = {calls:9,windows:{"20":{graded:129,graded_calls:325,hits:68,hit_rate_pct:52.7,avg_excess_pct:1.5}}};
  const miss = {ticker:"GONE",date:"2026-11-24",lens:"swing",label:"Bullish",window:20,stock_return:null,excess:null,late_entry:true};
  const track = extra => ({track:()=>record({round_trip_pct:.3,ungraded_overdue:10,by_lens:{swing},graded:[miss],...extra})});
  const p = await boot({hash:"#/track",asof:next,files:track({correction:{date:"2026-12-29",old_hit_rate_pct:61.8,old_graded:325}})});
  assert.match(p.app.innerHTML,/Corrected on Dec 29, 2026: repeated calls now count once, trading costs are included and a stock that stops trading is graded at its last real price, so the hit rate for swing calls over 20 trading days, shown before as 61\.8% of 325 calls, is 52\.7% of 129 separate bets as of Dec 14, 2026\./);
  assert.match(p.app.innerHTML,/never graded at another day\u2019s price/);assert.match(p.app.innerHTML,/A published grade stays as published, even if the price source later corrects a price\./);
  assert.match(p.app.innerHTML,/10 calls past a 5, 20 or 60 day window still wait for a grade/);
  assert.match(p.app.innerHTML,/neg" data-label="Vs S&amp;P">Miss, no price</);
  assert.match(p.app.innerHTML,/20d, late entry</);
  assert.match(p.app.innerHTML,/the first later close we logged is the entry/);
  // The next scan brings new grades: the sentence and the count of waiting calls follow the data, the old number stays.
  const later = {calls:9,windows:{"20":{graded:130,graded_calls:331,hits:69,hit_rate_pct:53.1,avg_excess_pct:1.5}}};
  const q = await boot({hash:"#/track",asof:next,files:track({by_lens:{swing:later},ungraded_overdue:0,correction:{date:"2026-12-29",old_hit_rate_pct:61.8,old_graded:325}})});
  assert.match(q.app.innerHTML,/shown before as 61\.8% of 325 calls, is 53\.1% of 130 separate bets/);
  assert.doesNotMatch(q.app.innerHTML,/52\.7%|wait for a grade/);
  const plain = await boot({hash:"#/track",asof:next,files:track({correction:null})});
  assert.doesNotMatch(plain.app.innerHTML,/Corrected on/);
  const v5 = detail(next);
  Object.assign(v5.stocks.TEST, {graded:[{...miss,call:"Bullish",hit:false,counted:true}]});
  const page = await boot({hash:stock,asof:next,files:{v5:()=>v5}});
  assert.match(page.app.innerHTML,/Miss, no price/);
  assert.match(page.app.innerHTML,/20d, late entry</);
});

test("no Fresh anywhere on a missed scan page with current and historical scores", async () => {
  const data = detail(next);
  data.stocks.TEST.current.mispricing = {label:"Bullish", reasons:[]};
  data.stocks.TEST.history.push({lens:"mispricing", date:next, call:"Bullish"});
  const p = await boot({hash:stock, asof:next, files:{v5:()=>data, watchdog:()=>({missed:["2026-12-09"]})}});
  assert.equal(p.wd.hidden, false);
  assert.equal((p.app.innerHTML.match(/class="score-date/g) || []).length, 2);
  for (const el of Object.values(p)) {
    assert.doesNotMatch([el.innerHTML, el.textContent].join(" "), /Fresh/);
  }
  assert.equal((p.app.innerHTML.match(/class="score-date"[^>]*><time>2026-12-14<\/time>/g) || []).length, 2);
});

test("an earlier gap names its date on the badge, a newer gap still warns", async () => {
  const files = {watchdog:()=>({missed:["2026-12-09","2026-12-10",next,"invalid"]})};
  const p = await boot({asof:next, files});
  assert.match(p.asofbadge.innerHTML, /Earlier scan missed on 2026-12-10/);
  assert.doesNotMatch(p.asofbadge.innerHTML, /0 days old|Fresh/);
  const late = await boot({asof:"2026-12-09", today:"2026-12-10", files});
  assert.match(late.asofbadge.innerHTML, /Scan missed, 1 day old/);
});

test("weekly and track headlines put the lower rate first and keep pending separate", async () => {
  const win = {date:"2026-12-07",lens:"swing",call:"Bullish"}, lost = {...win,date:"2026-12-08"};
  const v5 = detail(next);
  Object.assign(v5.stocks.TEST, {history:[win,lost], graded:[{...win,window:5,excess:.04,hit:true,counted:true}],
    ungradable:[{...lost,window:5}]});
  const swing = {calls:2,windows:{"5":{graded:1,graded_calls:1,hits:1,hit_rate_pct:100,avg_excess_pct:4,
    ungradable:1,hit_rate_if_misses_pct:50}}};
  const files = {track:()=>record({calls_logged:2,log:{verified:true,rows:2},by_lens:{swing},round_trip_pct:.3}),v5:()=>v5};
  const p = await boot({hash:"#/track",asof:next,files});
  const expected = "<strong>50%</strong> <small>(100% without the 1 that could not be graded)</small>";
  assert.ok(p.weekly.innerHTML.includes(expected), p.weekly.innerHTML);
  assert.ok(p.app.innerHTML.includes(expected));
  v5.stocks.TEST.ungradable = [];
  const q = await boot({hash:"#/track",asof:next,files});
  assert.match(q.weekly.innerHTML, /Pending/);
  assert.doesNotMatch(q.weekly.innerHTML, /100%/);
});

test("the lens report renders the lower rate and an all-ungradable window", async () => {
  const data = detail(next);
  const lens = {calls:2,windows:{
    5:{graded:1,hit_rate_pct:100,hit_rate_if_misses_pct:50,ungradable:1},
    20:{graded:0,hit_rate_pct:null,hit_rate_if_misses_pct:0,ungradable:2},
    60:{graded:0,hit_rate_pct:null,ungradable:0}
  }};
  data.report = {round_trip_pct:.3,trading_days:40,min_days:60,lenses:{swing:lens,short_term:lens,mispricing:lens}};
  const root = {querySelector:s=>s==="#weekly" ? {isConnected:true} : null, appendChild(el){this.html=el.innerHTML;}};
  const ctx = vm.createContext({addEventListener(){},document:{createElement:node,addEventListener(){}},fetch:async()=>({ok:true,json:()=>data})});
  ctx.window = ctx;
  for (const file of ["answer.js","v5.js"]) vm.runInContext(fs.readFileSync(path.join(__dirname,"../site",file),"utf8"),ctx);
  ctx.V5.scanDate = next;
  ctx.V5.report(root);
  await flush();
  assert.ok(root.html.includes("<strong>50%</strong> <small>(100% without the 1 that could not be graded)</small>"));
  assert.ok(root.html.includes("<strong>0%</strong> <small>(n/a without the 2 that could not be graded)</small>"));
  assert.doesNotMatch(root.html,/undefined|NaN|null%/);
});
