/* Print version of a commercial proposal (stage 11.5): the browser's print dialog saves a PDF. */
(() => {
  "use strict";

  const button = document.getElementById("pp-print");
  if (button) button.addEventListener("click", () => window.print());
  if (new URLSearchParams(window.location.search).get("auto") === "1") {
    window.addEventListener("load", () => window.setTimeout(() => window.print(), 300));
  }
})();
