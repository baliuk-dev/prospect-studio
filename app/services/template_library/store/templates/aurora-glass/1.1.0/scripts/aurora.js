/* aurora-glass 1.1.0: details that need a script. Menu, tabs, carousel buttons and in-page links
   are handled by the shared runtime (data-menu-toggle, data-tabs, data-carousel; it also marks
   the header .is-scrolled, which shrinks the pill); this file adds
     - priority+: the items that do not fit in the pill go behind the burger
     - glass under the cursor: tilt of the product cards ([data-tilt]) and the light on glass
       ([data-glow] -> --mx / --my / --glow); fine pointers only, only while motion is allowed
     - ArrowUp / ArrowDown in the vertical list of the capabilities console (←/→: runtime)
     - carousels: «previous» / «next» disabled at the ends, the reviews show their position
     - the JS fallback of the scroll-linked motion (no native scroll timelines): --ag-sp, the
       scroll progress of the page for the aura, and --ag-o / --ag-oa for the bend of the orbit
   Everything follows window.PSMotion (engine): no motion = nothing moves. */
(function () {
  "use strict";
  var doc = document.documentElement;
  var motion = window.PSMotion || { mode: "off", allowed: function () { return false; }, onChange: function () {} };
  var each = function (selector, fn) { Array.prototype.forEach.call(document.querySelectorAll(selector), fn); };
  var fine = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;

  // ---------- the pill: priority+ ----------
  var header = document.querySelector(".ag-header");
  if (header) {
    var pill = header.querySelector(".ag-pill");
    var list = header.querySelector(".ag-nav__list");
    var items = Array.prototype.slice.call(header.querySelectorAll(".ag-nav__list > li"));
    var nav = header.querySelector(".ag-nav");
    var tight = function () { return pill.scrollWidth > pill.clientWidth + 1 || (list && nav && list.scrollWidth > nav.clientWidth + 1); };
    var fit = function () {
      var open = doc.classList.contains("nav-open");
      if (open) { doc.classList.remove("nav-open"); }                                  // measure the closed pill
      var scrolled = header.classList.contains("is-scrolled");
      header.classList.remove("ag-compact", "ag-partial", "is-scrolled");               // measure the full (top) pill
      items.forEach(function (li) { li.classList.remove("is-over"); });
      var mode = "";
      if (window.innerWidth < 980) {
        mode = "ag-compact";
      } else if (tight()) {
        header.classList.add("ag-partial");
        var shown = items.length;
        while (shown > 0 && tight()) { shown -= 1; items[shown].classList.add("is-over"); }
        if (shown < 2) { mode = "ag-compact"; items.forEach(function (li) { li.classList.remove("is-over"); }); } else { mode = "ag-partial"; }
      }
      header.classList.remove("ag-partial");
      if (mode) { header.classList.add(mode); }
      if (scrolled) { header.classList.add("is-scrolled"); }
      if (open) { doc.classList.add("nav-open"); }
    };
    fit();
    window.addEventListener("resize", fit);
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fit); }
  }

  // ---------- glass under the cursor ----------
  if (fine) {
    var queued = null;
    var target = null; var ex = 0; var ey = 0;
    var paint = function () {
      queued = null;
      if (!target) { return; }
      var r = target.getBoundingClientRect();
      var x = (ex - r.left) / r.width; var y = (ey - r.top) / r.height;
      if (target.hasAttribute("data-glow")) {
        target.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
        target.style.setProperty("--my", (y * 100).toFixed(1) + "%");
        target.style.setProperty("--glow", "1");
      }
      if (target.hasAttribute("data-tilt")) {
        var k = doc.getAttribute("data-intensity") === "expressive" ? 9 : doc.getAttribute("data-intensity") === "subtle" ? 3.5 : 6;
        target.style.setProperty("--rx", ((0.5 - y) * k).toFixed(2) + "deg");
        target.style.setProperty("--ry", ((x - 0.5) * k).toFixed(2) + "deg");
      }
    };
    var leave = function (el) {
      el.style.setProperty("--glow", "0");
      el.style.removeProperty("--rx");
      el.style.removeProperty("--ry");
    };
    each("[data-glow], [data-tilt]", function (el) {
      el.addEventListener("pointermove", function (e) {
        if (!motion.allowed()) { return; }
        target = el; ex = e.clientX; ey = e.clientY;
        if (!queued) { queued = window.requestAnimationFrame(paint); }
      });
      el.addEventListener("pointerleave", function () { if (target === el) { target = null; } leave(el); });
    });
    motion.onChange(function () { if (!motion.allowed()) { each("[data-glow], [data-tilt]", leave); } });
  }

  // ---------- the capabilities console: ArrowUp / ArrowDown in its vertical list ----------
  each(".ag-console__list", function (list) {
    list.addEventListener("keydown", function (event) {
      var step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
      if (!step) { return; }
      var tabs = Array.prototype.slice.call(list.querySelectorAll("[data-tab]"));
      var index = tabs.indexOf(document.activeElement);
      if (index < 0) { return; }
      event.preventDefault();
      var next = tabs[(index + step + tabs.length) % tabs.length];
      next.click();
      next.focus();
    });
  });

  // ---------- carousels: state of the buttons, position of the reviews ----------
  each("[data-carousel]", function (box) {
    var track = box.querySelector("[data-track]");
    if (!track) { return; }
    var prev = box.querySelector("[data-prev]");
    var next = box.querySelector("[data-next]");
    var count = box.querySelector("[data-count] b");
    var orbit = track.classList.contains("ag-orbit--scroll") ? Array.prototype.slice.call(track.children) : null;
    var queued = false;
    var sync = function () {
      queued = false;
      var max = track.scrollWidth - track.clientWidth;
      if (prev) { prev.disabled = track.scrollLeft <= 2; }
      if (next) { next.disabled = track.scrollLeft >= max - 2; }
      if (count) {
        var first = track.firstElementChild;
        var width = first ? first.getBoundingClientRect().width : track.clientWidth;
        var gap = parseFloat(window.getComputedStyle(track).columnGap) || 0;
        count.textContent = String(Math.min(track.children.length, Math.round(track.scrollLeft / Math.max(1, width + gap)) + 1));
      }
      if (orbit && motion.mode === "js") {                                              // the bend without scroll timelines
        var t = track.getBoundingClientRect();
        var mid = t.left + t.width / 2;
        orbit.forEach(function (li) {
          var r = li.getBoundingClientRect();
          var o = Math.max(-1, Math.min(1, (r.left + r.width / 2 - mid) / (t.width / 2)));
          li.firstElementChild.style.setProperty("--ag-o", o.toFixed(3));
          li.firstElementChild.style.setProperty("--ag-oa", Math.abs(o).toFixed(3));
        });
      }
    };
    track.addEventListener("scroll", function () { if (!queued) { queued = true; window.requestAnimationFrame(sync); } }, { passive: true });
    window.addEventListener("resize", sync);
    motion.onChange(sync);
    sync();
  });

  // ---------- the aura without native scroll timelines ----------
  var ticking = false;
  var progress = function () {
    ticking = false;
    var max = Math.max(1, doc.scrollHeight - window.innerHeight);
    doc.style.setProperty("--ag-sp", Math.min(1, Math.max(0, (window.scrollY || 0) / max)).toFixed(4));
  };
  var onScroll = function () { if (!ticking) { ticking = true; window.requestAnimationFrame(progress); } };
  var follow = function (mode) {
    window.removeEventListener("scroll", onScroll);
    if (mode === "js") { window.addEventListener("scroll", onScroll, { passive: true }); progress(); } else { doc.style.removeProperty("--ag-sp"); }
  };
  motion.onChange(follow);
  follow(motion.mode);
})();
