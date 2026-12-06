/* Scroll motion layer (2026-12-06, grok). Design only: no data, no engine. Transform and opacity only, no layout reads in the
   scroll path except one getBoundingClientRect per frame. Own code plus vendored Lenis (desktop pointers only). No third-party requests.
   Off for prefers-reduced-motion (the page stays exactly as it was). Without JS nothing here runs and nothing is hidden. */
(function () {
  "use strict";
  var mq = window.matchMedia;
  if (!mq || mq("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) return;
  var root = document.documentElement, app = document.getElementById("app");
  if (!app) return;
  root.classList.add("fx");
  function clamp(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

  /* chrome: a scroll progress hairline and one slow layered glow that drifts against the scroll */
  var bar = document.createElement("div"), barI = document.createElement("i"), glow = document.createElement("div");
  bar.className = "fx-bar"; bar.setAttribute("aria-hidden", "true"); bar.appendChild(barI);
  glow.className = "fx-glow"; glow.setAttribute("aria-hidden", "true");
  document.body.appendChild(glow); document.body.appendChild(bar);

  /* smooth wheel scrolling on desktop pointers only; touch keeps the native momentum that feels best on phones */
  if (mq("(hover: hover) and (pointer: fine)").matches) {
    var s = document.createElement("script");
    s.src = "vendor/lenis.min.js?v=1"; s.async = true;
    s.onload = function () {
      if (!window.Lenis) return;
      var l = new window.Lenis({ lerp: 0.11, wheelMultiplier: 0.95, allowNestedScroll: true });
      window.__lenis = l;
      function snap(y) { l.scrollTo(y, { immediate: true, force: true }); }
      /* hash changes (Scan, Track, Home) must jump, not keep easing toward the last wheel target */
      window.addEventListener("hashchange", function () { snap(0); });
      window.addEventListener("keydown", function (e) {
        if (!window.__lenis) return;
        var t = e.target;
        if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
        /* Home and End must jump to the edge, not sync to a mid-lerp pageYOffset */
        if (e.key === "Home") { snap(0); return; }
        if (e.key === "End") { snap(Math.max(0, document.documentElement.scrollHeight - document.documentElement.clientHeight)); return; }
        if (["PageUp", "PageDown", " ", "ArrowUp", "ArrowDown"].indexOf(e.key) === -1) return;
        requestAnimationFrame(function () { snap(window.pageYOffset || 0); });
      });
      (function raf(t) { l.raf(t); requestAnimationFrame(raf); })(performance.now());
    };
    document.head.appendChild(s);
  }

  var L = null, revealIO = null, raf = 0, scanT = 0;

  function reveal(els) {
    if (revealIO) revealIO.disconnect();
    revealIO = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        var el = e.target; revealIO.unobserve(el); el.classList.add("fx-in");
        setTimeout(function () { el.classList.remove("fx-r", "fx-in"); }, 1400);
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.06 });
    var vh = window.innerHeight, groups = new Map();
    els.forEach(function (el) {
      if (el.getBoundingClientRect().top < vh * 0.96) return; /* already on screen: leave it alone, no flash, no shift */
      var g = groups.get(el.parentElement) || 0; groups.set(el.parentElement, g + 1);
      el.style.setProperty("--fxd", Math.min(g, 5) * 70 + "ms");
      el.classList.add("fx-r"); revealIO.observe(el);
    });
  }

  function scan() {
    var land = app.querySelector(".tmhost") && app.querySelector(".lhero");
    var list;
    if (L) { L.tm.classList.remove("fx-pin"); }
    L = null;
    if (land) {
      var tm = app.querySelector(".tmhost"), hero = app.querySelector(".lhero");
      L = { tm: tm, hero: hero, pin: false };
      pinCheck();
      list = [].slice.call(app.querySelectorAll(".dropnote,.v8kpi,.lcard"));
    } else {
      list = [].slice.call(app.children).filter(function (c) { return c.tagName !== "SCRIPT" && !c.hasAttribute("hidden"); });
    }
    reveal(list);
    frame();
  }
  function pinCheck() {
    if (!L) return;
    /* wide screens: the terminal sticks (its bottom edge stays in view if it is taller than the window) and the headline card slides over it */
    var on = window.innerWidth >= 900, H = L.tm.offsetHeight, vh = window.innerHeight;
    L.pin = on; L.tm.classList.toggle("fx-pin", on);
    L.tm.style.top = on ? Math.min(12, vh - H - 12) + "px" : "";
  }

  function frame() {
    raf = 0;
    var y = window.pageYOffset || 0, vh = window.innerHeight, max = Math.max(1, document.documentElement.scrollHeight - vh);
    barI.style.transform = "scaleX(" + clamp(y / max).toFixed(4) + ")";
    glow.style.transform = "translate3d(0," + (-y * 0.14).toFixed(1) + "px,0)";
    if (!L) return;
    var hr = L.hero.getBoundingClientRect(), tp, hq = clamp((vh - hr.top) / (vh * 0.62));
    var tr = L.tm.getBoundingClientRect();
    if (L.pin) tp = clamp((tr.bottom - hr.top) / Math.max(1, tr.bottom - Math.max(tr.top, 0)));
    else tp = clamp(-tr.top / Math.max(1, tr.height * 0.85));
    L.tm.style.setProperty("--tp", tp.toFixed(3));
    L.tm.style.visibility = tp >= 0.995 && L.pin ? "hidden" : "";
    L.hero.style.setProperty("--hq", hq.toFixed(3));
  }
  function ask() { if (!raf) raf = requestAnimationFrame(frame); }

  window.addEventListener("scroll", ask, { passive: true });
  window.addEventListener("resize", function () { pinCheck(); ask(); }, { passive: true });
  new MutationObserver(function () { clearTimeout(scanT); scanT = setTimeout(scan, 90); }).observe(app, { childList: true });
  /* the terminal sizes itself after its first draw; check again once it has settled */
  setTimeout(function () { pinCheck(); ask(); }, 1200);
  scan();
})();
