/* Lightweight charts for the reports (stage 8): horizontal bars and a column chart.
   Plain DOM built with PS.h (textContent only), no chart library and no canvas: every
   number is real text, so the charts stay readable, selectable and accessible. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const fmt = (value) => PS.formatNumber(value || 0);

  /* share 0..1 -> "12,5 %"; null (total is 0) -> "—". */
  function percent(share) {
    if (share === null || share === undefined) return "—";
    const value = Math.round(share * 1000) / 10;
    return `${value.toLocaleString("uk-UA")} %`;
  }

  function empty(text) {
    return h("p", { class: "ch-empty" }, text || "Немає даних за вибраними фільтрами.");
  }

  /* Horizontal bars. items: [{label, count, share?, hint?, status?, tag?}].
     options: unit ("лідів"), empty (text), showShare (default true), max (scale),
     keepZero (default true: rows with 0 stay, dimmed), emptyWhenZero (all zero -> empty). */
  function bars(items, options = {}) {
    const list = (items || []).filter((item) => item && (options.keepZero !== false || item.count > 0));
    if (!list.length) return empty(options.empty);
    const max = options.max || Math.max(1, ...list.map((item) => item.count || 0));
    const total = list.reduce((sum, item) => sum + (item.count || 0), 0);
    if (!total && options.emptyWhenZero) return empty(options.empty);
    const unit = options.unit ? ` ${options.unit}` : "";
    return h("ul", { class: "ch-bars", role: "list", "aria-label": options.label || null },
      list.map((item) => {
        const width = Math.max(0, Math.min(100, ((item.count || 0) * 100) / max));
        const title = [item.label, `${fmt(item.count)}${unit}`,
          options.showShare === false ? null : percent(item.share), item.hint].filter(Boolean).join(" · ");
        return h("li", { class: `ch-bar${item.count ? "" : " is-zero"}`, title, "data-status": item.status || null,
          "data-tone": item.tone || null },
          h("span", { class: "ch-bar__label" }, item.label,
            item.tag ? h("span", { class: "ch-bar__tag" }, item.tag) : null,
            item.hint ? h("span", { class: "ch-bar__hint" }, item.hint) : null),
          h("span", { class: "ch-bar__track", "aria-hidden": "true" },
            h("span", { class: "ch-bar__fill", style: `width: ${width.toFixed(2)}%` })),
          h("span", { class: "ch-bar__num" }, fmt(item.count),
            options.showShare === false ? null : h("small", {}, percent(item.share))));
      }));
  }

  /* Column chart of a time series. points: [{label, start, <key>: number}].
     options: key (value field), unit, label (accessible name), tone. */
  function columns(points, options = {}) {
    const key = options.key || "value";
    const list = points || [];
    const values = list.map((point) => point[key] || 0);
    const total = values.reduce((sum, value) => sum + value, 0);
    if (!list.length || !total) return empty(options.empty || "За вибраний період подій немає.");
    const max = Math.max(1, ...values);
    /* at most ~8 axis labels (4 on a phone: every other one is "minor"); a week's
       label "03.08–09.08" is shown on the axis by its first day */
    const step = Math.max(1, Math.ceil(list.length / 8));
    const unit = options.unit ? ` ${options.unit}` : "";
    const peak = list[values.indexOf(max)];
    const chart = h("div", {
      class: "ch-cols", role: "img", "data-tone": options.tone || null,
      "aria-label": `${options.label || "Динаміка"}: усього ${fmt(total)}${unit}, максимум ${fmt(max)} (${peak.label})`,
      style: `--cols: ${list.length}`,
    },
    list.map((point, index) => {
      const value = point[key] || 0;
      const height = (value * 100) / max;
      return h("div", { class: `ch-col${value ? "" : " is-zero"}`, title: `${point.label}: ${fmt(value)}${unit}` },
        h("span", { class: "ch-col__value" }, value ? fmt(value) : ""),
        h("span", { class: "ch-col__bar", style: `height: ${height.toFixed(2)}%` }),
        index % step === 0
          ? h("span", { class: `ch-col__label${index % (step * 2) ? " is-minor" : ""}` }, String(point.label).split("–")[0])
          : null);
    }));
    return h("div", { class: "ch-cols-wrap" },
      h("div", { class: "ch-cols-scale", "aria-hidden": "true" }, h("span", {}, fmt(max)), h("span", {}, "0")),
      chart);
  }

  /* Small number tiles. items: [{label, value, hint?, tone?}]. */
  function tiles(items) {
    return h("div", { class: "rp-tiles" }, items.map((item) =>
      h("div", { class: "rp-tile", "data-tone": item.tone || null, title: item.title || null },
        h("span", { class: "rp-tile__label" }, item.label),
        h("strong", { class: "rp-tile__value" }, item.value === null || item.value === undefined ? "—" : fmt(item.value)),
        item.hint ? h("span", { class: "rp-tile__hint" }, item.hint) : null)));
  }

  PS.charts = { bars, columns, tiles, percent, empty };
})();
