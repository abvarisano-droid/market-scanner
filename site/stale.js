/* Pure text for the stale-scan banner. No DOM. Also run by tests/test_stale.py through Node. */
(function (root) {
  "use strict";
  function parse(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
    if (!m) return null;
    var t = Date.UTC(+m[1], +m[2] - 1, +m[3]), d = new Date(t);
    if (d.getUTCFullYear() !== +m[1] || d.getUTCMonth() !== +m[2] - 1 || d.getUTCDate() !== +m[3]) return null;
    return t;
  }
  function validScanDate(asof, today) {
    var day = typeof asof === "string" ? parse(asof) : null, cutoff = parse(today);
    return day !== null && cutoff !== null && day <= cutoff;
  }
  function missedDates(asof, missed, today) {
    var cutoff = parse(today), latest = parse(asof);
    return Array.isArray(missed) ? Array.from(new Set(missed)).filter(function (date) {
      var day = typeof date === "string" ? parse(date) : null;
      // A delayed watchdog may still flag the scan already on screen.
      if (day === null || day === latest || (cutoff !== null && day > cutoff)) return false;
      var weekday = new Date(day).getUTCDay();
      return weekday !== 0 && weekday !== 6;
    }) : [];
  }
  function staleNote(asof, missed, today) {
    var cutoff = parse(today), latest = parse(asof), list = missedDates(asof, missed, today);
    var delay = lagNote(asof, today);
    if (!list.length) return delay;
    var miss = (list.length === 1 ? "Scan missed on " : "Scans missed on ") + list.join(", ") + ".";
    if (delay) return delay + " " + miss;
    if (latest === null || cutoff === null) return miss;
    var days = Math.round((cutoff - latest) / 86400000);
    if (days < 0) return miss;
    return "Latest scan is " + asof + ", " + days + (days === 1 ? " day old. " : " days old. ") + miss;
  }
  /* Needs no watchdog file: says so when the newest scan is more than 4 calendar days old (a long weekend is 4). */
  function lagNote(asof, today) {
    var a = parse(asof), t = parse(today);
    if (a === null || t === null) return "";
    var days = Math.round((t - a) / 86400000);
    if (days <= 4) return "";
    return "Latest scan is " + asof + ", " + days + " days old. The scan normally runs every weekday, so newer data is delayed.";
  }
  /* The scan's own sentence when the price source refused too many tickers (scanner/pipeline.incomplete), else "". */
  function incompleteNote(incomplete) {
    var note = incomplete && incomplete.note;
    return typeof note === "string" ? note : "";
  }
  var api = { missedDates: missedDates, validScanDate: validScanDate, staleNote: staleNote, lagNote: lagNote, incompleteNote: incompleteNote };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.STALE = api;
})(this);
