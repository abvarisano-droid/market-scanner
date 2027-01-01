(function () {
  "use strict";
  var HZ = [["mispricing", "Mispricing"], ["short_term", "Short-term"], ["swing", "Swing"]];
  var HZNAME = { mispricing: "Mispricing", short_term: "Short-term", swing: "Swing" };
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var HZHELP = { mispricing: "Valuation vs peers, quality, the analyst consensus gap and recent stretch. Score runs from -100 (looks rich) to +100 (looks cheap).", short_term: "Price vs its 20-day average, 5 and 10 day momentum, RSI and volume. Score 0 to 100.", swing: "50 and 200-day averages, their slope, 3-month strength vs the S&amp;P 500 and distance from the 52-week high. Score 0 to 100." };
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var app = document.getElementById("app");
  var S = { latest: null, track: null, hz: "mispricing", raf: 0, fstep: 0, keep: false, sec: null };
  /* iOS Safari only shows :active press feedback when a touch listener exists; this one does nothing else */
  document.addEventListener("touchstart", function () {}, { passive: true });

  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function pct(x, d) { if (x == null || x !== x) return "n/a"; return (x >= 0 ? "+" : "") + (x * 100).toFixed(d == null ? 1 : d) + "%"; }
  function sgn(v) { v = Math.round(v); return S.hz === "mispricing" ? (v > 0 ? "+" : "") + v : String(v); }
  function cls(l) { return l === "Bullish" ? "" : l === "Bearish" ? "bear" : "neutral"; }
  /* Sets above 8 items are split into labelled groups of about 7, in order, so every item stays reachable. */
  function chunk(items, attrs, noun) {
    if (items.length <= 8) return items.join("");
    var per = Math.ceil(items.length / Math.ceil(items.length / 7)), out = "";
    for (var i = 0; i < items.length; i += per) out += "<div " + attrs + ' role="group" aria-label="' + noun + " " + (i + 1) + " to " + Math.min(i + per, items.length) + '">' + items.slice(i, i + per).join("") + "</div>";
    return out;
  }
  function load(u) { return fetch(u).then(function (r) { if (!r.ok) throw new Error(u); return r.json(); }); }
  function today() { return new Date().toISOString().slice(0, 10); }

  /* data states: skeleton rows for loading, a designed empty state, text for error. No spinner, no "Loading..." text. */
  function skeleton(rows) {
    var r = ""; for (var i = 0; i < (rows || 3); i++) r += '<span class="skel skel-row"></span>';
    return '<section class="hero skelbox" aria-hidden="true"><span class="skel skel-title"></span>' + r + "</section>";
  }
  /* ", N days old" (plus ", stale" past 4 days) for any dataset with its own date */
  function ageOf(d) {
    var b = window.ANSWER ? ANSWER.badge(d, today()) : null;
    return !b || b.days == null ? "" : ", " + b.days + (b.days === 1 ? " day old" : " days old") + (b.stale ? ", stale" : "");
  }
  function emptyState(what, creates) { return '<div class="empty" role="status"><b>' + what + "</b>" + creates + "</div>"; }

  /* persistent as-of badge with the age in days; the words (and the icon) carry the state, not the color */
  /* Use the newest valid gap, even if the watchdog returned dates out of order. */
  /* check: "ok" once data/watchdog.json loaded with a list of missed days, "failed" when it did not, else pending.
     Only a loaded check can say Fresh: the 4 day rule alone cannot see a missed Monday. */
  function showBadge(asof, gaps, check) {
    var el = document.getElementById("asofbadge"); if (!el || !window.ANSWER) return;
    var b = ANSWER.badge(asof, today()), missed = !b.stale && gaps && gaps.sort().pop(), unread = !b.stale && !missed && check === "failed";
    el.classList.toggle("stale", b.stale || missed || unread);
    var d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(asof), dd = d && new Date(Date.UTC(+d[1], +d[2] - 1, +d[3]));
    var when = dd ? dd.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).replace(",", "") : "";
    var verdict = b.stale ? "Stale, " + b.days + " days old" : check === "ok" ? "Fresh" :
      unread ? "Missed-scan check could not be read" : "Checking for missed scans";
    if (missed) verdict = missed < asof ? "Earlier scan missed on " + missed :
      "Scan missed, " + b.days + (b.days === 1 ? " day old" : " days old");
    var text = when ? "Daily scan as of <time datetime=\"" + esc(asof) + "\">" + esc(when) + "</time>" + " \u00b7 " + verdict : esc(b.text);
    el.setAttribute("data-asof", asof);
    el.innerHTML = (b.stale || missed || unread ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4l9 16H3z"/><path d="M12 10v5M12 17.5v.5"/></svg>' : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>') + "<span>" + text + "</span>";
  }

  /* answer-first header: one sentence, then 5 to 7 metrics, each with a comparison (no prior where the data has none) */
  function answerHeader(L, hz, prior) {
    var m = ANSWER.metrics(L, hz, prior);
    return '<dl class="metrics" aria-label="Scan at a glance">' + metricsHtml(m) + "</dl>";
  }
  function metricsHtml(m) {
    return m.map(function (k) {
      return "<div><dt>" + esc(k.label) + '</dt><dd><span class="mv">' + esc(k.value) + '</span><span class="mc">' + esc(k.compare) + "</span></dd></div>";
    }).join("");
  }

  /* ---------- funnel dot field ---------- */
  var CAP = [
    function (v) { return v[0].toLocaleString() + " stocks from the major indexes enter the scan."; },
    function (v) { return v[1].toLocaleString() + " pass the data checks (enough history, fresh, liquid, sane values)."; },
    function (v) { return v[2].toLocaleString() + " get a score from the rules."; },
    function (v) { return v[3].toLocaleString() + " rank at the top as the day's setups."; }
  ];
  function funnel(canvas, f, counters, stages) {
    cancelAnimationFrame(S.raf); if (S.stop) S.stop();
    var ctx = canvas.getContext("2d");
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var W = canvas.clientWidth, H = canvas.clientHeight;
    canvas.width = W * dpr; canvas.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var N = Math.min(f.universe, W < 600 ? 260 : 460);
    var scale = function (v) { return Math.max(v > 0 ? 1 : 0, Math.round(N * v / f.universe)); };
    var cut = [N, scale(f.passed_checks), scale(f.scored), scale(f.picks)];
    var seed = 7; function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
    var order = []; for (var i = 0; i < N; i++) order.push(i);
    for (var j = N - 1; j > 0; j--) { var k = Math.floor(rnd() * (j + 1)); var t = order[j]; order[j] = order[k]; order[k] = t; }
    var dots = [];
    for (i = 0; i < N; i++) {
      var rank = order[i], lvl = rank < cut[3] ? 3 : rank < cut[2] ? 2 : rank < cut[1] ? 1 : 0;
      dots.push({ x: rnd(), y: rnd(), ph: rnd() * 6.28, lvl: lvl, r: 1.2 + rnd() * 1.4 });
    }
    var vals = [f.universe, f.passed_checks, f.scored, f.picks];
    /* counters start from the number on screen, so a tap mid-count or a step back never snaps to zero first */
    var shown = [0, 0, 0, 0], from = [0, 0, 0, 0];
    /* writes only what changed, so a running count touches one text node per frame instead of restyling all four stages */
    var onState = [null, null, null, null], txt = ["", "", "", ""];
    function setStage(s, p) {
      for (var q = 0; q < 4; q++) {
        var on = q <= s;
        if (onState[q] !== on) { stages[q].classList.toggle("on", on); onState[q] = on; }
        var to = on ? vals[q] : 0;
        shown[q] = from[q] + (to - from[q]) * p;
        var t = Math.round(shown[q]).toLocaleString();
        if (txt[q] !== t) { counters[q].textContent = t; txt[q] = t; }
      }
    }
    function draw(time, stage, p) {
      ctx.clearRect(0, 0, W, H);
      var padX = 18, padY = 18, gw = W - padX * 2, gh = H - padY * 2;
      for (var n = 0; n < dots.length; n++) {
        var d = dots[n];
        var surv = d.lvl >= stage, picked = stage === 3 && surv;
        var bx = padX + d.x * gw, by = padY + d.y * gh;
        /* Keep the field visible as it narrows toward the picks on the right. */
        if (stage === 3) {
          var endX = picked ? 0.9 + d.x * 0.1 : d.x * 0.88;
          bx += (endX - d.x) * gw * p;
          by += (H / 2 - by) * (picked ? 0.9 : 0.86 * d.x) * p;
        }
        var drift = reduce ? 0 : 3;
        var x = bx + Math.sin(time * 0.0006 + d.ph) * drift, y = by + Math.cos(time * 0.0005 + d.ph * 1.3) * drift;
        var a;
        if (stage === 0) a = 0.28 + 0.55 * p;
        else if (surv) a = 0.85;
        else {
          var start = d.lvl === stage - 1 ? 0.85 : 0.08;
          a = start + ((stage === 3 ? 0.55 : 0.08) - start) * p;
        }
        var r = d.r * (picked ? 1 + 1.2 * p : 1);
        ctx.fillStyle = picked ? "rgba(230,233,235," + a + ")" : surv ? "rgba(201,211,218," + a * 0.75 + ")" : "rgba(155,162,168," + a + ")";
        ctx.beginPath(); ctx.arc(x, y, r, 0, 6.2832); ctx.fill();
      }
    }
    /* a lens switch redraws the view; it keeps the step the reader was on instead of restarting the story */
    var keep = S.keep; S.keep = false;
    var cur = reduce ? 3 : keep ? S.fstep : 0, ts = keep || reduce ? -1e9 : performance.now(), timer = 0, desktop = window.innerWidth >= 760;
    S.fstep = cur;
    function go(s, instant) { from = shown.slice(); cur = Math.max(0, Math.min(3, s)); S.fstep = cur; ts = instant ? -1e9 : performance.now(); lastP = 0; caption(); wake(); }
    function stop() { clearTimeout(timer); timer = 0; }
    function caption() {
      var c = document.getElementById("cap"); if (!c) return;
      c.textContent = (cur + 1) + " of 4. " + CAP[cur](vals);
      for (var q = 0; q < 4; q++) stages[q].setAttribute("aria-current", q === cur ? "step" : "false");
      var nx = document.getElementById("nx"); if (nx) nx.textContent = cur === 3 ? "Replay" : "Next step";
    }
    function tick() { if (cur < 3) { go(cur + 1); timer = setTimeout(tick, 2300); } else timer = 0; }
    if (keep) from = [0, 1, 2, 3].map(function (q) { return q <= cur ? vals[q] : 0; });
    stages.forEach(function (el, q) { el.addEventListener("click", function () { stop(); go(q); }); });
    var nx = document.getElementById("nx"), sk = document.getElementById("sk");
    if (nx) nx.addEventListener("click", function () { stop(); go(cur === 3 ? 0 : cur + 1); });
    if (sk) sk.addEventListener("click", function () { stop(); go(3, true); });
    caption();
    if (!reduce && desktop && !keep) timer = setTimeout(tick, 1200);
    /* The frame loop only runs while something moves: a stage transition, or the idle drift while the field is on
       screen, the tab is visible and someone was active in the last 10 s. Phones and reduced motion get no idle drift,
       so the field settles into a still frame and the main thread goes quiet. Anything that wakes it restarts the loop. */
    var seen = true, last = 0, lastP = 0, poke = performance.now(), running = false, myRaf = 0;
    var driftOK = !reduce && desktop && !(window.matchMedia && matchMedia("(hover: none)").matches);
    function moving(now) { return now - ts < 1100 || (driftOK && seen && !document.hidden && now - poke < 10000); }
    function loop(now) {
      running = false;
      if (S.raf !== myRaf) return; /* a newer view owns the loop */
      var p = Math.min(1, (now - ts) / 1100); p = 1 - Math.pow(1 - p, 3);
      /* idle drift is drawn at about 24 fps; transitions every frame */
      if (p < 1 || lastP < 1 || now - last > 40) { setStage(cur, p); draw(now, cur, p); last = now; lastP = p; }
      if (moving(now)) { running = true; myRaf = S.raf = requestAnimationFrame(loop); }
    }
    function wake() { poke = performance.now(); if (!running && canvas.isConnected) { running = true; myRaf = S.raf = requestAnimationFrame(loop); } }
    if (window.IntersectionObserver) new IntersectionObserver(function (e) { seen = e[0].isIntersecting; if (seen) wake(); }).observe(canvas);
    /* the hero's CSS light drift pauses while the hero is off screen (class read by style.css) */
    var hero = canvas.closest(".hero");
    if (hero && window.IntersectionObserver) new IntersectionObserver(function (e) { hero.classList.toggle("still", !e[0].isIntersecting); }).observe(hero);
    /* it also holds still while the page scrolls: the light moving under the glass nav made the nav blur re-render every frame */
    S.hero = hero;
    if (!S.scrollWired) {
      S.scrollWired = true;
      var st = 0;
      window.addEventListener("scroll", function () {
        var h = S.hero; if (!h || !h.isConnected) return;
        if (!st) h.classList.add("scrolling");
        clearTimeout(st); st = setTimeout(function () { st = 0; if (S.hero) S.hero.classList.remove("scrolling"); }, 180);
      }, { passive: true });
    }
    canvas.parentNode.addEventListener("pointermove", function () { if (driftOK && performance.now() - poke > 500) wake(); }, { passive: true });
    if (!S.visWired) { S.visWired = true; document.addEventListener("visibilitychange", function () { if (!document.hidden && S.wake) S.wake(); }); }
    S.wake = wake;
    wake();
    S.stop = stop;
  }

  /* ---------- views ---------- */
  function listHtml(rows, kind) {
    if (!rows.length) return '<p class="note">No names on this list today.</p>';
    return rows.map(function (r, i) {
      return '<div class="row ' + kind + '"><div class="r1"><span class="rank">' + (i + 1) + '</span>' +
        '<a class="tk" href="#/lookup/' + encodeURIComponent(r.ticker) + '">' + esc(r.ticker) + '</a>' +
        '<span class="nm">' + esc(r.name) + '</span><span class="chip">' + esc(r.label) + '</span></div>' +
        '<div class="bar"><div class="track"><div class="fill" style="width:' + (r.bar != null ? r.bar : r.score) + '%"></div></div><span class="sc">' + sgn(r.score) + '</span></div>' + ANSWER.scoreDate(S.latest.asof) + ANSWER.inputDates(r.price_date, S.latest.asof, S.hz === "mispricing" && r) +
        '<ul class="why">' + r.reasons.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>" + (r.thesis ? '<p class="note thesis">' + esc(r.thesis) + "</p>" : "") + "</div>";
    }).join("");
  }

  function heatColor(v, max) {
    if (v == null) return "rgba(126,132,136,.14)";
    var t = Math.max(-1, Math.min(1, v / max)), a = (0.14 + 0.5 * Math.abs(t)).toFixed(2);
    return t >= 0 ? "rgba(201,211,218," + (a * 0.6).toFixed(2) + ")" : "rgba(255,122,69," + (a * 0.6).toFixed(2) + ")";
  }
  function relTxt(v) { return v == null ? "n/a" : (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%"; }
  function sectorHtml(secs) {
    if (!secs || !secs.length) return "";
    var mx = 0.01;
    secs.forEach(function (s) { mx = Math.max(mx, Math.abs(s.rel_1w || 0), Math.abs(s.rel_1m || 0)); });
    var tiles = chunk(secs.map(function (s, i) {
      var det = "Calls by view (Bullish / Bearish): " + HZ.map(function (h) { var c = s.calls[h[0]]; return h[1] + " " + c.Bullish + " / " + c.Bearish; }).join(", ") + ". " + s.n + " stocks in the scan.";
      return '<button type="button" class="sec" data-i="' + i + '" aria-pressed="false" title="' + esc(s.name + ". " + det) + '">' +
        '<span class="sname">' + esc(s.name) + '</span>' +
        '<span class="cell" style="background:' + heatColor(s.rel_1w, mx) + '"><span class="label">1 week</span><b>' + relTxt(s.rel_1w) + '</b></span>' +
        '<span class="cell" style="background:' + heatColor(s.rel_1m, mx) + '"><span class="label">1 month</span><b>' + relTxt(s.rel_1m) + '</b></span>' +
        '<span class="bb"><span class="pos">' + s.bullish + ' Bullish</span><span class="neg">' + s.bearish + ' Bearish</span></span></button>';
    }), 'class="secgrp"', "Sectors");
    return '<section class="heat"><h2>Sector heat</h2><p class="lede">Each sector\'s average move in local currency returns minus the S&amp;P 500 (SPY) over 1 week and 1 month, with how many of its stocks the mispricing view calls Bullish or Bearish. Light gray is ahead of the index, orange is behind, dark gray is level. Tap a tile for the other views.</p>' +
      '<div class="twrap"><span class="swipe" id="hsw" aria-hidden="true">Swipe for more &rarr;</span><div class="tw heatrow" id="hrow">' + tiles + '</div></div>' +
      '<p class="note" id="hdet" aria-live="polite">Tap a sector to see its calls in every view.</p></section>';
  }
  function sectorWire(secs) {
    var row = document.getElementById("hrow"), sw = document.getElementById("hsw"), det = document.getElementById("hdet");
    if (!row) return;
    [].forEach.call(row.querySelectorAll(".sec"), function (b) {
      b.addEventListener("click", function () {
        var s = secs[+b.getAttribute("data-i")]; S.sec = +b.getAttribute("data-i");
        [].forEach.call(row.querySelectorAll(".sec"), function (o) { o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
        det.textContent = s.name + ", " + s.n + " stocks. 1 week " + relTxt(s.rel_1w) + " and 1 month " + relTxt(s.rel_1m) + " vs SPY. Bullish / Bearish: " + HZ.map(function (h) { var c = s.calls[h[0]]; return h[1] + " " + c.Bullish + " / " + c.Bearish; }).join(", ") + ".";
      });
    });
    var upd = function () {
      tw_more(row);
      if (row.scrollLeft > 8 && sw) sw.hidden = true;
    };
    row.addEventListener("scroll", upd, { passive: true }); window.addEventListener("resize", upd); upd();
    if (S.sec != null) { var sb = row.querySelector('.sec[data-i="' + S.sec + '"]'); if (sb) sb.click(); }
  }
  function tw_more(tw) { tw.parentNode.classList.toggle("more", tw.scrollWidth - tw.clientWidth - tw.scrollLeft > 4); }

  function byIndexHtml(f) {
    var st = f.by_index_stages;
    if (!st) return "";
    var names = Object.keys(st.universe).sort(function (a, b) { return st.universe[b] - st.universe[a]; });
    var rows = names.map(function (n) {
      return '<tr><td data-label="Index">' + esc(n) + '</td><td data-label="In">' + st.universe[n].toLocaleString() + '</td><td data-label="With data">' + (st.with_data[n] || 0).toLocaleString() + '</td><td data-label="Passed checks">' + (st.passed_checks[n] || 0).toLocaleString() + "</td></tr>";
    }).join("");
    return '<details class="byix"><summary class="label">Funnel by index (a stock in two indexes counts in both)</summary><div class="tw" tabindex="0" role="region" aria-label="Funnel by index"><table class="cardtbl"><thead><tr><th>Index</th><th>In</th><th>With data</th><th>Passed checks</th></tr></thead><tbody>' + rows + "</tbody></table></div></details>";
  }

  function dropNote() {
    var d = (S.latest && S.latest.dropped_baskets) || [];
    var fb = (S.latest && S.latest.universe_fallbacks) || [];
    function count(n) {
      return Number.isInteger(n) && n >= 0 ? n.toLocaleString() + (n === 1 ? " stock" : " stocks") : "count unknown";
    }
    var inc = STALE.incompleteNote(S.latest && S.latest.incomplete);
    return (inc ? '<p class="note incnote" role="status">' + esc(inc) + "</p>" : "") +
      d.map(function (x) { return '<p class="note dropnote" role="status">' + esc(x.name) + " had no usable stocks on " + esc(x.date) + ", this scan ran without it (" + count(S.latest.funnel.mispricing.universe) + " in the scan).</p>"; }).join("") +
      fb.map(function (x) {
        var what = x.source === "cache" ? "its saved list from " + esc(x.asof || "an earlier date") + (x.stale ? ", which may be out of date" : "") : "a short backup list of its largest names, not the full index";
        return '<p class="note fbnote' + (x.stale ? " stale-note" : "") + '" role="status">' + (x.stale ? "<b>Stale:</b> " : "") + esc(x.name) + " live list unavailable on " + esc(x.date) + ", this scan used " + what + " (" + count(x.count) + ").</p>";
      }).join("");
  }

  /* fills the Picks comparison from the prior scan once v5.json (changes vs the previous scan) arrives; without it the tile keeps "no prior" */
  function priorCompare(L, hz) {
    if (!window.V5 || !V5.data || L.incomplete) return; /* nothing was logged: an earlier night's new calls are not tonight's */
    V5.data().then(function (d) {
      var c = d && d.changes, dl = app.querySelector(".metrics");
      if (!c || c.empty || !dl || !dl.isConnected) return;
      dl.innerHTML = metricsHtml(ANSWER.metrics(L, hz, { date: c.previous, "new": c["new"].filter(function (x) { return x.lens === hz; }).length }));
    }).catch(function () {});
  }

  /* one caption above a score table: what the score means, as-of and universe, a method link, then the dropped-stock line */
  function provHtml(hz) {
    var L = S.latest, dl = ANSWER.dropped(L, hz);
    return '<p class="note prov">' + HZHELP[hz] + " " + esc(ANSWER.provenance(L, hz)) + '. <a href="#/how">How scores are made</a></p>' +
      (dl ? '<p class="note dropped-line">' + esc(dl) + '. <a href="#/how">Method</a></p>' : "");
  }

  function home() {
    var L = S.latest;
    var f = L.funnel[S.hz];
    var tabs = HZ.map(function (h) {
      return '<button class="tab" role="tab" data-hz="' + h[0] + '" aria-selected="' + (S.hz === h[0]) + '">' + h[1] + "</button>";
    }).join("");
    var h = L.horizons[S.hz];
    var body = provHtml(S.hz) + '<div class="cols fade"><div class="bull"><div class="listhead"><h3>Bullish</h3><span class="label">' + h.counts.Bullish + ' of ' + f.scored + ' scored</span></div>' + listHtml(h.top_bull, "bull") +
      '</div><div class="bear"><div class="listhead"><h3>Bearish</h3><span class="label">' + h.counts.Bearish + ' of ' + f.scored + ' scored</span></div>' + listHtml(h.top_bear, "bear") + "</div></div>";
    var nIdx = Object.keys(L.funnel.by_index).length;
    var chips = chunk(L.indexes.map(function (i) { return '<span class="ix"><span class="label">' + esc(i.name) + '</span><b class="' + (i.chg_1d == null ? "" : i.chg_1d < 0 ? "neg" : "pos") + '">' + (i.chg_1d == null ? "" : '<span aria-hidden="true">' + (i.chg_1d < 0 ? "\u25bc " : "\u25b2 ") + "</span>") + pct(i.chg_1d) + "</b></span>"; }), 'class="ixg"', "Indexes");
    app.innerHTML =
      '<section class="hero answer">' +
      '<h1>' + f.universe.toLocaleString() + ' stocks in.<br><em>' + f.picks + ' setups out.</em></h1>' + answerHeader(L, S.hz, null) +
      '<p class="lede">Every weekday after the close we run each stock from the major indexes through data checks, a valuation model and a handful of plain price rules, then rank the strongest bullish and bearish setups. Every call is logged and graded against the S&amp;P 500 when its window closes.' + ungradedNote(L.ungraded_overdue) + '</p>' +
      '<div class="field"><canvas id="cv" aria-label="Animated field of dots. Each dot is a stock, narrowing from the full universe to the final picks." role="img"></canvas>' +
      '<div class="stages">' + ["Universe", "Passed checks", "Scored", "Picks"].map(function (n, q) { return '<button type="button" class="stage"><span class="k">' + n + '</span><span class="n">' + [f.universe, f.passed_checks, f.scored, f.picks][q].toLocaleString() + "</span></button>"; }).join("") + "</div></div>" +
      '<div class="story"><p id="cap" class="cap" aria-live="polite"></p><div class="ctl"><button type="button" id="nx" class="btn">Next step</button><button type="button" id="sk" class="btn ghost">Skip animation</button></div></div>' + byIndexHtml(L.funnel) + '</section>' + sectorHtml(L.sectors) +
      '<div class="ixs" tabindex="0" role="region" aria-label="Index moves today">' + chips + '</div>' + dropNote() + '<div class="tabs" role="tablist">' + tabs + "</div>" + body;
    sectorWire(L.sectors);
    requestAnimationFrame(function () { app.classList.remove("boot"); app.removeAttribute("aria-busy"); });
    if (window.V5) V5.changes(app);
    priorCompare(L, S.hz);
    var cv = document.getElementById("cv");
    funnel(cv, f, [].slice.call(app.querySelectorAll(".stage .n")), [].slice.call(app.querySelectorAll(".stage")));
    [].forEach.call(app.querySelectorAll(".tab"), function (b) {
      b.addEventListener("click", function () {
        S.hz = b.getAttribute("data-hz"); S.keep = true; home();
        /* the view is redrawn, so focus goes back to the tab the reader pressed */
        var nb = app.querySelector(".tab[aria-selected=true]"); if (nb) nb.focus({ preventScroll: true });
      });
    });
  }

  /* ---------- landing: the replay is the hero, then one line, the ticker search and three ways in ----------
     Spec: docs/forecast-cone-animation.md (landing section). The scan itself moved one click deeper, to #/scan. */
  function landing() {
    var L = S.latest, f = L.funnel.mispricing, nIdx = Object.keys(L.funnel.by_index).length;
    if (S.rg) { V5.unmount(S.rg); S.rg = null; }
    /* first paint: the static prerendered Today block stays (it is the LCP); the live desk is inserted after it */
    /* Reuse only the snapshot validated against this scan, including after a route change. */
    if (S.snapshot && !S.snapshot.isConnected) app.replaceChildren(S.snapshot);
    var kept = app.querySelector("[data-prerender]"), old = document.getElementById("landing-live");
    if (old) old.remove();
    var notes = kept && kept.querySelector("[data-scan-notes]");
    /* Keep the first paint when the same notes are already visible. Repainting it delays LCP. */
    var drop = L.dropped_baskets || [], shown = notes ? notes.querySelectorAll(".dropnote") : [];
    if (notes && (shown.length !== drop.length || drop.some(function (x, i) { return shown[i].textContent.indexOf(x.name + " had no usable stocks on " + x.date) !== 0; }) || notes.dataset.scanNotes !== JSON.stringify(L.universe_fallbacks || []))) {
      notes.innerHTML = dropNote();
    }
    var html =
      '<div class="desk"><div class="desk-title">' + (kept ? "" : "<h1>Today</h1>") + '</div><div class="desk-find">' +
      '<form class="search lsearch" id="lf" autocomplete="off" role="search"><label class="sr" for="lq">Ticker</label><input type="search" id="lq" list="ltl" placeholder="Ticker, e.g. GOOGL" enterkeyhint="go"><datalist id="ltl"></datalist><button type="submit" class="btn">Open</button></form>' +
      '<p class="note lnote" id="lmsg" role="status"></p></div><a class="desk-scan" href="#/scan">View scan <span aria-hidden="true">&rarr;</span></a></div>' +
      (kept ? "" : '<section class="answer" aria-label="Today at a glance"><p class="answerline">' + esc(ANSWER.sentence(L, "mispricing")) + "</p></section>") +
      (kept && kept.querySelector("#tmhost") ? "" : '<div class="tmhost" id="tmhost"></div>') +
      provHtml("mispricing") + '<section class="lhero"><div class="lhtext"><span class="label">Replay on past data &middot; not a forecast</span>' +
      '<h2>How far does a stock <em>really</em> move?</h2></div>' +
      '<p class="lfeat label" id="lfeat">&nbsp;</p><div class="lstage" id="lstage"></div>' +
      '<div class="lflow"><p class="lede lone">Market Scanner runs ' + f.universe.toLocaleString() + " stocks from " + nIdx + ' major indexes through plain rules every weekday, logs every call and grades it against the S&amp;P 500 when its window closes.' + ungradedNote(L.ungraded_overdue) + '</p></div></section>' + (notes ? '' : dropNote()) +
      '<section class="lcards" aria-label="Where to go next">' +
      '<a class="lcard" href="#/scan"><span class="label">Today\u2019s scan</span><b>' + f.universe.toLocaleString() + " in, " + f.picks + ' setups out</b><span class="lsub">The full funnel, sectors and the ranked bullish and bearish lists.</span><span class="lgo">Open the scan &rarr;</span></a>' +
      '<a class="lcard" id="lcs" href="#/lookup"><span class="label">Stock pages</span><b>Three years of price</b><span class="lsub">Candles, indicator layers, the volatility cone and the full five-round replay.</span><span class="lgo">Open a stock &rarr;</span></a>' +
      '<a class="lcard" href="#/track"><span class="label">Track record</span><b>Every call logged</b><span class="lsub">Calls are scored against the S&amp;P 500 over 5, 20 and 60 trading days. Repeat calls count once. Early results are noise, not proof.</span><span class="lgo">See the record &rarr;</span></a></section>';
    if (kept) { var live = document.createElement("div"); live.id = "landing-live"; live.innerHTML = html; kept.insertAdjacentElement("afterend", live); }
    else app.innerHTML = html;
    /* the terminal sits right under the scan figures, in space the static page already reserved; its data comes later */
    var term = document.getElementById("tmhost");
    if (term && !term.firstChild) term.innerHTML = window.TERM ? TERM.shell() : '<p class="note" role="status" style="margin:16px">The range terminal could not be opened. Reload to try again. The scan figures above are not affected.</p>';
    requestAnimationFrame(function () { app.classList.remove("boot"); app.removeAttribute("aria-busy"); });
    var host = document.getElementById("lstage"), stocks = {};
    S.rgW = window.innerWidth;
    /* v5.json (about 850 KB) loads only after the first render and the load event, so it never competes with the LCP */
    function startHero() {
      if (!host.isConnected) return;
      S.rg = V5.hero({ host: host, after: host, side: host.clientWidth >= 900, onTicker: function (t, d) {
      stocks = d.stocks;
      var fe = document.getElementById("lfeat"); if (fe) fe.textContent = "Featured: " + t + ", the largest company by US-dollar market cap with a stock page. Not a pick.";
      var cs = document.getElementById("lcs"); if (cs) { cs.href = "#/stock/" + encodeURIComponent(t); cs.querySelector(".lgo").innerHTML = "Open " + esc(t) + " &rarr;"; }
      var dl = document.getElementById("ltl"); if (dl) dl.innerHTML = Object.keys(d.stocks).sort().map(function (k) { return '<option value="' + esc(k) + '">'; }).join("");
      } });
      /* same featured stock as the replay, real scan numbers (terminal.js) */
      if (window.TERM && V5.data) V5.data().then(function (d) {
        var t = V5.featured(d);
        return load("data/charts/" + encodeURIComponent(TICKERFILE.fileStem(t)) + ".json").then(function (c) { if (term.isConnected) return TERM.mount(term, L, t, c, d.stocks[t].name); });
      }).catch(function () { if (term.isConnected) TERM.fail(term); });
    }
    if (!kept) startHero();
    else {
      var go = function () { if (window.requestIdleCallback) requestIdleCallback(startHero, { timeout: 3000 }); else setTimeout(startHero, 300); };
      if (document.readyState === "complete") go(); else window.addEventListener("load", go, { once: true });
    }
    document.getElementById("lf").addEventListener("submit", function (e) {
      e.preventDefault();
      var q = document.getElementById("lq").value.trim().toUpperCase(); if (!q) { document.getElementById("lmsg").textContent = "Type a ticker first."; return; }
      location.hash = stocks[q] ? "#/stock/" + encodeURIComponent(q) : "#/lookup/" + encodeURIComponent(q);
    });
  }

  function spark(vals) {
    var w = 600, h = 110, mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals), sp = mx - mn || 1;
    var pts = vals.map(function (v, i) { return (i / (vals.length - 1) * w).toFixed(1) + "," + (h - 8 - (v - mn) / sp * (h - 16)).toFixed(1); });
    var first = vals[0], last = vals[vals.length - 1];
    var move = ANSWER.direction(first, last) + " from " + first + " to " + last;
    return '<svg class="spark" viewBox="0 0 ' + w + " " + h + '" preserveAspectRatio="none" role="img" aria-label="Last ' + vals.length + ' closes. ' + esc(move) + '"><defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#c9d3da" stop-opacity=".28"/><stop offset="1" stop-color="#c9d3da" stop-opacity="0"/></linearGradient></defs>' +
      '<polygon points="0,' + h + " " + pts.join(" ") + " " + w + "," + h + '" fill="url(#g)"/><polyline points="' + pts.join(" ") + '" fill="none" stroke="#c9d3da" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>' +
      '<span class="label">' + esc(move) + '</span>';
  }

  function hzCard(name, r, signed, priceDate) {
    if (!r) return '<div class="hz"><span class="label">' + name + '</span><p class="note">Not enough data to score this view.</p></div>';
    return '<div class="hz"><span class="label">' + name + '</span>' + ANSWER.scoreDate(S.latest.asof) + ANSWER.inputDates(priceDate, S.latest.asof, signed && r) + '<div class="r1" style="margin-top:8px"><span class="big ' + (r.label === "Bearish" ? "neg" : "") + '">' + (signed && r.score > 0 ? "+" : "") + Math.round(r.score) + '</span><span class="chip ' + cls(r.label) + '">' + esc(r.label) + "</span></div>" +
      '<div class="bar" style="margin-left:0"><div class="track"><div class="fill ' + cls(r.label) + '" style="width:' + (signed ? (r.score + 100) / 2 : r.score) + '%"></div></div></div>' +
      '<ul class="why" style="margin-left:0">' + r.reasons.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></div>";
  }

  function lookup(sym) {
    var LK = S.lk;
    var picks = S.latest.horizons.mispricing.top_bull.slice(0, 4).concat(S.latest.horizons.mispricing.top_bear.slice(0, 3)).map(function (r) { return r.ticker; });
    app.innerHTML = '<section class="hero"><h1>Look up <em>any</em> name.</h1>' +
      '<p class="lede">Type a ticker to see the mispricing score, both technical horizons, the reasons behind each score, and its last 60 closes.</p>' +
      '<form class="search" id="f" autocomplete="off"><input type="search" id="q" list="tl" placeholder="Try ' + esc(picks[0] || "a ticker") + '" aria-label="Ticker" value="' + esc(sym || "") + '"><datalist id="tl"></datalist></form>' +
      '<div class="sugg">' + picks.map(function (p) { return '<button type="button" data-t="' + esc(p) + '">' + esc(p) + "</button>"; }).join("") + '</div><p class="sr" id="lstat" role="status"></p><div id="res"></div></section>';
    var q = document.getElementById("q"), res = document.getElementById("res");
    function show(v) {
      if (!LK) return;
      v = (v || "").trim().toUpperCase();
      if (!LK[v] && LK[v.replace(".", "-")]) v = v.replace(".", "-");
      if (!v) { res.innerHTML = ""; return; }
      var r = LK[v];
      if (!r) { res.innerHTML = '<p class="note">No scored data for "' + esc(v) + '" in the latest scan. It may be outside the universe or failed a data check.</p>'; return; }
      var price = r.ch && window.V5 ? V5.chartBox(v) : (r.spark && r.spark.length >= 2 ? spark(r.spark) + '<p class="note">Last 60 closes. The full 3-year chart and price tiles are drawn only for tickers the scan has called.</p>' : '<p class="note">No price history for this ticker in the latest scan.</p>');
      res.innerHTML = '<div class="card fade"><span class="label">' + esc((r.ix && r.ix.length > 1 ? r.ix.join(", ") + " | " : r.i ? r.i + " | " : "") + (r.s || "")) + "</span><h2>" + esc(v) + " <span style=\"color:var(--muted);font-size:.5em\">" + esc(r.n) + '</span></h2><div class="meta"><span class="label">Scan close ' + (r.price_date === undefined ? esc(S.latest.asof.slice(5)) : STALE.validScanDate(r.price_date, S.latest.asof) ? esc(r.price_date.slice(5)) : "date unknown") + ' ' + (r.c == null ? "n/a" : (Math.abs(r.c) < 1 ? String(+r.c.toPrecision(4)) : r.c.toFixed(2)) + (r.cur ? " " + esc(r.cur) : "")) + '</span></div>' +
        price + '<div class="hzs">' + hzCard("Mispricing", r.mp, true, r.price_date) + hzCard("Short-term", r.st, false, r.price_date) + hzCard("Swing", r.sw, false, r.price_date) + '</div><p class="note">Mechanical rules on past data, not a forecast. Not investment advice.</p></div>';
      var cb = res.querySelector(".chartbox"); if (cb) V5.chart(cb);
      if (window.V5) V5.link(res, v);
    }
    q.addEventListener("input", function () {
      show(q.value);
      // A native datalist selection fires input without a form submission.
      if (res.querySelector("h2")) say();
      else document.getElementById("lstat").textContent = "";
    });
    /* a screen reader hears the answer to a search; the card itself is too long to read out */
    function say() {
      var head = res.querySelector("h2"), status = document.getElementById("lstat");
      var message = head ? "Showing " + head.textContent : res.textContent;
      if (status.textContent !== message) status.textContent = message;
    }
    document.getElementById("f").addEventListener("submit", function (e) { e.preventDefault(); if (!LK) return; if (!q.value.trim()) { res.innerHTML = '<p class="note">Type a ticker first.</p>'; say(); return; } show(q.value); say(); });
    [].forEach.call(app.querySelectorAll(".sugg button"), function (b) { b.addEventListener("click", function () { q.value = b.getAttribute("data-t"); show(q.value); if (LK) say(); }); });
    var back = window.history && history.state && history.state.returnTo;
    q.value = back && back.query || sym || "";
    function ready() {
      document.getElementById("tl").innerHTML = Object.keys(LK).sort().map(function (k) { return '<option value="' + esc(k) + '">'; }).join("");
      show(q.value);
      if (q.value.trim()) say();
    }
    if (LK) ready();
    else {
      var hash = location.hash;
      app.classList.add("boot");
      res.innerHTML = '<span class="skel skel-row" role="status" aria-label="Ticker list is on its way"></span>';
      var request = load("data/latest.json");
      S.lookupRequest = request;
      request.then(function (d) {
        if (location.hash !== hash || request !== S.lookupRequest) return;
        if (d.asof !== S.latest.asof || !d.lookup || typeof d.lookup !== "object" ||
            Array.isArray(d.lookup) || !Object.keys(d.lookup).length) throw new Error("Invalid ticker list");
        LK = S.lk = d.lookup;
        app.classList.remove("boot");
        ready();
      }).catch(function () {
        if (location.hash !== hash || request !== S.lookupRequest) return;
        app.classList.remove("boot");
        S.lk = null;
        app.innerHTML = '<section class="hero"><h1>Lookup <em>unavailable.</em></h1><p class="lede">The ticker file could not be loaded. Try again later. Not investment advice.</p></section>';
      });
    }
  }

  /* ---------- scroll region with a "more to the side" hint ---------- */
  function scrollRegion(inner, label, id) {
    return '<div class="twrap"><span class="swipe" id="sw-' + id + '" aria-hidden="true">Scroll sideways for more &rarr;</span>' +
      '<div class="tw" id="tw-' + id + '" tabindex="0" role="region" aria-label="' + esc(label) + '">' + inner + "</div></div>";
  }
  function watchScroll(id) {
    var tw = document.getElementById("tw-" + id), sw = document.getElementById("sw-" + id);
    if (!tw) return;
    var upd = function () {
      var more = tw.scrollWidth - tw.clientWidth - tw.scrollLeft > 4;
      tw.parentNode.classList.toggle("more", more);
      if (tw.scrollLeft > 8 && sw) sw.hidden = true;
    };
    tw.addEventListener("scroll", upd, { passive: true }); window.addEventListener("resize", upd); upd();
    if (window.ResizeObserver) new ResizeObserver(upd).observe(tw);
  }

  /* ---------- long-term tab: SEC 10-K quality and valuation ---------- */
  function secUrl(cik, accn) { return "https://www.sec.gov/Archives/edgar/data/" + parseInt(cik, 10) + "/" + String(accn).replace(/-/g, "") + "/"; }
  function ltBatch() { return window.innerWidth < 760 ? 12 : 60; }
  var LT = { sort: "ck", q: "", n: ltBatch() };
  function ltCell(r, k, fmt, label) {
    var m = r[k];
    if (!m) return '<td class="num na" data-label="' + esc(label) + '" title="' + esc((r.nr && r.nr[k]) || "Not reported in a form we can read") + '">n/a</td>';
    return '<td class="num" data-label="' + esc(label) + '"><a class="fig" target="_blank" rel="noopener" href="' + secUrl(r.cik, m.a || r.a) + '" title="Open the SEC filing for fiscal year ending ' + esc(r.fy) + '">' + fmt(m) + "</a></td>";
  }
  function fp(x, d) { return (x * 100).toFixed(d == null ? 1 : d) + "%"; }
  var LTSORT = {
    ck: function (r) { return r.cm ? r.ck / r.cm + r.cm / 100 : -1; },
    rev_cagr: function (r) { return r.rev_cagr ? r.rev_cagr.v : -9; },
    fcf_margin: function (r) { return r.fcf_margin ? r.fcf_margin.v : -9; },
    roic: function (r) { return r.roic ? r.roic.v : -9; },
    debt_ebitda: function (r) { return r.debt_ebitda ? -r.debt_ebitda.v : -999; },
    t: function (r) { return r.t; }
  };
  function ltRows() {
    var q = LT.q.trim().toLowerCase(), f = LTSORT[LT.sort];
    var rows = S.lt.rows.filter(function (r) { return !q || r.t.toLowerCase().indexOf(q) === 0 || r.n.toLowerCase().indexOf(q) >= 0; });
    rows.sort(function (a, b) { var x = f(a), y = f(b); return LT.sort === "t" ? (x < y ? -1 : 1) : (y - x) || (a.t < b.t ? -1 : 1); });
    return rows;
  }
  function ltBody() {
    var rows = ltRows(), shown = rows.slice(0, LT.n);
    var html = shown.map(function (r) {
      return '<tr><td class="stk" data-label="Name"><a class="tk" href="#/lookup/' + encodeURIComponent(r.t) + '">' + esc(r.t) + '</a><span class="nm2">' + esc(r.n) + "</span></td>" +
        '<td class="num" data-label="Checks" title="' + esc(S.lt.rules.join("; ")) + '">' + r.ck + " of " + r.cm + "</td>" +
        ltCell(r, "rev_cagr", function (m) { return fp(m.v) + " <small>" + m.yrs + "y</small>"; }, "Revenue CAGR") +
        ltCell(r, "op_margin", function (m) { return fp(m.v) + " <small>" + (m.d >= 0 ? "+" : "") + (m.d * 100).toFixed(1) + " pts</small>"; }, "Op margin, 5y change") +
        ltCell(r, "fcf_margin", function (m) { return fp(m.v); }, "FCF margin") +
        ltCell(r, "roic", function (m) { return fp(m.v); }, "ROIC proxy") +
        ltCell(r, "shares", function (m) { return (m.v >= 0 ? "+" : "") + fp(m.v); }, "Shares, 2y") +
        ltCell(r, "debt_ebitda", function (m) { return m.v.toFixed(1) + "x"; }, "Debt / EBITDA") +
        ltCell(r, "fcf_yield", function (m) { return fp(m.v); }, "FCF yield") +
        ltCell(r, "ev_ebitda", function (m) { return m.v.toFixed(1) + "x"; }, "EV / EBITDA") + "</tr>";
    }).join("");
    return { html: html, total: rows.length, shown: shown.length };
  }
  function longterm() {
    var D = S.lt, c = D.coverage;
    function head(k, label, sortable) { return "<th" + (k && LT.sort === k ? ' aria-sort="descending"' : "") + ">" + label + "</th>"; }
    var tbl = '<table id="lttable" class="cardtbl"><thead><tr><th>Name</th>' + head("ck", "Checks") + head("rev_cagr", "Revenue CAGR") + head(0, "Op margin, 5y change") + head("fcf_margin", "FCF margin") + head("roic", "ROIC proxy") + head(0, "Shares, 2y") + head("debt_ebitda", "Debt / EBITDA") + head(0, "FCF yield") + head(0, "EV / EBITDA") + "</tr></thead><tbody id=\"ltbody\"></tbody></table>";
    app.innerHTML = '<section class="hero"><h1>Ten years of <em>10-K numbers.</em></h1>' +
      '<p class="label" id="lt-asof">Long-term data as of ' + esc(D.built || "unknown") + ageOf(D.built) + "</p>" +
      '<p class="lede">Quality and valuation for ' + D.count + " of " + D.universe + " S&amp;P 500 names, built only from annual SEC filings. Every figure links to the filing it came from. Mechanical rules on reported numbers: not forecasts, and nothing here is a recommendation. <strong>Not investment advice.</strong></p></section>" +
      '<section class="lt"><div class="ltbar"><label class="label" for="ltq">Find a name</label><input id="ltq" type="search" placeholder="Ticker or company" autocomplete="off" value="' + esc(LT.q) + '">' +
      '<label class="label" for="lts">Sort by</label><select id="lts"><option value="ck">Checks passed</option><option value="rev_cagr">Revenue CAGR</option><option value="fcf_margin">FCF margin</option><option value="roic">ROIC proxy</option><option value="debt_ebitda">Lowest debt / EBITDA</option><option value="t">Ticker A to Z</option></select></div>' +
      '<p class="note" id="ltcount" aria-live="polite"></p>' + scrollRegion(tbl, "Long-term SEC 10-K table", "lt") +
      '<p class="center"><button type="button" class="more-btn" id="ltmore">Show more</button></p>' +
      '<details class="how"><summary>How these are computed</summary><ul>' +
      "<li><b>Source:</b> SEC EDGAR XBRL companyfacts. 10-K annual facts only, one fact per period, the latest filing wins if a number was restated. Fiscal year of the latest 10-K is in each link.</li>" +
      "<li><b>Revenue CAGR:</b> compound growth over the longest span up to 10 years that the filings cover (at least 5).</li>" +
      "<li><b>Op margin:</b> operating income over revenue, with the change in points versus 5 years earlier.</li>" +
      "<li><b>FCF margin:</b> operating cash flow minus capital spending, over revenue.</li>" +
      "<li><b>ROIC proxy:</b> operating income after the company's own tax rate (21% if unusable, capped at 35%), over debt plus equity minus cash at year end. A proxy, not the company's own figure.</li>" +
      "<li><b>Shares, 2y:</b> change in diluted weighted shares over two years, both ends from the newest filing so splits line up.</li>" +
      "<li><b>Debt / EBITDA:</b> tagged debt over operating income plus depreciation and amortization. Shown only when EBITDA is positive. Finance leases count only where a company tags them inside its debt line; operating leases are left out.</li>" +
      "<li><b>FCF yield and EV / EBITDA:</b> use the last scan price and the 10-K cover share count (share classes added up). A price is a snapshot, so these move daily. Withheld (n/a) when the share count and the scan's market value disagree by more than about a third, for example after a split or merger.</li>" +
      "<li><b>Checks:</b> six yes or no tests: " + D.rules.map(esc).join("; ") + ". The count is of tests that could be measured. Banks, insurers and others without an operating income line show n/a.</li>" +
      "<li><b>Coverage:</b> revenue CAGR " + c.rev_cagr + ", operating margin " + c.op_margin + ", FCF margin " + c.fcf_margin + ", ROIC proxy " + c.roic + ", share change " + c.shares + ", debt / EBITDA " + c.debt_ebitda + ", FCF yield " + c.fcf_yield + ", EV / EBITDA " + c.ev_ebitda + " of " + D.count + " names. Data built " + esc(D.built) + ".</li></ul></details></section>";
    var q = document.getElementById("ltq"), sel = document.getElementById("lts"), more = document.getElementById("ltmore");
    sel.value = LT.sort;
    var pending;
    function draw() {
      clearTimeout(pending);
      if (!q.isConnected) return;
      var r = ltBody();
      document.getElementById("ltbody").innerHTML = r.html;
      document.getElementById("ltcount").textContent = "Showing " + r.shown + " of " + r.total + " names" + (LT.q ? " matching your search" : "") + ". Higher check counts are not a forecast.";
      more.hidden = r.shown >= r.total;
    }
    q.addEventListener("input", function () {
      LT.q = q.value; LT.n = ltBatch();
      clearTimeout(pending);
      pending = setTimeout(draw, 200);
    });
    sel.addEventListener("change", function () { LT.sort = sel.value; LT.n = ltBatch(); draw(); });
    more.addEventListener("click", function () { LT.n += 120; draw(); });
    draw(); watchScroll("lt");
  }

  /* sorted, direct-labelled bars replace the old donut: progress to the minimum sample, then average excess vs the S&P 500 per lens */
  function trackBars(T, p, noise) {
    var rows = Object.keys(T.by_lens).map(function (k) {
      var L = T.by_lens[k], best = null;
      Object.keys(L.windows).forEach(function (w) { if (L.windows[w].graded > 0) best = w; });
      var v = best && L.windows[best].avg_excess_pct != null ? L.windows[best].avg_excess_pct : null;
      return { name: HZNAME[k] || k, v: v, best: best };
    }).sort(function (a, b) { return (b.v == null ? -Infinity : b.v) - (a.v == null ? -Infinity : a.v); });
    var mx = Math.max.apply(null, rows.map(function (r) { return r.v == null ? 0 : Math.abs(r.v); }).concat([0.01]));
    var bars = rows.map(function (r) {
      if (r.v == null) return '<div class="tbrow"><span>' + esc(r.name) + '</span><span class="tbtrack"></span><span class="tbv">none yet</span></div>';
      var w = (Math.abs(r.v) / mx * 50).toFixed(1);
      return '<div class="tbrow"><span>' + esc(r.name) + '</span><span class="tbtrack"><i class="' + (r.v < 0 ? "neg" : "") + '" style="width:' + w + "%;" + (r.v < 0 ? "right:50%" : "left:50%") + '"></i></span><span class="tbv">' + (r.v >= 0 ? "+" : "") + r.v.toFixed(2) + "% " + (r.v >= 0 ? "ahead" : "behind") + "</span></div>";
    }).join("");
    var prog = '<div class="tbrow"><span>Trading days</span><span class="tbtrack prog"><i style="left:0;width:' + (p * 100).toFixed(1) + '%"></i></span><span class="tbv">' + T.trading_days + " of " + T.min_days + "</span></div>";
    return '<div class="trackbars" role="group" aria-label="Track record at a glance"><h2>' + (noise ? "Still noise: " + T.trading_days + " of " + T.min_days + " trading days" : "Past " + T.min_days + " trading days") + "</h2>" + prog +
      '<p class="tbnote">Average excess vs the S&amp;P 500 before costs at the longest window graded so far, sorted high to low.</p>' + bars + "</div>";
  }

  function showWeeks(record) {
    var slot = document.getElementById("weekly");
    if (!slot) return;
    function unavailable() {
      slot.removeAttribute("aria-busy");
      slot.textContent = "Weekly rates unavailable. The full call history could not be verified for this scan.";
    }
    if (!window.V5 || !record.log || record.log.verified !== true || record.log.rows !== record.calls_logged ||
        typeof record.round_trip_pct !== "number") return unavailable();
    V5.data().then(function (data) {
      if (!slot.isConnected) return;
      slot.removeAttribute("aria-busy");
      var weeks = ANSWER.weekly(data.stocks, record.asof, record.calls_logged);
      if (!weeks.length) { slot.textContent = "No calls logged yet."; return; }
      var rows = weeks.map(function (w) {
        var pending = w.calls - w.graded - (w.ungradable || 0), u = w.ungradable || 0;
        var rate = pending ? "Pending" : ANSWER.hitRate(w.bets ? 100 * w.hits / w.bets : null,
          !u ? null : typeof w.bets_if_misses !== "number" ? 100 * w.hits / (w.bets + u) /* export without the flag */
            : w.bets_if_misses ? 100 * w.hits_if_misses / w.bets_if_misses : null, u, true);
        var count = pending ? pending + " ungraded" : (!w.bets ? "No new bets" : w.hits + " of " + w.bets + " separate bets") + (u ? ", " + u + " could not be graded" : "");
        return '<tr><th scope="row">' + w.monday + '</th><td>' + count + '</td><td>' + rate + '</td></tr>';
      }).join("");
      slot.innerHTML = '<table aria-label="Five-day results by call week"><thead><tr><th>Week of</th><th>Hits or status</th><th>Hit rate</th></tr></thead><tbody>' + rows + "</tbody></table>";
    }).catch(unavailable);
  }

  /* the cost clause of the hit rule, left out for data exported before the rule existed */
  function costs(p) { return typeof p === "number" ? " by more than " + p + " point, a round trip\u2019s cost" : ""; }
  /* the count comes from the export */
  function ungradedNote(n) {
    return typeof n === "number" && n > 0 ? " " + n.toLocaleString() + (n === 1 ? " call past a" : " calls past a") + " 5, 20 or 60 day window still wait" + (n === 1 ? "s" : "") + " for a grade." : "";
  }
  /* windows held for a price problem (ticker, reason, since when) and windows published as could not be graded */
  function heldNote(T) {
    var H = Array.isArray(T.held) ? T.held : [], U = Array.isArray(T.ungradable) ? T.ungradable : [], out = "";
    if (H.length) out += '<p class="note" id="held">' + (H.length === 1 ? "1 grade is" : H.length + " grades are") + " held for a price problem, for at most " + (T.hold_sessions || 10) + " sessions each, then published as could not be graded:</p><ul class=\"note\">" +
      H.map(function (h) { return "<li>" + esc(h.ticker) + ", " + h.window + " day window of the " + esc(h.date) + " call: " + esc(h.reason) + ", held since " + esc(h.since || "an unknown date") + "</li>"; }).join("") + "</ul>";
    if (U.length) out += '<p class="note" id="ungradable">' + (U.length === 1 ? "1 window" : U.length + " windows") + " could not be graded. Each counts on its own, never as a hit:</p><ul class=\"note\">" +
      U.map(function (u) { return "<li>" + esc(u.ticker) + ", " + u.window + " day window of the " + esc(u.date) + " call: " + esc(u.state) + "</li>"; }).join("") + "</ul>";
    return out;
  }

  /* ---------- calls published after their own entry price: they stay in the score and carry a mark ---------- */
  function onDay(d, year) { var x = String(d || "").slice(0, 10).split("-"); return MONTHS[+x[1] - 1] + " " + (+x[2]) + (year ? ", " + x[0] : ""); }
  function utc(t) { return onDay(t) + ", " + t.slice(11, 16) + " UTC"; }
  function times(c) {
    if (c.time_unknown) return "When this call was published, or when its exchange closed, is not known.";
    var L = c.late, early = L.published_from === "scan_run" ? "Published no earlier than " : "Published ";
    return (L.published ? early + utc(L.published) : "Publishing time unknown") + ". Its entry price is the close of " + (L.entry_close ? utc(L.entry_close) : "an unknown time") + ".";
  }
  function mark(name, text) { return '<details class="mark"><summary>' + name + "</summary><p>" + esc(text) + "</p></details>"; }
  function marks(c) {
    return (c.late ? mark("Published after entry", times(c)) : c.time_unknown ? mark("Time unknown", times(c)) : "") +
      (c.prices_of ? mark("Built on " + onDay(c.prices_of) + " prices", "That day\u2019s S&P 500 and US closing prices were missing when this call was made, so it used those of " + onDay(c.prices_of) + ". It counts like any other call.") : "");
  }
  function calls(n) { return n.toLocaleString() + (n === 1 ? " call" : " calls"); }
  function windowRate(w, fixed) {
    return ANSWER.hitRate(w.hit_rate_pct, w.hit_rate_if_misses_pct, w.ungradable, fixed);
  }
  /* beside the hit rates, always in view: how many counted calls carry the mark, and the rate without them */
  function lateNote(T) {
    var P = T.published_late;
    if (!P) return "";
    var a = P.all_views["with"]["5"], b = P.all_views.without["5"], g = P.graded_marked.all["5"], out = "";
    if (P.marked) {
      out = "<strong>Includes " + P.marked.toLocaleString() + " of " + calls(T.calls_logged) + " published after their entry price</strong>, " + (g || "none") + " of them graded at 5 days. ";
      var withLate = windowRate(a, true), without = windowRate(b, true);
      if (withLate !== "n/a" && without !== "n/a") out += withLate === without ? "Without them the 5-day hit rate of all views together stays " + withLate + ". " :
        "Without them the 5-day hit rate of all views together is " + without + " instead of " + withLate + ". ";
    } else out = "<strong>No call so far was published after its entry price.</strong> ";
    if (P.no_entry_yet) out += calls(P.no_entry_yet) + (P.no_entry_yet === 1 ? " has" : " have") + " no entry price yet and " + (P.no_entry_yet === 1 ? "is" : "are") + " checked when " + (P.no_entry_yet === 1 ? "it gets one. " : "they get one. ");
    if (P.time_unknown) out += "For " + calls(P.time_unknown) + " the time is unknown. ";
    P.old_prices.forEach(function (o) {
      out += "The " + calls(o.calls) + " of " + onDay(o.date) + " " + (o.calls === 1 ? "was" : "were") + " built on the S&amp;P 500 and US closing prices of " + onDay(o.prices_of) + " and " + (o.calls === 1 ? "is" : "are") + " included too. ";
    });
    var list = P.calls.map(function (c) {
      return '<li><a class="tk" href="#/lookup/' + encodeURIComponent(c.ticker) + '">' + esc(c.ticker) + "</a> " + esc(HZNAME[c.lens] || c.lens) + ", called " + onDay(c.date) + ". " + esc(times(c)) + "</li>";
    }).join("");
    P.old_prices.forEach(function (o) {
      list += "<li>Built on " + onDay(o.prices_of) + " prices, called " + onDay(o.date) + ": " + o.tickers.map(esc).join(", ") + ".</li>";
    });
    return '<div class="latebox" id="late-calls"><p class="note">' + out.trim() + "</p>" + (list ? '<details class="mark"><summary>See the marked calls and their times</summary><ul>' + list + "</ul></details>" : "") + "</div>";
  }

  function track() {
    if (!S.track) {
      var hash = location.hash, request = initialTrack || load("data/track.json");
      initialTrack = null;
      S.trackRequest = request;
      app.innerHTML = skeleton(4);
      request.then(function (record) {
        if (location.hash !== hash || request !== S.trackRequest) return;
        if (!record || record.asof !== S.latest.asof) throw new Error("Track date mismatch");
        S.track = record;
        track();
      }).catch(function () {
        if (location.hash !== hash || request !== S.trackRequest) return;
        S.track = null;
        app.textContent = "Track record unavailable. Try again later.";
      });
      return;
    }
    var T = S.track, p = Math.min(1, T.trading_days / T.min_days), noise = T.trading_days < T.min_days;
    var FG = T.first_grades || {}, MON = MONTHS;
    function day(d) { var x = String(d || "").split("-"); return x.length === 3 ? MON[+x[1] - 1] + " " + (+x[2]) : ""; }
    var due5 = day(FG["5"]);
    function stat(k) {
      var L = T.by_lens[k] || { calls: 0, windows: {} }, best = null;
      Object.keys(L.windows).forEach(function (w) { if (L.windows[w].graded > 0) best = w; });
      var v = best ? L.windows[best] : null, P = T.published_late, n = P && best ? P.graded_marked[k][best] : 0;
      var clean = n && ((P.without.by_lens[k] || {}).windows || {})[best];
      var late = n ? " &middot; includes " + calls(n) + " published after entry, " + (clean && windowRate(clean) !== "n/a" ? windowRate(clean) + " without " + (n === 1 ? "it" : "them") : "nothing graded without " + (n === 1 ? "it" : "them")) : "";
      return '<div class="stat"><span class="label">' + HZNAME[k] + '</span><div class="v">' + (!v || v.avg_excess_pct == null ? (due5 && !T.graded.length ? '<span style="font-size:.6em">First grades ' + due5 + "</span>" : "None yet") : (v.avg_excess_pct >= 0 ? "+" : "") + v.avg_excess_pct.toFixed(2) + "%") + '</div><span class="label">' + (v ? "avg vs S&amp;P 500 before costs over " + best + " days (longest window graded so far) &middot; " + windowRate(v) + " hit rate after costs" + (v.ci_low_pct == null ? "" : " (95% range for graded bets " + v.ci_low_pct + "% to " + v.ci_high_pct + "%, wider still because calls made on the same day move together)") + " &middot; n = " + v.graded + " separate bets (" + v.graded_calls + " graded calls)" + late : (due5 && !T.graded.length ? "5-day grades land after the " + due5 + " close" : "nothing graded yet")) + (ANSWER.ungradable(L.windows) ? " &middot; " + ANSWER.ungradable(L.windows) : "") + " &middot; " + L.calls + " logged</span></div>";
    }
    var rows = T.graded.slice().sort(function (a, b) { return a.date < b.date ? 1 : a.date > b.date ? -1 : 0; }).slice(0, 40);
    var tbl = rows.length ? scrollRegion('<table class="cardtbl"><thead><tr><th>Called</th><th>Name</th><th>View</th><th>Call</th><th>Window</th><th>Stock</th><th>Vs S&amp;P</th></tr></thead><tbody>' +
      rows.map(function (g) {
        var gc;
        return '<tr><td data-label="Called">' + esc(g.date) + '</td><td data-label="Name"><a class="tk" href="#/lookup/' + encodeURIComponent(g.ticker) + '">' + esc(g.ticker) + "</a></td><td data-label=\"View\">" + esc(HZNAME[g.lens] || g.lens) + '</td><td data-label="Call">' + esc(g.label) + marks(g) + '</td><td class="num" data-label="Window">' + g.window + 'd' + (g.late_entry ? ', late entry' : '') + '</td><td class="num" data-label="Stock">' + pct(g.stock_return) + '</td><td class="num ' + (gc = ANSWER.gradeCell(g, T.round_trip_pct)).cls + '" data-label="Vs S&amp;P">' + esc(gc.text) + "</td></tr>";
      }).join("") + "</tbody></table>", "Graded calls table", "graded") : emptyState("No graded calls yet", "Graded calls will appear here once the first 5 trading day window closes. The daily scan logs every call; grading runs by itself after each window.");
    var C = T.correction, W = ((T.by_lens.swing || {}).windows || {})["20"];
    var fixed = C && W && W.hit_rate_pct != null ? '<p class="note" id="correction">Corrected on ' + day(C.date) + ", " + C.date.slice(0, 4) + ": repeated calls now count once, trading costs are included and a stock that stops trading is graded at its last real price, so the hit rate for swing calls over 20 trading days, shown before as " + C.old_hit_rate_pct + "% of " + C.old_graded + " calls, is " + windowRate(W) + (W.ungradable ? ", based on " : " of ") + W.graded + " separate bets as of " + day(T.asof) + ", " + T.asof.slice(0, 4) + ".</p>" : "";
    var list = T.corrections || [];
    var grade = function (pctv, hit) { return (pctv >= 0 ? "+" : "") + pctv.toFixed(2) + "%, " + (hit ? "hit" : "miss"); };
    var fixes = list.length ? '<section id="fixes"><h2>Corrected grades</h2><p class="lede">A published grade is not rewritten. When one is found wrong it is listed here. Hit rates use the corrected grade and entry day; a repeat call still does not count.</p>' +
      '<ul class="mlist">' + list.map(function (c) { return "<li><b>" + esc(c.ticker) + ", called " + esc(c.date) + ", " + esc(HZNAME[c.lens] || c.lens) + ", " + c.window + " days.</b> Published: " + grade(c.old_excess_pct, c.old_hit) + ". Right: " + grade(c.new_excess_pct, c.new_hit) + " (against the S&amp;P 500). " + esc(c.reason) + " Corrected " + esc(c.approved_on) + ".</li>"; }).join("") + "</ul></section>" : "";
    var open = T.late_unchecked || [];
    var unchecked = open.length ? '<section id="late-unchecked"><h2>Late starts not checked</h2><p class="lede">These grades also started late. The daily bars we kept do not cover their whole window, so they could not be checked. They stay as published, and hit rates use them from the late start; a repeat call does not count.</p>' +
      '<ul class="mlist">' + open.map(function (c) { return "<li><b>" + esc(c.ticker) + ", called " + esc(c.date) + ", " + esc(HZNAME[c.lens] || c.lens) + ", " + c.window + " days.</b></li>"; }).join("") + "</ul></section>" : "";
    app.innerHTML = '<section class="hero"><h1>Track record</h1><p class="note"><a href="#/paper">Paper trades: what these calls would have done with play money</a></p>' + fixed +
      '<h2 class="weekly-title">Weekly hit rate</h2><p class="note">Five trading days after entry, across all views, with the same rules as the record below: a Bullish call hit when it beat the S&amp;P 500' + costs(T.round_trip_pct) + ', and a repeat call counts once. ' + ANSWER.bearishRule(T.round_trip_pct) + ' ' + esc(T.note) + ' Not investment advice.</p>' +
      '<p class="note">Weeks start Monday and group calls by scan date. Each view counts separately. A rate appears when every five-day window has a grade or a final reason it could not be graded. We show the lower of two rates first. One counts windows that could not be graded as misses and the other leaves them out.</p>' + lateNote(T) + heldNote(T) +
      '<div id="weekly" aria-live="polite" aria-busy="true">Checking the call history…</div>' +
      '<h2>How calls are graded</h2>' +
      '<p class="lede">Every published pick is logged with its date, then graded against the S&amp;P 500 from the first close after the signal date on a day when both the stock and the S&amp;P 500 closed, over 5, 20 and 60 trading days. A Bullish call counts as a hit if it beats the index' + costs(T.round_trip_pct) + '; a Bearish call if it lags' + (costs(T.round_trip_pct) && ' by more than that') + '. A repeat call on the same name and direction inside the window of a call already counted is the same bet, so the graded count is separate bets. A window is graded only when the stock\u2019s closes on its entry day, its last day and every session between are in the download. Otherwise it is held for at most 10 sessions, then published as could not be graded; it is never graded at another day\u2019s price, so a stock that stops trading or changes its ticker is held, not graded at its last close. A published grade stays as published, even if the price source later corrects a price. A grade marked late entry is from the rule before Dec 31, 2026, when the price source had lost the entry price: the first later close we logged is the entry. It stands unless it is listed under Corrected grades.' + ungradedNote(T.ungraded_overdue) + '</p>'  +
      '<p class="lede sample" id="sample-size"><strong>Sample size:</strong> ' + T.calls_logged.toLocaleString() + " calls logged, " + (T.calls_logged - T.pending - (T.could_not_grade || 0)).toLocaleString() + " graded, " + (T.could_not_grade ? T.could_not_grade.toLocaleString() + " could not be graded, " : "") + "across " + T.trading_days + " trading day" + (T.trading_days === 1 ? "" : "s") + ". " + (due5 && !T.graded.length ? "Nothing can be graded yet: the shortest window is 5 trading days, so the first grades land after the " + due5 + " close, then 20-day grades after " + day(FG["20"]) + " and 60-day grades after " + day(FG["60"]) + ". " : "") + (noise ? "Day " + T.trading_days + " of " + T.min_days + ": under " + T.min_days + " trading days this is still noise, do not read skill into it." : "Past " + T.min_days + " trading days, but a few months of calls is still a small sample.") +
      " Calls made on the same day move together, so the true ranges are wider than shown" + (noise ? ", and it is too early to tell skill from luck." : ".") + "</p>" +
      trackBars(T, p, noise) +
      '<div class="stats">' + stat("mispricing") + stat("short_term") + stat("swing") + '<div class="stat"><span class="label">Calls logged</span><div class="v">' + T.calls_logged.toLocaleString() + '</div><span class="label">' + T.pending + " pending</span></div>" +
      '<div class="stat"><span class="label">Rule</span><div class="v" style="font-size:18px">Append-only: a check fails if a past row is edited, removed or reordered.</div></div></div></section>' +
      fixes + unchecked + '<section><h2>Graded calls</h2><p class="lede" style="margin-top:8px">Most recent 40 of the latest 300 graded calls shown here. <a href="https://github.com/abvarisano-droid/market-scanner/blob/main/data/picks.csv" target="_blank" rel="noopener">Full ledger</a> (every call, logged once and never replaced by a later run). Every row carries a hash chain value, so a check fails if any past row is edited, removed or reordered, and the record is snapshotted weekly. Neutral names are never called. Results this early are not evidence of skill.</p>' + tbl + "</section>";
    watchScroll("graded");
    // Paint the grading rules and summary before fetching the much larger stock history.
    var owner = document.getElementById("weekly");
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (!owner || !owner.isConnected) return;
        showWeeks(T);
        if (window.V5) V5.report(app);
      });
    });
  }

  function loadLT() {
    app.innerHTML = skeleton(5);
    load("data/longterm.json").then(function (d) { S.lt = d; if (location.hash.indexOf("#/longterm") === 0) longterm(); })
      .catch(function () { app.innerHTML = '<section class="hero"><h1>Long-term data <em>unavailable.</em></h1><p class="lede">The SEC data file could not be loaded. Not investment advice.</p></section>'; });
  }

  /* ---------- how it works (every number comes from data/method.json, built from the code constants) ---------- */
  var MNAME = { forwardPE: "forward P/E", trailingPE: "trailing P/E", enterpriseToEbitda: "EV/EBITDA", priceToBook: "price to book", fcf_yield: "free cash flow yield", returnOnEquity: "return on equity", profitMargins: "profit margin", revenueGrowth: "revenue growth", debtToEquity: "debt to equity" };
  var RNAME = { ma20: "Price vs its 20-day average", momentum: "5 and 10 day momentum", rsi: "RSI(14)", volume: "Volume vs its 20-day average", ma50: "Price vs its 50-day average", ma200: "Price vs its 200-day average", slope: "Slope of the 50 and 200-day averages", rs: "3-month return vs the S&amp;P 500", high52: "Distance from the 52-week high" };
  function mlist(a) { return a.map(function (k) { return MNAME[k] || k; }).join(", "); }
  function wtable(w) { return "<ul>" + Object.keys(w).sort(function (a, b) { return w[b] - w[a]; }).map(function (k) { return "<li><b>" + w[k] + "%</b> " + RNAME[k] + "</li>"; }).join("") + "</ul>"; }
  function methodology() {
    var M = S.method, U = M.universe, F = M.funnel, P = M.mispricing, T = M.technical, G = M.grading, w = G.windows;
    var live = U.live.join(", "), bk = Object.keys(U.baskets), bn = bk.reduce(function (s, k) { return s + U.baskets[k]; }, 0);
    var wv = P.weights_pct;
    app.innerHTML = '<section class="hero"><h1>Rules you can <em>read.</em></h1>' +
      '<p class="lede">Everything below is taken from the scanner\'s own code, and the numbers on this page are read from the same constants the scan uses. Mechanical rules on public price and valuation data: not forecasts, and nothing here is a recommendation. <strong>Not investment advice.</strong></p></section>' +
      '<section class="mx"><h2>AI price range, taken off</h2><p class="lede" id="airange">' + (window.KRONOS ? KRONOS.sentence(null) : "") + '</p><p class="note">The record is kept: <a href="data/kronos_record.json">every range that ended, beside the real return</a> and <a href="data/kronos/index.json">the list of stored range files</a>.</p></section>' +
      '<section class="mx"><h2>1. The universe</h2><p class="lede">Stocks come from the index lists. ' + esc(live) + ' are pulled live from Wikipedia when it is reachable. The other ' + bk.length + ' indexes use a fixed basket of large names (' + bn + ' tickers in total), so global coverage is thin. ' + U.index_levels + ' index levels and ' + esc(U.benchmark) + ' (the S&amp;P 500 fund used as the yardstick) are tracked for context and are not scored as stocks. The Russell 2000 uses its real constituents from the ' + esc(U.russell.source) + ' file (a pull under ' + U.russell.min_equities.toLocaleString() + ' equities is rejected as a bad file). Prices and fundamentals come from Yahoo Finance, which is free and can be delayed or wrong.</p>' + dropNote() + '</section>' +
      '<section class="mx"><h2>2. The funnel</h2><p class="lede">Each stock must clear these data checks before any lens scores it. A stock that fails is dropped, and the site counts why.</p><ul class="mlist">' +
      "<li><b>History:</b> at least " + F.min_bars + " daily bars (about a year).</li>" +
      "<li><b>Price age:</b> the latest bar is no more than " + F.stale_days + " calendar days older than the newest bar in the scan.</li>" +
      "<li><b>Clean:</b> no zero or negative closes, no missing close or volume.</li>" +
      "<li><b>Liquid:</b> average daily dollar volume (close times volume) over the last 20 days of at least $" + F.min_dollar_vol.toLocaleString() + ".</li>" +
      "<li><b>Mispricing only:</b> at least " + F.min_coverage_pct + "% of its value and quality metrics must exist, or it is not ranked.</li>" +
      "<li><b>Picks:</b> each technical lens lists up to " + F.top_n + " names per side. Mispricing lists the top " + F.mp_top + " and the bottom " + F.mp_low + ".</li></ul></section>" +
      '<section class="mx"><h2>3. The three lenses</h2>' +
      '<h3>Mispricing, -100 to +100</h3><p class="lede">Each metric is compared with sector peers (market-wide if a sector has fewer than 3 usable names), trimmed at the 5th and 95th percentile, and turned into a score. Negative multiples are ignored. The blocks are weighted: <b>' + wv.value + '% value</b> (' + esc(mlist(P.value)) + '), <b>' + wv.quality + '% quality</b> (' + esc(mlist(P.quality)) + '), <b>' + wv.analyst + '% analyst gap</b> (the average analyst estimate vs the last close, scaled by how many analysts cover it, full weight at 10 or more), and <b>' + wv.momentum + '% recent stretch</b> (a deep 3-month drop scores as cheap, a big run-up as stretched, relative to the stock\'s own volatility). A score of ' + P.call_at + ' or more is Bullish and ' + (-P.call_at) + ' or less is Bearish, after a small nudge from headline wording. With an AI key set, a language model can write the thesis and call from the same numbers; otherwise the rules decide.</p>' +
      '<h3>Short-term, 0 to 100</h3><p class="lede">Needs at least ' + T.min_short + ' bars. Weighted rules:</p>' + wtable(T.short_weights_pct) +
      '<h3>Swing, 0 to 100</h3><p class="lede">Needs at least ' + T.min_swing + ' bars plus the S&amp;P 500 on matching dates. Weighted rules:</p>' + wtable(T.swing_weights_pct) +
      '<p class="lede">Each rule scores from 0 (bearish) to 1 (bullish), and the lens score is 100 times the weighted average. The three strongest pulls become the reasons shown.</p></section>' +
      '<section class="mx"><h2>4. How calls are labeled</h2><p class="lede">Short-term and Swing: <b>Bullish</b> at ' + T.bull_at + ' or more, <b>Bearish</b> at ' + T.bear_at + ' or less, <b>Neutral</b> in between. Mispricing uses the +/-' + P.call_at + ' cut above. Only Bullish and Bearish calls are logged; Neutral is never graded. Older logs used other names, which still load and map to these three.</p></section>' +
      '<section class="mx"><h2>5. How calls are graded</h2><ul class="mlist">' +
      "<li><b>Entry</b> is the first close after the signal date on a day when both the stock and the S&amp;P 500 closed. Before Dec 29, 2026 a foreign stock could enter on a US holiday; one open call (600276.SS, Dec 24) moved from Dec 25 to Dec 28.</li>" +
      "<li><b>Windows</b> are " + w.join(", ") + " trading days counted from that entry close.</li>" +
      "<li><b>A hit</b> for a Bullish call is beating the S&amp;P 500 over the window" + costs(G.round_trip_pct) + ". For a Bearish call it is lagging it" + (costs(G.round_trip_pct) && " by more than that") + ". A repeat call on the same name and direction inside the window of a call already counted is the same bet and counts once.</li>" +
      "<li><b>A missing close</b> holds the window: " + "A window is graded only when the stock\u2019s closes on its entry day, its last day and every session between are in the download. Otherwise it is held for at most 10 sessions, then published as could not be graded; it is never graded at another day\u2019s price, so a stock that stops trading or changes its ticker is held, not graded at its last close. A published grade stays as published, even if the price source later corrects a price." + "</li>" +
      "<li><b>Published after entry:</b> some nightly scans ran hours late or first got the day before\u2019s prices, so a call could go out after the close it is graded from, most often in Asia, which closes first; such calls stay in the score and are marked on the <a href=\"#/track\">track record</a>. A scan that does not get the closed day\u2019s prices now stops and publishes nothing, and a call that still goes out after its entry price gets the mark at the next scan.</li>" +
      "<li><b>Still noise:</b> until the log covers " + G.min_days + " trading days, the whole record is labeled still noise. Even after that, a few weeks of calls is a small sample.</li>" +
      "<li>Rows logged under an older same-day entry rule keep it, so history is not rewritten.</li></ul></section>" +
      '<section class="mx"><h2>6. The Long-term tab</h2><p class="lede">It uses only annual SEC 10-K filings, not Yahoo data, for S&amp;P 500 names, and links each figure to its filing. Six yes or no checks are counted: ' + M.longterm.rules.map(esc).join("; ") + '. They describe past reported numbers.</p></section>' +
      '<section class="mx"><h2>7. Honest limits</h2><ul class="mlist">' +
      "<li>Free data: Yahoo Finance fundamentals can be stale, missing or restated, and prices are adjusted for splits and dividends by the provider.</li>" +
      "<li>There are no earnings estimate revisions, no insider or options data, and no sector-specific models. The analyst gap uses one average analyst estimate only.</li>" +
      "<li>Banks, insurers and other unusual reporters often lack clean multiples and show gaps.</li>" +
      "<li>Technical rules look only at price and volume, so they say nothing about why a stock moved.</li>" +
      "<li>The track record is short and each lens has few calls, so hit rates swing widely. " + (costs(G.round_trip_pct) && "Hit rates allow " + G.round_trip_pct + " point for a round trip. ") + "Average excess returns are before costs and taxes.</li>" +
      "<li>The global baskets are fixed lists, not full index membership.</li></ul>" +
      '<p class="disc" style="margin-top:24px"><strong>Not investment advice.</strong> Read the <a href="#/track">track record</a> before trusting any lens.</p></section>';
    window.scrollTo(0, 0);
    var air = document.getElementById("airange");
    if (window.KRONOS) KRONOS.load().then(function (r) { if (air.isConnected) air.textContent = KRONOS.sentence(r); });
  }
  function loadMethod() {
    app.innerHTML = skeleton(5);
    load("data/method.json").then(function (d) { S.method = d; if (location.hash.indexOf("#/how") === 0) methodology(); })
      .catch(function () { app.innerHTML = '<section class="hero"><h1>Method <em>unavailable.</em></h1><p class="lede">The method file could not be loaded. Not investment advice.</p></section>'; });
  }

  /* ---------- router ---------- */
  function route() {
    cancelAnimationFrame(S.raf);
    /* close any replay (landing or stock page) first; a failure here must never stop the next view from drawing */
    try { if (window.V5) V5.closeAll(); } catch (e) { if (window.console) console.warn("replay close failed", e); }
    S.rg = null;
    try { if (window.TERM) TERM.stop(); } catch (e) {}
    var h = location.hash.replace(/^#\/?/, "").split("?")[0], parts = h.split("/"), pg = parts[0] || "home";
    if (pg !== "home") { app.classList.remove("boot"); app.removeAttribute("aria-busy"); }
    [].forEach.call(document.querySelectorAll("nav a"), function (a) { var on = a.getAttribute("data-nav") === pg; a.classList.toggle("on", on); if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    var moreCur = document.querySelectorAll("details.more a[aria-current]").length;
    [].forEach.call(document.querySelectorAll("details.more summary"), function (s) { s.classList.toggle("on", moreCur > 0); });
    try {
      if (pg === "stock" && window.V5) V5.stock(app, decodeURIComponent(parts[1] || ""));
      else if (pg === "lookup") lookup(decodeURIComponent(parts[1] || ""));
      else if (pg === "track") track();
      else if (pg === "paper" && window.PAPER) PAPER.show(app);
      else if (pg === "market" && window.TREND) TREND.show(app);
      else if (pg === "how") { if (S.method) methodology(); else loadMethod(); }
      else if (pg === "longterm") { if (S.lt) longterm(); else loadLT(); }
      else if (pg === "scan") home();
      else if (window.V5) landing(); else home();
    } catch (e) {
      app.classList.remove("boot"); app.removeAttribute("aria-busy");
      if (window.console) console.warn("view failed", pg, e);
      app.innerHTML = '<section class="hero"><h1>This view <em>hit a snag.</em></h1><p class="lede">Something in this page could not be drawn. Use the menu to open another view. Not investment advice.</p></section>';
    }
    window.scrollTo(0, 0);
  }

  // A valid date alone cannot establish freshness. Zero picks is a valid scan.
  function hasScanData(summary) {
    var f = summary.funnel && summary.funnel.mispricing, h = summary.horizons && summary.horizons.mispricing;
    function positive(n) { return Number.isInteger(n) && n > 0; }
    function complete(rows) {
      return Array.isArray(rows) && rows.every(function (r) {
        return r && r.ticker && Number.isFinite(r.score) && Array.isArray(r.reasons);
      });
    }
    return f && h && h.counts && complete(h.top_bull) && complete(h.top_bear) &&
      Array.isArray(summary.indexes) && summary.funnel.by_index && positive(f.universe) && positive(f.passed_checks) &&
      (f.with_data === undefined || positive(f.with_data)) && (summary.lookup_n === undefined || positive(summary.lookup_n)) &&
      Number.isInteger(f.scored) && Number.isInteger(f.picks) && HZ.some(function (view) {
        var lens = summary.funnel[view[0]];
        return lens && positive(lens.scored);
      });
  }

  // Direct Track visits need both small files. Validate their dates together before rendering.
  var initialTrack = /^#\/?track(?:[/?]|$)/.test(location.hash)
    ? load("data/track.json").catch(function () { return null; }) : null;
  load("data/summary.json").then(function (summary) {
    if (!summary || !STALE.validScanDate(summary.asof, new Date().toISOString().slice(0, 10))) throw new Error("Invalid scan date");
    if (!hasScanData(summary)) throw new Error("Empty or incomplete scan");
    /* A cached HTML shell may predate the fetched scan. Check before showBadge overwrites its date. */
    var snapshot = app.querySelector("[data-prerender]"), badge = document.getElementById("asofbadge");
    if (snapshot && (!badge || badge.getAttribute("data-asof") !== summary.asof)) snapshot.remove();
    else if (snapshot) {
      S.snapshot = snapshot;
      var stacked = window.matchMedia("(max-width:759px)");
      function tableFocus() {
        snapshot.querySelectorAll(".pr-setups .tw").forEach(function (region) {
          region.tabIndex = stacked.matches ? -1 : 0;
        });
      }
      tableFocus();
      stacked.addEventListener("change", tableFocus);
      var staleLists = (summary.universe_fallbacks || []).filter(function (x) { return x.stale; });
      snapshot.querySelectorAll(".pr-setups td:nth-child(4)").forEach(function (cell) {
        var list = staleLists.find(function (x) { return x.name === cell.textContent; });
        if (list) {
          var warning = document.createElement("span");
          warning.className = "index-status";
          warning.textContent = "Stale list" + (list.asof ? " · " + list.asof : "");
          cell.appendChild(warning);
        }
      });
      snapshot.querySelectorAll(".pr-setups td.num").forEach(function (cell) {
        cell.insertAdjacentHTML("beforeend", ANSWER.scoreDate(summary.asof));
      });
    }
    S.latest = summary;
    if (window.V5) V5.scanDate = summary.asof;
    showBadge(S.latest.asof);
    if (S.latest.banner) { var b = document.getElementById("banner"); b.textContent = S.latest.banner; b.hidden = false; }
    var watchdog = null, check = "pending";
    function showScanStatus() {
      var message = STALE.staleNote(S.latest.asof, watchdog && watchdog.missed, new Date().toISOString().slice(0, 10));
      showBadge(S.latest.asof, STALE.missedDates(S.latest.asof, watchdog && watchdog.missed, today()), check);
      var el = document.getElementById("wd");
      el.textContent = message;
      el.hidden = !message;
    }
    showScanStatus(); // A stalled watchdog must not hide a known delay.
    fetch("data/watchdog.json").then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; }).then(function (w) {
        check = w && typeof w === "object" && Array.isArray(w.missed) ? "ok" : "failed";
        watchdog = check === "ok" ? w : null;
        showScanStatus();
      });
    var lastDay = today();
    function refreshScores() {
      if (document.hidden) return;
      lastDay = today();
      showScanStatus();
      function refreshDates(container) {
        container.querySelectorAll(".score-date[data-day]").forEach(function (el) {
          el.outerHTML = ANSWER.scoreDate(el.dataset.day);
        });
      }
      refreshDates(app);
      if (S.snapshot && !S.snapshot.isConnected) refreshDates(S.snapshot);
    }
    document.addEventListener("visibilitychange", refreshScores);
    // A dashboard can stay visible across midnight UTC.
    if (window.setInterval) window.setInterval(function () {
      if (today() !== lastDay) refreshScores();
    }, 60000);
    /* data health: say so when tonight's scan saw only part of the market (scripts/build_health_trend.py) */
    fetch("data/health.json").then(function (r) { return r.ok ? r.json() : null; }).then(function (h) {
      var l = h && h.latest;
      if (!l || l.status !== "warn" || !l.warnings) return;
      var el = document.getElementById("hn");
      el.textContent = "Data note for the " + l.date + " scan: " + l.warnings + ".";
      el.hidden = false;
    }).catch(function () {});
    window.addEventListener("hashchange", function (e) { if (window.MOVE) MOVE(route, e); else route(); });
    var rt; window.addEventListener("resize", function () { clearTimeout(rt); rt = setTimeout(function () { if (/^#\/scan/.test(location.hash)) home(); else if (S.rg && Math.abs(window.innerWidth - S.rgW) > 40) landing(); }, 250); });
    route();
  }).catch(function () {
    app.classList.remove("boot"); app.removeAttribute("aria-busy");
    /* the prerendered Today view is the last good scan: keep it on screen and say the refresh failed, with Retry */
    var kept = app.querySelector("[data-prerender]"), bn = document.getElementById("banner");
    if (kept && bn) {
      var lastGood = document.getElementById("asofbadge"), gd = lastGood && lastGood.getAttribute("data-asof");
      bn.innerHTML = "<span>Couldn\u2019t load the latest scan" + (gd ? ". Showing the last good scan from " + esc(gd) : "") + '.</span> <button type="button" class="btn retry">Retry</button>';
      bn.setAttribute("role", "alert"); bn.hidden = false;
      if (window.TERM) TERM.fail(document.getElementById("tmhost"));
      bn.querySelector(".retry").addEventListener("click", function () { location.reload(); });
      return;
    }
    app.innerHTML = '<section class="hero"><h1>Scan data <em>unavailable.</em></h1><p class="lede">The data files could not be loaded. Try again later. Not investment advice.</p></section>';
  });
})();
