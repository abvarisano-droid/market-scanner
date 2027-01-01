/* The AI price range (Kronos) was taken off the stock pages on December 31, 2026, because it did not work.
   No range, line or price from it is shown any more. What stays is the record: data/kronos_record.json (every range
   that has ended, computed by scripts/export_site.py) and the range files themselves. The figures in the sentence are
   counted here from that record. */
(function () {
  var REC = null, WHY = "The AI price range was taken off on December 31, 2026, because it did not work";
  function sign(v) { return (v > 0) - (v < 0); }
  function sentence(rec) {
    var pages = (rec && rec.pages) || {};
    var rows = Object.keys(pages).map(function (t) { return pages[t]; }).filter(function (p) { return p && typeof p.real === "number" && typeof p.mid === "number"; });
    if (!rows.length) return WHY + ".";
    var share = function (ok) { return Math.round(100 * rows.filter(ok).length / rows.length); };
    return WHY + ": after " + rec.window + " trading days only " + share(function (p) { return p.inside === true; }) + " of 100 prices ended inside it (" +
      rec.aim_pct + " were promised), and it got the direction right " + share(function (p) { return sign(p.mid) === sign(p.real); }) + " percent of the time.";
  }
  function load() {
    if (!REC) REC = fetch("data/kronos_record.json").then(function (r) { if (!r.ok) throw new Error("record"); return r.json(); })
      .catch(function () { REC = null; return null; });  /* a failed record is fetched again on the next page */
    return REC;
  }
  function mount(sec) {
    if (!sec) return;
    sec.innerHTML = '<p class="note kxoff"><span>' + sentence(null) + '</span> <a href="#/how">See the kept record</a>.</p>';
    load().then(function (rec) { if (sec.isConnected) sec.querySelector("span").textContent = sentence(rec); });
  }
  var api = { mount: mount, load: load, sentence: sentence };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; return; }
  window.KRONOS = api;
})();
