/* clinic-pure 1.0.0: details that need a script. Menu, tabs, carousel buttons and in-page links
   are handled by the shared runtime (data-menu-toggle, data-tabs, data-carousel); this file adds
     - the header switches to the overlay menu when its items do not fit in one line
     - ArrowUp / ArrowDown move between the treatment areas (the list is vertical on desktop)
     - carousels (doctors, reviews): «previous» / «next» are disabled at the ends and the
       reviews show their position (1 / 3)
   Nothing here moves by itself: motion belongs to the CSS and the engine. */
(function () {
  "use strict";
  var each = function (selector, fn) { Array.prototype.forEach.call(document.querySelectorAll(selector), fn); };

  // ---------- header: the items that do not fit go behind the burger ("priority+") ----------
  var header = document.querySelector(".cp-header");
  if (header) {
    var inner = header.querySelector(".cp-header__in");
    var nav = header.querySelector(".cp-nav");
    var items = Array.prototype.slice.call(header.querySelectorAll(".cp-nav__list > li"));
    var tight = function () {
      var list = header.querySelector(".cp-nav__list");
      return inner.scrollWidth > inner.clientWidth + 1 || (list && nav && list.scrollWidth > nav.clientWidth + 1);
    };
    var fit = function () {
      if (!inner) { return; }
      var open = document.documentElement.classList.contains("nav-open");
      if (open) { document.documentElement.classList.remove("nav-open"); }          // measure the closed header
      header.classList.remove("cp-compact", "cp-partial");
      items.forEach(function (li) { li.classList.remove("is-over"); });
      var mode = "";
      if (window.innerWidth < 980) {
        mode = "cp-compact";
      } else if (tight()) {
        header.classList.add("cp-partial");                                          // the burger takes its place first
        var shown = items.length;
        while (shown > 0 && tight()) { shown -= 1; items[shown].classList.add("is-over"); }
        mode = shown >= 2 ? "cp-partial" : "cp-compact";
        if (mode === "cp-compact") { items.forEach(function (li) { li.classList.remove("is-over"); }); }
      }
      header.classList.remove("cp-partial");
      if (mode) { header.classList.add(mode); }
      if (open && mode) { document.documentElement.classList.add("nav-open"); }
    };
    fit();
    window.addEventListener("resize", fit);
    if (document.fonts && document.fonts.ready) { document.fonts.ready.then(fit); }
  }

  // ---------- treatment areas: vertical arrows ----------
  each(".cp-dir__tabs", function (list) {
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
    };
    track.addEventListener("scroll", function () { if (!queued) { queued = true; window.requestAnimationFrame(sync); } }, { passive: true });
    window.addEventListener("resize", sync);
    sync();
  });
})();
