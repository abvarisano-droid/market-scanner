/* Route changes for keyboard and screen reader users. The router (app.js) redraws #app on every hash change.
   #app used to be one big aria-live region, so each view was read out in full; instead, focus moves to the
   new view (a screen reader then reads its start) and the tab title names the view.
   Some views load their data after the route change (lookup, long-term, how it works) and can end in an error
   view. Redraws after focus has moved are spoken through #route-status: errors as an alert, a finished load politely. */
(function () {
  "use strict";
  /* The More disclosure in the main nav: Escape closes it and returns focus to its summary; a click outside or a route change closes it too. */
  function closeMore(focus) {
    var d = document.querySelector("details.more[open]");
    if (!d) return;
    d.removeAttribute("open");
    var s = d.querySelector("summary");
    if (focus && s) s.focus();
  }
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" || e.key === "Esc") closeMore(true); });
  document.addEventListener("click", function (e) {
    var d = document.querySelector("details.more[open]");
    if (d && !d.contains(e.target)) closeMore(false);
  });
  window.addEventListener("hashchange", function () { closeMore(false); });
  var app = document.getElementById("app");
  if (!app || app.classList.contains("arb")) return; /* the arb page is not the routed shell: only the nav handlers above apply */
  var base = document.title, focused = false, lastSaid = "";
  var live = document.getElementById("route-status");
  var ERROR = /unavailable|could not|hit a snag/i;
  function heading() {
    var h = app.querySelector("h1");
    return h ? (h.innerText || h.textContent).replace(/\s+/g, " ").trim() : "";
  }
  function title(t) { document.title = t && !/^Loading/.test(t) ? t + " | " + base : base; }
  function say(text, urgent) {
    if (!live || !text || text === lastSaid) return;
    lastSaid = text;
    live.setAttribute("role", urgent ? "alert" : "status");
    live.textContent = "";
    setTimeout(function () { live.textContent = text; }, 50);
  }
  function redrawn() {
    var t = heading();
    title(t);
    /* A redraw after focus moved to the view is a late load or a load error: say it, since focus will not move again. */
    if (focused && t && !/^Loading/.test(t)) {
      var lede = app.querySelector(".lede"), extra = lede ? (lede.innerText || lede.textContent).replace(/\s+/g, " ").trim() : "";
      var text = t + (extra ? " " + extra : "");
      say(text, ERROR.test(text));
    }
  }
  if (window.MutationObserver) new MutationObserver(redrawn).observe(app, { childList: true });
  // Store the exact occurrence, since a ticker can appear in several rows.
  function links(href) {
    return Array.from(app.querySelectorAll("a[href]")).filter(function (a) { return a.getAttribute("href") === href; });
  }
  app.addEventListener("click", function (event) {
    var link = event.target.closest('a[href^="#/lookup/"], a[href^="#/stock/"]');
    if (!link || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    var href = link.getAttribute("href"), q = app.querySelector("#q"), table = link.closest(".tw");
    var returnTo = { href: href, index: links(href).indexOf(link), top: link.getBoundingClientRect().top,
      left: table && table.scrollLeft, query: q && q.value };
    history.replaceState(Object.assign({}, history.state, { returnTo: returnTo }), "");
  });

  /* The router draws the new view in the same hashchange event, so wait two frames before moving focus. */
  window.addEventListener("hashchange", function () {
    var hash = location.hash;
    focused = false; lastSaid = "";
    if (live) live.textContent = ""; /* an old message must not linger into the next view */
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        if (hash !== location.hash) return;
        var back = history.state && history.state.returnTo;
        var link = back && links(back.href)[back.index];
        if (link) {
          var table = link.closest(".tw");
          if (table) table.scrollLeft = back.left;
          link.focus({ preventScroll: true });
          window.scrollBy(0, link.getBoundingClientRect().top - back.top);
          focused = true;
          return;
        }
        app.setAttribute("tabindex", "-1");
        try { app.focus({ preventScroll: true }); } catch (e) { app.focus(); }
        focused = true;
      });
    });
  });
})();
