/* Market coverage (stage 11.2): place x category matrix. DOM is built with PS.h only. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const root = document.getElementById("cv-root");
  if (!root || root.hidden) return;

  const els = {
    region: document.getElementById("cv-region"),
    metric: document.getElementById("cv-metric"),
    category: document.getElementById("cv-category"),
    only: document.getElementById("cv-only"),
    refresh: document.getElementById("cv-refresh"),
    totals: document.getElementById("cv-totals"),
    head: document.getElementById("cv-head"),
    body: document.getElementById("cv-body"),
    note: document.getElementById("cv-note"),
  };
  const LABELS = { found: "Знайдено", verified: "Перевірено", no_site: "Без сайту", in_work: "У роботі", clients: "Клієнти" };
  const STALE_MS = 30 * 24 * 3600 * 1000;
  let data = null;

  const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString("uk-UA") : "ще не шукали");

  function tooltip(cell) {
    return [
      ...Object.entries(LABELS).map(([key, label]) => `${label}: ${cell[key]}`),
      `Останній пошук: ${fmtDate(cell.last_searched_at)}${cell.searches ? ` (пошуків: ${cell.searches})` : ""}`,
    ].join("\n");
  }

  function level(value, max) {
    if (!value) return 0;
    if (max <= 0) return 1;
    return Math.min(4, 1 + Math.floor((value / max) * 3.999));
  }

  async function search(place, categories) {
    if (!categories.length) return;
    if (!window.confirm(`Запустити пошук: ${place.name} × ${categories.length} категорій?`)) return;
    try {
      await PS.api("/api/discovery/jobs", {
        method: "POST",
        body: JSON.stringify({ all_ukraine: false, place_ids: [place.id], category_ids: categories.map((c) => c.id) }),
      });
      PS.toast("Завдання пошуку додано в чергу (Lead Finder)", "success");
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  function render() {
    if (!data) return;
    const metric = els.metric.value;
    const cats = data.categories;
    const t = data.totals;
    els.totals.replaceChildren(...Object.entries(LABELS).map(([key, label]) =>
      h("span", { class: "cv-total" }, `${label}: `, h("strong", {}, PS.formatNumber(t[key] || 0)))));
    if (!data.rows.length) {
      els.head.replaceChildren();
      els.body.replaceChildren(h("tr", {}, h("td", { class: "muted" }, "Даних ще немає. Запусти пошук у Lead Finder або створи кампанію.")));
      els.note.textContent = "";
      return;
    }
    const max = Math.max(0, ...data.rows.flatMap((row) => Object.values(row.cells).map((cell) => cell[metric] || 0)));
    els.head.replaceChildren(h("tr", {},
      h("th", { scope: "col" }, "Населений пункт"),
      ...cats.map((cat) => h("th", { scope: "col", class: "cv-col" }, cat.name)),
      h("th", { scope: "col", class: "cv-col" }, "Разом"),
      h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Дії"))));
    const now = Date.now();
    els.body.replaceChildren(...data.rows.map((row) => {
      const cells = cats.map((cat) => {
        const cell = row.cells[String(cat.id)];
        if (!cell) return h("td", { class: "cv-cell is-empty", title: "Ще не шукали й немає лідів" }, "—");
        const stale = cell.last_searched_at && now - new Date(cell.last_searched_at).getTime() > STALE_MS;
        const params = new URLSearchParams({ city: row.place.name, category_id: String(cat.id) });
        return h("td", {
          class: `cv-cell${stale ? " is-stale" : ""}${cell.last_searched_at ? "" : " is-unsearched"}`,
          "data-level": level(cell[metric] || 0, max), title: tooltip(cell),
        }, h("a", { href: `/leads?${params}` }, PS.formatNumber(cell[metric] || 0)));
      });
      const shown = cats.filter((cat) => row.cells[String(cat.id)]);
      return h("tr", {},
        h("th", { scope: "row" }, row.place.name, row.place.region ? h("span", { class: "muted small cv-region" }, row.place.region) : null),
        ...cells,
        h("td", { class: "cv-cell cv-total-cell", title: tooltip(row.total) }, PS.formatNumber(row.total[metric] || 0)),
        h("td", {}, h("button", { type: "button", class: "btn btn--ghost btn--sm", title: "Пошук для цього місця й показаних категорій", onclick: () => search(row.place, shown) }, "Пошук")));
    }));
    els.note.textContent = data.truncated ? `Показано перші ${data.limit} населених пунктів (за кількістю лідів). Звузь фільтр областю.` : "";
  }

  async function load() {
    const params = new URLSearchParams();
    if (els.region.value) params.set("region_id", els.region.value);
    if (els.category.value) params.append("category_id", els.category.value);
    if (els.only.checked) params.set("only_searched", "true");
    try {
      data = await PS.api(`/api/coverage?${params}`);
      render();
    } catch (error) {
      els.body.replaceChildren(h("tr", {}, h("td", { class: "muted" }, error.message)));
    }
  }

  async function init() {
    try {
      const regions = (await PS.api("/api/geo/children")).filter((item) => item.level === 1);
      regions.forEach((r) => els.region.append(h("option", { value: String(r.id) }, r.name)));
    } catch (_) { /* geography not imported yet: the matrix still works */ }
    try {
      const cats = await PS.api("/api/categories");
      cats.forEach((c) => els.category.append(h("option", { value: String(c.id) }, c.name_uk)));
    } catch (_) { /* ignore */ }
    load();
  }

  els.metric.addEventListener("change", render);
  [els.region, els.category, els.only].forEach((el) => el.addEventListener("change", load));
  els.refresh.addEventListener("click", load);
  init();
})();
