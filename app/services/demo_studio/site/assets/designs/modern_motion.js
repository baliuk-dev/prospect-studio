/* Modern Motion: scroll progress, magnetic buttons, tilting cards, hero parallax.
   Pointer effects only for a fine pointer; nothing moves with prefers-reduced-motion. */
(function () {
  "use strict";
  var doc = document.documentElement;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var bar = document.querySelector("[data-progress]");
  var parallax = document.querySelector("[data-parallax]");
  var frame = false;

  function update() {
    frame = false;
    var y = window.scrollY || 0;
    if (bar) {
      var height = doc.scrollHeight - window.innerHeight;
      bar.style.transform = "scaleX(" + (height > 0 ? Math.min(1, y / height) : 0).toFixed(4) + ")";
    }
    if (parallax && !reduce && y < window.innerHeight * 1.2) {
      parallax.style.transform = "translate3d(0," + (y * 0.18).toFixed(1) + "px,0)";
      parallax.style.opacity = String(Math.max(0.2, 1 - y / (window.innerHeight * 1.1)));
    }
  }
  window.addEventListener("scroll", function () {
    if (!frame) { frame = true; window.requestAnimationFrame(update); }
  }, { passive: true });
  update();

  if (reduce || doc.classList.contains("anim-off") || doc.classList.contains("no-hover")) { return; }
  if (!(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches)) { return; }

  Array.prototype.forEach.call(document.querySelectorAll("[data-magnetic]"), function (el) {
    el.addEventListener("pointermove", function (event) {
      var rect = el.getBoundingClientRect();
      var dx = event.clientX - (rect.left + rect.width / 2);
      var dy = event.clientY - (rect.top + rect.height / 2);
      el.style.transform = "translate3d(" + (dx * 0.22).toFixed(1) + "px," + (dy * 0.32).toFixed(1) + "px,0)";
    });
    el.addEventListener("pointerleave", function () { el.style.transform = ""; });
  });

  Array.prototype.forEach.call(document.querySelectorAll("[data-tilt]"), function (el) {
    el.addEventListener("pointermove", function (event) {
      if (!el.classList.contains("rv-done") && el.classList.contains("rv")) { return; }
      var rect = el.getBoundingClientRect();
      var px = (event.clientX - rect.left) / rect.width - 0.5;
      var py = (event.clientY - rect.top) / rect.height - 0.5;
      el.style.transform = "perspective(900px) rotateX(" + (-py * 7).toFixed(2) + "deg) rotateY(" + (px * 9).toFixed(2) + "deg) translateY(-4px)";
    });
    el.addEventListener("pointerleave", function () { el.style.transform = ""; });
  });
})();
