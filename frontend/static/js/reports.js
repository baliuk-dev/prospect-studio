/* Excel & Reports (stage 8): filters in the URL, report sections from /api/reports,
   Excel downloads of the whole report, one section or the leads behind the numbers. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const CH = PS.charts;
  const FILTERS = ["region", "city", "category_id", "crm_status", "priority", "website_status", "contact"];
  const PERIODS = [
    ["today", "Сьогодні"], ["7d", "7 днів"], ["30d", "30 днів"], ["90d", "90 днів"],
    ["all", "Увесь час"], ["custom", "Свій період"],
  ];
  const DEFAULT_PERIOD = "all";
  const SERIES = [
    ["leads_created", "Нові ліди", "лідів"],
    ["interactions", "Взаємодії", "взаємодій"],
    ["status_changes", "Зміни статусу", "змін"],
  ];
  const BUCKETS = { day: "по днях", week: "по тижнях (з понеділка)", month: "по місяцях", year: "по роках" };

  const $ = (id) => document.getElementById(id);
  const els = {
    form: $("rp-filters"), chips: $("rp-period-chips"), custom: $("rp-custom"),
    dateFrom: $("rp-date-from"), dateTo: $("rp-date-to"), region: $("rp-region"), city: $("rp-city"),
    category: $("rp-category"), status: $("rp-status"), priority: $("rp-priority"), website: $("rp-website"),
    contact: $("rp-contact"), reset: $("rp-reset"), applied: $("rp-applied"), state: $("rp-state"),
    report: $("rp-report"), kpis: $("rp-kpis"), notes: $("rp-notes"), generated: $("rp-generated"),
    exportReport: $("rp-export-report"), exportLeads: $("rp-export-leads"),
    /* UX sandbox: compact header, collapsible groups, one export menu */
    heroPeriod: $("rp-hero-period"), kpisMore: $("rp-kpis-more"), kpisMoreLabel: $("rp-kpis-more-label"),
    more: $("rp-more"), moreBtn: $("rp-more-btn"), moreLabel: $("rp-more-label"),
    exportOpen: $("rp-export-open"), exportPanel: $("rp-export-panel"), xSections: $("rp-x-sections"),
    exportChosen: $("rp-export-chosen"), leadsHint: $("rp-x-leads-hint"),
    expandAll: $("rp-expand-all"), collapseAll: $("rp-collapse-all"),
  };
  const GROUPS_KEY = "ps.reports.groups";
  const GROUP_DEFAULTS = { sales: true, activity: true, market: false, reach: false, notes: false };
  const controls = {
    region: els.region, city: els.city, category_id: els.category, crm_status: els.status,
    priority: els.priority, website_status: els.website, contact: els.contact,
  };
  const section = (key) => document.querySelector(`.rp-section[data-section="${key}"]`);

  const state = {
    period: DEFAULT_PERIOD, date_from: "", date_to: "", filters: {}, options: null,
    report: null, series: "leads_created", seq: 0,
  };

  /* ----- URL <-> state ----- */
  function readUrl() {
    const params = new URLSearchParams(window.location.search);
    const period = params.get("period");
    state.period = PERIODS.some(([key]) => key === period) ? period : DEFAULT_PERIOD;
    state.date_from = params.get("date_from") || "";
    state.date_to = params.get("date_to") || "";
    FILTERS.forEach((name) => { state.filters[name] = params.get(name) || ""; });
  }

  function writeUrl() {
    const params = new URLSearchParams();
    if (state.period !== DEFAULT_PERIOD) params.set("period", state.period);
    if (state.period === "custom") {
      if (state.date_from) params.set("date_from", state.date_from);
      if (state.date_to) params.set("date_to", state.date_to);
    }
    FILTERS.forEach((name) => { if (state.filters[name]) params.set(name, state.filters[name]); });
    const search = params.toString();
    window.history.replaceState(null, "", search ? `?${search}` : window.location.pathname);
  }

  /* The query string of /api/reports (and of the exports: same filters, same period). */
  function query() {
    const params = new URLSearchParams();
    FILTERS.forEach((name) => { if (state.filters[name]) params.set(name, state.filters[name]); });
    params.set("period", state.period);
    if (state.period === "custom") {
      if (state.date_from) params.set("date_from", state.date_from);
      if (state.date_to) params.set("date_to", state.date_to);
    }
    params.set("tz_offset", C.tzOffset());
    return params.toString();
  }

  /* ----- filter controls ----- */
  const isoDate = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;

  function renderChips() {
    els.chips.replaceChildren(...PERIODS.map(([key, label]) => h("button", {
      type: "button", class: "rp-chip", "aria-pressed": String(state.period === key), "data-period": key,
      onclick: () => {
        if (state.period === key) return;
        state.period = key;
        if (key === "custom" && !state.date_from && !state.date_to) {
          const today = new Date();
          state.date_to = isoDate(today);
          state.date_from = isoDate(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 29));
        }
        changed();
      },
    }, label)));
    els.custom.hidden = state.period !== "custom";
    els.dateFrom.value = state.date_from;
    els.dateTo.value = state.date_to;
  }

  function fillSelects() {
    C.fillOptions(els.category, C.meta.categories, state.filters.category_id, "Усі категорії");
    C.fillOptions(els.status, [{ key: "IN_WORK", label: "У роботі (усі етапи)" }, ...C.meta.statuses],
      state.filters.crm_status, "Усі статуси");
    C.fillOptions(els.priority, [...C.meta.priorities].reverse(), state.filters.priority, "Усі пріоритети");
    fillRegions();
    fillCities();
  }

  function fillRegions() {
    const regions = state.options ? state.options.regions : [];
    const current = state.filters.region;
    const items = regions.map((r) => ({ key: r.name, label: `${r.name} (${PS.formatNumber(r.count)})` }));
    if (current && !items.some((item) => item.key === current)) items.unshift({ key: current, label: current });
    C.fillOptions(els.region, items, current, "Усі області");
  }

  function fillCities() {
    const cities = state.options ? state.options.cities : [];
    const region = state.filters.region;
    const byName = new Map();
    cities.filter((c) => !region || c.region === region).forEach((c) => {
      byName.set(c.name, (byName.get(c.name) || 0) + c.count);
    });
    const current = state.filters.city;
    const items = [...byName].map(([name, count]) => ({ key: name, label: `${name} (${PS.formatNumber(count)})` }));
    if (current && !byName.has(current)) items.unshift({ key: current, label: current });
    C.fillOptions(els.city, items, current, region ? "Усі міста області" : "Усі міста");
  }

  function syncControls() {
    renderChips();
    FILTERS.forEach((name) => { controls[name].value = state.filters[name]; });
    if (els.moreLabel) syncMoreLabel();
  }

  function changed() {
    writeUrl();
    syncControls();
    load();
  }

  /* ----- loading / errors / empty ----- */
  function showState(node) {
    els.state.replaceChildren(...(node ? [node] : []));
  }

  function loadingState() {
    return h("article", { class: "card rp-loading", "aria-busy": "true" },
      h("div", { class: "rp-skeleton" }, ...Array.from({ length: 6 }, () => h("span", {}))),
      h("p", { class: "muted small" }, "Рахуємо показники…"));
  }

  function errorState(error) {
    const retry = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => load() },
      h("span", {}, "Спробувати ще раз"));
    return h("article", { class: "card rp-error", role: "alert" },
      h("h2", { class: "card__title" }, error.code === "schema_outdated" ? "Потрібно оновити базу даних" : "Не вдалося побудувати звіт"),
      h("p", { class: "muted" }, error.message),
      h("div", { class: "form__actions" }, retry));
  }

  function emptyState() {
    const filtered = state.period !== DEFAULT_PERIOD || FILTERS.some((name) => state.filters[name]);
    return h("article", { class: "card empty rp-empty" },
      h("h2", {}, filtered ? "За цими фільтрами лідів немає" : "У базі ще немає лідів"),
      h("p", { class: "muted" }, filtered
        ? "Зміни період або зніми частину фільтрів."
        : "Знайди бізнеси в Lead Finder або додай їх вручну в розділі «Ліди» — звіти з'являться тут."),
      h("div", { class: "form__actions" },
        filtered ? h("button", { type: "button", class: "btn btn--ghost btn--text", onclick: resetFilters }, h("span", {}, "Скинути фільтри")) : null,
        h("a", { class: "btn btn--ghost btn--text", href: "/lead-finder" }, h("span", {}, "Відкрити Lead Finder"))));
  }

  /* ----- report sections ----- */
  const fmt = (value) => PS.formatNumber(value || 0);
  const pct = CH.percent;

  /* The overview: the main pipeline numbers first, the other seven behind «Ще N показників».
     All twelve values are the server's overview, unchanged; a share is value / total, only shown. */
  function renderKpis(report) {
    const o = report.overview;
    const share = (value) => (o.total ? `${pct(value / o.total)} від усіх` : null);
    const kpi = (label, value, { hint = null, tone = null, main = false } = {}) => h("div", {
      class: `rp-kpi${main ? " is-main" : ""}`, "data-tone": tone,
    },
    h("span", { class: "rp-kpi__label" }, label),
    h("strong", { class: "rp-kpi__value" }, fmt(value)),
    hint ? h("span", { class: "rp-kpi__hint" }, hint) : null);
    els.kpis.replaceChildren(
      kpi("Усього лідів", o.total, { main: true, tone: "accent", hint: "за фільтрами звіту" }),
      kpi("Нові", o.new, { hint: share(o.new) }),
      kpi("У роботі", o.in_work, { hint: share(o.in_work) || "До контакту, контакт, зацікавлені, переговори" }),
      kpi("Зацікавлені", o.interested, { hint: share(o.interested) }),
      kpi("Клієнти", o.clients, { tone: o.clients ? "success" : null, hint: share(o.clients) }));
    const secondary = [
      { label: "Відмови", value: o.rejected },
      { label: "Не контактувати", value: o.do_not_contact, tone: o.do_not_contact ? "danger" : null },
      { label: "З контактами", value: o.with_contacts },
      { label: "Без контактів", value: o.without_contacts },
      { label: "Сайт знайдено", value: o.website_found },
      { label: "Без сайту (вручну)", value: o.confirmed_no_website },
      { label: "Потребують перевірки", value: o.uncertain, hint: "Невизначений результат перевірки", tone: o.uncertain ? "warning" : null },
    ];
    els.kpisMore.replaceChildren(CH.tiles(secondary));
    const flagged = secondary.filter((item) => item.tone).map((item) => `${item.label.toLowerCase()}: ${fmt(item.value)}`);
    els.kpisMoreLabel.textContent = `Ще ${secondary.length} показників${flagged.length ? ` · ${flagged.join(" · ")}` : ""}`;
    els.heroPeriod.textContent = report.filters.map((f) => f.value).join(" · ");
  }

  /* ----- collapsible groups (UX sandbox) ----- */
  const groupEl = (key) => document.querySelector(`.rp-group[data-group="${key}"]`);

  function readGroups() {
    try { return { ...GROUP_DEFAULTS, ...(JSON.parse(localStorage.getItem(GROUPS_KEY) || "{}") || {}) }; } catch (_) { return { ...GROUP_DEFAULTS }; }
  }

  function setGroup(key, open, { save = true } = {}) {
    const group = groupEl(key);
    if (!group) return;
    const toggle = group.querySelector(".rp-group__toggle");
    const bodyEl = document.getElementById(toggle.getAttribute("aria-controls"));
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    bodyEl.hidden = !open;
    group.classList.toggle("is-open", open);
    if (save) {
      const saved = readGroups();
      saved[key] = open;
      try { localStorage.setItem(GROUPS_KEY, JSON.stringify(saved)); } catch (_) { /* storage is unavailable */ }
    }
  }

  function setupGroups() {
    const saved = readGroups();
    document.querySelectorAll(".rp-group").forEach((group) => {
      const key = group.dataset.group;
      setGroup(key, Boolean(saved[key]), { save: false });
      group.querySelector(".rp-group__toggle").addEventListener("click", () => {
        setGroup(key, group.querySelector(".rp-group__toggle").getAttribute("aria-expanded") !== "true");
      });
    });
    const all = (open) => document.querySelectorAll(".rp-group").forEach((group) => setGroup(group.dataset.group, open));
    els.expandAll.addEventListener("click", () => all(true));
    els.collapseAll.addEventListener("click", () => all(false));
  }

  /* One line under each group title: the main numbers of the group, visible even when folded. */
  function renderSummaries(report) {
    const sum = (key, parts) => {
      const node = groupEl(key)?.querySelector("[data-sum]");
      if (node) node.textContent = parts.filter(Boolean).join(" · ");
    };
    const f = report.funnel;
    const created = report.timeline.points.reduce((total, point) => total + (point.leads_created || 0), 0);
    sum("sales", [`у роботі ${fmt(f.in_work)}`, `клієнти ${fmt(f.clients)}`, `відмови ${fmt(f.rejected)}`,
      report.timeline.points.length ? `нових за період ${fmt(created)}` : null]);
    const a = report.activity;
    sum("activity", [`взаємодій ${fmt(a.interactions_total)}`, `змін статусу ${fmt(a.status_changes)}`,
      `нагадувань виконано ${fmt(a.reminders_done)}`, a.reminders_overdue ? `прострочені ${fmt(a.reminders_overdue)}` : null]);
    const g = report.geography;
    const top = g.cities[0];
    const withLeads = report.categories.items.filter((item) => item.count > 0).length;
    sum("market", [top ? `найбільше: ${top.name || "місто не вказано"} (${fmt(top.count)})` : null,
      `міст ${fmt(g.cities_total)}`, `категорій з лідами ${fmt(withLeads)}`]);
    const w = report.websites;
    const c = report.contacts;
    sum("reach", [`сайт є ${fmt(w.website_found)}`, `ручних рішень ${fmt(w.manual_decisions)}`,
      `з телефоном ${fmt(c.with_phone)}`, `без контактів ${fmt(c.without)}`]);
    sum("notes", [`${fmt(report.notes.length)} пояснень`, `сформовано ${C.fmtDateTime(report.generated_at)}`]);
  }

  function body(key) {
    return section(key).querySelector("[data-body]");
  }

  function renderFunnel(report) {
    const f = report.funnel;
    body("funnel").replaceChildren(
      CH.bars(f.statuses.map((s) => ({ label: s.label, count: s.count, share: s.share, status: s.key })),
        { unit: "лідів", label: "Ліди за CRM-статусом" }),
      h("p", { class: "rp-summary small" },
        `У роботі: ${fmt(f.in_work)} (${pct(f.total ? f.in_work / f.total : null)}) · `,
        `Клієнти: ${fmt(f.clients)} (${pct(f.total ? f.clients / f.total : null)}) · `,
        `Відмови: ${fmt(f.rejected)}`),
      h("h3", { class: "rp-sub" }, "Пріоритет"),
      CH.bars(f.priorities.map((p) => ({ label: p.label, count: p.count, share: p.share, tone: p.key.toLowerCase() })),
        { unit: "лідів", label: "Ліди за пріоритетом" }));
  }

  function renderSeriesButtons() {
    const host = section("timeline").querySelector("[data-series]");
    host.replaceChildren(...SERIES.map(([key, label]) => h("button", {
      type: "button", class: "rp-chip rp-chip--sm", "aria-pressed": String(state.series === key),
      onclick: () => { state.series = key; renderSeriesButtons(); renderTimeline(state.report); },
    }, label)));
  }

  function renderTimeline(report) {
    const t = report.timeline;
    const [, label, unit] = SERIES.find(([key]) => key === state.series);
    section("timeline").querySelector("[data-sub]").textContent = t.bucket
      ? `${label} ${BUCKETS[t.bucket] || ""} · ${report.period.label}`
      : "Нові ліди, взаємодії й зміни статусів";
    const total = t.points.reduce((sum, p) => sum + (p[state.series] || 0), 0);
    PS.fill(body("timeline"),
      CH.columns(t.points, { key: state.series, unit, label }),
      t.points.length ? h("p", { class: "rp-summary small" }, `Усього за період: ${fmt(total)} ${unit}`) : null);
  }

  function renderGeography(report) {
    const g = report.geography;
    const cities = g.cities.map((c) => ({
      label: c.name || "Місто не вказано",
      count: c.count, share: c.share,
      hint: [c.region, c.top_categories.length ? c.top_categories.map((t) => `${t.name} ${fmt(t.count)}`).join(", ") : null]
        .filter(Boolean).join(" · ") || null,
    }));
    const regions = g.regions.map((r) => ({
      label: r.name || "Область не вказана", count: r.count, share: r.share,
      hint: r.cities ? `міст: ${fmt(r.cities)}` : null,
    }));
    const foot = [];
    if (g.other_cities_leads) foot.push(`Ще ${fmt(g.other_cities_leads)} лідів в інших містах (усього міст: ${fmt(g.cities_total)}).`);
    else if (g.cities_total) foot.push(`Усього міст: ${fmt(g.cities_total)}.`);
    if (g.unknown_city) foot.push(`Без міста: ${fmt(g.unknown_city)}.`);
    section("geography").querySelector("[data-sub]").textContent = g.cities.length
      ? `Топ-${g.cities.length} міст за кількістю лідів` : "Де найбільше лідів";
    body("geography").replaceChildren(
      h("div", { class: "rp-two" },
        h("div", {}, h("h3", { class: "rp-sub" }, "Міста"),
          CH.bars(cities, { unit: "лідів", empty: "Міст немає.", label: "Ліди за містом" }),
          foot.length ? h("p", { class: "rp-summary small" }, foot.join(" ")) : null),
        h("div", {}, h("h3", { class: "rp-sub" }, "Області"),
          CH.bars(regions, { unit: "лідів", empty: "Областей немає.", label: "Ліди за областю" }))));
  }

  function renderCategories(report) {
    const c = report.categories;
    const items = c.items.map((item) => {
      const clients = item.statuses.CLIENT || 0;
      const work = C.meta.in_work.reduce((sum, key) => sum + (item.statuses[key] || 0), 0);
      const hint = [work ? `у роботі ${fmt(work)}` : null, clients ? `клієнтів ${fmt(clients)}` : null].filter(Boolean).join(" · ");
      return { label: item.name, count: item.count, share: item.share, hint: hint || null };
    });
    PS.fill(body("categories"),
      CH.bars(items, { unit: "лідів", empty: "Лідів немає.", label: "Ліди за категорією" }),
      c.empty_categories ? h("p", { class: "rp-summary small" }, `Категорій без лідів: ${fmt(c.empty_categories)}.`) : null);
  }

  function renderWebsites(report) {
    const w = report.websites;
    const tones = { found_manual: "success", found_auto: "success", uncertain: "warning", broken: "danger" };
    body("websites").replaceChildren(
      CH.tiles([
        { label: "Перевірено", value: w.checked },
        { label: "Не перевірено", value: w.unchecked },
        { label: "Сайт є", value: w.website_found, tone: "success" },
        { label: "Ручних рішень", value: w.manual_decisions },
      ]),
      CH.bars(w.items.map((item) => ({ label: item.label, count: item.count, share: item.share,
        tag: item.manual ? "вручну" : null, tone: tones[item.key] || null })), { unit: "лідів", label: "Ліди за статусом сайту" }));
  }

  function renderContacts(report) {
    const c = report.contacts;
    body("contacts").replaceChildren(
      CH.tiles([
        { label: "З телефоном", value: c.with_phone },
        { label: "З email", value: c.with_email },
        { label: "З соцмережами", value: c.with_social },
        { label: "2+ контакти", value: c.with_multiple },
        { label: "Без контактів", value: c.without, tone: c.without ? "warning" : null },
      ]),
      h("h3", { class: "rp-sub" }, `Контакти за типом · усього ${fmt(c.contacts_total)}`),
      CH.bars(c.by_type.filter((item) => item.count > 0), { unit: "контактів", empty: "Контактів немає.", label: "Контакти за типом" }));
  }

  function renderActivity(report) {
    const a = report.activity;
    section("activity").querySelector("[data-sub]").textContent = `Події за період: ${report.period.label}`;
    body("activity").replaceChildren(
      CH.tiles([
        { label: "Взаємодій", value: a.interactions_total, tone: "accent" },
        { label: "Дзвінки", value: a.calls },
        { label: "Повідомлення", value: a.messages },
        { label: "Зустрічі", value: a.meetings },
        { label: "Нотатки", value: a.notes },
        { label: "Змін статусу", value: a.status_changes },
        { label: "Нагадувань створено", value: a.reminders_created },
        { label: "Нагадувань виконано", value: a.reminders_done, tone: a.reminders_done ? "success" : null },
        { label: "Закрито «Не контактувати»", value: a.reminders_closed_dnc },
        { label: "Активні зараз", value: a.reminders_active, hint: "Не залежить від періоду" },
        { label: "Прострочені зараз", value: a.reminders_overdue, hint: "Не залежить від періоду", tone: a.reminders_overdue ? "danger" : null },
      ]),
      h("div", { class: "rp-two" },
        h("div", {}, h("h3", { class: "rp-sub" }, "Взаємодії за типом"),
          CH.bars(a.by_kind.filter((item) => item.count > 0), { unit: "взаємодій", empty: "Взаємодій за період немає.", label: "Взаємодії за типом" })),
        h("div", {}, h("h3", { class: "rp-sub" }, "Нові CRM-статуси"),
          CH.bars(a.status_changes_to.filter((item) => item.count > 0).map((item) => ({ ...item, status: item.key })),
            { unit: "змін", empty: "Змін статусу за період немає.", label: "Зміни статусу" }))));
  }

  function renderNotes(report) {
    els.notes.replaceChildren(...report.notes.map((text) => h("li", {}, text)));
    els.generated.textContent = `Сформовано: ${C.fmtDateTime(report.generated_at)} · межі днів за часовим поясом ${report.period.zone}`;
  }

  function renderApplied(report) {
    els.applied.replaceChildren(h("span", { class: "muted" }, "Застосовано: "),
      ...report.filters.map((f, index) => h("span", { class: "rp-applied__item" },
        index ? " · " : "", h("span", { class: "muted" }, `${f.label}: `), f.value)));
  }

  function render(report) {
    state.report = report;
    renderApplied(report);
    const o = report.overview;
    const a = report.activity;
    const nothing = o.total === 0 && a.interactions_total === 0 && a.status_changes === 0 && a.reminders_created === 0;
    if (nothing) {
      els.report.hidden = true;
      showState(emptyState());
      return;
    }
    showState(o.total === 0
      ? h("p", { class: "note note--warning" }, "Лідів, доданих у цей період, немає; нижче — активність CRM за період для лідів з іншими фільтрами.")
      : null);
    renderKpis(report);
    renderFunnel(report);
    renderSeriesButtons();
    renderTimeline(report);
    renderGeography(report);
    renderCategories(report);
    renderWebsites(report);
    renderContacts(report);
    renderActivity(report);
    renderNotes(report);
    renderSummaries(report);
    els.leadsHint.textContent = `${fmt(o.total)} лідів за цими фільтрами · обсяг, набір даних, аркуші й колонки — у наступному вікні`;
    els.report.hidden = false;
    els.report.classList.remove("is-loading");
  }

  async function load() {
    const seq = ++state.seq;
    if (state.period === "custom") {
      if (!state.date_from && !state.date_to) {
        showState(h("p", { class: "note note--warning", role: "alert" }, "Для власного періоду вкажи дату «від» або «до»."));
        return;
      }
      if (state.date_from && state.date_to && state.date_from > state.date_to) {
        showState(h("p", { class: "note note--warning", role: "alert" }, "Дата «від» пізніша за дату «до»."));
        return;
      }
    }
    if (state.report) els.report.classList.add("is-loading");
    else showState(loadingState());
    setExportsDisabled(true);
    try {
      const report = await PS.api(`/api/reports?${query()}`);
      if (seq !== state.seq) return;
      render(report);
      setExportsDisabled(false);
    } catch (error) {
      if (seq !== state.seq) return;
      state.report = null;
      els.report.hidden = true;
      els.report.classList.remove("is-loading");
      els.applied.replaceChildren();
      showState(errorState(error));
    }
  }

  function setExportsDisabled(disabled) {
    state.exportsDisabled = disabled;
    els.exportReport.disabled = disabled;
    els.exportLeads.disabled = disabled;
    document.querySelectorAll("[data-export-section]").forEach((button) => { button.disabled = disabled; });
    syncChosen();
  }

  /* ----- exports ----- */
  /* key: null (the whole report), one section key, or a list of section keys (the same
     /api/reports/export with ?sections=… repeated — the API already accepts several). */
  async function exportReport(button, key) {
    const label = button.querySelector("span");
    const text = label ? label.textContent : "";
    button.disabled = true;
    button.classList.add("is-loading");
    if (label) label.textContent = "Формується…";
    try {
      const keys = key === null || key === undefined ? [] : [].concat(key);
      const sections = keys.map((item) => `&sections=${encodeURIComponent(item)}`).join("");
      const file = await PS.download(`/api/reports/export?${query()}${sections}`);
      PS.toast(`Файл ${file.name} завантажено`, "success");
    } catch (error) {
      PS.toast(error.code === "export_busy" ? "Зараз уже формуються інші файли. Спробуй ще раз за хвилину." : error.message, "error");
    } finally {
      button.disabled = Boolean(state.exportsDisabled);
      button.classList.remove("is-loading");
      if (label) label.textContent = text;
      syncChosen();
    }
  }

  /* ----- the export menu (UX sandbox): the whole report, chosen sections, the leads ----- */
  const chosenSections = () => [...els.xSections.querySelectorAll("input[type=checkbox]:checked")].map((input) => input.value);

  function syncChosen() {
    if (!els.exportChosen || els.exportChosen.classList.contains("is-loading")) return;
    const n = chosenSections().length;
    els.exportChosen.disabled = Boolean(state.exportsDisabled) || n === 0;
    els.exportChosen.querySelector("span").textContent = n ? `Завантажити вибрані (${n})` : "Вибери хоча б один розділ";
  }

  async function loadExportSections() {
    try {
      const options = await PS.api("/api/reports/export/options");
      els.xSections.replaceChildren(...options.sections.map((item) => h("label", { class: "check small rp-x-check", title: item.hint || null },
        h("input", { type: "checkbox", value: item.key, checked: item.default !== false || null, onchange: syncChosen }),
        h("span", {}, item.label))));
    } catch (error) {
      els.xSections.replaceChildren(h("p", { class: "muted small" }, `Список розділів недоступний: ${error.message}`));
    }
    syncChosen();
  }

  function setExportPanel(open, { focus = true } = {}) {
    els.exportPanel.hidden = !open;
    els.exportOpen.setAttribute("aria-expanded", open ? "true" : "false");
    if (open && focus) els.exportReport.focus();
  }

  /* ----- the filter panel (UX sandbox): period always visible, the seven selects on demand ----- */
  function activeFilters() {
    return FILTERS.filter((name) => state.filters[name]).length;
  }

  function setMore(open) {
    els.more.hidden = !open;
    els.moreBtn.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function syncMoreLabel() {
    const n = activeFilters();
    els.moreLabel.textContent = n ? `Фільтри · ${n}` : "Фільтри";
    els.moreBtn.classList.toggle("is-active", n > 0);
  }

  function exportLeads() {
    const report = state.report;
    const description = report
      ? report.filters.map((f) => `${f.label === "Період" ? "Додано в базу" : f.label}: ${f.value}`).join(" · ")
      : "";
    PS.exportLeads.open({
      mode: "filtered",
      filtered: { query: `${query()}&sort=name&direction=asc`, count: report ? report.overview.total : null, description },
    });
  }

  function resetFilters() {
    state.period = DEFAULT_PERIOD;
    state.date_from = "";
    state.date_to = "";
    FILTERS.forEach((name) => { state.filters[name] = ""; });
    fillRegions();
    fillCities();
    changed();
  }

  /* ----- events ----- */
  FILTERS.forEach((name) => {
    controls[name].addEventListener("change", () => {
      state.filters[name] = controls[name].value;
      if (name === "region") {
        /* a city of another region would give an empty report: drop it */
        const keep = !state.options || state.options.cities.some((c) => c.name === state.filters.city
          && (!state.filters.region || c.region === state.filters.region));
        if (state.filters.city && !keep) state.filters.city = "";
        fillCities();
      }
      changed();
    });
  });
  const onDate = () => {
    state.date_from = els.dateFrom.value;
    state.date_to = els.dateTo.value;
    changed();
  };
  els.dateFrom.addEventListener("change", onDate);
  els.dateTo.addEventListener("change", onDate);
  els.form.addEventListener("submit", (event) => event.preventDefault());
  els.reset.addEventListener("click", resetFilters);
  els.exportReport.addEventListener("click", () => exportReport(els.exportReport, null));
  els.exportLeads.addEventListener("click", () => { setExportPanel(false, { focus: false }); exportLeads(); });
  els.exportChosen.addEventListener("click", () => exportReport(els.exportChosen, chosenSections()));
  els.exportOpen.addEventListener("click", () => setExportPanel(els.exportPanel.hidden));
  document.addEventListener("click", (event) => {
    /* only a person's click outside closes the menu: PS.download starts a file with a synthetic
       click on a temporary link, and that must not close the menu while the file is being made */
    if (!event.isTrusted) return;
    if (!els.exportPanel.hidden && !event.target.closest(".rp-x-wrap")) setExportPanel(false, { focus: false });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !els.exportPanel.hidden && !document.querySelector("dialog[open]")) {
      event.preventDefault();
      setExportPanel(false, { focus: false });
      els.exportOpen.focus();
    }
  });
  els.moreBtn.addEventListener("click", () => setMore(els.more.hidden));
  document.querySelectorAll("[data-export-section]").forEach((button) =>
    button.addEventListener("click", () => exportReport(button, button.dataset.exportSection)));

  /* ----- start ----- */
  async function start() {
    readUrl();
    fillSelects();
    syncControls();
    setMore(activeFilters() > 0);  // a link with filters opens the panel, so nothing is hidden
    setupGroups();
    loadExportSections();
    load();
    try {
      state.options = await PS.api("/api/reports/options");
      fillRegions();
      fillCities();
      syncControls();
    } catch (_) {
      /* the report itself shows the error (e.g. schema_outdated) */
    }
  }

  start();
})();
