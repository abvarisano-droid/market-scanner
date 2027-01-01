// Run with node --test tests/phone_scanner.cjs and an installed playwright-core.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const {test, before, after} = require("node:test");
const path = require("node:path");

// Fixed fixtures keep the checks independent of nightly picks and chart availability.
const asof = "2026-12-14";
const pick = {ticker:"XY", name:"Example", score:55, label:"Bullish", reasons:[]};
const rows = Array.from({length:70}, (_, i) => ({
  t:i ? "XY" + i : "DEMO", n:"Example " + i, ck:1, cm:2
}));
const data = {
  "summary":{asof, lookup_n:1, indexes:[], funnel:{by_index:{},
    mispricing:{universe:1,passed_checks:1,scored:1,picks:1}},
    horizons:{mispricing:{counts:{Bullish:1,Bearish:0},top_bull:[pick],top_bear:[]}}},
  "latest":{asof, lookup:{XY:{n:pick.name,mp:pick}}},
  "longterm":{built:asof, rows, rules:[], coverage:{}, count:rows.length, universe:rows.length},
  "v5":{asof,stocks:{DEMO:{name:"Example Company",current:{},history:[],graded:[],chart:true}}},
  "charts/DEMO":{t:"DEMO",asof,d0:"2026-12-08",x:[0,6],ix:[0,1],dc:[8,9],last:9,
    c:[8,9],o:[7,8],h:[9,10],l:[6,7],v:[1,1],daily_from:0}
};

let browser, page;
before(async () => {
  browser = await chromium.launch({executablePath:process.env.BROWSER_EXE});
  page = await browser.newPage({viewport:{width:390,height:844}, isMobile:true, hasTouch:true});
  page.setDefaultTimeout(5000);
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== "https://fixture.invalid") return route.abort();
    const file = /^\/data\/(.+)\.json$/.exec(url.pathname);
    if (file) return route.fulfill({json:data[file[1]] || {}});
    return route.fulfill({path:path.join(__dirname, "../site", url.pathname === "/" ? "index.html" : url.pathname)});
  });
});
after(async () => browser?.close());

test("lookup keeps a focused query typed before the ticker file arrives", async () => {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const hold = async route => { await pending; await route.fallback(); };
  await page.route("**/data/latest.json", hold);
  try {
    await page.goto("https://fixture.invalid/#/scan");
    await page.locator(".row a.tk").first().waitFor();
    // Focus as soon as the field appears, before the router's delayed focus move.
    await page.evaluate(() => {
      const observer = new MutationObserver(() => {
        const q = document.querySelector("#q");
        if (q) { observer.disconnect(); q.focus(); }
      });
      observer.observe(document.querySelector("#app"), {childList:true});
    });
    await page.locator('[data-nav="lookup"]').tap();
    await page.locator("#q").waitFor();
    await page.evaluate(() => new Promise(done =>
      requestAnimationFrame(() => requestAnimationFrame(() => done()))));
    assert.equal(await page.evaluate(() => document.activeElement.id), "q");
    await page.locator("#q").fill("XY");
    assert.equal(await page.locator("#res h2").count(), 0);
    release();
    await page.locator("#res h2").waitFor();
    assert.match(await page.locator("#lstat").textContent(), /Showing XY/);
    assert.equal(await page.evaluate(() => document.activeElement.id), "q");
  } finally {
    release();
    await page.unroute("**/data/latest.json", hold);
  }
});

test("Long term defers row replacement and uses the latest input", async () => {
  await page.goto("https://fixture.invalid/#/longterm");
  const field = page.locator("#ltq");
  await field.waitFor();
  const initial = await page.locator("#ltbody tr").count();
  assert.ok(initial > 0 && initial < 60);
  await page.locator("#ltmore").click();
  assert.equal(await page.locator("#ltbody tr").count(), rows.length);
  assert.ok(await field.evaluate(q => {
    const first = document.querySelector("#ltbody tr");
    for (const value of ["D", "DE", "DEM", "DEMO"]) {
      q.value = value;
      q.dispatchEvent(new Event("input"));
    }
    return first.isConnected;
  }));
  await page.waitForFunction(() => document.querySelectorAll("#ltbody tr").length === 1);
  assert.equal(await page.locator("#ltbody a.tk").textContent(), "DEMO");
});

test("Scan ticker targets fit the phone and are at least 44px square", async () => {
  await page.goto("https://fixture.invalid/#/scan");
  await page.locator(".row a.tk").first().waitFor();
  assert.ok(await page.locator("a.tk:visible").evaluateAll(links =>
    links.length && links.every(a => a.offsetWidth >= 44 && a.offsetHeight >= 44)));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
});

test("stock chart layer controls accept taps without scrolling", async () => {
  await page.goto("https://fixture.invalid/#/stock/DEMO");
  await page.locator(".cplot svg").waitFor();
  assert.ok(await page.locator(".tgs button").count() > 0);
  assert.deepEqual(await page.locator(".tgs button").evaluateAll(buttons => buttons.filter(b => {
    const r = b.getBoundingClientRect();
    return !b.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2));
  }).map(b => b.textContent)), []);
});
