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
    var share = function (v) { return f.scored ? Math.round(v / f.scored * 100) + "% of scored" : "none scored"; };
    out.push({ label: "Universe", value: n(f.universe), compare: "no prior scan count" });
    out.push({ label: "Scored", value: n(f.scored), compare: Math.round(f.scored / f.universe * 100) + "% of universe" });
    out.push({ label: "Bullish", value: n(c.Bullish || 0), compare: share(c.Bullish || 0) });
    out.push({ label: "Bearish", value: n(c.Bearish || 0), compare: share(c.Bearish || 0) });
    out.push({ label: "Picks", value: n(f.picks), compare: prior ? prior["new"] + " new vs " + prior.date : "no prior scan count" });
    var sp = (L.indexes || []).filter(function (i) { return i.name === "S&P 500"; })[0];
    if (sp && sp.chg_1d != null) out.push({ label: "S&P 500", value: pct(sp.chg_1d), compare: sp.chg_1m == null ? "today, no 1 month figure" : "today, " + pct(sp.chg_1m) + " over 1 month" });
    return out;
  }

  /* the date of the Russell 2000 list the scan used, said beside the scan date wherever freshness is claimed:
     the export's russell_asof, else the saved list's date on a fallback night; "" when unknown */
  function listDate(L) {
    var d = L && L.russell_asof;
    if (!d) (L && L.universe_fallbacks || []).forEach(function (x) { if (x.name === "Russell 2000" && x.asof) d = x.asof; });
    return d ? "Russell 2000 list of " + d : "";
  }

  /* "As of <date> · N stocks across K indexes": the provenance of every score table, straight from the summary */
  function provenance(L, hz) {
    var f = L.funnel[hz] || {}, k = Object.keys(L.funnel.by_index || {}).length, r = listDate(L);
    return "As of " + L.asof + (r ? " (" + r + ")" : "") + " \u00b7 " + n(f.universe) + " stocks across " + k + " indexes";
  }

  /* the graded table's last cell: the color and the word follow the grade (the export's hit, else the same rule:
     the call's excess, already signed for Bearish, above the round trip), never the sign of the excess alone */
  function gradeCell(g, roundTripPct) {
    if (g.excess == null) return { cls: "neg", text: "Miss, no price" };
    var hit = typeof g.hit === "boolean" ? g.hit : g.excess > (typeof roundTripPct === "number" ? roundTripPct / 100 : 0);
    return { cls: hit ? "pos" : "neg", text: (hit ? "Hit " : "Miss ") + pct(g.excess) + (g.repeat ? ". Repeat, not counted" : "") };
  }
  function bearishRule(p) {
    return typeof p === "number" ? "Bearish calls hit when they do worse than the index by more than " + p + " points." : "Bearish calls hit when they do worse than the index.";
  }
  // Same display contract as scanner.record.rate_display. Keep old exports readable.
  function hitRate(graded, misses, count, fixed) {
    function percent(v) {
      if (!Number.isFinite(v)) return "n/a";
      return (fixed && !count ? v.toFixed(1) : Number(v.toFixed(1))) + "%";
    }
    if (!Number.isInteger(count) || count <= 0 || !Number.isFinite(misses)) return percent(graded);
    var lower = !Number.isFinite(graded) || misses <= graded;
    var note = lower ? percent(graded) + " without the " + count + " that could not be graded" :
      percent(misses) + " if the " + count + " that could not be graded counted as misses";
    return "<strong>" + percent(lower ? misses : graded) + "</strong> <small>(" + note + ")</small>";
  }

  /* "3 could not be graded (2 at 5 days, 1 at 60 days)" from a view's windows; "" when none */
  function ungradable(windows) {
    var parts = [], total = 0;
    Object.keys(windows || {}).sort(function (a, b) { return a - b; }).forEach(function (w) {
      var k = (windows[w] || {}).ungradable;
      if (k > 0) { total += k; parts.push(k + " at " + w + " days"); }
    });
    return total ? total + " could not be graded (" + parts.join(", ") + ")" : "";
  }

  /* "184 of 2,577 excluded: 96 illiquid, 58 short history, 30 no data"; empty when nothing was dropped */
  function dropped(L, hz) {
    var d = L.dropped || {}, order = ["illiquid", "short history", "no data"];
    Object.keys(d).forEach(function (k) { if (order.indexOf(k) < 0) order.push(k); });
    var parts = [], total = 0;
    order.forEach(function (k) { var v = d[k]; if (typeof v === "number" && v > 0) { total += v; parts.push(n(v) + " " + k); } });
    if (!total) return "";
    return n(total) + " of " + n((L.funnel[hz] || {}).universe) + " excluded: " + parts.join(", ");
  }

  /* The stock export contains all horizons. track.json only includes the latest 300 rows. */
  /* the pool behind the rate if every could-not-be-graded window were a miss, as the scorecard filters it: the export
     flags each window counted_if_misses (exports from before the flag have none, and keep no pool) */
  function pool(week, flag, hit) {
    if (typeof flag !== "boolean") return;
    week.bets_if_misses = (week.bets_if_misses || 0) + (flag ? 1 : 0);
    week.hits_if_misses = (week.hits_if_misses || 0) + (flag && hit ? 1 : 0);
  }

  function weekly(stocks, asof, expected) {
    var weeks = new Map(), total = 0;
    Object.values(stocks).forEach(function (stock) {
      var calls = new Map();
      stock.history.forEach(function (h) {
        var key = h.date + "/" + h.lens;
        var date = new Date(parse(h.date));
        if (calls.has(key) || date.toISOString().slice(0, 10) !== h.date || h.date > asof ||
            !Object.hasOwn(LENS, h.lens) || !["Bullish", "Bearish"].includes(h.call)) throw new Error("Invalid call");
        date.setUTCDate(date.getUTCDate() - (date.getUTCDay() + 6) % 7);
        var monday = date.toISOString().slice(0, 10);
        if (!weeks.has(monday)) weeks.set(monday, { monday: monday, calls: 0, graded: 0, bets: 0, hits: 0 });
        var week = weeks.get(monday);
        calls.set(key, { week: week, call: h.call });
        week.calls++;
        total++;
      });
      stock.graded.forEach(function (g) {
        if (g.window !== 5) return;
        var key = g.date + "/" + g.lens, row = calls.get(key);
        if (!row || row.call !== g.call || !(Number.isFinite(g.excess) || (g.excess === null && g.hit === false)) || typeof g.hit !== "boolean" ||
            typeof g.counted !== "boolean") throw new Error("Invalid grade");
        calls.delete(key);
        row.week.graded++;
        // the rate if every could-not-be-graded window were a miss: the scorecard's own pool and repeat rule
        pool(row.week, g.counted_if_misses, g.hit);
        // The export applies the main record's rules: a repeat inside a counted call's window is not a new bet,
        // and a hit beat the S&P 500 by more than a round trip. Without those flags there is no rate to show.
        if (!g.counted) return;
        row.week.bets++;
        if (g.hit) row.week.hits++;
      });
      /* a five-day window published as could not be graded is final: counted on its own, never pending */
      (stock.ungradable || []).forEach(function (u) {
        if (u.window !== 5) return;
        var key = u.date + "/" + u.lens, row = calls.get(key);
        if (!row || row.call !== u.call) throw new Error("Invalid grade");
        calls.delete(key);
        row.week.ungradable = (row.week.ungradable || 0) + 1;
        pool(row.week, u.counted_if_misses, false);
      });
    });
    if (total !== expected) throw new Error("Incomplete history");
    return Array.from(weeks.values()).sort(function (a, b) { return b.monday.localeCompare(a.monday); });
  }

  function scoreDate(date) {
    var now = new Date().toISOString().slice(0, 10);
    if (!root.STALE.validScanDate(date, now)) return '<span class="score-date stale">Date unavailable</span>';
    var stale = badge(date, now).stale;
    return '<span class="score-date' + (stale ? ' stale' : '') + '" data-day="' + date + '">' +
      "<time>" + date + "</time></span>";
  }

  /* The front page panel shows a price and belongs to a scan, and the two days can differ: name both. */
  function panelDates(scan, prices) {
    var now = new Date().toISOString().slice(0, 10), old = badge(prices, now).stale;
    return '<span class="panel-dates"><span>Scan: ' + scoreDate(scan) + '</span> <span' + (old ? ' class="stale"' : "") + '>Prices to ' +
      (root.STALE.validScanDate(prices, now) ? "<time>" + prices + "</time>" + (old ? ", stale" : "") : "an unknown date") + "</span></span>";
  }

  function inputDates(day, scan, valuation) {
    function stamp(label, date, cutoff) {
      var valid = root.STALE.validScanDate(date, cutoff);
      return '<span class="' + (valid && date !== scan ? "note" : "sr") + '"> ' + label + ' ' +
        (valid ? '<time>' + date + '</time>' : "date unknown") + '</span>';
    }
    if (day === undefined) return ""; /* an export from before input dates existed: say nothing, not "unknown" */
    return stamp("Price input", day, scan) + (valuation ?
      stamp("Fundamentals fetched", valuation.fund_date, new Date().toISOString().slice(0, 10)) : "");
  }

  function direction(first, last) {
    if (!Number.isFinite(first) || !Number.isFinite(last)) return "Direction unknown";
    return first < last ? "Up" : first > last ? "Down" : "Flat";
  }

  var api = { hitRate: hitRate, inputDates: inputDates, direction: direction, weekly: weekly, scoreDate: scoreDate, panelDates: panelDates, badge: badge, sentence: sentence, metrics: metrics, provenance: provenance, dropped: dropped, listDate: listDate, gradeCell: gradeCell, bearishRule: bearishRule, ungradable: ungradable };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.ANSWER = api;
})(this);
