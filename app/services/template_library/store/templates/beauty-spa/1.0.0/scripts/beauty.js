/* beauty-spa 1.0.0: details that need a script. Menu, carousel buttons and in-page links are
   handled by the shared runtime (data-menu-toggle, data-carousel); this file adds
     - the treatment menu: the photo of the row under the pointer / in focus takes the stage
     - carousels (masters, reviews): «previous» / «next» are disabled at the ends and the
       reviews show their position (1 / 3)
   Nothing here moves by itself: motion belongs to the CSS and the engine. */
(function () {
  "use strict";
  var each = function (selector, root, fn) { Array.prototype.forEach.call((root || document).querySelectorAll(selector), fn); };

  // ---------- treatment menu: the stage follows the row ----------
  each("[data-stage-box]", null, function (box) {
    var show = function (key) {
      each(".bs-svc__shot[data-shot]", box, function (img) { img.classList.toggle("is-on", img.getAttribute("data-shot") === key); });
      each(".bs-svc__row", box, function (row) { row.classList.toggle("is-on", row.getAttribute("data-shot-key") === key); });
    };
    each(".bs-svc__row[data-shot-key]", box, function (row) {
      var key = row.getAttribute("data-shot-key");
      row.addEventListener("pointerenter", function () { show(key); });
      row.addEventListener("focusin", function () { show(key); });
    });
  });

  // ---------- carousels: state of the buttons, position of the reviews ----------
  each("[data-carousel]", null, function (box) {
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
