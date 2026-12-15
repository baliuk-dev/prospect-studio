/* Agenda of planned actions: overdue, today, upcoming and done reminders of all leads. */
(() => {
  "use strict";

  const PS = window.PS;
  const C = PS.crm;
  const h = PS.h;
  const $ = (id) => document.getElementById(id);

  const SCOPES = {
    overdue: { title: "Прострочені", empty: "Прострочених дій немає.", hint: "Час нагадування вже минув — виконай дію або перенеси її." },
    today: { title: "Сьогодні", empty: "На сьогодні більше нічого не заплановано.", hint: "Дії, час яких ще не настав, до кінця сьогоднішнього дня." },
    upcoming: { title: "Найближчі", empty: "Найближчими днями нічого не заплановано.", hint: "Дії з завтрашнього дня на вибраний період." },
    done: { title: "Виконані", empty: "Виконаних дій ще немає.", hint: "Останні виконані дії. Нагадування можна відкрити знову." },
  };
  const PAGE = 50;

  const els = {
    scopes: $("ag-scopes"), days: $("ag-days"), daysField: $("ag-days-field"), section: $("ag-section"),
    title: $("ag-title"), total: $("ag-total"), hint: $("ag-hint"), list: $("ag-list"),
    moreWrap: $("ag-more-wrap"), more: $("ag-more"), refresh: $("ag-refresh"),
  };

  const params = new URLSearchParams(window.location.search);
  const state = {
    scope: SCOPES[params.get("scope")] ? params.get("scope") : "today",
    days: ["3", "7", "14", "30"].includes(params.get("days")) ? Number(params.get("days")) : 7,
    items: [],
    total: 0,
  };
  let requestId = 0;

  const api = (path, method, body) =>
    PS.api(path, body === undefined ? { method } : { method, body: JSON.stringify(body) });

  function syncUrl() {
    const query = new URLSearchParams();
    if (state.scope !== "today") query.set("scope", state.scope);
    if (state.days !== 7) query.set("days", String(state.days));
    const text = query.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${text ? `?${text}` : ""}`);
  }

  function renderScopes(counts) {
    els.scopes.querySelectorAll("[data-scope]").forEach((button) => {
      const scope = button.dataset.scope;
      button.setAttribute("aria-pressed", String(scope === state.scope));
      const count = counts ? counts[scope] : null;
      const strong = button.querySelector("[data-count]");
      if (counts) strong.textContent = PS.formatNumber(count);
      button.classList.toggle("is-alert", scope === "overdue" && Boolean(count));
    });
    els.daysField.hidden = state.scope !== "upcoming";
    els.days.value = String(state.days);
  }

  function leadLine(lead) {
    return h("div", { class: "ag-item__lead" },
      h("a", { href: `/leads/${lead.id}` }, lead.name),
      lead.city_name ? h("span", {}, lead.city_name) : null,
      C.statusBadge(lead.crm_status),
      C.priorityBadge(lead.priority),
      lead.main_contact ? h("span", {}, C.contactLink(lead.main_contact)) : null);
  }

  function whenBlock(item) {
    if (item.is_done) {
      return h("div", { class: "ag-item__when", title: C.fmtDateTime(item.done_at) },
        `виконано ${C.whenLabel(item.done_at)}`,
        h("small", {}, `план: ${C.fmtDateTime(item.due_at)}`));
    }
    return h("div", { class: "ag-item__when", title: C.fmtDateTime(item.due_at) },
      C.whenLabel(item.due_at), h("small", {}, C.relative(item.due_at)));
  }

  async function patch(item, body, message, button) {
    await C.busy(button, async () => {
      await api(`/api/crm/reminders/${item.id}`, "PATCH", body);
      PS.toast(message, "success");
      await load({ keep: true });
    });
  }

  function toggleReschedule(li, item) {
    const existing = li.querySelector(".lc-rem__resched");
    if (existing) { existing.remove(); return; }
    const input = h("input", { type: "datetime-local", value: C.toLocalInput(item.due_at), "aria-label": "Нова дата й час" });
    const save = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Перенести"));
    save.addEventListener("click", () => {
      const due = C.fromLocalInput(input.value);
      if (!due) { PS.toast("Вкажи дату й час", "error"); return; }
      patch(item, { due_at: due }, "Нагадування перенесено", save);
    });
    const shift = (days) => {
      const date = new Date(item.due_at);
      const base = date < new Date() ? new Date() : date;
      base.setDate(base.getDate() + days);
      input.value = C.toLocalInput(base);
    };
    li.append(h("div", { class: "lc-rem__resched ag-item__resched" }, input,
      h("div", { class: "lc-quick-dates" },
        h("button", { type: "button", onclick: () => { input.value = C.toLocalInput(new Date(Date.now() + 3600 * 1000)); } }, "Через годину"),
        h("button", { type: "button", onclick: () => shift(1) }, "+1 день"),
        h("button", { type: "button", onclick: () => shift(3) }, "+3 дні"),
        h("button", { type: "button", onclick: () => shift(7) }, "+1 тиждень")),
      save));
    input.focus();
  }

  function itemRow(item) {
    const li = h("li", { class: `ag-item${item.overdue ? " is-overdue" : ""}${item.is_done ? " is-done" : ""}`, "data-reminder": item.id });
    const actions = h("div", { class: "ag-item__actions" });
    if (item.is_done) {
      const reopen = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Відкрити знову"));
      reopen.addEventListener("click", () => patch(item, { is_done: false }, "Нагадування знову відкрито", reopen));
      actions.append(reopen);
    } else {
      const done = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Виконано"));
      done.addEventListener("click", () => patch(item, { is_done: true }, "Дію виконано", done));
      const move = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Перенести"));
      move.addEventListener("click", () => toggleReschedule(li, item));
      actions.append(done, move);
    }
    /* Stage 12.1: from an open reminder the card offers to close it with the logged result. */
    actions.append(h("a", { class: "btn btn--ghost btn--sm btn--text", href: item.is_done ? `/leads/${item.lead.id}` : `/leads/${item.lead.id}?reminder=${item.id}` }, h("span", {}, "Картка")));
    li.append(whenBlock(item), h("div", {}, h("div", { class: "ag-item__text" }, item.text), leadLine(item.lead)), actions);
    return li;
  }

  function render() {
    const info = SCOPES[state.scope];
    els.title.textContent = state.scope === "upcoming" ? `${info.title} · ${els.days.selectedOptions[0].textContent}` : info.title;
    els.section.classList.toggle("is-overdue", state.scope === "overdue" && state.total > 0);
    els.hint.textContent = info.hint;
    els.total.textContent = state.total ? `Показано ${PS.formatNumber(state.items.length)} з ${PS.formatNumber(state.total)}` : "";
    els.list.replaceChildren(...(state.items.length ? state.items.map(itemRow)
      : [h("li", { class: "muted" }, info.empty)]));
    els.moreWrap.hidden = state.items.length >= state.total;
  }

  async function load({ keep = false, append = false } = {}) {
    const id = ++requestId;
    const limit = keep ? Math.max(PAGE, state.items.length) : PAGE;
    const offset = append ? state.items.length : 0;
    const query = new URLSearchParams({ scope: state.scope, days: String(state.days), limit: String(Math.min(limit, 200)),
      offset: String(offset), tz_offset: String(C.tzOffset()) });
    els.refresh.disabled = true;
    try {
      const data = await PS.api(`/api/crm/reminders?${query}`);
      if (id !== requestId) return;
      state.items = append ? [...state.items, ...data.items] : data.items;
      state.total = data.total;
      renderScopes(data.counts);
      render();
    } catch (error) {
      if (id !== requestId) return;
      els.list.replaceChildren(h("li", { class: "note note--warning" }, `Не вдалося завантажити нагадування: ${error.message}`));
      els.moreWrap.hidden = true;
    } finally {
      if (id === requestId) els.refresh.disabled = false;
    }
  }

  els.scopes.addEventListener("click", (event) => {
    const button = event.target.closest("[data-scope]");
    if (!button || button.dataset.scope === state.scope) return;
    state.scope = button.dataset.scope;
    state.items = [];
    syncUrl();
    renderScopes(null);
    load();
  });
  els.days.addEventListener("change", () => {
    state.days = Number(els.days.value);
    syncUrl();
    load();
  });
  els.more.addEventListener("click", () => C.busy(els.more, () => load({ append: true })));
  els.refresh.addEventListener("click", () => load({ keep: true }));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load({ keep: true }); });

  renderScopes(null);
  load();
})();
