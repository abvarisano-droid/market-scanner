/* Ticker to file name and back, so a ticker that is a Windows reserved device name (CON, PRN, AUX, NUL,
   COM1 to COM9, LPT1 to LPT9) can be saved on a Windows checkout. Same rule as scanner/tickerfile.py;
   tests/test_tickerfile.py runs both over the same list. "CON" -> "CON_", "CON.HK" -> "CON_.HK". */
(function (root) {
  "use strict";
  var RESERVED = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
  function split(s) { var i = s.indexOf("."); return i < 0 ? [s, ""] : [s.slice(0, i), s.slice(i)]; }
  function fileStem(t) { var p = split(t); return RESERVED.test(p[0]) ? p[0] + "_" + p[1] : t; }
  function tickerFromStem(s) {
    var p = split(s);
    return p[0].slice(-1) === "_" && RESERVED.test(p[0].slice(0, -1)) ? p[0].slice(0, -1) + p[1] : s;
  }
  var api = { fileStem: fileStem, tickerFromStem: tickerFromStem };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.TICKERFILE = api;
})(this);
