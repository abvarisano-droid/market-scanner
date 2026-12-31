/* Paper trades: play money, read from data/paper.json (scanner/paper/book.py). Not investment advice. */
(function () {
  "use strict";
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function esc(x) { return String(x).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function day(d, short) { var x = String(d || "").slice(0, 10).split("-"); return x.length === 3 ? +x[2] + " " + MONTHS[x[1] - 1] + (short ? "" : " " + x[0]) : ""; }
  function range(a, b) { return day(a, String(a).slice(0, 4) === String(b).slice(0, 4)) + " to " + day(b); }
  function money(n) { return Math.round(n).toLocaleString("en-US"); }
  function price(n) { return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function tone(v) { return v > 0 ? "pos" : v < 0 ? "neg" : ""; }
  function pct(x) {
    var v = Math.round(x * 1000) / 10;
    return '<span class="' + tone(v) + '">' + (v > 0 ? "+" : "") + v.toFixed(1) + "%</span>";
  }
  function words(x) {
    var v = Math.round(x * 1000) / 10;
    return '<b class="' + tone(v) + '">' + (v > 0 ? "plus " : v < 0 ? "minus " : "") + Math.abs(v).toFixed(1) + " percent</b>";
  }
  function why(t) { var r = t.reason.replace(/_/g, " "); return r + (t.flag && t.flag !== r ? ", " + t.flag : ""); }

  /* Both lines are named where they end, so neither colour nor a legend is needed. Labels are HTML, so they grow with the text. */
  function chart(curve, name, gaps) {
    if (curve.length < 2) return '<p class="note">The lines appear after two days.</p>';
    var all = [100000];
    curve.forEach(function (r) { all.push(r[1], r[2]); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), span = hi - lo || 1, n = curve.length - 1;
    function y(v) { return 87 - (v - lo) / span * 74; } /* percent of the plot's height, with room for the labels */
    function x(k) { return k * 100 / n; }
    function line(i) { return curve.map(function (r, k) { return x(k).toFixed(2) + "," + y(r[i]).toFixed(2); }).join(" "); }
    var first = curve[0], last = curve[n], upper = last[1] >= last[2];
    /* the start label goes on the side of the quiet line that the early days leave free */
    var below = curve.slice(0, Math.ceil(curve.length / 4)).reduce(function (s, r) { return s + r[1] + r[2] - 200000; }, 0) > 0;
    function end(label, v, cls, top) {
      return '<p class="pp-end ' + cls + (top ? " up" : "") + '" style="top:' + y(v).toFixed(2) + '%"><span>' + label + "</span> <b>" + money(v) + "</b></p>";
    }
    var missed = gaps.filter(function (d) { return curve.some(function (r) { return r[0] === d; }); });
    var alt = name + ", " + range(first[0], last[0]).replace(/^(\d+ \w{3}) to/, "$1 " + first[0].slice(0, 4) + " to") + ". Paper book ended at " + money(last[1]) +
      ", lowest " + money(Math.min.apply(null, curve.map(function (r) { return r[1]; }))) + ". S&P 500, the same money, ended at " + money(last[2]) + ". Both against 100,000 at the start.";
    return '<figure class="pp-chart"><div class="pp-plot" role="img" aria-label="' + esc(alt) + '"><div class="pp-area" aria-hidden="true">' +
      '<svg viewBox="0 0 100 100" preserveAspectRatio="none">' +
      '<polygon class="pp-fill" points="0,' + y(100000).toFixed(2) + " " + line(1) + " 100," + y(100000).toFixed(2) + '"/>' +
      '<line class="pp-quiet" x1="0" x2="100" y1="' + y(100000).toFixed(2) + '" y2="' + y(100000).toFixed(2) + '"/>' +
      '<polyline class="pp-spy" points="' + line(2) + '"/><polyline class="pp-book" points="' + line(1) + '"/></svg>' +
      '<span class="pp-start' + (below ? " below" : "") + '" style="top:' + y(100000).toFixed(2) + '%">100,000</span>' +
      '<i class="pp-dot spy" style="top:' + y(last[2]).toFixed(2) + '%"></i><i class="pp-dot" style="top:' + y(last[1]).toFixed(2) + '%"></i>' +
      curve.map(function (r, k) { return missed.indexOf(r[0]) < 0 ? "" : '<i class="pp-tick" style="left:' + x(k).toFixed(2) + '%"></i>'; }).join("") +
      '</div><div class="pp-ends" aria-hidden="true">' + end("Paper book", last[1], "book", upper) + end("S&amp;P 500", last[2], "spy", !upper) + "</div></div>" +
      '<div class="pp-dates"><span>' + day(first[0]) + "</span><span>" + day(last[0]) + "</span></div>" +
      (missed.length ? '<figcaption class="label">Small ticks mark days without a scan.</figcaption>' : "") + "</figure>";
  }

  function fig(label, value, sub) {
    return '<div><dt>' + label + "</dt><dd><b>" + value + "</b>" + (sub ? "<span>" + sub + "</span>" : "") + "</dd></div>";
  }

  function figures(r) {
    var sorted = r.closed.slice().sort(function (a, b) { return b.result - a.result; });
    var best = sorted[0], worst = sorted[sorted.length - 1];
    return '<dl class="pp-figs">' +
      fig("Trades", r.trades, r.longs + " bought, " + r.shorts + " shorted") +
      fig("Share won", r.closed.length ? Math.round(100 * r.wins / r.closed.length) + "%" : "None yet", r.closed.length ? r.wins + " of " + r.closed.length + " closed" : "") +
      fig("Worst fall", pct(r.worst_fall), "from a high, at a day's close") +
      fig("Best and worst trade", best ? pct(best.result) + " <small>" + esc(best.ticker) + "</small><br>" + pct(worst.result) + " <small>" + esc(worst.ticker) + "</small>" : "None yet", "") +
      "</dl>" +
      '<p class="note">Shorts refused by the price and volume limits: ' + r.short_refused + ". Picks missed because the run was late: " + r.missed + ".</p>";
  }

  function row(ticker, name, side, result, when, wide) {
    return '<li><a href="#/lookup/' + encodeURIComponent(ticker) + '"><span class="pp-who"><b>' + esc(ticker) + '</b><span class="pp-name">' + esc(name || "") +
      '</span><span class="pp-side">' + (side === "long" ? "Bought" : "Shorted") + '</span></span><span class="pp-res">' + result +
      '</span><span class="pp-when">' + when + (wide ? '<span class="pp-wide">, ' + wide + "</span>" : "") + "</span></a></li>";
  }

  function trade(t) {
    var when = t.exit_day ? day(t.entry_day, true) + " to " + day(t.exit_day) : "since " + day(t.entry_day);
    return row(t.ticker, t.name, t.side, pct(t.result), when + ", " + esc(why(t)), price(t.entry) + " to " + price(t.exit) + ", " + esc(t.market));
  }

  /* The ten newest first; the rest on request. */
  function list(cls, title, rows, one, key) {
    if (!rows.length) return "<h3>" + title + ' (0)</h3><p class="note">None.</p>';
    return "<h3>" + title + " (" + rows.length + ')</h3><ul class="pp-list ' + cls + '" id="pp-' + key + '">' + rows.slice(0, 10).map(one).join("") + "</ul>" +
      (rows.length > 10 ? '<button type="button" class="pp-more" data-list="' + key + '">Show all ' + rows.length + "</button>" : "");
  }

  function trades(r, key, lists) {
    lists[key + "-open"] = [r.open.slice().reverse(), trade];
    lists[key + "-closed"] = [r.closed.slice().reverse(), trade];
    lists[key + "-voided"] = [(r.voided || []).slice().reverse(), function (v) {
      return row(v.ticker, v.name, v.side, "No trade", day(v.day) + ", " + esc(v.reason.replace(/ session \d{4}-\d\d-\d\d$/, " day")));
    }];
    function one(cls, title, what) { var l = lists[key + "-" + what]; return list(cls, title, l[0], l[1], key + "-" + what); }
    return one("pp-open", "Open trades", "open") + one("pp-closed", "Closed trades", "closed") +
      (lists[key + "-voided"][0].length ? one("pp-voided", "Picks voided", "voided") : "");
  }

  function live(l, lists) {
    var days = "";
    for (var i = 0; i < l.of; i++) days += i < l.days_done ? '<li class="done"></li>' : "<li></li>";
    var waiting = l.waiting && !l.ended ? " " + l.waiting + (l.waiting === 1 ? " pick has" : " picks have") + " no entry price yet." : "";
    var head = "<section><h2>Live, " + l.of + " trading days from " + day(l.start) + "</h2>" +
      '<ol class="pp-days" role="img" aria-label="' + l.days_done + " of " + l.of + ' days done">' + days + "</ol>" +
      '<p class="note">' + (l.days_done ? l.days_done + " of " + l.of + " days." + (l.ended ? " Finished." : "") :
        "No day yet. The first fills on " + day(l.start) + ".") + waiting + "</p>";
    if (!l.days_done) return head + "</section>";
    return head + chart(l.curve, "Live", l.gaps.map(function (g) { return g.day; })) + figures(l) + trades(l, "live", lists) + "</section>";
  }

  function method(k, r, l) {
    var gaps = l.gaps.map(function (g) { return day(g.day) + " (" + esc(g.why) + ")"; }).join(", ");
    return '<section id="pp-method"><h2>Method</h2>' +
      '<p class="note">Rules now: up to ' + k.max_new_per_day + " new trades a scan day. The three views take turns, each taking its strongest call; equal calls are ordered by a fixed scramble of date, name and view. " +
      "Each trade is " + k.weight * 100 + "% of the money, entered at the next open after the call was published, and leaves at a stop, a target or the close of trading day " + k.max_hold_sessions + ". " +
      "A US stock is shorted only at " + k.min_price + " dollars or more with at least " + k.min_dollar_volume / 1e6 + " million dollars traded a day on average. " + k.cost_bps_per_side / 100 + "% cost on each side. " +
      "The S&amp;P 500 line is the SPY price with the same starting money.</p>" +
      (r ? '<p class="note">Rebuilt part. Days without a scan: ' + (r.no_scan.map(function (d) { return day(d); }).join(", ") || "none") + ".</p>" : "") +
      (l.days_done ? '<p class="note">Live part. Days without a scan or a run: ' + (gaps || "none") + ".</p>" : "") +
      '<p class="note" id="first-rules">A first version of the rules, with ties broken by the alphabet, ended the same rebuilt days at ' + price(k.first_version_end) + "; it was replaced before the live log began, for the reasons below.</p>" +
      '<ul class="note"><li>Every pick had the same top strength, so the alphabet chose the names.</li><li>One of the three views, mispricing, never got a pick.</li>' +
      "<li>It shorted very cheap and thinly traded US stocks, which are hard to short in real life.</li><li>A position could be dropped from the book when its prices stopped.</li></ul></section>";
  }

  /* The plain result first, from the data: the book and the S&P 500 over the same days. */
  function top(d) {
    var k = d.rules, r = d.rebuilt;
    var answer = r ? "<span>Play money book " + words(r.end_equity / k.start_equity - 1) + (r.spy_return == null ? "" : ",</span> <span>S&amp;P 500 " + words(r.spy_return)) + ".</span>" :
      "What the scanner's calls would have done with " + money(k.start_equity) + " of play money.";
    return '<section class="hero pp-top"><h1>Paper trades</h1><p class="pp-answer">' + answer + "</p>" +
      (r ? '<p class="pp-span"><span class="pp-flag">Rebuilt afterwards</span> <span>' + range(r.from, r.to) + "</span></p>" : "") +
      '<p class="pp-limits">Play money. No real orders are placed. ' +
      (r ? "A short time, worked out later with rules fixed on " + day(r.made) + ", so these days prove nothing about the future. " : "A short time. ") +
      "No borrow fees, dividends or exchange rates; each result is in the stock's own currency. <strong>Not investment advice.</strong></p>" +
      '<p class="label">Data as of ' + day(d.as_of) + "</p></section>";
  }

  function draw(app, d) {
    var r = d.rebuilt, lists = {};
    app.innerHTML = '<div class="paper">' + top(d) +
      (r ? "<section><h2>Rebuilt afterwards, " + range(r.from, r.to) + "</h2>" + chart(r.curve, "Rebuilt afterwards", r.no_scan) + figures(r) + "</section>" : "") +
      live(d.live, lists) +
      (r ? "<section><h2>Trades, rebuilt afterwards</h2>" + trades(r, "rebuilt", lists) + "</section>" : "") +
      method(d.rules, r, d.live) + "</div>";
    app.firstChild.addEventListener("click", function (e) {
      var b = e.target.closest(".pp-more");
      if (!b) return;
      var l = lists[b.getAttribute("data-list")], ul = document.getElementById("pp-" + b.getAttribute("data-list"));
      ul.innerHTML = l[0].map(l[1]).join("");
      var next = ul.children[10];
      b.remove();
      if (next) next.firstChild.focus({ preventScroll: true });
    });
  }

  var data;
  function show(app) {
    if (data) return draw(app, data);
    var hash = location.hash;
    app.innerHTML = '<section class="hero pp-wait"><h1>Paper trades</h1><p class="note" role="status">Loading the trades.</p></section>';
    fetch("data/paper.json").then(function (r) { if (!r.ok) throw new Error("paper"); return r.json(); }).then(function (d) {
      if (location.hash === hash) draw(app, data = d);
    }).catch(function () {
      if (location.hash === hash) app.innerHTML = '<section class="hero"><h1>Paper trades</h1><p class="note">The trades are unavailable. Try again later.</p></section>';
    });
  }
  window.PAPER = { show: show };
})();
