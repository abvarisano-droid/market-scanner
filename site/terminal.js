/* Range terminal: the one moving moment of the front page (first built 2026-11-01, rebuilt in the current design 2026-12-29).
   Every price, path and log line comes from the committed scan files and range.js (the same bootstrap the replay uses).
   The only made up part is motion: a sweep through the 20 days and a small sway. The panel says so on screen.
   app.js reserves the height, draws shell() with the page and calls mount() after load, so nothing shifts.
   Canvas 2D, no dependencies. Reduced motion gets one still frame. */
(function () {
  "use strict";
  var MQ = window.matchMedia ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  var CUR = null, RP = null;
  var PAUSED = false; /* the reader's choice, kept while the page is open */
  /* one cycle, in ms: sweep out over the 20 days, hold, settle back */
  var SWEEP = 4800, HOLD = 1400, SETTLE = 1200, SWAY = 2;
  var FONT = "12px ui-monospace,SFMono-Regular,Menlo,Consolas,monospace";
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function pc(v, d) { return v == null || v !== v ? "n/a" : (v >= 0 ? "+" : "") + (v * 100).toFixed(d == null ? 1 : d) + "%"; }
  function money(v) { return v == null ? "n/a" : v >= 1000 ? v.toFixed(0) : Math.abs(v) < 1 ? String(+v.toPrecision(4)) : v.toFixed(2); }
  function day(d) { return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }); }
  function $(id) { return document.getElementById(id); }
  function range() {
    if (window.RANGE) return Promise.resolve(window.RANGE);
    if (!RP) RP = new Promise(function (ok, no) { var s = document.createElement("script"); s.src = "range.js?v=1"; s.onload = function () { ok(window.RANGE); }; s.onerror = no; document.head.appendChild(s); });
    return RP;
  }
  function cell(id, label) { return '<div><dt id="' + id + 'l">' + label + '</dt><dd><b id="' + id + '">&nbsp;</b><span id="' + id + 's">&nbsp;</span></dd></div>'; }
  function bar(id, label) { return '<div class="tmbar"><span>' + label + '</span><b id="' + id + '">&nbsp;</b><i aria-hidden="true"><i id="' + id + 'b"></i></i></div>'; }
  function shell() {
    return '<section class="tm" id="tm" aria-labelledby="tmh"><header class="tmhead"><div><h2 id="tmh">Range terminal</h2><p id="tmt">&nbsp;</p></div>' +
      '<button type="button" class="tmpause" id="tmp" hidden>Pause motion</button></header>' +
      '<div class="tmchart"><canvas id="tmc" role="img" aria-label="Recent daily candles, then a fan of simulated 20 trading day paths." aria-describedby="tmdesc"></canvas><p class="tmerr" id="tmerr" role="status" hidden></p></div>' +
      '<p class="tmcap"><b>Illustrative motion, not market data.</b> Gray paths end up, orange paths end down.</p>' +
      '<dl class="tmnums">' + cell("tmlast", "Last close") + cell("tm90", "90th percentile") + cell("tm50", "Median path") + cell("tm10", "10th percentile") + '</dl>' +
      '<div class="tmfoot"><div class="tmbars">' + bar("tmup", "Simulated paths ending up") + bar("tmhit", "Past 20-day ranges that held") + '<div class="tmbar"><span>Price pattern now</span><b id="tmreg">&nbsp;</b></div></div>' +
      '<div class="tmlog"><h3 id="tmlh">Scan log</h3><div class="tmlogv" aria-labelledby="tmlh" role="region" tabindex="0" id="tmlog"></div></div></div>' +
      '<p class="tmnote">A 20 trading day range built from the stock\'s own past daily moves. A simulated range, not a prediction. <strong>Not investment advice.</strong></p><p class="sr" id="tmdesc"></p></section>';
  }
  function kv(o) {
    return "<p>" + Object.keys(o).map(function (k) {
      var attr = k === "status" ? " data-score-status" : "";
      var value = typeof o[k] === "string" ? '"' + o[k] + '"' : String(o[k]);
      return '<span class="k">' + esc(k) + '</span> <span class="v"' + attr + ">" + esc(value) + "</span>";
    }).join(" ") + "</p>";
  }
  function stop() {
    if (!CUR) return;
    CUR.dead = true; cancelAnimationFrame(CUR.raf);
    if (CUR.io) CUR.io.disconnect();
    if (CUR.ro) CUR.ro.disconnect();
    if (CUR.wake) { document.removeEventListener("visibilitychange", CUR.wake); if (MQ.removeEventListener) MQ.removeEventListener("change", CUR.wake); }
    CUR = null;
  }
  /* the scan figures above stay on screen; only this panel says it has nothing to draw */
  function fail(host) {
    stop();
    if (!host) return;
    host.innerHTML = shell();
    $("tmerr").textContent = "The price file for this panel could not be opened. The scan figures above are not affected.";
    $("tmerr").hidden = false;
  }

  function mount(host, L, t, ch, name) {
    stop();
    host.innerHTML = shell();
    var me = { dead: false, raf: 0, seen: true, t: 0 }; CUR = me;
    $("tmt").innerHTML = "<b>" + esc(t) + "</b><span>" + esc(name || "") + "</span>" + ANSWER.panelDates(L.asof, ch.asof);
    return range().then(function (R) {
      if (me.dead) return;
      var f = L.funnel.mispricing, hz = L.horizons.mispricing, dc = ch.dc, k = dc.length - 1;
      var sim = R.simulate(dc, k, 20, t + "|today20"), reg = R.regime(dc, k);
      /* same rounds and seeds as RANGE.summary, without its 252 day run that this panel does not use */
      var rounds = R.roundDays(dc).map(function (kk, j) { return R.replay(dc, t, j, kk); }), hits = rounds.filter(function (r) { return r.hit; }).length;
      function put(id, v, sub) { $(id).textContent = v; $(id + "s").textContent = sub; }
      function vs(v) { return pc(v / sim.start - 1) + " vs last close"; }
      put("tmlast", money(sim.start), (ch.cur ? ch.cur + ", " : "") + pc(dc[k] / dc[k - 1] - 1) + " on the day");
      put("tm90", money(sim.p90), vs(sim.p90)); put("tm50", money(sim.p50), vs(sim.p50)); put("tm10", money(sim.p10), vs(sim.p10));
      $("tmup").textContent = sim.upPct + "% of " + sim.n.toLocaleString("en-US");
      $("tmupb").style.transform = "scaleX(" + sim.upPct / 100 + ")";
      $("tmhit").textContent = rounds.length ? hits + " of " + rounds.length : "n/a";
      $("tmhitb").style.transform = "scaleX(" + (rounds.length ? hits / rounds.length : 0) + ")";
      $("tmreg").textContent = reg.label.charAt(0) + reg.label.slice(1).toLowerCase();
      $("tmdesc").textContent = t + " stood at " + money(sim.start) + " on " + ch.asof + ", in the scan of " + L.asof + ". " + sim.n + " simulated paths over 20 trading days: 10th percentile " + money(sim.p10) + ", median " + money(sim.p50) + ", 90th percentile " + money(sim.p90) + ". " + sim.upPct + "% of paths end up.";
      /* log: real scan facts, one per line */
      var lines = [kv({ scan: L.asof, universe: f.universe, passed: f.passed_checks, scored: f.scored, picks: f.picks })];
      lines.push(kv({ range: t, days: 20, paths: sim.n, p10: +sim.p10.toFixed(2), p50: +sim.p50.toFixed(2), p90: +sim.p90.toFixed(2) }));
      rounds.forEach(function (r, j) { lines.push(kv({ replay: j + 1, start: +r.start.toFixed(2), p10: +r.p10.toFixed(2), p90: +r.p90.toFixed(2), real: +r.real.toFixed(2), inside: r.hit })); });
      var status = ANSWER.badge(L.asof, new Date().toISOString().slice(0, 10)).stale ? "Stale" : "Fresh";
      [["Bullish", hz.top_bull], ["Bearish", hz.top_bear]].forEach(function (c) {
        c[1].slice(0, 5).forEach(function (r) { lines.push(kv({ call: c[0], ticker: r.ticker, score: Math.round(r.score), scan: L.asof, status: status })); });
      });
      L.indexes.forEach(function (i) { lines.push(kv({ index: i.name, chg_1d: pc(i.chg_1d) })); });
      $("tmlog").innerHTML = lines.join("");
      chart(me, ch, sim);
    }).catch(function (e) { if (window.console) console.warn("terminal", e); if (!me.dead) fail(host); });
  }

  function chart(me, ch, sim) {
    var cv = $("tmc"), ctx = cv.getContext("2d"), pb = $("tmp"), css = getComputedStyle(document.documentElement), W, H, G, last = 0;
    var INK = css.getPropertyValue("--text").trim(), NEG = css.getPropertyValue("--neg").trim(), MUTED = css.getPropertyValue("--muted").trim(), GRID = "#1d2226";
    var d0 = new Date(ch.d0 + "T00:00:00Z");
    function date(i) { var d = new Date(d0); d.setUTCDate(d.getUTCDate() + ch.x[i]); return day(d); }
    /* 10th and 90th percentile of all paths on each day: the quiet band behind the lines */
    var band = [[sim.start, sim.start]], col = new Float64Array(sim.n);
    for (var s = 1; s <= sim.h; s++) {
      for (var p = 0; p < sim.n; p++) col[p] = sim.cum[p * sim.w + s];
      col.sort();
      band.push([sim.start * Math.exp(RANGE.pct(col, 0.1)), sim.start * Math.exp(RANGE.pct(col, 0.9))]);
    }
    var ends = []; for (p = 0; p < sim.n; p++) ends.push([sim.cum[p * sim.w + sim.h], p]);
    ends.sort(function (a, b) { return a[0] - b[0]; });

    function layout() {
      var dpr = Math.min(window.devicePixelRatio || 1, 2); W = cv.clientWidth; H = cv.clientHeight;
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.font = FONT;
      var narrow = W < 560, nP = narrow ? 16 : 28, nC = Math.min(ch.c.length - ch.daily_from, narrow ? 26 : 44), o0 = ch.c.length - nC;
      /* paths at evenly spaced end ranks, so the fan shows the whole spread */
      var paths = [], lo = Infinity, hi = -Infinity, i, v;
      for (i = 0; i < nP; i++) {
        var e = ends[Math.round((i + 0.5) / nP * (sim.n - 1))], o = e[1] * sim.w, pts = [];
        for (var s = 0; s <= sim.h; s++) { v = sim.start * Math.exp(sim.cum[o + s]); pts.push(v); lo = Math.min(lo, v); hi = Math.max(hi, v); }
        paths.push({ pts: pts, col: e[0] >= 0 ? INK : NEG, ph: i * 1.7 });
      }
      for (i = o0; i < ch.c.length; i++) { lo = Math.min(lo, ch.l[i]); hi = Math.max(hi, ch.h[i]); }
      var raw = (hi - lo) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw))), step = [1, 2, 5, 10].map(function (m) { return m * mag; }).filter(function (m) { return m >= raw; })[0];
      var ticks = []; for (v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(+v.toPrecision(8));
      var left = 12 + Math.max.apply(null, ticks.map(function (x) { return ctx.measureText(String(x)).width; })) + 8;
      var right = W - ctx.measureText("90th").width - 20, top = 32, bot = H - 32, xNow = Math.round(left + (right - left) * 0.5);
      G = { nC: nC, o0: o0, paths: paths, ticks: ticks, left: left, right: right, top: top, bot: bot, xNow: xNow, step: (right - xNow) / sim.h, cw: (xNow - left - 8) / nC,
        Y: function (x) { return bot - (x - lo) / (hi - lo) * (bot - top); } };
    }
    /* a smooth line through one path; sway grows with distance from the last close, which never moves */
    function trace(q, t) {
      var y = function (s) { return G.Y(q.pts[s]) + (t == null ? 0 : Math.sin(t * 0.0011 + q.ph + s * 0.35) * SWAY * s / sim.h); };
      var ax = G.xNow, ay = y(0); q.y = y;
      ctx.beginPath(); ctx.moveTo(ax, ay);
      for (var s = 1; s <= sim.h; s++) { var bx = G.xNow + s * G.step, by = y(s); ctx.quadraticCurveTo(ax, ay, (ax + bx) / 2, (ay + by) / 2); ax = bx; ay = by; }
      ctx.lineTo(ax, ay); ctx.stroke();
    }
    function fan(a, t) { ctx.lineWidth = 1.2; ctx.globalAlpha = a; G.paths.forEach(function (q) { ctx.strokeStyle = q.col; trace(q, t); }); ctx.globalAlpha = 1; }
    function text(s, x, y, align, color) { ctx.textAlign = align; ctx.fillStyle = color; ctx.fillText(s, x, y); }

    /* t = ms into the motion, or null for the still frame */
    function draw(t) {
      var i, c = t == null ? SWEEP : t % (SWEEP + HOLD + SETTLE), u = Math.min(1, c / SWEEP), settle = Math.max(0, (c - SWEEP - HOLD) / SETTLE), front = G.xNow + u * sim.h * G.step;
      ctx.clearRect(0, 0, W, H); ctx.font = FONT; ctx.textBaseline = "middle"; ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.strokeStyle = GRID; ctx.lineWidth = 1;
      G.ticks.forEach(function (v) { var y = Math.round(G.Y(v)) + 0.5; ctx.beginPath(); ctx.moveTo(G.left, y); ctx.lineTo(G.right, y); ctx.stroke(); text(String(v), G.left - 8, y, "right", MUTED); });
      /* the real past */
      for (i = 0; i < G.nC; i++) {
        var j = G.o0 + i, x = G.left + (i + 0.5) * G.cw, up = ch.c[j] >= ch.o[j], w = Math.max(2, G.cw * 0.6), y1 = G.Y(Math.max(ch.o[j], ch.c[j])), y2 = G.Y(Math.min(ch.o[j], ch.c[j]));
        ctx.strokeStyle = ctx.fillStyle = up ? INK : NEG; ctx.globalAlpha = 0.75;
        ctx.beginPath(); ctx.moveTo(x, G.Y(ch.h[j])); ctx.lineTo(x, G.Y(ch.l[j])); ctx.stroke();
        ctx.fillRect(x - w / 2, y1, w, Math.max(1, y2 - y1));
      }
      /* the simulated range: band, faint fan, then the part the sweep has reached */
      ctx.globalAlpha = 0.07; ctx.fillStyle = INK; ctx.beginPath(); ctx.moveTo(G.xNow, G.Y(sim.start));
      for (i = 1; i <= sim.h; i++) ctx.lineTo(G.xNow + i * G.step, G.Y(band[i][1]));
      for (i = sim.h; i > 0; i--) ctx.lineTo(G.xNow + i * G.step, G.Y(band[i][0]));
      ctx.fill();
      fan(0.16, t);
      ctx.save(); ctx.beginPath(); ctx.rect(G.xNow - 2, 0, front - G.xNow + 2, H); ctx.clip(); fan(0.5 * (1 - settle), t); ctx.restore();
      ctx.strokeStyle = INK; ctx.lineWidth = 2; trace({ pts: sim.med, ph: 0 }, null);
      if (t != null && u < 1) {
        var sf = u * sim.h, s0 = Math.floor(sf), fr = sf - s0;
        ctx.strokeStyle = MUTED; ctx.lineWidth = 1; ctx.globalAlpha = 0.6; ctx.beginPath(); ctx.moveTo(front, G.top - 8); ctx.lineTo(front, G.bot); ctx.stroke(); ctx.globalAlpha = 1;
        G.paths.forEach(function (q) { ctx.fillStyle = q.col; ctx.beginPath(); ctx.arc(front, q.y(s0) + (q.y(Math.min(sim.h, s0 + 1)) - q.y(s0)) * fr, 2, 0, 6.2832); ctx.fill(); });
        text("Day " + Math.max(1, Math.ceil(sf)), Math.max(G.xNow + 24, Math.min(front, G.right - 24)), 12, "center", INK);
      }
      /* the last real close */
      ctx.strokeStyle = MUTED; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(G.xNow, G.top - 8); ctx.lineTo(G.xNow, G.bot + 8); ctx.stroke();
      ctx.fillStyle = INK; ctx.beginPath(); ctx.arc(G.xNow, G.Y(sim.start), 4, 0, 6.2832); ctx.fill();
      text(date(G.o0), G.left, H - 12, "left", MUTED); text(date(ch.c.length - 1), G.xNow, H - 12, "center", INK); text("+20 days", W - 12, H - 12, "right", MUTED);
      var ys = [G.Y(sim.p90), G.Y(sim.p50), G.Y(sim.p10)]; ys[0] = Math.min(ys[0], ys[1] - 16); ys[2] = Math.max(ys[2], ys[1] + 16);
      ["90th", "Med", "10th"].forEach(function (n, m) { text(n, G.right + 8, ys[m], "left", m === 1 ? INK : MUTED); });
    }
    function paint() { draw(MQ.matches ? null : me.t); }
    function loop(now) {
      me.raf = 0; if (me.dead) return;
      if (last) me.t += Math.min(50, now - last); /* a pause or a hidden tab never makes the sweep jump */
      last = now; paint();
      if (!MQ.matches && !PAUSED && me.seen && !document.hidden) me.raf = requestAnimationFrame(loop);
    }
    me.wake = function () {
      pb.hidden = MQ.matches;
      if (document.hidden || !me.seen || PAUSED) { cancelAnimationFrame(me.raf); me.raf = 0; if (PAUSED || MQ.matches) paint(); return; }
      if (!me.raf) { last = 0; me.raf = requestAnimationFrame(loop); }
    };
    function label() { pb.textContent = PAUSED ? "Play motion" : "Pause motion"; }
    pb.onclick = function () { PAUSED = !PAUSED; label(); me.wake(); };
    label(); layout();
    if (PAUSED) me.t = SWEEP; /* a reader who paused and came back sees the whole fan, not an empty start */
    paint();
    if (window.ResizeObserver) { me.ro = new ResizeObserver(function () { if (me.dead || (cv.clientWidth === W && cv.clientHeight === H) || !cv.clientWidth) return; layout(); paint(); }); me.ro.observe(cv); }
    if (window.IntersectionObserver) { me.io = new IntersectionObserver(function (en) { me.seen = en[en.length - 1].isIntersecting; me.wake(); }); me.io.observe(cv); }
    document.addEventListener("visibilitychange", me.wake);
    if (MQ.addEventListener) MQ.addEventListener("change", me.wake);
    me.wake();
  }
  window.TERM = { mount: mount, stop: stop, shell: shell, fail: fail };
})();
