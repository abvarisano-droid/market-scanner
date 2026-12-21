/* Market view (#/market): breadth, new highs vs lows, sector strength and a plain regime, from data/trend.json.
   Built nightly by scripts/build_health_trend.py from the scan's own per-stock table. A description of the market,
   not a forecast. Not investment advice. */
(function () {
  "use strict";
  var MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var SERIES = [["sp500_above_200", "S&P 500", "s1", "S&P"], ["r2k_above_200", "Russell 2000", "s2", "R2K"], ["intl_above_200", "International", "s3", "Intl"]];
  var NARROW = 760;  /* under this width the chart gets a taller shape and short labels */
  var D = null, firstChart = true;

  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function day(d) { var x = String(d || "").split("-"); return x.length === 3 ? MON[+x[1] - 1] + " " + (+x[2]) : ""; }
  function p0(v) { return v == null ? "n/a" : Math.round(v) + "%"; }
  function pts(v) { return v == null ? "n/a" : (v > 0 ? "+" : "") + v.toFixed(1); }
  function chg(v) { return v == null ? "n/a" : (v > 0 ? "+" : "") + v.toFixed(1) + "%"; }
  function tone(v) { return v == null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : ""; }
  function rcls(r) { return r === "Risk-on" ? "on" : r === "Risk-off" ? "off" : "mixed"; }

  /* ---------- parts ---------- */
  function regime() {
    var u = D.us, r = D.read || {};
    var dir = r.direction ? " Breadth is <b>" + esc(r.direction) + "</b>: " + pts(r.change) + " points since " + esc(day(r.since)) + "." : "";
    return '<div class="mk-regime"><p class="mk-read">US market regime. <b>' + p0(u.above_200) + "</b> of US stocks are above their 200-day average, and new highs minus new lows is <b>" + pts(u.net_highs) + "</b> points." + dir + "</p>" +
      (r.divergence ? '<p class="mk-div">' + esc(r.divergence) + ".</p>" : "") + "</div>";
  }

  function tiles() {
    var u = D.us;
    function t(label, v, sub, c) { return '<div class="mk-tile"><span class="label">' + label + '</span><b class="' + (c || "") + '">' + v + '</b><span class="mk-sub">' + sub + "</span></div>"; }
    return '<div class="mk-tiles">' +
      t("Above 200-day", p0(u.above_200), "of " + u.n.toLocaleString() + " US stocks") +
      t("New highs - lows", pts(u.net_highs), "points, within 1% of 52-week", tone(u.net_highs)) +
      t("Up over 1 month", p0(u.up_1m), "median change " + chg(u.median_1m)) +
      t("Up today", p0(u.up_1d), "share of US stocks") + "</div>";
  }

  /* breadth over time: one line per group, labelled at its end, with the 50% line for reference */
  function chart() {
    var narrow = window.innerWidth < NARROW, H = D.history || [], W = narrow ? 400 : 720, Ht = narrow ? 300 : 260, L = 30, R = narrow ? 76 : 150, T = 14, B = 28;
    var xs = function (i) { return L + (H.length < 2 ? 0 : i * (W - L - R) / (H.length - 1)); };
    var ys = function (v) { return T + (100 - v) * (Ht - T - B) / 100; };
    var grid = [0, 25, 50, 75, 100].map(function (v) {
      return '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + ys(v) + '" y2="' + ys(v) + '" class="' + (v === 50 ? "mk-mid" : "mk-grid") + '"/><text x="' + (L - 6) + '" y="' + (ys(v) + 4) + '" class="mk-ax" text-anchor="end">' + v + "</text>";
    }).join("");
    var step = Math.max(1, Math.ceil(H.length / (narrow ? 4 : 6)));
    /* every step-th date plus the last one; a regular tick too close to the last is dropped so labels never overlap */
    var ticks = H.map(function (h, i) { return (i % step === 0 && H.length - 1 - i >= step * 0.6) || i === H.length - 1 ? '<text x="' + xs(i) + '" y="' + (Ht - 8) + '" class="mk-ax" text-anchor="middle">' + esc(day(h.date)) + "</text>" : ""; }).join("");
    var ends = [];
    var lines = SERIES.map(function (s) {
      var p = [], last = null;
      H.forEach(function (h, i) { if (h[s[0]] != null) { p.push((p.length ? "L" : "M") + xs(i).toFixed(1) + " " + ys(h[s[0]]).toFixed(1)); last = { x: xs(i), y: ys(h[s[0]]), v: h[s[0]] }; } });
      if (last) ends.push({ y: last.y, x: last.x, html: function (y) { return '<circle cx="' + last.x + '" cy="' + last.y + '" r="3" class="mk-dot ' + s[2] + '"/><text x="' + (W - R + 10) + '" y="' + (y + 4) + '" class="mk-end ' + s[2] + '">' + esc(narrow ? s[3] : s[1]) + " " + Math.round(last.v) + "%</text>"; } });
      return '<path d="' + p.join("") + '" class="mk-line ' + s[2] + '"/>';
    }).join("");
    // Reveal all series together without moving any plotted value or covering labels.
    if (firstChart && H.length > 1) {
      firstChart = false;
      lines = '<defs><clipPath id="breadth-reveal"><rect width="' + W + '" height="' + Ht + '"/></clipPath></defs>' +
        '<g clip-path="url(#breadth-reveal)">' + lines + '</g>';
    }
    ends.sort(function (a, b) { return a.y - b.y; });  /* keep end labels from overlapping */
    var prev = -1e9, labels = ends.map(function (e) { var y = Math.max(e.y, prev + 15); prev = y; return e.html(y); }).join("");
    return '<figure class="mk-chart"><figcaption><span class="label">Share of stocks above their 200-day average</span></figcaption>' +
      '<svg viewBox="0 0 ' + W + " " + Ht + '" style="aspect-ratio:' + W + "/" + Ht + '" role="img" aria-label="Share of stocks above their 200-day average by group, ' + esc(day(H[0] && H[0].date)) + " to " + esc(day(D.asof)) + '">' + grid + ticks + lines + labels + "</svg>" +
      '<p class="mk-cap">Above the dashed 50% line, most stocks are in long-term uptrends. A falling line while the index holds up means fewer stocks are carrying it.</p></figure>';
  }

  function groups() {
    var rows = [["US, all", D.us]].concat(SERIES.map(function (s) { return [s[1], D.groups[s[1]]]; }));
    return '<div class="mk-tw" tabindex="0" role="region" aria-label="Breadth by group"><table class="mk-table cardtbl"><caption class="sr">Breadth by group</caption><thead><tr><th>Group</th><th>Stocks</th><th>Above 200-day</th><th>Near highs</th><th>Near lows</th><th>Net highs</th><th>Up 1M</th><th>Median 1M</th><th>Median 3M</th></tr></thead><tbody>' +
      rows.map(function (r) {
        var g = r[1] || {};
        return '<tr><th scope="row" data-label="Group">' + esc(r[0]) + '</th><td class="num" data-label="Stocks">' + (g.n || 0).toLocaleString() + '</td><td class="num" data-label="Above 200-day">' + p0(g.above_200) + '</td><td class="num" data-label="Near highs">' + p0(g.near_high) + '</td><td class="num" data-label="Near lows">' + p0(g.near_low) + '</td><td class="num ' + tone(g.net_highs) + '" data-label="Net highs">' + pts(g.net_highs) + '</td><td class="num" data-label="Up 1M">' + p0(g.up_1m) + '</td><td class="num ' + tone(g.median_1m) + '" data-label="Median 1M">' + chg(g.median_1m) + '</td><td class="num ' + tone(g.median_3m) + '" data-label="Median 3M">' + chg(g.median_3m) + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  /* sectors: median 3-month change as a bar from zero, breadth beside it */
  function sectors() {
    var S = D.sectors || [];
    if (!S.length) return '<p class="note">No sector has enough stocks with data tonight.</p>';
    var m = Math.max.apply(null, S.map(function (s) { return Math.abs(s.median_3m || 0); })) || 1;
    return '<ol class="mk-sec">' + S.map(function (s) {
      var v = s.median_3m || 0, w = Math.abs(v) / m * 50;
      return '<li><span class="mk-sname">' + esc(s.sector) + '</span><span class="mk-bar" aria-hidden="true"><i class="' + (v < 0 ? "neg" : "pos") + '" style="' + (v < 0 ? "right:50%" : "left:50%") + ";width:" + w.toFixed(1) + '%"></i></span>' +
        '<span class="num ' + tone(v) + '">' + chg(s.median_3m) + '</span><span class="num mk-sb">' + p0(s.above_200) + " above 200d</span></li>";
    }).join("") + "</ol>";
  }

  function sec(title, lede, body) { return '<section class="mk-s"><h2>' + title + "</h2>" + (lede ? '<p class="lede">' + lede + "</p>" : "") + body + "</section>"; }

  var notes = function () {
    return '<details class="how"><summary>How these are computed</summary><ul>' +
      "<li><b>Source:</b> the nightly scan's own table of about 2,400 stocks: the S&amp;P 500, the Russell 2000 members and 8 to 15 leaders from each other major index. Every past scan is rolled up the same way.</li>" +
      "<li><b>Above 200-day:</b> share of stocks whose last close is above the average of their last 200 closes. Stocks with under 200 days of history are left out.</li>" +
      "<li><b>Near highs / lows:</b> within 1% of the 52-week high or low. Net highs is the first minus the second, in percentage points.</li>" +
      "<li><b>Regime:</b> Risk-on when at least 60% of US stocks are above their 200-day average and highs outnumber lows; Risk-off when 40% or fewer are and lows outnumber highs; Mixed otherwise.</li>" +
      "<li><b>Direction:</b> change in the US share above the 200-day average over the last 10 scans. Three points or more either way counts as improving or fading.</li>" +
      "<li><b>Sectors:</b> US stocks with a Yahoo sector, sectors with at least 15 stocks, ranked by median 3-month change.</li>" +
      "</ul><p>" + esc(D.disclaimer) + "</p></details>";
  };

  /* Layout chosen 2026-11-30 from three alternatives (A dashboard grid, B narrative, C split): B, the regime word as
     the headline and the full-width breadth chart under it, plus A's four tiles. C squeezed the chart; A buried the
     answer under a generic title. */
  function render(app) {
    app.innerHTML = '<div class="mk"><section class="hero mk-hero"><span class="label">Market, ' + esc(day(D.asof)) + '</span><h1 class="' + rcls(D.regime) + '">' + esc(D.regime) + ".</h1>" + regime() + tiles() + "</section>" +
      sec("", "", chart()) + sec("Under the surface", "The same reading split by group.", groups()) +
      sec("Sectors", "US sectors ranked by median 3-month change.", sectors()) + notes() + "</div>";
  }

  function show(app) {
    if (D) return render(app);
    app.innerHTML = '<section class="hero skelbox" aria-hidden="true"><span class="skel skel-title"></span><span class="skel skel-row"></span><span class="skel skel-row"></span></section>';
    fetch("data/trend.json").then(function (r) { if (!r.ok) throw new Error("trend"); return r.json(); }).then(function (d) {
      D = d; if (/^#\/market/.test(location.hash)) render(app);
    }).catch(function () {
      app.innerHTML = '<section class="hero"><h1>Market data <em>unavailable.</em></h1><p class="lede">The market file could not be loaded. Not investment advice.</p></section>';
    });
  }

  /* redraw only when the width crosses the chart breakpoint (the chart shape changes there) */
  var wasNarrow = window.innerWidth < NARROW, rt;
  window.addEventListener("resize", function () {
    clearTimeout(rt);
    rt = setTimeout(function () {
      var n = window.innerWidth < NARROW;
      if (n !== wasNarrow) { wasNarrow = n; if (D && /^#\/market/.test(location.hash)) render(document.getElementById("app")); }
    }, 200);
  });

  window.TREND = { show: show };
})();
