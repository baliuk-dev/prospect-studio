/* noir-cinema 1.0.2: details that need a script. Everything follows window.PSMotion (engine):
   no motion = nothing moves. Menu, tabs, gallery buttons and in-page links are handled by
   the shared runtime (data-menu-toggle, data-tabs, data-carousel).
     - the header switches to the overlay menu when its items do not fit in one line
     - the light of the first screen follows the pointer (--mx / --my), fine pointers only
     - the timecode of the viewfinder runs at 24 frames per second while the hero is visible
     - the film strip can be dragged with a mouse (touch scrolls natively) */
/* Scroll bridge (1.0.2). On phones and tablets the page scrolls inside <body> (see styles/noir.css). This keeps everything that
   listens to the window working: the body scroll position is reported as window.scrollY / pageYOffset, window.scrollTo goes to the
   body, and the body's scroll events are re-sent to the window (motion engine fallback, header state, in-page links). */
(function () {
  "use strict";
  if (!window.matchMedia || !window.matchMedia("(max-width: 899px), (hover: none) and (pointer: coarse)").matches) { return; }
  var sc = document.body;
  function top() { return sc.scrollTop || 0; }
  try {
    Object.defineProperty(window, "scrollY", { configurable: true, get: top });
    Object.defineProperty(window, "pageYOffset", { configurable: true, get: top });
  } catch (e) { /* read-only in this browser: the page still scrolls, only window-based animations stay static */ }
  function to(a, b) {
    var o = (a && typeof a === "object") ? a : { left: a, top: b };
    if (sc.scrollTo) { sc.scrollTo({ top: o.top || 0, left: o.left || 0, behavior: o.behavior || "auto" }); } else { sc.scrollTop = o.top || 0; }
  }
  window.scrollTo = to; window.scroll = to;
  var queued = false;
  sc.addEventListener("scroll", function () {
    if (queued) { return; }
    queued = true;
    window.requestAnimationFrame(function () { queued = false; window.dispatchEvent(new Event("scroll")); });
  }, { passive: true });
})();

(function () {
  "use strict";
  var motion = window.PSMotion || { allowed: function () { return false; }, onChange: function () {} };
  var fine = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  var hero = document.querySelector(".nc-hero");

  // ---------- header: the overlay menu when the items do not fit in one line ----------
  var header = document.querySelector(".nc-header");
  if (header) {
    var fit = function () {
      header.classList.remove("nc-compact");
      header.classList.toggle("nc-compact", window.innerWidth < 900 || header.scrollWidth > header.clientWidth + 1);
      if (!header.classList.contains("nc-compact")) { document.documentElement.classList.remove("nav-open"); }
    };
    fit();
    window.addEventListener("resize", fit);
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fit); }
  }

  // ---------- light follows the pointer ----------
  if (hero && fine) {
    var queued = false; var mx = 70; var my = 40;
    hero.addEventListener("pointermove", function (e) {
      if (!motion.allowed()) { return; }
      var r = hero.getBoundingClientRect();
      mx = ((e.clientX - r.left) / r.width) * 100; my = ((e.clientY - r.top) / r.height) * 100;
      if (!queued) {
        queued = true;
        window.requestAnimationFrame(function () {
          queued = false;
          hero.style.setProperty("--mx", mx.toFixed(1) + "%");
          hero.style.setProperty("--my", my.toFixed(1) + "%");
        });
      }
    });
  }

  // ---------- timecode ----------
  var tc = document.querySelector("[data-timecode]");
  if (tc && hero) {
    var running = false; var visible = true; var start = 0; var raf = 0; var shown = "";
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    var tick = function (now) {
      if (!running) { return; }
      raf = window.requestAnimationFrame(tick);
      if (!start) { start = now; }
      var f = Math.floor(((now - start) / 1000) * 24);
      var text = pad(Math.floor(f / 86400) % 24) + ":" + pad(Math.floor(f / 1440) % 60) + ":" + pad(Math.floor(f / 24) % 60) + ":" + pad(f % 24);
      if (text !== shown) { shown = text; tc.textContent = text; }
    };
    var sync = function () {
      var want = visible && !document.hidden && motion.allowed();
      if (want && !running) { running = true; raf = window.requestAnimationFrame(tick); }
      if (!want && running) { running = false; window.cancelAnimationFrame(raf); }
    };
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (entries) { visible = entries[0].isIntersecting; sync(); }).observe(hero);
    }
    document.addEventListener("visibilitychange", sync);
    motion.onChange(sync);
    sync();
  }

  // ---------- drag the film strip ----------
  Array.prototype.forEach.call(document.querySelectorAll("[data-drag]"), function (track) {
    var down = false; var moved = false; var x0 = 0; var left0 = 0;
    track.addEventListener("pointerdown", function (e) {
      if (e.pointerType !== "mouse" || e.button !== 0) { return; }
      down = true; moved = false; x0 = e.clientX; left0 = track.scrollLeft;
    });
    window.addEventListener("pointermove", function (e) {
      if (!down) { return; }
      var dx = e.clientX - x0;
      if (!moved && Math.abs(dx) > 4) { moved = true; track.classList.add("is-dragging"); }
      if (moved) { track.scrollLeft = left0 - dx; }
    });
    window.addEventListener("pointerup", function () {
      if (!down) { return; }
      down = false;
      if (moved) {
        track.classList.remove("is-dragging");
        var frame = track.querySelector(".nc-strip__frame");
        var step = frame ? frame.getBoundingClientRect().width + 16 : track.clientWidth;
        track.scrollTo({ left: Math.round(track.scrollLeft / step) * step, behavior: motion.allowed() ? "smooth" : "auto" });
      }
    });
    track.addEventListener("click", function (e) { if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; } }, true);
  });
})();
