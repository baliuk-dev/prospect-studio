/* PROSPECT STUDIO motion engine 1.0.0 — picks how the page moves.
   css   native scroll-driven animations (engine.css does the work, no JS per frame)
   js    fallback: --p (0..1) of every [data-reveal] / [data-parallax] from the scroll position
   off   "Анімації шаблону" off, or the visitor's "Зменшити рух": a static page
   window.PSMotion = { mode, allowed(), onChange(fn) } lets template scripts follow the same
   decision (and react when "Зменшити рух" is switched while the page is open).
   Test hook: ?ps-sda=js in the address forces the fallback where native support exists. */
(function () {
  "use strict";
  var doc = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  var native = !!(window.CSS && CSS.supports && CSS.supports("animation-timeline: view()"));
  var forced = /[?&]ps-sda=js\b/.test(location.search);
  var listeners = [];
  var items = [];
  var ticking = false;
  var mode = "off";

  function allowed() { return !doc.classList.contains("anim-off") && !(mq && mq.matches); }

  function update() {
    ticking = false;
    var h = window.innerHeight || 1;
    for (var i = 0; i < items.length; i += 1) {
      var el = items[i];
      var r = el.getBoundingClientRect();
      var p;
      if (el.hasAttribute("data-parallax")) {
        p = (h - r.top) / (h + r.height);                    // 0 entering at the bottom, 1 leaving at the top
      } else {
        p = (h - r.top) / Math.max(1, Math.min(r.height, h) * 0.3 + h * 0.08);
      }
      el.style.setProperty("--p", Math.min(1, Math.max(0, p)).toFixed(3));
    }
  }
  function schedule() { if (!ticking) { ticking = true; window.requestAnimationFrame(update); } }

  function apply() {
    var next = !allowed() ? "off" : native && !forced ? "css" : "js";
    doc.classList.toggle("ps-sda-css", next === "css");
    doc.classList.toggle("ps-sda-js", next === "js");
    if (next === "js" && mode !== "js") {
      items = Array.prototype.slice.call(document.querySelectorAll("[data-reveal],[data-parallax]"));
      window.addEventListener("scroll", schedule, { passive: true });
      window.addEventListener("resize", schedule);
      update();
    } else if (next !== "js" && mode === "js") {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      items.forEach(function (el) { el.style.removeProperty("--p"); });
      items = [];
    }
    mode = next;
    window.PSMotion.mode = mode;
    doc.setAttribute("data-motion", mode);
    listeners.forEach(function (fn) { try { fn(mode); } catch (e) { /* a template script failed */ } });
  }

  window.PSMotion = { mode: mode, native: native, allowed: allowed, onChange: function (fn) { listeners.push(fn); } };
  if (mq && mq.addEventListener) { mq.addEventListener("change", apply); }
  apply();
})();
