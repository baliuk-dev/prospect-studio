/* Shared UI behaviour: navigation, toasts, API helper, animations. */
(() => {
  "use strict";

  const body = document.body;
  const root = document.documentElement;
  const mobile = window.matchMedia("(max-width: 960px)");

  const animationsOn = () =>
    body.dataset.animations !== "off" &&
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches &&
    typeof window.gsap !== "undefined";

  const formatNumber = (value) => Number(value).toLocaleString("uk-UA");

  function formatSize(bytes) {
    if (bytes === null || bytes === undefined) return "—";
    let size = Number(bytes);
    const units = ["Б", "КБ", "МБ"];
    for (const unit of units) {
      if (size < 1024) return unit === "Б" ? `${Math.round(size)} ${unit}` : `${size.toFixed(1)} ${unit}`;
      size /= 1024;
    }
    return `${size.toFixed(1)} ГБ`;
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      ...options,
    });

    let payload = null;
    try {
      payload = await response.json();
    } catch (_) {
      /* empty or non-JSON body */
    }

    if (!response.ok) throw apiError(response, payload);
    return payload;
  }

  function apiError(response, payload) {
    const error = payload && payload.error ? payload.error : null;
    const message = error && error.message ? error.message : `Помилка запиту (${response.status})`;
    const failure = new Error(message);
    failure.status = response.status;
    failure.code = error ? error.code : null;
    failure.details = error ? error.details : null;
    return failure;
  }

  /* File name from Content-Disposition (filename*=UTF-8'' or filename="..."). */
  function dispositionName(header) {
    if (!header) return null;
    const extended = /filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i.exec(header);
    if (extended) {
      try { return decodeURIComponent(extended[2].trim()); } catch (_) { /* malformed */ }
    }
    const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
    return plain ? plain[1].trim() : null;
  }

  /* Download a generated file (stage 8 Excel export): fetch -> Blob -> <a download>.
     A JSON error response becomes an Error exactly as in api(). */
  async function download(path, options = {}) {
    const { filename, ...init } = options;
    const response = await fetch(path, {
      ...init,
      headers: { Accept: "application/octet-stream, application/json", ...(init.body ? { "Content-Type": "application/json" } : {}), ...(init.headers || {}) },
    });
    if (!response.ok) {
      let payload = null;
      try { payload = await response.json(); } catch (_) { /* not JSON */ }
      throw apiError(response, payload);
    }
    const blob = await response.blob();
    const name = dispositionName(response.headers.get("Content-Disposition")) || filename || "export.xlsx";
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    return { name, size: blob.size, headers: response.headers };
  }

  function toast(message, tone = "info") {
    const host = document.getElementById("toasts");
    if (!host) return;
    const item = document.createElement("div");
    item.className = `toast toast--${tone}`;
    item.setAttribute("role", tone === "error" ? "alert" : "status");
    item.textContent = message;
    host.appendChild(item);
    window.setTimeout(() => item.remove(), 4200);
  }

  function countUp(element, target) {
    const finalText = formatNumber(target);
    if (!animationsOn()) {
      element.textContent = finalText;
      return;
    }
    const state = { value: 0 };
    window.gsap.to(state, {
      value: target,
      duration: 0.9,
      ease: "power2.out",
      onUpdate: () => {
        element.textContent = formatNumber(Math.round(state.value));
      },
      onComplete: () => {
        element.textContent = finalText;
      },
    });
  }

  /* ----- Navigation ----- */
  const toggle = document.querySelector("[data-nav-toggle]");

  function setMobileNav(open) {
    body.classList.toggle("nav-open", open);
    if (toggle) toggle.setAttribute("aria-expanded", String(open));
  }

  function toggleSidebar() {
    if (mobile.matches) {
      setMobileNav(!body.classList.contains("nav-open"));
      return;
    }
    const collapsed = root.dataset.sidebar === "collapsed";
    root.dataset.sidebar = collapsed ? "expanded" : "collapsed";
    try {
      localStorage.setItem("ps.sidebar", collapsed ? "expanded" : "collapsed");
    } catch (_) {
      /* storage is unavailable */
    }
  }

  if (toggle) toggle.addEventListener("click", toggleSidebar);

  document.querySelectorAll("[data-nav-close]").forEach((el) =>
    el.addEventListener("click", () => setMobileNav(false))
  );

  document.querySelectorAll(".nav__link").forEach((link) =>
    link.addEventListener("click", () => setMobileNav(false))
  );

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") setMobileNav(false);
  });

  mobile.addEventListener("change", () => setMobileNav(false));

  /* ----- Entrance animations ----- */
  const revealItems = document.querySelectorAll("[data-reveal]");
  if (revealItems.length && animationsOn()) {
    window.gsap.from(revealItems, {
      opacity: 0,
      y: 16,
      duration: 0.55,
      stagger: 0.06,
      ease: "power2.out",
      clearProps: "opacity,transform",
    });
  }

  document.querySelectorAll("[data-count]").forEach((el) => {
    const target = Number(el.dataset.count);
    if (Number.isFinite(target)) countUp(el, target);
  });

  window.PS = { api, download, toast, animationsOn, formatSize, formatNumber, countUp };
})();

