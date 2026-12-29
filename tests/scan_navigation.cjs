// Standalone offline test with an existing Playwright installation. All URLs are intercepted.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");
const test = require("node:test");
const path = require("node:path");
const asof = "2026-12-14", price_date = "2026-12-11";
const rows = Array.from({length: 12}, (_, i) => ({
  ticker:"DEMO"+i, name:"Test "+i, label:"Bullish", score:55, price_date, reasons:["Above average"]
}));
const lookup = Object.fromEntries(rows.map(r => [r.ticker,
  {n:r.name, c:8, spark:[10,11,8], price_date, mp:r}]));
const files = {
  summary:{asof, lookup_n:12, indexes:[], funnel:{by_index:{},
    mispricing:{universe:12,passed_checks:12,scored:12,picks:12}},
    horizons:{mispricing:{counts:{Bullish:12,Bearish:0},top_bull:rows,top_bear:[]}}},
  latest:{asof,lookup},
  v5:{asof,changes:{empty:true},stocks:{DEMO2:{name:"Test 2",current:{},history:[],graded:[]}}}
};
const assets = ["style.css","tokens.css","a11y.js","tickerfile.js","v5.js","stale.js","answer.js","app.js"];
const html = '<!doctype html><meta charset="utf-8"><div id="asofbadge"></div><div id="wd"></div>' +
  '<main id="app"></main><p id="route-status" role="status"></p>' +
  assets.map(a => a.endsWith(".js") ? '<script src="'+a+'"></script>' : '<link rel="stylesheet" href="'+a+'">').join("");

test("offline scan and lookup", async t => {
  const browser = await chromium.launch({executablePath:process.env.BROWSER_EXE});
  try {
    const page = await browser.newPage({viewport:{width:390,height:740},reducedMotion:"reduce"});
    page.setDefaultTimeout(7000);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      const url = new URL(route.request().url());
      if (url.origin !== "https://fixture.invalid") return route.abort();
      const file = url.pathname.slice(1);
      if (!file) return route.fulfill({contentType:"text/html",body:html});
      if (assets.includes(file)) return route.fulfill({path:path.join(__dirname,"../site",file)});
      const data = /^data\/(\w+)\.json$/.exec(file);
      if (data) return route.fulfill({json:files[data[1]] || {}});
      return route.abort();
    });
    const open = hash => page.goto("https://fixture.invalid/#/"+hash);
    await t.test("back restores the selected scan link and its viewport position", async () => {
      await open("scan");
      const link = page.locator('.row a[href="#/lookup/DEMO8"]');
      await link.evaluate(el => el.scrollIntoView({block:"center"}));
      const top = (await link.boundingBox()).y;
      await link.click();
      await page.locator("#res h2").waitFor();
      await page.goBack();
      await link.waitFor();
      await page.waitForFunction(() => document.activeElement.textContent === "DEMO8");
      assert.ok(Math.abs((await link.boundingBox()).y-top) < 2);
    });
    await t.test("suggestion announces one result, then back restores the chosen ticker", async () => {
      await open("lookup");
      await page.locator(".sugg button").first().waitFor();
      await page.evaluate(() => {
        window.updates = [];
        document.querySelectorAll('[role="status"]').forEach(el =>
          new MutationObserver(() => updates.push(el.textContent)).observe(el,{childList:true,subtree:true}));
      });
      await page.locator('[data-t="DEMO2"]').click();
      await page.locator(".v5link a").waitFor();
      assert.deepEqual(await page.evaluate(() => updates), ["Showing DEMO2 Test 2"]);
      await page.locator(".v5link a").click();
      await page.locator(".hist").waitFor();
      await page.goBack();
      await page.locator("#res h2").waitFor();
      assert.equal(await page.locator("#q").inputValue(),"DEMO2");
    });
    await t.test("a datalist match is announced once and clearing it removes the result", async () => {
      await open("lookup");
      await page.locator("#q").fill("DEMO3");
      assert.equal(await page.locator("#lstat").textContent(), "Showing DEMO3 Test 3");
      await page.locator("#q").clear();
      assert.equal(await page.locator("#lstat").textContent(), "");
      assert.equal(await page.locator("#res").textContent(), "");
    });
    await t.test("sparkline and reasons describe the dated input without color", async () => {
      await open("lookup/DEMO8");
      assert.match(await page.locator(".spark").getAttribute("aria-label"), /Down from 10 to 8/);
      assert.match(await page.locator("#res").innerText(), /Price input.*2026-12-11/i);
      assert.deepEqual(errors, []);
    });
  } finally {
    await browser.close();
  }
});
