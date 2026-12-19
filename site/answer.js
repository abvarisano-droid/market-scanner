/* Pure text for the answer-first header and the stale badge. No DOM. Also run by tests/test_answer.py through Node.
   Every metric carries a comparison from data already in summary.json; where none exists it says "no prior". */
(function (root) {
  "use strict";
  var LENS = { mispricing: "mispricing", short_term: "short-term", swing: "swing" };
  function parse(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : null;
  }
  function n(v) { return Number(v).toLocaleString("en-US"); }
  function pct(v) { return v == null ? null : (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%"; }
  function days(k) { return k + (k === 1 ? " day old" : " days old"); }

  /* Persistent state next to the as-of date: the words carry the state, not color. Stale after 4 calendar days (a long weekend). */
  function badge(asof, today) {
    var a = parse(asof), t = parse(today);
    if (a === null || t === null) return { stale: true, days: null, text: "No scan date" };
    var k = Math.round((t - a) / 86400000), stale = k > 4;
    return { stale: stale, days: k, text: (stale ? "Stale: as of " : "As of ") + asof + ", " + days(k) };
  }

  function sentence(L, hz) {
    var f = L.funnel[hz];
    return "On " + L.asof + " the " + (LENS[hz] || hz) + " scan ranked " + n(f.picks) + " setups out of " + n(f.universe) + " stocks.";
  }

  function metrics(L, hz, prior) {
    var f = L.funnel[hz], c = (L.horizons[hz] || {}).counts || {}, out = [];
    var share = function (v) { return f.scored ? Math.round(v / f.scored * 100) + "% of scored" : "no prior"; };
    out.push({ label: "Universe", value: n(f.universe), compare: "no prior scan count" });
    out.push({ label: "Scored", value: n(f.scored), compare: Math.round(f.scored / f.universe * 100) + "% of universe" });
    out.push({ label: "Bullish", value: n(c.Bullish || 0), compare: share(c.Bullish || 0) });
    out.push({ label: "Bearish", value: n(c.Bearish || 0), compare: share(c.Bearish || 0) });
    out.push({ label: "Picks", value: n(f.picks), compare: prior ? prior["new"] + " new, " + prior.flipped + " flipped vs " + prior.date : "no prior scan count" });
    var sp = (L.indexes || []).filter(function (i) { return i.name === "S&P 500"; })[0];
    if (sp && sp.chg_1d != null) out.push({ label: "S&P 500 today", value: pct(sp.chg_1d), compare: sp.chg_1m == null ? "no 1 month figure" : "vs " + pct(sp.chg_1m) + " over 1 month" });
    return out;
  }

  var api = { badge: badge, sentence: sentence, metrics: metrics };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ANSWER = api;
})(this);
