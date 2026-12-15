/* Leads Database: filters in the URL, server pagination, inline CRM changes, bulk and quick actions,
   Excel export (stage 8), lead score, tags and saved views (stage 11.1).
   Stage 12.2: the compact list — four main filters + the «Фільтри (N)» panel, chips of the active
   filters, «Компактно» (kept in localStorage), the selection bar only while something is selected,
   «Почати чергу» (lead-queue.js) in the order of the current filters. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const PAGE = 50;
  const MAX_BULK = 5000;
  const S11 = C.stage11;  /* migration 0008 applied: scores, tags, saved views */
  /* Stage 12.4: job_id — «Відкрити знайдені в Leads» of Lead Finder / Campaigns (one search). */
  const FILTERS = ["q", "crm_status", "priority", "website_status", "category_id", "city", "action", "interaction", "contact",
    "job_id", ...(S11 ? ["score_tier", "score_min", "tag"] : [])];
  /* Several values in the URL (?tag=1&tag=2); kept as "1,2" in the state and in the selects. */
  const MULTI = new Set(["crm_status", "priority", "score_tier", "tag"]);
  const DEFAULT_SORT = "updated:desc";
  const COLS = S11 ? 9 : 8;
  /* The filters of the «Фільтри (N)» panel (the main row: search, CRM status, city, sort). */
  const PANEL = ["priority", "website_status", "category_id", "action", "interaction", "contact",
    ...(S11 ? ["score_tier", "score_min", "tag"] : [])];
  const COMPACT_KEY = "ps.leads.compact";
  const TIER_OPTIONS = [
    { key: "HOT,WARM", label: "Гарячі й теплі" }, { key: "HOT", label: "Гарячі" }, { key: "WARM", label: "Теплі" },
    { key: "COLD", label: "Холодні" }, { key: "EXCLUDED", label: "Виключені (клієнти, «Не контактувати»)" },
    { key: "NONE", label: "Ще не оцінені" },
  ];
  const NEW_TAG = "__new";

  const $ = (id) => document.getElementById(id);
  const els = {
    funnel: $("ld-funnel"), filters: $("ld-filters"), q: $("ld-q"), status: $("ld-f-status"),
    priority: $("ld-f-priority"), website: $("ld-f-website"), category: $("ld-f-category"), city: $("ld-f-city"),
    action: $("ld-f-action"), interaction: $("ld-f-interaction"), contact: $("ld-f-contact"), sort: $("ld-f-sort"),
    reset: $("ld-reset"), bulk: $("ld-bulk"), selected: $("ld-selected"), selectAll: $("ld-select-all"),
    clear: $("ld-clear"), bulkStatus: $("ld-bulk-status"), bulkStatusGo: $("ld-bulk-status-go"),
    bulkPriority: $("ld-bulk-priority"), bulkPriorityGo: $("ld-bulk-priority-go"),
    bulkReminder: $("ld-bulk-reminder"), bulkVerify: $("ld-bulk-verify"), pageAll: $("ld-page-all"),
    bulkExport: $("ld-bulk-export"), exportOpen: $("ld-export-open"),
    tier: $("ld-f-tier"), scoreMin: $("ld-f-score-min"), tag: $("ld-f-tag"), upgrade: $("ld-upgrade"),
    views: $("ld-views"), viewSave: $("ld-view-save"), viewDialog: $("ld-view-dialog"), viewForm: $("ld-view-form"),
    viewLead: $("ld-view-lead"), viewsDialog: $("ld-views-dialog"), viewsList: $("ld-views-list"),
    bulkTag: $("ld-bulk-tag"), bulkTagAdd: $("ld-bulk-tag-add"), bulkTagRemove: $("ld-bulk-tag-remove"),
    tagDialog: $("ld-tag-dialog"), tagForm: $("ld-tag-form"), tagColors: $("ld-tag-colors"),
    rows: $("ld-rows"), count: $("ld-count"), prev: $("ld-prev"), next: $("ld-next"),
    range: $("ld-range"), more: $("ld-more"), moreBtn: $("ld-more-btn"), moreLabel: $("ld-more-label"),
    jobContext: $("ld-job-context"),
    chips: $("ld-chips"), compact: $("ld-compact"), queueStart: $("ld-queue-start"), card: $("ld-card"),
    addOpen: $("ld-add-open"), addDialog: $("ld-add-dialog"), addForm: $("ld-add-form"), addDups: $("ld-add-dups"),
    addSave: $("ld-add-save"), cityList: $("ld-city-list"),
    noteDialog: $("ld-note-dialog"), noteForm: $("ld-note-form"), noteLead: $("ld-note-lead"),
    noteClose: $("ld-note-close"), noteCloseText: $("ld-note-close-text"),
    reminderDialog: $("ld-reminder-dialog"), reminderForm: $("ld-reminder-form"), reminderLead: $("ld-reminder-lead"),
    reminderDue: $("ld-reminder-due"), reminderPresets: $("ld-reminder-presets"),
  };

  const state = { filters: {}, sort: DEFAULT_SORT, offset: 0, total: 0, items: [], selected: new Set(), counts: {},
    tags: [], views: [] };

  /* ----- filters <-> URL ----- */
  function readParams(params) {
    FILTERS.forEach((name) => {
      state.filters[name] = MULTI.has(name) ? params.getAll(name).filter(Boolean).join(",") : (params.get(name) || "");
    });
    if (!/^\d{1,10}$/.test(state.filters.job_id || "")) state.filters.job_id = "";
    state.sort = params.get("sort") || DEFAULT_SORT;
    if (!S11 && state.sort.startsWith("score:")) state.sort = DEFAULT_SORT;
    const offset = Number(params.get("offset"));
    state.offset = Number.isInteger(offset) && offset > 0 ? offset : 0;
  }

  function readUrl() {
    readParams(new URLSearchParams(window.location.search));
  }

  function appendFilters(params) {
    FILTERS.forEach((name) => {
      const value = state.filters[name];
      if (!value) return;
      if (MULTI.has(name)) value.split(",").filter(Boolean).forEach((item) => params.append(name, item));
      else params.set(name, value);
    });
    return params;
  }

  /* Filters + sort of the list as stored by a saved view (no page offset). */
  function viewQuery() {
    const params = appendFilters(new URLSearchParams());
    if (state.sort !== DEFAULT_SORT) params.set("sort", state.sort);
    return params.toString();
  }

  function writeUrl() {
    const params = new URLSearchParams(viewQuery());
    if (state.offset) params.set("offset", state.offset);
    const search = params.toString();
    window.history.replaceState(null, "", search ? `?${search}` : window.location.pathname);
    try { sessionStorage.setItem("ps.leads.url", window.location.search); } catch (_) { /* unavailable */ }
  }

  function query(extra = {}) {
    const params = appendFilters(new URLSearchParams());
    const [sort, direction] = state.sort.split(":");
    params.set("sort", sort);
    params.set("direction", direction || "asc");
    params.set("tz_offset", C.tzOffset());
    Object.entries(extra).forEach(([key, value]) => params.set(key, value));
    return params.toString();
  }

  /* A select shows the state's value; a combination from the URL (?priority=HIGH&priority=URGENT)
     gets its own option so the control never lies about the active filter. */
  function selectValue(select, value) {
    select.querySelectorAll("option[data-extra]").forEach((option) => { if (option.value !== value) option.remove(); });
    if (value && ![...select.options].some((option) => option.value === value)) {
      select.append(h("option", { value, "data-extra": "" }, "Кілька значень"));
    }
    select.value = value;
  }

  function syncControls() {
    els.q.value = state.filters.q;
    selectValue(els.status, state.filters.crm_status);
    selectValue(els.priority, state.filters.priority);
    els.website.value = state.filters.website_status;
    els.category.value = state.filters.category_id;
    els.city.value = state.filters.city;
    els.action.value = state.filters.action;
    els.interaction.value = state.filters.interaction;
    els.contact.value = state.filters.contact;
    if (S11) {
      selectValue(els.tier, state.filters.score_tier);
      selectValue(els.tag, state.filters.tag);
      if (document.activeElement !== els.scoreMin) els.scoreMin.value = state.filters.score_min;
    }
    if (![...els.sort.options].some((option) => option.value === state.sort)) {
      els.sort.append(h("option", { value: state.sort }, "Власне сортування"));
    }
    els.sort.value = state.sort;
    renderChips();
    const [sortKey, sortDirection] = state.sort.split(":");
    const sorted = sortDirection === "desc" ? "descending" : "ascending";
    document.querySelectorAll(".ld-table [data-sort]").forEach((el) => {
      const on = el.dataset.sort === sortKey;
      if (on) el.dataset.sorted = sorted;
      else delete el.dataset.sorted;
      if (el.tagName !== "TH") return;  /* aria-sort is valid on column headers only */
      if (on) el.setAttribute("aria-sort", sorted);
      else el.removeAttribute("aria-sort");
    });
    renderViews();
  }

  /* ----- active filters: «Фільтри (N)» and the chips ----- */
  const CONTROL = () => ({ q: els.q, crm_status: els.status, priority: els.priority, website_status: els.website,
    category_id: els.category, city: els.city, action: els.action, interaction: els.interaction, contact: els.contact,
    score_tier: els.tier, score_min: els.scoreMin, tag: els.tag });

  function activeFilters() {
    const controls = CONTROL();
    return FILTERS.filter((name) => state.filters[name]).map((name) => {
      const control = controls[name];
      const label = control && control.closest("label") ? control.closest("label").querySelector("span").textContent : name;
      if (name === "q") return { name, label, value: state.filters.q, text: `Пошук: ${state.filters.q}` };
      if (name === "job_id") return { name, label: "Пошук Lead Finder", value: state.filters.job_id, text: jobText(state.filters.job_id) };
      if (name === "score_min") return { name, label, value: state.filters.score_min, text: `Бал від ${state.filters.score_min}` };
      const option = control && control.selectedOptions ? control.selectedOptions[0] : null;
      const value = option && option.value ? option.textContent : state.filters[name];
      return { name, label, value, text: `${label}: ${value}` };
    });
  }

  /* ----- stage 12.4: the leads of one search (/leads?job_id=12) ----- */
  const jobs = new Map();  /* id -> the job (null while loading, false if missing) */

  function jobText(id) {
    const job = jobs.get(id);
    return `Знайдені пошуком #${id}${job && job.title ? ` «${job.title}»` : ""}`;
  }

  async function ensureJob(id) {
    if (!id || jobs.has(id)) return;
    jobs.set(id, null);
    try {
      jobs.set(id, await PS.api(`/api/discovery/jobs/${id}`));
    } catch (_) {
      jobs.set(id, false);
    }
    if (state.filters.job_id === id) { renderChips(); renderJobContext(); }
  }

  function renderJobContext() {
    const box = els.jobContext;
    if (!box) return;
    const id = state.filters.job_id;
    if (!id) { box.hidden = true; box.replaceChildren(); return; }
    ensureJob(id);
    const job = jobs.get(id);
    const when = job && (job.finished_at || job.created_at) ? C.fmtDateTime(job.finished_at || job.created_at) : null;
    PS.fill(box,
      h("strong", {}, jobText(id)),
      job === false ? h("span", { class: "muted" }, " · цього пошуку вже немає в журналі") : null,
      when ? h("span", { class: "muted" }, ` · ${when}`) : null,
      h("span", {}, ` · у списку ${PS.formatNumber(state.total)} ${plural(state.total)}`),
      h("span", { class: "muted" }, " · лише ліди цього пошуку, кожен один раз (об'єднані — у картці, що залишилась)"),
      " ",
      h("a", { href: "/lead-finder", class: "ld-job-context__back" }, "До Lead Finder"));
    box.hidden = false;
  }

  function renderChips() {
    const active = activeFilters();
    const hidden = active.filter((item) => PANEL.includes(item.name)).length;
    els.moreLabel.textContent = hidden ? `Фільтри (${hidden})` : "Фільтри";
    els.moreBtn.classList.toggle("is-on", hidden > 0);
    if (!active.length) {
      els.chips.hidden = true;
      els.chips.replaceChildren();
      return;
    }
    PS.fill(els.chips,
      ...active.map((item) => h("span", { class: "ld-chip", "data-filter": item.name },
        h("span", { class: "ld-chip__text" }, item.text),
        h("button", { type: "button", class: "ld-chip__x", title: "Прибрати фільтр", "aria-label": `Прибрати фільтр «${item.text}»`,
          onclick: () => setFilter(item.name, "") }, "×"))),
      h("button", { type: "button", class: "btn btn--text btn--sm ld-chips__clear", id: "ld-chips-clear", onclick: clearFilters },
        h("span", {}, "Очистити всі")));
    els.chips.hidden = false;
  }

  function clearFilters() {
    FILTERS.forEach((name) => { state.filters[name] = ""; });
    state.offset = 0;
    load();
  }

  function setFilter(name, value) {
    state.filters[name] = value || "";
    state.offset = 0;
    load();
  }

  /* ----- funnel ----- */
  function renderFunnel() {
    const counts = state.counts;
    const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
    const inWork = C.meta.in_work.reduce((sum, key) => sum + (counts[key] || 0), 0);
    const current = state.filters.crm_status;
    const chip = (value, label, count, status) => h("button", {
      type: "button", class: "crm-funnel__item", "data-status": status || null,
      "aria-pressed": String(current === value),
      onclick: () => { setFilter("crm_status", current === value ? "" : value); },
    }, label, h("strong", {}, PS.formatNumber(count)));
    els.funnel.replaceChildren(
      chip("", "Усі", total),
      chip("IN_WORK", "У роботі", inWork),
      ...C.meta.statuses.map((s) => chip(s.key, s.label, counts[s.key] || 0, s.key))
    );
  }

  /* ----- rows ----- */
  /* Phones: the bar shows the count first; the actions open on «Дії» (a half-screen bar otherwise). */
  function setBulkOpen(open) {
    const toggle = $("ld-bulk-toggle");
    els.bulk.classList.toggle("is-open", open);
    if (toggle) toggle.setAttribute("aria-expanded", open ? "true" : "false");
  }

  function updateSelection() {
    const count = state.selected.size;
    els.selected.textContent = `Вибрано: ${PS.formatNumber(count)}`;
    els.bulk.classList.toggle("is-active", count > 0);
    /* Stage 12.2: the bar exists only while something is selected (fixed at the bottom). */
    els.bulk.hidden = count === 0;
    if (count === 0) setBulkOpen(false);
    document.body.classList.toggle("has-ld-selection", count > 0);
    [els.clear, els.bulkStatusGo, els.bulkPriorityGo, els.bulkReminder, els.bulkVerify, els.bulkExport].forEach((button) => {
      button.disabled = count === 0;
    });
    if (S11) {
      const tagChosen = /^\d+$/.test(els.bulkTag.value);
      els.bulkTagAdd.disabled = count === 0 || !tagChosen;
      els.bulkTagRemove.disabled = count === 0 || !tagChosen;
    }
    const onPage = state.items.map((lead) => lead.id);
    els.pageAll.checked = onPage.length > 0 && onPage.every((id) => state.selected.has(id));
    els.rows.querySelectorAll("tr[data-id]").forEach((tr) => tr.classList.toggle("is-selected", state.selected.has(Number(tr.dataset.id))));
    /* stage 11.4: the "Add to a sequence" group (leads-sequences.js) follows the selection */
    document.dispatchEvent(new CustomEvent("ps:leads-selection", { detail: { ids: [...state.selected].slice(0, MAX_BULK) } }));
  }

  async function patchLead(lead, body, select) {
    select.disabled = true;
    try {
      const updated = await PS.api(`/api/crm/leads/${lead.id}`, { method: "PATCH", body: JSON.stringify(body) });
      Object.assign(lead, { crm_status: updated.crm_status, priority: updated.priority, next_action: updated.next_action,
        open_reminders: updated.open_reminders, updated_at: updated.updated_at });
      if (updated.score_detail) Object.assign(lead, { score: updated.score_detail.score, score_tier: updated.score_detail.tier });
      replaceRow(lead);
      refreshCounts();
      return true;
    } catch (error) {
      PS.toast(error.message, "error");
      if (error.code === "stale_value") load();
      return false;
    } finally {
      select.disabled = false;
    }
  }

  async function changeStatus(lead, value, select) {
    const before = lead.crm_status;
    if (value === before) return;
    if (value === C.DNC && !(await PS.confirm(
      `«${lead.name}» більше не з'являтиметься в масових діях, а відкриті нагадування буде закрито.`,
      { title: "Позначити «Не контактувати»?", confirmLabel: "Позначити", danger: true }))) {
      select.value = before;
      return;
    }
    if (before === C.DNC && !(await PS.confirm(
      `Бізнес просив не контактувати з ним. Зняти позначку для «${lead.name}»?`,
      { title: "Зняти «Не контактувати»?", confirmLabel: "Зняти позначку" }))) {
      select.value = before;
      return;
    }
    const ok = await patchLead(lead, { crm_status: value, expected_crm_status: before }, select);
    if (ok) PS.toast(`«${lead.name}»: ${C.statusLabel(before)} → ${C.statusLabel(value)}`, "success");
    else select.value = lead.crm_status;
  }

  async function changePriority(lead, value, select) {
    const before = lead.priority;
    if (value === before) return;
    const ok = await patchLead(lead, { priority: value, expected_priority: before }, select);
    if (ok) PS.toast(`«${lead.name}»: пріоритет ${C.priorityLabel(value).toLowerCase()}`, "success");
    else select.value = lead.priority;
  }

  async function markDone(lead, button) {
    await C.busy(button, async () => {
      await PS.api(`/api/crm/reminders/${lead.next_action.id}`, { method: "PATCH", body: JSON.stringify({ is_done: true }) });
      PS.toast("Дію виконано", "success");
      load();
    });
  }

  function nextActionCell(lead) {
    const next = lead.next_action;
    if (!next) {
      if (lead.crm_status === C.DNC) return h("span", { class: "muted small" }, "—");
      return h("button", { type: "button", class: "ld-plan", title: "Запланувати наступну дію", onclick: () => openReminder(lead) }, "не заплановано");
    }
    const done = h("button", { type: "button", class: "ld-icon-btn is-ok", title: "Позначити виконаним", "aria-label": "Позначити виконаним" }, C.icon("check"));
    done.addEventListener("click", () => markDone(lead, done));
    const more = lead.open_reminders > 1 ? ` · ще ${lead.open_reminders - 1}` : "";
    return h("div", { class: `ld-next${next.overdue ? " is-overdue" : ""}`, title: `${next.text}${more}` },
      h("div", { class: "ld-next__row" }, h("span", { class: "ld-next__when" }, C.whenLabel(next.due_at)), done),
      h("span", { class: "ld-next__text ld-sub" }, `${next.text}${more}`));
  }

  function row(lead) {
    const box = h("input", {
      type: "checkbox", "aria-label": `Вибрати ${lead.name}`, checked: state.selected.has(lead.id),
      onchange: (event) => {
        if (event.target.checked) state.selected.add(lead.id);
        else state.selected.delete(lead.id);
        updateSelection();
      },
    });
    const statusSel = C.statusSelect(lead.crm_status, (value, select) => changeStatus(lead, value, select), `CRM-статус: ${lead.name}`);
    const prioritySel = C.prioritySelect(lead.priority, (value, select) => changePriority(lead, value, select), `Пріоритет: ${lead.name}`);
    const site = lead.website_url;
    const dnc = lead.crm_status === C.DNC;
    const place = [lead.city_name, lead.category_name].filter(Boolean).join(" · ");
    const last = lead.last_interaction_at
      ? `остання взаємодія ${C.relative(lead.last_interaction_at)}${C.KIND[lead.last_interaction_kind] ? ` · ${C.KIND[lead.last_interaction_kind]}` : ""}`
      : "взаємодії ще не було";
    return h("tr", { "data-id": lead.id, class: `${state.selected.has(lead.id) ? "is-selected" : ""}${dnc ? " is-dnc" : ""}` },
      h("td", { class: "ld-c-box" }, box),
      h("td", { class: "ld-c-biz ld-biz" }, h("a", { class: "ld-name", href: `/leads/${lead.id}` }, lead.name),
        place ? h("span", { class: "ld-dim" }, place) : null,
        S11 && lead.tags && lead.tags.length ? h("span", { class: "ld-tags ld-sub" }, lead.tags.map(rowTag)) : null),
      h("td", { class: "ld-c-status" }, statusSel),
      h("td", { class: "ld-c-priority" }, prioritySel),
      S11 ? h("td", { class: "ld-score-col ld-c-score" }, h("a", { class: "ld-score", href: `/leads/${lead.id}#lc-score`,
        "aria-label": lead.score === null || lead.score === undefined ? "Оцінку ще не розраховано" : `Бал ${lead.score}: чому — у картці` },
        C.scoreBadge(lead.score, lead.score_tier))) : null,
      h("td", { class: "ld-c-site" }, C.websiteBadge(lead.website_status),
        site ? h("span", { class: "ld-site ld-sub" }, C.externalLink(site, site.replace(/^https?:\/\/(www\.)?/i, "").replace(/\/$/, "").slice(0, 28))) : null),
      h("td", { class: "ld-c-contact" },
        h("span", { class: "ld-contact" }, C.contactLink(lead.main_contact),
          lead.contacts_count > 1 ? h("span", { class: "ld-plus", title: `Усього контактів: ${lead.contacts_count}` }, `+${lead.contacts_count - 1}`) : null),
        h("span", { class: "ld-faint ld-sub", title: lead.last_interaction_at ? C.fmtDateTime(lead.last_interaction_at) : null }, last)),
      h("td", { class: "ld-c-next" }, nextActionCell(lead)),
      h("td", { class: "ld-c-act" }, h("div", { class: "ld-actions" },
        dnc ? null : h("a", { class: "ld-icon-btn", href: `/leads/${lead.id}#cm-connect`, title: "Зв'язатися: канал і шаблон у картці", "aria-label": `Зв'язатися: ${lead.name}` }, C.icon("chat")),
        h("button", { type: "button", class: "ld-icon-btn", title: "Записати взаємодію", "aria-label": "Записати взаємодію", onclick: () => openNote(lead) }, C.icon("edit")),
        dnc ? null
          : h("button", { type: "button", class: "ld-icon-btn ld-act-plan", title: "Запланувати дію", "aria-label": "Запланувати дію", onclick: () => openReminder(lead) }, C.icon("clock"))))
    );
  }

  function rowTag(tag) {
    const chip = C.tagChip(tag, { href: `/leads?tag=${tag.id}` });
    chip.querySelector("a").addEventListener("click", (event) => {
      event.preventDefault();
      setFilter("tag", String(tag.id));
    });
    return chip;
  }

  function replaceRow(lead) {
    const current = els.rows.querySelector(`tr[data-id="${lead.id}"]`);
    if (current) current.replaceWith(row(lead));
  }

  function renderRows() {
    els.rows.replaceChildren(
      ...(state.items.length
        ? state.items.map(row)
        : [h("tr", {}, h("td", { colspan: COLS, class: "muted" },
            state.total === 0 && !FILTERS.some((name) => state.filters[name])
              ? "У базі ще немає бізнесів. Знайди їх у Lead Finder або додай вручну."
              : "Немає лідів за цими фільтрами."))])
    );
  }

  async function load() {
    writeUrl();
    syncControls();
    try {
      const data = await PS.api(`/api/crm/leads?${query({ limit: PAGE, offset: state.offset })}`);
      state.items = data.items;
      state.total = data.total;
      state.counts = data.status_counts;
      if (data.items.length === 0 && state.offset > 0 && data.total > 0) {
        state.offset = Math.max(0, Math.floor((data.total - 1) / PAGE) * PAGE);
        load();
        return;
      }
      renderRows();
      renderFunnel();
      const from = data.total ? state.offset + 1 : 0;
      const to = Math.min(state.offset + PAGE, data.total);
      els.count.textContent = `${PS.formatNumber(data.total)} ${plural(data.total)}`;
      renderJobContext();
      els.range.textContent = `${PS.formatNumber(from)}–${PS.formatNumber(to)} з ${PS.formatNumber(data.total)}`;
      els.queueStart.disabled = data.total === 0;
      els.prev.disabled = state.offset === 0;
      els.next.disabled = state.offset + PAGE >= data.total;
      updateSelection();
    } catch (error) {
      els.rows.replaceChildren(h("tr", {}, h("td", { colspan: COLS, class: "muted" }, error.message)));
    }
  }

  function plural(count) {
    const n = Math.abs(count) % 100;
    const d = n % 10;
    if (n > 10 && n < 20) return "лідів";
    if (d === 1) return "лід";
    if (d >= 2 && d <= 4) return "ліди";
    return "лідів";
  }

  async function refreshCounts() {
    try {
      const data = await PS.api(`/api/crm/leads?${query({ limit: 1, offset: 0 })}`);
      state.counts = data.status_counts;
      renderFunnel();
    } catch (_) { /* the list itself shows errors */ }
  }

  /* ----- bulk actions ----- */
  async function selectAllMatching() {
    await C.busy(els.selectAll, async () => {
      const data = await PS.api(`/api/crm/leads/ids?${query()}`);
      data.ids.forEach((id) => state.selected.add(id));
      updateSelection();
      if (data.truncated) {
        PS.toast(`Вибрано перші ${PS.formatNumber(data.ids.length)} із ${PS.formatNumber(data.total)}: це максимум для однієї дії`, "info");
      } else {
        PS.toast(`Вибрано ${PS.formatNumber(data.ids.length)}`, "info");
      }
    });
  }

  const selectedIds = () => [...state.selected].slice(0, MAX_BULK);

  /* Stage 12.2: «Почати чергу» — the leads of the current filters in the list order (or only the
     selected ones, in the same order); «Не контактувати» is skipped (skip_dnc). */
  async function startQueue() {
    await C.busy(els.queueStart, async () => {
      const data = await PS.api(`/api/crm/leads/ids?${query({ skip_dnc: "true" })}`);
      let ids = data.ids;
      if (state.selected.size) {
        /* Only the selected leads of the current list, in its order: the server has already left
           out «Не контактувати», so a selected lead that is missing here is skipped, not guessed. */
        const chosen = new Set(state.selected);
        ids = ids.filter((id) => chosen.has(id));
        const skipped = state.selected.size - ids.length;
        if (skipped > 0 && ids.length) {
          PS.toast(`Пропущено вибраних: ${PS.formatNumber(skipped)} — «Не контактувати» або поза поточними фільтрами`, "info");
        }
      }
      if (!ids.length) {
        PS.toast(state.selected.size
          ? "Немає лідів для черги: вибрані ліди — «Не контактувати» або поза поточними фільтрами"
          : "Немає лідів для черги: за цими фільтрами лише «Не контактувати» або нічого", "info");
        return;
      }
      if (data.truncated && !state.selected.size) {
        PS.toast(`У черзі перші ${PS.formatNumber(ids.length)} із ${PS.formatNumber(data.total)}`, "info");
      }
      const description = filterDescription();
      const label = state.selected.size ? `Вибрані (${PS.formatNumber(ids.length)})` : (description ? `Ліди: ${description}` : "Усі ліди");
      PS.queue.start(ids, { label, back: `/leads${window.location.search}` });
    });
  }

  async function bulkStatus() {
    const value = els.bulkStatus.value;
    const count = Math.min(state.selected.size, MAX_BULK);
    const dnc = value === C.DNC ? " Їхні відкриті нагадування буде закрито." : "";
    if (!(await PS.confirm(`Змінити CRM-статус ${PS.formatNumber(count)} лідів на «${C.statusLabel(value)}»? Ліди «Не контактувати» буде пропущено.${dnc}`,
      { title: "Масова зміна статусу", confirmLabel: "Змінити", danger: value === C.DNC }))) return;
    await C.busy(els.bulkStatusGo, async () => {
      const result = await PS.api("/api/crm/leads/bulk/status", { method: "POST", body: JSON.stringify({ business_ids: selectedIds(), crm_status: value }) });
      PS.toast(C.bulkSummary(result, "Змінено"), "success");
      load();
      loadViews();
    });
  }

  async function bulkPriority() {
    const value = els.bulkPriority.value;
    const count = Math.min(state.selected.size, MAX_BULK);
    if (!(await PS.confirm(`Встановити пріоритет «${C.priorityLabel(value)}» для ${PS.formatNumber(count)} лідів? Ліди «Не контактувати» буде пропущено.`,
      { title: "Масова зміна пріоритету", confirmLabel: "Змінити" }))) return;
    await C.busy(els.bulkPriorityGo, async () => {
      const result = await PS.api("/api/crm/leads/bulk/priority", { method: "POST", body: JSON.stringify({ business_ids: selectedIds(), priority: value }) });
      PS.toast(C.bulkSummary(result, "Змінено"), "success");
      load();
      loadViews();
    });
  }

  /* ----- Excel export (stage 8): the shared dialog of export-dialog.js ----- */
  function filterDescription() {
    return activeFilters().map((item) => item.text).join(" · ");
  }

  function openExport(mode) {
    PS.exportLeads.open({
      mode,
      filtered: { query: query(), count: state.total, description: filterDescription() || "Фільтри не задано: усі ліди списку" },
      selected: { ids: selectedIds() },
    });
  }

  async function bulkVerify() {
    const count = Math.min(state.selected.size, MAX_BULK);
    if (!(await PS.confirm(`Запустити перевірку сайтів і збір контактів для ${PS.formatNumber(count)} бізнесів? Уже перевірені не перевірятимуться повторно, ручний статус «Без сайту» не зміниться.`,
      { title: "Перевірити сайти", confirmLabel: "Запустити" }))) return;
    await C.busy(els.bulkVerify, async () => {
      const job = await PS.api("/api/verification/jobs", { method: "POST", body: JSON.stringify({ business_ids: selectedIds(), recheck: false, collect_contacts: true }) });
      PS.toast(`Завдання перевірки #${job.id} створено: прогрес у розділі «Перевірка сайтів»`, "success");
    });
  }

  /* ----- dialogs: quick note, reminder (one lead or bulk), manual business ----- */
  let noteLeadItem = null;
  let reminderTarget = null;

  function openNote(lead) {
    noteLeadItem = lead;
    els.noteForm.reset();
    els.noteLead.textContent = lead.name;
    els.noteForm.elements.occurred_at.value = C.toLocalInput(new Date());
    els.noteForm.elements.kind.value = "CALL";
    /* Stage 12.1: the record can close the lead's next action (pre-checked when it is due). */
    const next = lead.next_action;
    els.noteClose.hidden = !next;
    if (next) {
      const now = new Date();
      const due = new Date(next.due_at) < new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
      els.noteCloseText.textContent = `Закрити нагадування «${next.text}» (${C.fmtDateTime(next.due_at)})`;
      els.noteForm.elements.close_reminder.checked = due;
    }
    els.noteDialog.showModal();
    els.noteForm.elements.text.focus();
  }

  async function saveNote(event) {
    event.preventDefault();
    const form = els.noteForm.elements;
    const text = form.text.value.trim();
    if (!text) { PS.toast("Запис не може бути порожнім", "error"); return; }
    const button = els.noteForm.querySelector('button[type="submit"]');
    await C.busy(button, async () => {
      const next = noteLeadItem.next_action;
      const close = next && !els.noteClose.hidden && form.close_reminder.checked;
      await PS.api(`/api/crm/leads/${noteLeadItem.id}/interactions`, { method: "POST", body: JSON.stringify({
        kind: form.kind.value, text, occurred_at: C.fromLocalInput(form.occurred_at.value),
        close_reminder_ids: close ? [next.id] : [] }) });
      els.noteDialog.close();
      PS.toast(close ? "Запис додано в історію · нагадування закрито" : "Запис додано в історію", "success");
      load();
    });
  }

  function openReminder(lead) {
    reminderTarget = lead ? [lead] : null;
    els.reminderForm.reset();
    els.reminderLead.textContent = lead ? lead.name
      : `Для ${PS.formatNumber(Math.min(state.selected.size, MAX_BULK))} вибраних лідів (крім «Не контактувати»)`;
    els.reminderDue.value = C.toLocalInput(new Date(Date.now() + 86400 * 1000));
    els.reminderDialog.showModal();
    els.reminderForm.elements.text.focus();
  }

  async function saveReminder(event) {
    event.preventDefault();
    const form = els.reminderForm.elements;
    const due = C.fromLocalInput(form.due_at.value);
    const text = form.text.value.trim();
    if (!due) { PS.toast("Вкажи дату й час", "error"); return; }
    if (!text) { PS.toast("Опиши наступну дію", "error"); return; }
    const button = els.reminderForm.querySelector('button[type="submit"]');
    await C.busy(button, async () => {
      if (reminderTarget) {
        await PS.api(`/api/crm/leads/${reminderTarget[0].id}/reminders`, { method: "POST", body: JSON.stringify({ due_at: due, text }) });
        PS.toast("Дію заплановано", "success");
      } else {
        const result = await PS.api("/api/crm/leads/bulk/reminder", { method: "POST", body: JSON.stringify({ business_ids: selectedIds(), due_at: due, text, tz_offset: C.tzOffset() }) });
        PS.toast(C.bulkSummary(result, "Заплановано"), "success");
      }
      els.reminderDialog.close();
      load();
    });
  }

  function showDuplicates(details) {
    const dups = (details && details.duplicates) || [];
    els.addDups.replaceChildren(
      h("p", {}, "Схожий бізнес уже є в базі:"),
      h("ul", { class: "dialog__dups" }, dups.map((d) => h("li", {},
        h("a", { href: `/leads/${d.id}`, target: "_blank", rel: "noopener" }, `#${d.id} ${d.name}`),
        d.city_name ? ` · ${d.city_name}` : ""))),
      h("p", {}, "Якщо це інший бізнес, натисни «Додати все одно».")
    );
    els.addDups.hidden = false;
    els.addSave.querySelector("span").textContent = "Додати все одно";
    els.addSave.dataset.force = "1";
  }

  function openAdd() {
    els.addForm.reset();
    els.addDups.hidden = true;
    els.addSave.querySelector("span").textContent = "Додати";
    delete els.addSave.dataset.force;
    els.addForm.elements.crm_status.value = "NEW";
    els.addForm.elements.priority.value = "MEDIUM";
    els.addDialog.showModal();
    els.addForm.elements.name.focus();
  }

  async function saveAdd(event) {
    event.preventDefault();
    const form = els.addForm.elements;
    const body = {
      name: form.name.value.trim(), city_name: form.city_name.value, address: form.address.value,
      phone: form.phone.value, email: form.email.value, website_url: form.website_url.value,
      crm_status: form.crm_status.value, priority: form.priority.value, note: form.note.value,
      category_id: form.category_id.value ? Number(form.category_id.value) : null,
      force: els.addSave.dataset.force === "1",
    };
    if (!body.name) { PS.toast("Вкажи назву бізнесу", "error"); form.name.focus(); return; }
    els.addSave.disabled = true;
    try {
      const lead = await PS.api("/api/crm/leads", { method: "POST", body: JSON.stringify(body) });
      els.addDialog.close();
      PS.toast(`«${lead.name}» додано`, "success");
      window.location.href = `/leads/${lead.id}`;
    } catch (error) {
      if (error.code === "possible_duplicate") showDuplicates(error.details);
      else PS.toast(error.message, "error");
    } finally {
      els.addSave.disabled = false;
    }
  }

  /* ----- tags (stage 11.1): the filter, bulk add / remove, a new tag ----- */
  function fillTagControls() {
    const current = state.filters.tag;
    els.tag.replaceChildren(h("option", { value: "" }, "Усі"), h("option", { value: "none" }, "Без міток"),
      ...state.tags.map((tag) => h("option", { value: String(tag.id) }, `${tag.name} (${PS.formatNumber(tag.leads)})`)));
    selectValue(els.tag, current);
    const bulkCurrent = els.bulkTag.value;
    els.bulkTag.replaceChildren(h("option", { value: "" }, state.tags.length ? "Мітка…" : "Міток ще немає"),
      ...state.tags.map((tag) => h("option", { value: String(tag.id) }, tag.name)),
      h("option", { value: NEW_TAG }, "+ Нова мітка…"));
    els.bulkTag.value = state.tags.some((tag) => String(tag.id) === bulkCurrent) ? bulkCurrent : "";
    updateSelection();
  }

  async function loadTags() {
    try {
      state.tags = await PS.api("/api/crm/tags");
    } catch (error) {
      state.tags = [];
      if (error.code !== "schema_outdated") PS.toast(`Мітки: ${error.message}`, "error");
    }
    fillTagControls();
  }

  let tagCreated = null;

  function openNewTag(onCreated) {
    tagCreated = onCreated;
    els.tagForm.reset();
    const first = els.tagColors.querySelector('input[value="blue"]') || els.tagColors.querySelector("input");
    if (first) first.checked = true;
    els.tagDialog.showModal();
    els.tagForm.elements.name.focus();
  }

  async function saveNewTag(event) {
    event.preventDefault();
    const name = els.tagForm.elements.name.value.trim();
    if (!name) { PS.toast("Вкажи назву мітки", "error"); return; }
    const color = (els.tagColors.querySelector("input:checked") || {}).value || "gray";
    await C.busy(els.tagForm.querySelector('button[type="submit"]'), async () => {
      const tag = await PS.api("/api/crm/tags", { method: "POST", body: JSON.stringify({ name, color }) });
      els.tagDialog.close();
      PS.toast(`Мітку «${tag.name}» створено`, "success");
      await loadTags();
      if (tagCreated) tagCreated(tag);
    });
  }

  function onBulkTagChange() {
    if (els.bulkTag.value === NEW_TAG) {
      els.bulkTag.value = "";
      openNewTag((tag) => { els.bulkTag.value = String(tag.id); updateSelection(); });
    }
    updateSelection();
  }

  async function bulkTags(action) {
    const tag = state.tags.find((item) => String(item.id) === els.bulkTag.value);
    if (!tag) return;
    const count = Math.min(state.selected.size, MAX_BULK);
    const button = action === "add" ? els.bulkTagAdd : els.bulkTagRemove;
    if (count > 50 && !(await PS.confirm(
      `${action === "add" ? "Додати мітку" : "Зняти мітку"} «${tag.name}» ${action === "add" ? "для" : "з"} ${PS.formatNumber(count)} лідів?`,
      { title: action === "add" ? "Масово додати мітку" : "Масово зняти мітку", confirmLabel: action === "add" ? "Додати" : "Зняти" }))) return;
    await C.busy(button, async () => {
      const result = await PS.api("/api/crm/leads/bulk/tags", { method: "POST",
        body: JSON.stringify({ business_ids: selectedIds(), tag_id: tag.id, action }) });
      PS.toast(`«${tag.name}»: ${C.bulkSummary(result, action === "add" ? "Додано" : "Знято")}`, "success");
      await loadTags();
      load();
      loadViews();
    });
  }

  /* ----- saved views (stage 11.1) ----- */
  const queryKey = (text) => {
    const params = new URLSearchParams(text || "");
    params.delete("offset");
    if (!params.get("sort")) params.set("sort", DEFAULT_SORT);
    return [...params.entries()].map(([key, value]) => `${key}=${value}`).sort().join("&");
  };
  const notifyViews = () => window.dispatchEvent(new CustomEvent("ps:views-changed"));

  function renderViews() {
    if (!S11) return;
    const current = queryKey(viewQuery());
    const chips = state.views.map((view) => {
      const active = queryKey(view.query) === current;
      const link = h("a", { class: "ld-view", href: `/leads${view.query ? `?${view.query}` : ""}`,
        "aria-current": active ? "true" : null, title: view.pinned ? `${view.name} · у бічному меню` : view.name },
      h("span", { class: "ld-view__name" }, view.name),
      view.count === null || view.count === undefined ? null : h("strong", {}, PS.formatNumber(view.count)));
      link.addEventListener("click", (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        applyQuery(view.query);
      });
      return link;
    });
    PS.fill(els.views,
      h("span", { class: "ld-views__label" }, "Вигляди"),
      ...(chips.length ? chips : [h("span", { class: "muted small" }, "Збережи поточні фільтри кнопкою «Зберегти вигляд» — вони з'являться тут і в бічному меню.")]),
      chips.length ? h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: openViewsManager }, h("span", {}, "Керувати")) : null);
    els.views.hidden = false;
  }

  async function loadViews() {
    if (!S11) return;
    try {
      state.views = await PS.api("/api/crm/views?counts=true");
    } catch (error) {
      state.views = [];
      if (error.code !== "schema_outdated") PS.toast(`Вигляди: ${error.message}`, "error");
    }
    renderViews();
    if (els.viewsDialog.open) renderViewsManager();
  }

  function applyQuery(text) {
    readParams(new URLSearchParams(text || ""));
    state.offset = 0;
    load();
  }

  function openSaveView() {
    els.viewForm.reset();
    els.viewForm.elements.pinned.checked = true;
    els.viewLead.textContent = `${filterDescription() || "Усі ліди, без фільтрів"} · сортування: ${els.sort.selectedOptions[0] ? els.sort.selectedOptions[0].textContent : state.sort}`;
    els.viewDialog.showModal();
    els.viewForm.elements.name.focus();
  }

  async function saveView(event) {
    event.preventDefault();
    const form = els.viewForm.elements;
    const name = form.name.value.trim();
    if (!name) { PS.toast("Вкажи назву вигляду", "error"); form.name.focus(); return; }
    await C.busy(els.viewForm.querySelector('button[type="submit"]'), async () => {
      const view = await PS.api("/api/crm/views", { method: "POST", body: JSON.stringify({ name, query: viewQuery(), pinned: form.pinned.checked }) });
      els.viewDialog.close();
      PS.toast(`Вигляд «${view.name}» збережено`, "success");
      await loadViews();
      notifyViews();
    });
  }

  async function patchView(view, body, message) {
    await C.busy(null, async () => {
      await PS.api(`/api/crm/views/${view.id}`, { method: "PATCH", body: JSON.stringify(body) });
      if (message) PS.toast(message, "success");
      await loadViews();
      notifyViews();
    });
  }

  async function moveView(index, delta) {
    const ids = state.views.map((view) => view.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    await C.busy(null, async () => {
      state.views = await PS.api("/api/crm/views/order", { method: "PUT", body: JSON.stringify({ ids }) });
      await loadViews();
      notifyViews();
    });
  }

  async function deleteView(view) {
    if (!(await PS.confirm(`Вигляд «${view.name}» буде видалено. Ліди не зміняться.`,
      { title: "Видалити вигляд?", confirmLabel: "Видалити", danger: true }))) return;
    await C.busy(null, async () => {
      await PS.api(`/api/crm/views/${view.id}`, { method: "DELETE" });
      PS.toast("Вигляд видалено", "success");
      await loadViews();
      notifyViews();
    });
  }

  function renderViewsManager() {
    els.viewsList.replaceChildren(...(state.views.length ? state.views.map((view, index) => {
      const name = h("input", { type: "text", value: view.name, maxlength: 60, "aria-label": "Назва вигляду" });
      const rename = () => {
        const value = name.value.trim();
        if (!value || value === view.name) { name.value = view.name; return; }
        patchView(view, { name: value }, "Назву змінено");
      };
      name.addEventListener("change", rename);
      name.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); name.blur(); } });
      const pinned = h("input", { type: "checkbox", checked: view.pinned, "aria-label": "У бічному меню" });
      pinned.addEventListener("change", () => patchView(view, { pinned: pinned.checked },
        pinned.checked ? "Вигляд показано в бічному меню" : "Вигляд прибрано з бічного меню"));
      return h("li", { class: "ld-views-list__item" },
        h("div", { class: "ld-views-list__main" }, name,
          h("span", { class: "muted small" }, view.count === null || view.count === undefined ? "" : `${PS.formatNumber(view.count)} лідів`)),
        h("label", { class: "check small" }, pinned, h("span", {}, "У меню")),
        h("div", { class: "ld-views-list__actions" },
          h("button", { type: "button", class: "ld-icon-btn", title: "Вище", "aria-label": "Вище", disabled: index === 0, onclick: () => moveView(index, -1) }, "↑"),
          h("button", { type: "button", class: "ld-icon-btn", title: "Нижче", "aria-label": "Нижче", disabled: index === state.views.length - 1, onclick: () => moveView(index, 1) }, "↓"),
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", title: "Записати у вигляд поточні фільтри й сортування списку",
            onclick: () => patchView(view, { query: viewQuery() }, `«${view.name}»: фільтри оновлено`) }, h("span", {}, "Поточні фільтри")),
          h("button", { type: "button", class: "ld-icon-btn btn--danger", title: "Видалити", "aria-label": `Видалити ${view.name}`, onclick: () => deleteView(view) }, C.icon("trash"))));
    }) : [h("li", { class: "muted small" }, "Збережених виглядів немає.")]));
  }

  function openViewsManager() {
    renderViewsManager();
    els.viewsDialog.showModal();
  }

  function setupStage11() {
    if (!S11) {
      els.sort.querySelectorAll("option[data-stage11]").forEach((option) => option.remove());
      if (C.meta.upgrade_hint) {
        els.upgrade.textContent = `Оцінка лідів, мітки й збережені вигляди з'являться після оновлення бази. ${C.meta.upgrade_hint}`;
        els.upgrade.hidden = false;
      }
      return;
    }
    document.querySelectorAll("[data-stage11]").forEach((el) => { el.hidden = false; });
    C.fillOptions(els.tier, TIER_OPTIONS, "", "Будь-яка");
    els.tier.addEventListener("change", () => setFilter("score_tier", els.tier.value));
    els.tag.addEventListener("change", () => setFilter("tag", els.tag.value));
    els.scoreMin.addEventListener("input", PS.debounce(() => {
      const raw = els.scoreMin.value.trim();
      const value = raw === "" ? "" : String(Math.min(100, Math.max(0, Math.round(Number(raw)) || 0)));
      if (value !== state.filters.score_min) setFilter("score_min", value);
    }, 400));
    els.bulkTag.addEventListener("change", onBulkTagChange);
    els.bulkTagAdd.addEventListener("click", () => bulkTags("add"));
    els.bulkTagRemove.addEventListener("click", () => bulkTags("remove"));
    els.viewSave.addEventListener("click", openSaveView);
    els.viewForm.addEventListener("submit", saveView);
    els.tagForm.addEventListener("submit", saveNewTag);
    els.tagColors.append(...C.TAG_COLORS.map((color) => h("label", { class: "ps-color", title: color.label },
      h("input", { type: "radio", name: "color", value: color.key, "aria-label": color.label }),
      h("span", { class: "ps-color__dot", "data-color": color.key }))));
    fillTagControls();
  }

  /* ----- setup ----- */
  function setupControls() {
    C.fillOptions(els.status, [{ key: "IN_WORK", label: "У роботі (усі етапи)" }, ...C.meta.statuses], "", "Усі");
    C.fillOptions(els.priority, [...C.meta.priorities].reverse(), "", "Усі");
    C.fillOptions(els.category, C.meta.categories, "", "Усі категорії");
    C.fillOptions(els.bulkStatus, C.meta.statuses, "TO_CONTACT");
    C.fillOptions(els.bulkPriority, [...C.meta.priorities].reverse(), "HIGH");
    C.fillOptions(document.getElementById("ld-add-category"), C.meta.categories, "", "Без категорії");
    C.fillOptions(document.getElementById("ld-add-status"), C.meta.statuses, "NEW");
    C.fillOptions(document.getElementById("ld-add-priority"), C.meta.priorities, "MEDIUM");
    C.fillOptions(document.getElementById("ld-note-kind"), C.meta.kinds, "CALL");
    els.reminderPresets.replaceChildren(C.presetButtons(els.reminderDue));
    els.bulkStatus.addEventListener("change", () => { els.bulkStatus.dataset.status = els.bulkStatus.value; });
    els.bulkStatus.dataset.status = els.bulkStatus.value;
    els.bulkPriority.addEventListener("change", () => { els.bulkPriority.dataset.priority = els.bulkPriority.value; });
    els.bulkPriority.dataset.priority = els.bulkPriority.value;

    const bind = (element, name) => element.addEventListener("change", () => setFilter(name, element.value));
    bind(els.status, "crm_status");
    bind(els.priority, "priority");
    bind(els.website, "website_status");
    bind(els.category, "category_id");
    bind(els.city, "city");
    bind(els.action, "action");
    bind(els.interaction, "interaction");
    bind(els.contact, "contact");
    els.q.addEventListener("input", PS.debounce(() => setFilter("q", els.q.value.trim()), 300));
    els.filters.addEventListener("submit", (event) => event.preventDefault());
    els.sort.addEventListener("change", () => { state.sort = els.sort.value; state.offset = 0; load(); });
    document.querySelectorAll(".ld-table [data-sort] button").forEach((button) => {
      button.addEventListener("click", () => {
        const key = button.closest("[data-sort]").dataset.sort;
        const [current, direction] = state.sort.split(":");
        const fallback = ["priority", "last_interaction", "updated", "created", "score"].includes(key) ? "desc" : "asc";
        state.sort = `${key}:${current === key ? (direction === "asc" ? "desc" : "asc") : fallback}`;
        state.offset = 0;
        load();
      });
    });
    els.moreBtn.addEventListener("click", () => {
      const open = els.more.hidden;
      els.more.hidden = !open;
      els.moreBtn.setAttribute("aria-expanded", String(open));
      if (open) {
        const first = els.more.querySelector("select, input");
        if (first) first.focus();
      }
    });
    let compact = false;
    try { compact = localStorage.getItem(COMPACT_KEY) === "1"; } catch (_) { /* storage is unavailable */ }
    const setCompact = (on) => {
      els.card.classList.toggle("is-compact", on);
      els.compact.setAttribute("aria-pressed", String(on));
    };
    setCompact(compact);
    els.compact.addEventListener("click", () => {
      compact = !compact;
      setCompact(compact);
      try { localStorage.setItem(COMPACT_KEY, compact ? "1" : "0"); } catch (_) { /* storage is unavailable */ }
    });
    els.queueStart.addEventListener("click", startQueue);
    els.reset.addEventListener("click", () => {
      FILTERS.forEach((name) => { state.filters[name] = ""; });
      state.sort = DEFAULT_SORT;
      state.offset = 0;
      load();
    });
    els.prev.addEventListener("click", () => { state.offset = Math.max(0, state.offset - PAGE); load(); });
    els.next.addEventListener("click", () => { state.offset += PAGE; load(); });
    els.pageAll.addEventListener("change", () => {
      state.items.forEach((lead) => (els.pageAll.checked ? state.selected.add(lead.id) : state.selected.delete(lead.id)));
      els.rows.querySelectorAll('tr[data-id] input[type="checkbox"]').forEach((box) => { box.checked = els.pageAll.checked; });
      updateSelection();
    });
    els.selectAll.addEventListener("click", selectAllMatching);
    if ($("ld-bulk-toggle")) $("ld-bulk-toggle").addEventListener("click", () => setBulkOpen(!els.bulk.classList.contains("is-open")));
    els.clear.addEventListener("click", () => {
      state.selected.clear();
      els.rows.querySelectorAll('tr[data-id] input[type="checkbox"]').forEach((box) => { box.checked = false; });
      updateSelection();
    });
    els.bulkStatusGo.addEventListener("click", bulkStatus);
    els.bulkPriorityGo.addEventListener("click", bulkPriority);
    els.bulkReminder.addEventListener("click", () => openReminder(null));
    els.bulkVerify.addEventListener("click", bulkVerify);
    els.bulkExport.addEventListener("click", () => openExport("selected"));
    els.exportOpen.addEventListener("click", () => openExport(state.selected.size ? "selected" : "filtered"));
    els.addOpen.addEventListener("click", openAdd);
    els.addForm.addEventListener("submit", saveAdd);
    els.noteForm.addEventListener("submit", saveNote);
    els.reminderForm.addEventListener("submit", saveReminder);
    document.querySelectorAll("dialog [data-close]").forEach((button) =>
      button.addEventListener("click", () => button.closest("dialog").close()));
    ["name", "city_name", "phone"].forEach((name) => els.addForm.elements[name].addEventListener("input", () => {
      if (els.addSave.dataset.force) {
        delete els.addSave.dataset.force;
        els.addSave.querySelector("span").textContent = "Додати";
        els.addDups.hidden = true;
      }
    }));
  }

  async function loadCities() {
    try {
      const cities = await PS.api("/api/crm/cities");
      els.city.replaceChildren(h("option", { value: "" }, "Усі міста"),
        ...cities.map((city) => h("option", { value: city }, city)));
      els.cityList.replaceChildren(...cities.map((city) => h("option", { value: city })));
      if (state.filters.city && !cities.includes(state.filters.city)) {
        els.city.append(h("option", { value: state.filters.city }, state.filters.city));
      }
      els.city.value = state.filters.city;
    } catch (_) { /* the filter still works with an empty list */ }
  }

  readUrl();
  setupControls();
  setupStage11();
  loadCities().then(load);
  if (S11) {
    loadTags();
    loadViews();
  }
  if (window.location.hash === "#add") {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    openAdd();
  }
})();
