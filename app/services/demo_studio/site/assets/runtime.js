/* Prospect Studio demo sites: behaviour shared by all designs.
   Reveal on scroll (IntersectionObserver, stagger), reduced motion, header state, mobile
   menu, in-page links, menu tabs, gallery strip and, in the editor preview, messages to
   and from the editor (postMessage). No network access, no inline handlers. The same
   file is assets/js/main.js of an exported site (data-mode="export"). */
(function () {
  "use strict";
  var doc = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  var reduce = !!(mq && mq.matches);
  var preview = doc.getAttribute("data-mode") === "preview" && window.parent !== window;
  var settle = preview && doc.getAttribute("data-settle") === "1";
  var animate = !reduce && !doc.classList.contains("anim-off") && "IntersectionObserver" in window;
  var STEP = { subtle: 60, normal: 90, expressive: 120 }[doc.getAttribute("data-intensity")] || 90;
  var DUR = { fast: 500, normal: 850, slow: 1250 };
  var targets = [];
  var observer = null;
  doc.classList.add("ps-js");

  function post(message) {
    if (!preview) { return; }
    message.source = "ps-demo";
    try { window.parent.postMessage(message, "*"); } catch (e) { /* editor closed */ }
  }

  // ---------- reveal ----------
  function prepare() {
    var sections = document.querySelectorAll("[data-anim]");
    Array.prototype.forEach.call(sections, function (section) {
      if (section.getAttribute("data-anim") === "none") { return; }
      var items = section.querySelectorAll(".rv");
      if (!items.length) { section.classList.add("rv"); items = [section]; }
      var base = parseInt(section.getAttribute("data-delay") || "0", 10) || 0;
      var stagger = section.getAttribute("data-stagger") === "1";
      var duration = DUR[section.getAttribute("data-dur")] || 850;
      var counters = [];
      Array.prototype.forEach.call(items, function (el) {
        var parent = el.parentNode;
        var found = null;
        for (var i = 0; i < counters.length; i += 1) {
          if (counters[i].node === parent) { found = counters[i]; break; }
        }
        if (!found) { found = { node: parent, n: 0 }; counters.push(found); }
        var delay = base + (stagger ? Math.min(found.n, 8) * STEP : 0);
        found.n += 1;
        el.style.setProperty("--delay", delay + "ms");
        el.psDone = delay + duration + 60;
        targets.push(el);
      });
    });
  }

  function finish(el) {
    el.classList.add("rv-done");
    el.classList.remove("rv-instant");
    el.style.removeProperty("--delay");
  }

  function show(el, instant) {
    if (el.classList.contains("is-in")) { return; }
    if (instant) { el.classList.add("rv-instant"); }
    el.classList.add("is-in");
    window.setTimeout(function () { finish(el); }, instant ? 40 : el.psDone || 900);
    if (observer) { observer.unobserve(el); }
  }

  function inView(el) {
    var rect = el.getBoundingClientRect();
    return rect.top < window.innerHeight && rect.bottom > 0;
  }

  function revealVisible(instant) {
    targets.forEach(function (el) { if (inView(el)) { show(el, instant); } });
  }

  function observe() {
    observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) { if (entry.isIntersecting) { show(entry.target, false); } });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0 });
    targets.forEach(function (el) { if (!el.classList.contains("is-in")) { observer.observe(el); } });
  }

  if (animate) {
    prepare();
    doc.classList.add("ps-anim");
    if (settle) {
      // The editor restores the scroll position first ("ps:restore"), then animations start.
      window.setTimeout(function () { if (!observer) { observe(); } }, 450);
    } else {
      observe();
    }
  }

  // ---------- header, menu, in-page links ----------
  var header = document.querySelector("[data-header]");
  var toggle = document.querySelector("[data-menu-toggle]");
  var ticking = false;
  var lastSent = -1;

  function onScroll() {
    if (ticking) { return; }
    ticking = true;
    window.requestAnimationFrame(function () {
      ticking = false;
      var y = window.scrollY || window.pageYOffset || 0;
      if (header) { header.classList.toggle("is-scrolled", y > 8); }
      if (preview && Math.abs(y - lastSent) > 24) { lastSent = y; post({ type: "ps:scroll", y: Math.round(y) }); }
    });
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  function setNav(open) {
    doc.classList.toggle("nav-open", open);
    if (toggle) { toggle.setAttribute("aria-expanded", open ? "true" : "false"); }
  }
  if (toggle) {
    toggle.addEventListener("click", function () { setNav(!doc.classList.contains("nav-open")); });
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && doc.classList.contains("nav-open")) { setNav(false); if (toggle) { toggle.focus(); } }
  });

  function scrollToId(id, smooth) {
    var target = id === "top" ? document.body : document.getElementById(id);
    if (!target) { return false; }
    var offset = header && window.getComputedStyle(header).position === "sticky" ? header.offsetHeight : 0;
    var top = id === "top" ? 0 : target.getBoundingClientRect().top + (window.scrollY || 0) - offset + 1;
    var behavior = smooth && !reduce && doc.classList.contains("smooth") ? "smooth" : "auto";
    window.scrollTo({ top: Math.max(0, top), behavior: behavior });
    return true;
  }

  // In-page links are handled here: inside the editor (srcdoc) "#id" would otherwise
  // resolve against the editor's own address.
  document.addEventListener("click", function (event) {
    var link = event.target.closest ? event.target.closest("a[href^='#']") : null;
    if (!link) { return; }
    var id = link.getAttribute("href").slice(1);
    if (!id) { return; }
    if (scrollToId(id, true)) {
      event.preventDefault();
      setNav(false);
      if (id === "main") { var main = document.getElementById("main"); if (main) { main.setAttribute("tabindex", "-1"); main.focus({ preventScroll: true }); } }
    }
  });

  // ---------- tabs (menu groups) ----------
  Array.prototype.forEach.call(document.querySelectorAll("[data-tabs]"), function (box) {
    var buttons = box.querySelectorAll("[data-tab]");
    var panels = box.querySelectorAll("[data-panel]");
    if (!buttons.length) { return; }
    box.classList.add("tabs-on");
    function select(key, focus) {
      Array.prototype.forEach.call(buttons, function (b) {
        var on = b.getAttribute("data-tab") === key;
        b.setAttribute("aria-selected", on ? "true" : "false");
        b.tabIndex = on ? 0 : -1;
        if (on && focus) { b.focus(); }
      });
      Array.prototype.forEach.call(panels, function (p) {
        p.hidden = p.getAttribute("data-panel") !== key;
        if (!p.hidden) { Array.prototype.forEach.call(p.querySelectorAll(".rv"), function (el) { show(el, true); }); }
      });
    }
    Array.prototype.forEach.call(buttons, function (b, index) {
      b.addEventListener("click", function () { select(b.getAttribute("data-tab"), false); });
      b.addEventListener("keydown", function (event) {
        var step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
        if (!step) { return; }
        event.preventDefault();
        var next = buttons[(index + step + buttons.length) % buttons.length];
        select(next.getAttribute("data-tab"), true);
      });
    });
    select(buttons[0].getAttribute("data-tab"), false);
  });

  // ---------- gallery strip ----------
  Array.prototype.forEach.call(document.querySelectorAll("[data-carousel]"), function (box) {
    var track = box.querySelector("[data-track]");
    if (!track) { return; }
    function move(direction) {
      track.scrollBy({ left: direction * track.clientWidth * 0.8, behavior: reduce ? "auto" : "smooth" });
    }
    var prev = box.querySelector("[data-prev]");
    var next = box.querySelector("[data-next]");
    if (prev) { prev.addEventListener("click", function () { move(-1); }); }
    if (next) { next.addEventListener("click", function () { move(1); }); }
    track.addEventListener("keydown", function (event) {
      if (event.key === "ArrowRight") { event.preventDefault(); move(1); }
      if (event.key === "ArrowLeft") { event.preventDefault(); move(-1); }
    });
  });

  // ---------- editor preview ----------
  if (preview) {
    var highlighted = null;
    window.addEventListener("message", function (event) {
      if (event.source !== window.parent) { return; }
      var data = event.data;
      if (!data || typeof data !== "object" || typeof data.type !== "string") { return; }
      if (data.type === "ps:restore") {
        var y = Number(data.y) || 0;
        window.scrollTo({ top: y, behavior: "auto" });
        if (animate) { revealVisible(true); if (!observer) { observe(); } }
      } else if (data.type === "ps:scrollTo" && typeof data.id === "string") {
        if (scrollToId(data.id, true) && animate) { window.setTimeout(function () { revealVisible(false); }, 400); }
      } else if (data.type === "ps:highlight") {
        if (highlighted) { highlighted.classList.remove("ps-hl"); highlighted = null; }
        if (typeof data.id === "string" && data.id) {
          highlighted = document.querySelector("[data-ps-section='" + data.id.replace(/[^a-z0-9-]/g, "") + "']");
          if (highlighted) { highlighted.classList.add("ps-hl"); }
        }
      }
    });
    // With visual editing on (html.ps-visual, editor.js) selection is handled there.
    document.addEventListener("click", function (event) {
      if (doc.classList.contains("ps-visual")) { return; }
      var section = event.target.closest ? event.target.closest("[data-ps-section]") : null;
      if (section) { post({ type: "ps:select", id: section.getAttribute("data-ps-section") }); }
    }, true);
    // Undo / redo / save shortcuts reach the editor while the preview has the focus.
    document.addEventListener("keydown", function (event) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey) { return; }
      var t = event.target;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || ""))) { return; }
      var key = (event.key || "").toLowerCase();
      var command = key === "z" ? (event.shiftKey ? "redo" : "undo") : key === "y" ? "redo" : key === "s" ? "save" : "";
      if (!command) { return; }
      event.preventDefault();
      post({ type: "ps:key", key: command });
    });
    post({ type: "ps:ready" });
  } else if (window.parent !== window && doc.getAttribute("data-mode") === "public") {
    // The editor's client mode shows the public page in a frame: Esc there leaves the mode
    // (a page opened by its own address has no parent and is not affected).
    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || doc.classList.contains("nav-open")) { return; }
      try { window.parent.postMessage({ source: "ps-demo", type: "ps:key", key: "escape" }, "*"); } catch (e) { /* closed */ }
    }, true);
  }
})();
