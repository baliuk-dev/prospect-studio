/* PROSPECT STUDIO motion engine 1.0.0 — the 3D scene of a template, loaded only when useful.
   A section with data-scene (the renderer adds data-scene, data-scene-src, data-scene-params)
   keeps the template's poster until ALL of these hold: motion allowed (no "Зменшити рух",
   template animations on), a real WebGL 2 context (checked before the half-megabyte download),
   no Save-Data, the section within one screen. Then the vendor bundle (Three.js) is loaded
   once, a canvas is added to [data-scene-stage] and fades in over the poster on its first frame.
   The scene pauses off screen and in a hidden tab, is disposed on pagehide and when
   "Зменшити рух" is switched on; a lost context or a too slow device returns to the poster.
   State for the page and for tests: data-scene-state = waiting | loading | live | poster,
   data-scene-reason, window.__psScene = { events, info() }. */
(function () {
  "use strict";
  var nodes = Array.prototype.slice.call(document.querySelectorAll("[data-scene][data-scene-src]"));
  var R = window.__psScene = { events: [], info: function () { return null; } };
  function mark(name, extra) {
    var e = { name: name, t: Math.round(window.performance ? performance.now() : 0) };
    if (extra) { for (var k in extra) { if (Object.prototype.hasOwnProperty.call(extra, k)) { e[k] = extra[k]; } } }
    R.events.push(e);
  }
  if (!nodes.length) { return; }
  var doc = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;

  function poster(node, reason) {
    if (node.psScene) { try { node.psScene.dispose(); } catch (e) { /* already gone */ } node.psScene = null; }
    var canvas = node.querySelector(".ps-scene-canvas");
    if (canvas) { canvas.parentNode.removeChild(canvas); }
    node.setAttribute("data-scene-state", "poster");
    node.setAttribute("data-scene-reason", reason);
    mark("poster", { reason: reason });
  }

  function webgl2() {
    if (!("WebGL2RenderingContext" in window)) { return false; }
    try {
      var probe = document.createElement("canvas").getContext("webgl2");
      var lose = probe && probe.getExtension("WEBGL_lose_context");
      if (lose) { lose.loseContext(); }
      return !!probe;
    } catch (e) { return false; }
  }

  var reason = doc.classList.contains("anim-off") ? "motion-off"
    : mq && mq.matches ? "reduced-motion"
    : navigator.connection && navigator.connection.saveData ? "save-data"
    : !webgl2() ? "no-webgl2" : "";
  if (reason) { nodes.forEach(function (n) { poster(n, reason); }); return; }

  var loading = null;
  function load(src) {
    if (!loading) {
      loading = new Promise(function (ok, fail) {
        var s = document.createElement("script");
        s.src = src;
        s.async = true;
        s.onload = function () { mark("bundle-loaded"); if (window.PSScenes) { ok(window.PSScenes); } else { fail(new Error("no PSScenes")); } };
        s.onerror = function () { fail(new Error("bundle failed")); };
        mark("bundle-request");
        document.head.appendChild(s);
      });
    }
    return loading;
  }

  function start(node) {
    node.setAttribute("data-scene-state", "loading");
    load(node.getAttribute("data-scene-src")).then(function (lib) {
      if (mq && mq.matches) { poster(node, "reduced-motion"); return; }
      var stage = node.querySelector("[data-scene-stage]") || node;
      var canvas = document.createElement("canvas");
      canvas.className = "ps-scene-canvas";
      canvas.setAttribute("aria-hidden", "true");
      stage.appendChild(canvas);
      var handle;
      try {
        var params = JSON.parse(node.getAttribute("data-scene-params") || "{}");
        params.intensity = doc.getAttribute("data-intensity") || "normal";
        handle = lib.mount(canvas, node.getAttribute("data-scene"), params, {
          onFirstFrame: function () { node.setAttribute("data-scene-state", "live"); mark("first-frame"); },
          onFallback: function (why) { poster(node, why); },
        });
      } catch (e) {
        R.error = String((e && e.message) || e);
        poster(node, "mount-failed");
        return;
      }
      node.psScene = handle;
      R.info = function () { return node.psScene ? node.psScene.info() : null; };
      var visible = true;
      new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          visible = entry.isIntersecting;
          if (!node.psScene) { return; }
          if (visible && !document.hidden) { node.psScene.start(); mark("resume"); } else { node.psScene.stop(); mark("pause"); }
        });
      }).observe(node);
      document.addEventListener("visibilitychange", function () {
        if (!node.psScene) { return; }
        if (document.hidden) { node.psScene.stop(); } else if (visible) { node.psScene.start(); }
      });
      window.addEventListener("pagehide", function () { if (node.psScene) { node.psScene.dispose(); node.psScene = null; } });
    }, function (e) {
      R.error = String((e && e.message) || e);
      nodes.forEach(function (n) { poster(n, "bundle-failed"); });
    });
  }

  if (mq && mq.addEventListener) {
    mq.addEventListener("change", function (e) { if (e.matches) { nodes.forEach(function (n) { poster(n, "reduced-motion"); }); } });
  }
  var io = new IntersectionObserver(function (entries, observer) {
    entries.forEach(function (entry) {
      if (entry.isIntersecting) { observer.unobserve(entry.target); start(entry.target); }
    });
  }, { rootMargin: "100% 0px" });
  nodes.forEach(function (n) { n.setAttribute("data-scene-state", "waiting"); io.observe(n); });
})();
