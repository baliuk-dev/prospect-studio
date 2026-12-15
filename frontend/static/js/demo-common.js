/* Demo Studio (stages 9-10): helpers shared by the list page and the editor.
   Icons are built from constant shapes; user data only ever goes into textContent. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const SVG_NS = "http://www.w3.org/2000/svg";

  const ICONS = {
    plus: [["path", { d: "M12 5v14M5 12h14" }]],
    trash: [["path", { d: "M3 6h18" }], ["path", { d: "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" }],
      ["path", { d: "M10 11v6M14 11v6" }], ["path", { d: "M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" }]],
    copy: [["rect", { x: 9, y: 9, width: 12, height: 12, rx: 2 }], ["path", { d: "M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" }]],
    eye: [["path", { d: "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" }], ["circle", { cx: 12, cy: 12, r: 3 }]],
    eyeOff: [["path", { d: "M3 3l18 18" }], ["path", { d: "M10.6 5.1A10.7 10.7 0 0 1 12 5c6.4 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2" }],
      ["path", { d: "M6.6 6.6C3.9 8.4 2 12 2 12s3.6 7 10 7a9.7 9.7 0 0 0 5.4-1.6" }], ["path", { d: "M9.9 9.9a3 3 0 0 0 4.2 4.2" }]],
    up: [["path", { d: "M12 19V5M6 11l6-6 6 6" }]],
    down: [["path", { d: "M12 5v14M6 13l6 6 6-6" }]],
    external: [["path", { d: "M14 4h6v6" }], ["path", { d: "M20 4l-9 9" }], ["path", { d: "M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5" }]],
    desktop: [["rect", { x: 2, y: 4, width: 20, height: 13, rx: 2 }], ["path", { d: "M8 21h8M12 17v4" }]],
    tablet: [["rect", { x: 5, y: 2, width: 14, height: 20, rx: 2 }], ["path", { d: "M11 18h2" }]],
    mobile: [["rect", { x: 7, y: 2, width: 10, height: 20, rx: 2 }], ["path", { d: "M11 18h2" }]],
    play: [["path", { d: "M7 4l13 8-13 8z" }]],
    save: [["path", { d: "M5 3h11l5 5v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z" }], ["path", { d: "M7 3v6h8V3M7 21v-7h10v7" }]],
    image: [["rect", { x: 3, y: 4, width: 18, height: 16, rx: 2 }], ["circle", { cx: 9, cy: 10, r: 2 }], ["path", { d: "M21 16l-5-5-9 9" }]],
    chevron: [["path", { d: "M9 6l6 6-6 6" }]],
    close: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
    upload: [["path", { d: "M12 16V4M7 9l5-5 5 5" }], ["path", { d: "M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" }]],
    refresh: [["path", { d: "M20 11a8 8 0 0 0-14.6-4.5L4 8" }], ["path", { d: "M4 4v4h4" }],
      ["path", { d: "M4 13a8 8 0 0 0 14.6 4.5L20 16" }], ["path", { d: "M20 20v-4h-4" }]],
    spark: [["path", { d: "M12 3l1.9 5.6 5.6 1.9-5.6 1.9L12 18l-1.9-5.6-5.6-1.9 5.6-1.9z" }]],
    layers: [["path", { d: "M12 3l9 5-9 5-9-5z" }], ["path", { d: "M3 13l9 5 9-5" }]],
    palette: [["path", { d: "M12 3a9 9 0 1 0 0 18c1.4 0 2-1 2-2s-1-1.6-1-2.6 1-1.4 2-1.4h2a4 4 0 0 0 4-4c0-4.4-4-8-9-8z" }],
      ["circle", { cx: 7.5, cy: 11, r: 1.1 }], ["circle", { cx: 11, cy: 7, r: 1.1 }], ["circle", { cx: 15.5, cy: 8, r: 1.1 }]],
    building: [["path", { d: "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16" }], ["path", { d: "M16 9h2a2 2 0 0 1 2 2v10" }],
      ["path", { d: "M8 7h4M8 11h4M8 15h4M3 21h18" }]],
    grip: [["circle", { cx: 9, cy: 6, r: 1 }], ["circle", { cx: 15, cy: 6, r: 1 }], ["circle", { cx: 9, cy: 12, r: 1 }],
      ["circle", { cx: 15, cy: 12, r: 1 }], ["circle", { cx: 9, cy: 18, r: 1 }], ["circle", { cx: 15, cy: 18, r: 1 }]],
    back: [["path", { d: "M19 12H5M11 5l-7 7 7 7" }]],
    check: [["path", { d: "M20 6L9 17l-5-5" }]],
    warning: [["path", { d: "M12 3l10 18H2z" }], ["path", { d: "M12 10v4M12 17.5v.5" }]],
    undo: [["path", { d: "M9 14L4 9l5-5" }], ["path", { d: "M4 9h10.5a5.5 5.5 0 0 1 0 11H11" }]],
    redo: [["path", { d: "M15 14l5-5-5-5" }], ["path", { d: "M20 9H9.5a5.5 5.5 0 0 0 0 11H13" }]],
    history: [["path", { d: "M3 12a9 9 0 1 0 3-6.7L3 8" }], ["path", { d: "M3 3v5h5" }], ["path", { d: "M12 7v5l3 2" }]],
    link: [["path", { d: "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7" }], ["path", { d: "M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7" }]],
    download: [["path", { d: "M12 4v12M7 11l5 5 5-5" }], ["path", { d: "M4 20h16" }]],
    pen: [["path", { d: "M4 20h4L19 9l-4-4L4 16z" }], ["path", { d: "M13.5 6.5l4 4" }]],
    user: [["circle", { cx: 12, cy: 8, r: 4 }], ["path", { d: "M4 21a8 8 0 0 1 16 0" }]],
  };

  function icon(name, size = 16) {
    const svg = document.createElementNS(SVG_NS, "svg");
    const attrs = { class: "icon", width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
      "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" };
    Object.entries(attrs).forEach(([key, value]) => svg.setAttribute(key, String(value)));
    (ICONS[name] || []).forEach(([tag, shape]) => {
      const node = document.createElementNS(SVG_NS, tag);
      Object.entries(shape).forEach(([key, value]) => node.setAttribute(key, String(value)));
      svg.append(node);
    });
    return svg;
  }

  /* An icon of the site icon set: the SVG markup comes from the server's constant catalog
     (never from user data) and is parsed as SVG, not as HTML. */
  function siteIcon(svgText) {
    const doc = new DOMParser().parseFromString(String(svgText || ""), "image/svg+xml");
    const svg = doc.documentElement;
    if (!svg || svg.nodeName !== "svg" || doc.querySelector("parsererror, script, foreignObject")) return h("span");
    [...svg.querySelectorAll("*")].forEach((node) => {
      [...node.attributes].forEach((attr) => { if (/^on/i.test(attr.name)) node.removeAttribute(attr.name); });
    });
    return document.importNode(svg, true);
  }

  const HEX = /^#[0-9a-fA-F]{6}$/;
  const color = (value, fallback) => (HEX.test(value || "") ? value : fallback);

  /* A small abstract picture of a design system (its composition, not a screenshot). */
  function mock(design, colors) {
    const c = colors || {};
    const style = [
      `--m-bg:${color(c.background, "#f4f5f7")}`, `--m-sf:${color(c.surface, "#ffffff")}`,
      `--m-tx:${color(c.text, "#1d1d1f")}`, `--m-ac:${color(c.accent, "#0a84ff")}`,
      `--m-ac2:${color(c.accent_2, "#5e5ce6")}`,
    ].join(";");
    const key = /^[a-z_]+$/.test(design || "") ? design : "apple_glass";
    return h("div", { class: `ds-mock ds-mock--${key}`, style, "aria-hidden": "true" },
      h("span", { class: "ds-mock__bar" }, h("i"), h("i"), h("i")),
      h("span", { class: "ds-mock__hero" }, h("b"), h("b"), h("em")),
      h("span", { class: "ds-mock__cards" }, h("i"), h("i"), h("i")),
      h("span", { class: "ds-mock__deco" }));
  }

  function swatches(colors) {
    const c = colors || {};
    return h("span", { class: "ds-swatches", "aria-hidden": "true" },
      ["background", "surface", "text", "accent", "accent_2"].map((key) =>
        h("i", { style: `background:${color(c[key], "#888888")}` })));
  }

  function apiError(response, payload) {
    const error = payload && payload.error ? payload.error : null;
    const failure = new Error(error && error.message ? error.message : `Помилка запиту (${response.status})`);
    failure.status = response.status;
    failure.code = error ? error.code : null;
    failure.details = error ? error.details : null;
    return failure;
  }

  /* Multipart upload (PS.api always sends JSON). */
  async function upload(path, file) {
    const form = new FormData();
    form.append("file", file, file.name);
    const response = await fetch(path, { method: "POST", body: form, headers: { Accept: "application/json" } });
    let payload = null;
    try { payload = await response.json(); } catch (_) { /* not JSON */ }
    if (!response.ok) throw apiError(response, payload);
    return payload;
  }

  const send = (path, method, body) => PS.api(path, { method, body: JSON.stringify(body) });

  function formatBytes(size) {
    if (typeof PS.formatSize === "function") return PS.formatSize(size);
    return `${Math.round(size / 1024)} КБ`;
  }

  PS.demo = { icon, siteIcon, mock, swatches, upload, send, apiError, formatBytes, color };
})();
