/* Leads -> "Sequences" (stage 11.4): list with stats, editor of steps, leads in a sequence.
   A sequence only plans touches: due steps appear in "My day", nothing is sent by the app. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("sq-root");
  if (!root) return;

  const meta = C.meta;
  const CHANNELS = meta.channels || [];
  const CHANNEL = Object.fromEntries(CHANNELS.map((c) => [c.key, c.label]));
  const WRITTEN = new Set(meta.written_channels || []);
  const STOP_DEFAULT = ["INTERESTED", "NEGOTIATION", "CLIENT", "REJECTED"];
  const MAX_STEPS = 20;
  const PAGE = 50;
  const FILTERS = [["OPEN", "Відкриті"], ["ACTIVE", "Активні"], ["PAUSED", "На паузі"],
    ["COMPLETED", "Завершені"], ["STOPPED", "Зупинені"], ["", "Усі"]];

  const els = {
    list: $("sq-list"), count: $("sq-count"), add: $("sq-new"), form: $("sq-form"),
    title: $("sq-editor-title"), del: $("sq-delete"), stats: $("sq-stats"), category: $("sq-category"),
    stops: $("sq-stop-statuses"), steps: $("sq-steps"), addStep: $("sq-add-step"), total: $("sq-total"),
    save: $("sq-save"), saveHint: $("sq-save-hint"), enrCard: $("sq-enr-card"), enrCount: $("sq-enr-count"),
    enrFilter: $("sq-enr-filter"), enrollments: $("sq-enrollments"), more: $("sq-enr-more"),
  };

  const S = { sequences: [], templates: [], current: null, steps: [], filter: "OPEN", offset: 0, enrTotal: 0, dirty: false };
  const api = (path, method, body) => PS.api(path, body === undefined ? { method } : { method, body: JSON.stringify(body) });
  const tz = () => `tz_offset=${C.tzOffset()}`;

  /* ---------- templates for a channel ---------- */

  function fits(template, channel) {
    return template.channel === channel || (template.channel === "ANY" && WRITTEN.has(channel));
  }

  async function loadTemplates() {
    try {
      const items = await PS.api("/api/comms/templates");
      S.templates = (items || []).filter((t) => t.is_active);
    } catch (_) {
      S.templates = []; /* the templates of stage 11.3 are optional for a sequence */
    }
  }

  /* ---------- list ---------- */

  function listItem(seq) {
    const st = seq.stats;
    const button = h("button", {
      type: "button", class: `sq-item${seq.is_active ? "" : " is-inactive"}`,
      "aria-current": String(Boolean(S.current && S.current.id === seq.id)),
      onclick: () => select(seq.id),
    },
    h("span", { class: "sq-item__name" }, seq.name),
    h("span", { class: "sq-item__meta" },
      h("span", {}, `${seq.steps.length} ${plural(seq.steps.length, "крок", "кроки", "кроків")} · ${seq.total_days} дн.`),
      seq.category_name ? h("span", {}, seq.category_name) : null,
      h("span", {}, `в роботі: ${PS.formatNumber(st.active + st.paused)}`),
      st.due ? h("strong", {}, `на сьогодні: ${PS.formatNumber(st.due)}`) : null,
      seq.is_active ? null : h("span", {}, "вимкнена")));
    return h("li", {}, button);
  }

  function plural(n, one, few, many) {
    const m10 = n % 10;
    const m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
  }

  function renderList() {
    els.count.textContent = S.sequences.length ? ` · ${S.sequences.length}` : "";
    PS.fill(els.list, S.sequences.length ? S.sequences.map(listItem)
      : h("li", { class: "muted small" }, "Ще немає послідовностей. Створи першу."));
  }

  async function loadList(selectId) {
    try {
      S.sequences = await PS.api(`/api/sequences?${tz()}`);
    } catch (error) {
      PS.fill(els.list, h("li", { class: "note note--warning" }, error.message));
      return;
    }
    const wanted = selectId || (S.current && S.current.id) || Number(new URLSearchParams(location.search).get("id")) || null;
    const found = S.sequences.find((s) => s.id === wanted) || (selectId === "new" ? null : S.sequences[0]);
    renderList();
    if (found) select(found.id, true); else startNew();
  }

  /* ---------- editor ---------- */

  function blankStep(index) {
    return index === 0
      ? { delay_days: 0, channel: "PHONE", template_id: null, title: "Перший дзвінок" }
      : { delay_days: 2, channel: "VIBER", template_id: null, title: "Повідомлення" };
  }

  function startNew() {
    S.current = null;
    S.dirty = false;
    S.steps = [blankStep(0), blankStep(1)];
    els.title.textContent = "Нова послідовність";
    els.del.hidden = true;
    els.stats.hidden = true;
    els.enrCard.hidden = true;
    const f = els.form.elements;
    f.name.value = "";
    f.description.value = "";
    f.is_active.checked = true;
    f.stop_on_reply.checked = true;
    els.category.value = "";
    renderStops(STOP_DEFAULT);
    renderSteps();
    els.saveHint.textContent = "";
    renderList();
    f.name.focus();
  }

  function select(id, keepScroll) {
    const seq = S.sequences.find((s) => s.id === id);
    if (!seq) return;
    S.current = seq;
    S.dirty = false;
    S.steps = seq.steps.map((st) => ({ delay_days: st.delay_days, channel: st.channel, template_id: st.template_id, title: st.title }));
    els.title.textContent = seq.name;
    els.del.hidden = false;
    const f = els.form.elements;
    f.name.value = seq.name;
    f.description.value = seq.description || "";
    f.is_active.checked = seq.is_active;
    f.stop_on_reply.checked = seq.stop_on_reply;
    els.category.value = seq.category_id ? String(seq.category_id) : "";
    renderStops(seq.stop_statuses);
    renderSteps();
    renderStats(seq.stats);
    els.saveHint.textContent = "";
    renderList();
    S.offset = 0;
    loadEnrollments();
    const url = new URL(location.href);
    url.searchParams.set("id", String(seq.id));
    history.replaceState(null, "", url);
    if (!keepScroll && window.matchMedia("(max-width: 960px)").matches) els.form.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  function renderStats(st) {
    els.stats.hidden = false;
    const cell = (label, value, tone) => h("div", { class: `td-count${tone && value ? ` is-${tone}` : ""}` },
      h("strong", {}, PS.formatNumber(value || 0)), h("span", {}, label));
    PS.fill(els.stats,
      cell("активні", st.active, "accent"), cell("на паузі", st.paused), cell("на сьогодні", st.due, "danger"),
      cell("відповіли", st.replied, "success"), cell("завершені", st.completed), cell("зупинені", st.stopped));
  }

  function renderStops(selected) {
    const chosen = new Set(selected || []);
    PS.fill(els.stops, (meta.statuses || []).filter((s) => s.key !== C.DNC && s.key !== "NEW").map((s) =>
      h("label", { class: "check small" },
        h("input", { type: "checkbox", value: s.key, checked: chosen.has(s.key) }), h("span", {}, s.label))));
  }

  function templateOptions(step) {
    const list = S.templates.filter((t) => fits(t, step.channel));
    const empty = step.channel === "PHONE" ? "Без скрипту" : "Без шаблону";
    return [h("option", { value: "" }, list.length ? empty : `${empty} (немає для цього каналу)`),
      ...list.map((t) => h("option", { value: t.id, selected: String(t.id) === String(step.template_id) },
        t.category_name ? `${t.name} · ${t.category_name}` : t.name))];
  }

  function stepRow(step, index) {
    const delay = h("input", { type: "number", min: 0, max: 365, step: 1, value: step.delay_days, required: true, "aria-label": `Крок ${index + 1}: через, днів` });
    delay.addEventListener("input", () => { step.delay_days = Math.max(0, Math.min(365, Number(delay.value) || 0)); renderTotal(); markDirty(); });
    const channel = h("select", { "aria-label": `Крок ${index + 1}: канал` },
      CHANNELS.map((c) => h("option", { value: c.key, selected: c.key === step.channel }, c.label)));
    const template = h("select", { "aria-label": `Крок ${index + 1}: шаблон` }, templateOptions(step));
    channel.addEventListener("change", () => {
      step.channel = channel.value;
      const current = S.templates.find((t) => String(t.id) === String(step.template_id));
      if (current && !fits(current, step.channel)) step.template_id = null;
      template.replaceChildren(...templateOptions(step));
      markDirty();
    });
    template.addEventListener("change", () => {
      step.template_id = template.value ? Number(template.value) : null;
      const chosen = S.templates.find((t) => t.id === step.template_id);
      if (chosen && (!step.title || /^(Перший дзвінок|Повідомлення|Крок \d+)$/.test(step.title))) {
        step.title = chosen.name.slice(0, 200);
        title.value = step.title;
      }
      markDirty();
    });
    const title = h("input", { type: "text", maxlength: 200, value: step.title, required: true, placeholder: "Що зробити: подзвонити, нагадати про демо…", "aria-label": `Крок ${index + 1}: що зробити` });
    title.addEventListener("input", () => { step.title = title.value; markDirty(); });
    const tool = (label, text, disabled, onClick) => h("button", { type: "button", class: "btn btn--ghost btn--sm", title: label, "aria-label": label, disabled, onclick: onClick }, text);
    return h("li", { class: "sq-step" },
      h("span", { class: "sq-step__num", "aria-hidden": "true" }, String(index + 1)),
      h("label", { class: "field" }, h("span", {}, index === 0 ? "Через, днів" : "Ще через, днів"), delay),
      h("label", { class: "field" }, h("span", {}, "Канал"), channel),
      h("label", { class: "field sq-step__template" }, h("span", {}, step.channel === "PHONE" ? "Скрипт" : "Шаблон"), template),
      h("div", { class: "sq-step__tools" },
        tool("Вище", "↑", index === 0, () => move(index, -1)),
        tool("Нижче", "↓", index === S.steps.length - 1, () => move(index, 1)),
        tool("Видалити крок", "×", S.steps.length <= 1, () => { S.steps.splice(index, 1); renderSteps(); markDirty(); })),
      h("label", { class: "field sq-step__title" }, h("span", {}, "Що зробити"), title));
  }

  function move(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= S.steps.length) return;
    [S.steps[index], S.steps[target]] = [S.steps[target], S.steps[index]];
    renderSteps();
    markDirty();
  }

  function renderTotal() {
    const days = S.steps.reduce((sum, st) => sum + (Number(st.delay_days) || 0), 0);
    els.total.textContent = `${S.steps.length} ${plural(S.steps.length, "крок", "кроки", "кроків")}, разом ${days} дн.`;
    els.addStep.disabled = S.steps.length >= MAX_STEPS;
  }

  function renderSteps() {
    PS.fill(els.steps, S.steps.map(stepRow));
    renderTotal();
  }

  function markDirty() {
    S.dirty = true;
    els.saveHint.textContent = S.current && (S.current.stats.active + S.current.stats.paused)
      ? "Ліди, які вже йдуть послідовністю, продовжать з того ж номера кроку."
      : "";
  }

  function payload() {
    const f = els.form.elements;
    return {
      name: f.name.value.trim(),
      description: f.description.value.trim() || null,
      category_id: els.category.value ? Number(els.category.value) : null,
      is_active: f.is_active.checked,
      stop_on_reply: f.stop_on_reply.checked,
      stop_statuses: [...els.stops.querySelectorAll("input:checked")].map((i) => i.value),
      steps: S.steps.map((st) => ({ delay_days: Number(st.delay_days) || 0, channel: st.channel,
        template_id: st.template_id || null, title: (st.title || "").trim() })),
    };
  }

  async function save(event) {
    event.preventDefault();
    const body = payload();
    if (!body.name) { PS.toast("Вкажи назву послідовності", "error"); els.form.elements.name.focus(); return; }
    const empty = body.steps.findIndex((st) => !st.title);
    if (empty >= 0) { PS.toast(`Крок ${empty + 1}: опиши, що зробити`, "error"); return; }
    await C.busy(els.save, async () => {
      const saved = S.current
        ? await api(`/api/sequences/${S.current.id}`, "PATCH", body)
        : await api("/api/sequences", "POST", body);
      S.dirty = false;
      PS.toast(S.current ? "Послідовність збережено" : "Послідовність створено", "success");
      S.current = saved;
      await loadList(saved.id);
    });
  }

  async function remove() {
    if (!S.current) return;
    const ok = await PS.confirm(`Видалити послідовність «${S.current.name}»? Історія дотиків у картках лідів залишиться.`,
      { title: "Видалити послідовність", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await C.busy(els.del, async () => {
      await api(`/api/sequences/${S.current.id}`, "DELETE");
      PS.toast("Послідовність видалено", "success");
      S.current = null;
      await loadList();
    });
  }

  /* ---------- enrollments ---------- */

  function statusChip(item) {
    const tone = { ACTIVE: "is-active", PAUSED: "is-paused", STOPPED: "is-stopped" }[item.status] || "";
    return h("span", { class: `sq-status ${tone}` }, item.stop_reason_label ? `${item.status_label}: ${item.stop_reason_label}` : item.status_label);
  }

  function enrollmentRow(item) {
    const url = `/api/sequences/enrollments/${item.id}`;
    const act = (label, action, kind) => h("button", { type: "button", class: `btn ${kind || "btn--ghost"} btn--sm btn--text`,
      onclick: (event) => C.busy(event.currentTarget, async () => {
        if (action === "stop") {
          const ok = await PS.confirm(`Зупинити послідовність для «${item.business_name || "ліда"}»?`, { title: "Зупинити", confirmLabel: "Зупинити", danger: true });
          if (!ok) return;
        }
        await api(`${url}/${action}?${tz()}`, "POST", {});
        PS.toast({ pause: "Поставлено на паузу", resume: "Продовжено", stop: "Зупинено" }[action], "success");
        await refreshCurrent();
      }) }, h("span", {}, label));
    const next = item.next_step;
    const detail = [];
    detail.push(`Крок ${Math.min(item.step_index + 1, item.steps_total)} з ${item.steps_total} · виконано ${item.steps_done}`);
    if (next && (item.status === "ACTIVE" || item.status === "PAUSED")) {
      detail.push(`${next.channel_label}: ${next.title}`);
      if (item.next_due_at && item.status === "ACTIVE") detail.push(`${item.is_due ? "на сьогодні" : C.whenLabel(item.next_due_at)}`);
    }
    if (item.finished_at) detail.push(`завершено ${C.whenLabel(item.finished_at)}`);
    const actions = [];
    if (item.status === "ACTIVE") actions.push(act("Пауза", "pause"));
    if (item.status === "PAUSED") actions.push(act("Продовжити", "resume", "btn--primary"));
    if (item.status === "ACTIVE" || item.status === "PAUSED") actions.push(act("Зупинити", "stop"));
    return h("li", { class: `sq-enr${item.is_due ? " is-due" : ""}` },
      h("div", {},
        h("div", { class: "sq-enr__lead" }, h("a", { href: `/leads/${item.business_id}` }, item.business_name || `Лід #${item.business_id}`), " ", statusChip(item)),
        h("div", { class: "sq-enr__meta" }, detail.join(" · "))),
      h("div", { class: "sq-enr__actions" }, actions));
  }

  function renderFilter() {
    PS.fill(els.enrFilter, FILTERS.map(([key, label]) => h("button", {
      type: "button", class: "cm-chip", "aria-pressed": String(S.filter === key),
      onclick: () => { if (S.filter === key) return; S.filter = key; S.offset = 0; renderFilter(); loadEnrollments(); },
    }, label)));
  }

  async function loadEnrollments(append) {
    if (!S.current) return;
    els.enrCard.hidden = false;
    const params = new URLSearchParams({ limit: String(PAGE), offset: String(S.offset), tz_offset: String(C.tzOffset()) });
    if (S.filter) params.set("status", S.filter);
    try {
      const data = await PS.api(`/api/sequences/${S.current.id}/enrollments?${params}`);
      S.enrTotal = data.total;
      els.enrCount.textContent = data.total ? ` · ${PS.formatNumber(data.total)}` : "";
      const rows = data.items.map(enrollmentRow);
      if (append) els.enrollments.append(...rows);
      else PS.fill(els.enrollments, rows.length ? rows : h("li", { class: "muted small" }, "Тут поки нікого немає."));
      els.more.hidden = S.offset + data.items.length >= data.total;
    } catch (error) {
      PS.fill(els.enrollments, h("li", { class: "note note--warning" }, error.message));
    }
  }

  async function refreshCurrent() {
    const id = S.current && S.current.id;
    try {
      S.sequences = await PS.api(`/api/sequences?${tz()}`);
    } catch (_) { return; }
    const seq = S.sequences.find((s) => s.id === id);
    renderList();
    if (seq) { S.current = seq; renderStats(seq.stats); }
    S.offset = 0;
    loadEnrollments();
  }

  /* ---------- start ---------- */

  C.fillOptions(els.category, (meta.categories || []).map((c) => ({ id: c.id, name: c.name })), "", "Будь-яка ніша");
  renderFilter();
  els.form.addEventListener("submit", save);
  els.addStep.addEventListener("click", () => {
    if (S.steps.length >= MAX_STEPS) return;
    S.steps.push({ ...blankStep(1), title: `Крок ${S.steps.length + 1}` });
    renderSteps();
    markDirty();
    const inputs = els.steps.querySelectorAll(".sq-step__title input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  });
  els.del.addEventListener("click", remove);
  if (els.add) els.add.addEventListener("click", startNew);
  els.more.addEventListener("click", () => { S.offset += PAGE; loadEnrollments(true); });
  els.form.addEventListener("input", (event) => { if (!event.target.closest(".sq-steps")) markDirty(); });
  window.addEventListener("beforeunload", (event) => { if (S.dirty) { event.preventDefault(); event.returnValue = ""; } });
  loadTemplates().then(() => loadList());
})();
