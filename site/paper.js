/* Paper trades: play money, read from data/paper.json (scanner/paper/book.py). Not investment advice. */
(function () {
  "use strict";
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var VIEW = { mispricing: "Mispricing", swing: "Swing", short_term: "Short-term" };

  function esc(x) { return String(x).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function day(d) { var x = String(d || "").split("-"); return x.length === 3 ? +x[2] + " " + MONTHS[x[1] - 1] + " " + x[0] : ""; }
  function money(n) { return Math.round(n).toLocaleString("en-US"); }
  function price(n) { return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function pct(x) {
    var v = Math.round(x * 1000) / 10;
    return '<span class="' + (v > 0 ? "pos" : v < 0 ? "neg" : "") + '">' + (v > 0 ? "+" : "") + v.toFixed(1) + "%</span>";
  }
  function stat(label, value, sub) {
    return '<div class="stat"><span class="label">' + label + '</span><div class="v">' + value + "</div>" + (sub ? '<span class="label">' + sub + "</span>" : "") + "</div>";
  }

  /* Two equity lines: the paper book solid, the S&P 500 dashed, so colour is not needed to tell them apart. */
  function chart(curve, name) {
    if (curve.length < 2) return '<p class="note">The equity line appears after two days.</p>';
    var all = [];
    curve.forEach(function (r) { all.push(r[1], r[2]); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), span = hi - lo || 1, W = 600, H = 180;
    function line(i) {
      return curve.map(function (r, k) { return (k * W / (curve.length - 1)).toFixed(1) + "," + (H - 8 - (r[i] - lo) / span * (H - 16)).toFixed(1); }).join(" ");
    }
    var last = curve[curve.length - 1];
    return '<figure style="margin:16px 0 0"><svg viewBox="0 0 ' + W + " " + H + '" width="100%" role="img" aria-label="' + esc(name) + ": paper book ended at " + money(last[1]) + ", S&amp;P 500 at " + money(last[2]) + '">' +
      '<polyline points="' + line(2) + '" fill="none" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>' +
      '<polyline points="' + line(1) + '" fill="none" stroke="var(--text)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>' +
      '<figcaption class="label">Solid: paper book. Dashed: S&amp;P 500 (SPY price) with the same starting money. ' + day(curve[0][0]) + " to " + day(last[0]) + "; lowest " + money(lo) + ", highest " + money(hi) + ".</figcaption></figure>";
  }

  function table(rows, open, name) {
    if (!rows.length) return '<p class="note">No ' + name.toLowerCase() + " yet.</p>";
    var head = ["Name", "Market", "Side", "Entry", open ? "Last" : "Exit", "Result", "Reason"];
    function cell(i, html, cls) { return "<td" + (cls ? ' class="' + cls + '"' : "") + ' data-label="' + head[i] + '">' + html + "</td>"; }
    return '<div class="tw" tabindex="0" role="region" aria-label="' + name + '"><table class="cardtbl"><thead><tr>' + head.map(function (h) { return "<th>" + h + "</th>"; }).join("") + "</tr></thead><tbody>" +
      rows.map(function (t) {
        var why = t.reason.replace(/_/g, " ") + (t.flag && t.flag !== t.reason ? ", " + t.flag : "");
        return "<tr>" + cell(0, '<a class="tk" href="#/lookup/' + encodeURIComponent(t.ticker) + '">' + esc(t.ticker) + "</a>") + cell(1, esc(t.market)) +
          cell(2, (t.side === "long" ? "Bought" : "Shorted") + ", " + (VIEW[t.view] || esc(t.view))) + cell(3, price(t.entry) + " on " + day(t.entry_day)) +
          cell(4, price(t.exit) + (t.exit_day ? " on " + day(t.exit_day) : "")) + cell(5, pct(t.result), "num") + cell(6, esc(why)) + "</tr>";
      }).join("") + "</tbody></table></div>";
  }

  function part(r, name) {
    var closed = r.closed.slice().reverse();
    return '<div class="stats">' +
      stat("Money now", money(r.end_equity), "started with 100,000") +
      stat("Trades", r.trades, r.longs + " bought, " + r.shorts + " shorted") +
      stat("Share won", r.closed.length ? Math.round(100 * r.wins / r.closed.length) + "%" : "None yet", r.closed.length ? r.wins + " of " + r.closed.length + " closed trades" : "") +
      stat("Worst fall", pct(r.worst_fall), "from a high, at day's close") +
      stat("S&amp;P 500", r.spy_return == null ? "None yet" : pct(r.spy_return), r.spy_from ? "since " + day(r.spy_from) : "") + "</div>" +
      chart(r.curve, name) +
      '<p class="note">Shorts refused by the price and volume limits: ' + r.short_refused + ". Picks missed because the run was late: " + r.missed + ".</p>" +
      "<h3>Open trades (" + r.open.length + ")</h3>" + table(r.open, true, "Open trades") +
      "<h3>Closed trades (" + closed.length + ")</h3>" +
      (closed.length ? '<details class="mark"><summary>Show all ' + closed.length + " closed trades, newest first</summary>" + table(closed, false, "Closed trades") + "</details>" : table(closed, false, "Closed trades"));
  }

  function live(l) {
    var head = "<section><h2>Live, next " + l.of + " trading days</h2>";
    var waiting = l.waiting ? " " + l.waiting + " picks are waiting for the open." : "";
    if (!l.days_done) return head + '<p class="lede">Starts ' + day(l.start) + ". 0 of " + l.of + " days." + waiting + "</p></section>";
    var gaps = l.gaps.map(function (g) { return day(g.day) + " (" + esc(g.why) + ")"; }).join(", ");
    return head + '<p class="lede">Started ' + day(l.start) + ". " + l.days_done + " of " + l.of + " days." + (l.ended ? " Finished." : waiting) + "</p>" +
      '<p class="note">Days without a scan or a run: ' + (gaps || "none") + ".</p>" + part(l, "Live") + "</section>";
  }

  function rebuilt(r) {
    if (!r) return "";
    return '<section><h2>Rebuilt afterwards, last ' + r.curve.length + " trading days</h2>" +
      '<p class="lede">' + day(r.from) + " to " + day(r.to) + ". Worked out later from the calls published at the time.</p>" +
      '<p class="note">Days without a scan: ' + (r.no_scan.map(day).join(", ") || "none") + ".</p>" + part(r, "Rebuilt") + "</section>";
  }

  function method(k) {
    return "<section><h2>Method</h2>" +
      '<p class="note" id="first-rules">A first version of the rules, with ties broken by the alphabet, ended the same rebuilt days at ' + price(k.first_version_end) + "; it was replaced before the live log began, for the reasons below.</p>" +
      "<ul class=\"note\"><li>Every pick had the same top strength, so the alphabet chose the names.</li><li>One of the three views, mispricing, never got a pick.</li>" +
      "<li>It shorted very cheap and thinly traded US stocks, which are hard to short in real life.</li><li>A position could be dropped from the book when its prices stopped.</li></ul>" +
      '<p class="note">Rules now: up to ' + k.max_new_per_day + " new trades a scan day. The three views take turns, each taking its strongest call; equal calls are ordered by a fixed scramble of date, name and view. " +
      "Each trade is " + k.weight * 100 + "% of the money, entered at the next open after the call was published, and leaves at a stop, a target or the close of trading day " + k.max_hold_sessions + ". " +
      "A US stock is shorted only at " + k.min_price + " dollars or more with at least " + k.min_dollar_volume / 1e6 + " million dollars traded a day on average. " + k.cost_bps_per_side / 100 + "% cost on each side.</p></section>";
  }

  /* The plain result first, from the data: money lost or made, and the S&P 500 over the same days. */
  function verdict(r, k) {
    if (!r) return "";
    var x = r.end_equity / k.start_equity - 1;
    return '<p class="lede">Over the rebuilt days the book ' + (x < 0 ? "lost money: " : "made money: ") + money(k.start_equity) + " became " + money(r.end_equity) + " (" + pct(x) + ")" +
      (r.spy_return == null ? "" : ". The S&amp;P 500 " + (r.spy_return < 0 ? "fell " : "rose ") + Math.abs(r.spy_return * 100).toFixed(1) + "% from " + day(r.spy_from)) + ".</p>";
  }

  function draw(app, d) {
    var k = d.rules, r = d.rebuilt;
    app.innerHTML = '<section class="hero"><h1>Paper trades</h1><p class="lede">What the scanner\'s calls would have done with ' + money(k.start_equity) + " of play money. No real orders are placed.</p>" +
      "<ul class=\"note\"><li>Play money only.</li>" +
      (r ? "<li>The last " + r.curve.length + " trading days were rebuilt afterwards, with rules fixed on " + day(r.made) + ", so they prove nothing about the future.</li>" : "") +
      "<li>No borrow fees, dividends or exchange rates. Each result is in the stock's own currency.</li><li>This is a short time.</li><li><strong>Not investment advice.</strong></li></ul>" +
      verdict(r, k) + "</section>" + live(d.live) + rebuilt(r) + method(k);
  }

  var data;
  function show(app) {
    if (data) return draw(app, data);
    var hash = location.hash;
    app.innerHTML = '<section class="hero"><h1>Paper trades</h1><p class="note" role="status">Loading the trades.</p></section>';
    fetch("data/paper.json").then(function (r) { if (!r.ok) throw new Error("paper"); return r.json(); }).then(function (d) {
      if (location.hash === hash) draw(app, data = d);
    }).catch(function () {
      if (location.hash === hash) app.innerHTML = '<section class="hero"><h1>Paper trades</h1><p class="note">The trades are unavailable. Try again later.</p></section>';
    });
  }
  window.PAPER = { show: show };
})();
