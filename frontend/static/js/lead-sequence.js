/* Lead card (stage 11.4): the sequence of touches of this lead — the next step, actions on it,
   adding to a sequence and the finished ones. Nothing is sent: "Connect" opens the "Connect"
   card with the channel and the template of the step. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const card = $("sq-card");
  const body = $("sq-card-body");
  if (!root || !card || !body) return;

  const leadId = Number(root.dataset.businessId);
  const meta = C.meta;
  const S = { state: null, lead: null, requestId: 0 };
  const post = (path, data) => PS.api(`${path}?tz_offset=${C.tzOffset()}`, { method: "POST", body: JSON.stringify(data || {}) });

  const btn = (label, kind, onClick) => h("button", { type: "button", class: `btn ${kind} btn--sm btn--text`,
    onclick: (event) => onClick(event.currentTarget) }, h("span", {}, label));

  async function run(button, action, message) {
    await C.busy(button, async () => {
      await action();
      if (message) PS.toast(message, "success");
      await load();
    });
  }

  function progress(item) {
    const pct = item.steps_total ? Math.round((item.steps_done / item.steps_total) * 100) : 0;
    return h("div", { class: "sq-card__progress", role: "progressbar", "aria-valuemin": "0",
      "aria-valuemax": String(item.steps_total), "aria-valuenow": String(item.steps_done),
      "aria-label": `Виконано ${item.steps_done} з ${item.steps_total}` }, h("span", { style: `width:${pct}%` }));
  }

  function currentBlock(item) {
    const url = `/api/sequences/enrollments/${item.id}`;
    const expected = { expected_step: item.step_index };
    const next = item.next_step;
    const overdue = item.is_due && item.next_due_at && new Date(item.next_due_at) < new Date(new Date().setHours(0, 0, 0, 0));
    const lines = [
      h("div", { class: "sq-card__title" }, item.sequence_name, " ",
        h("span", { class: `sq-status ${item.status === "ACTIVE" ? "is-active" : "is-paused"}` }, item.status_label)),
      progress(item),
    ];
    if (next) {
      lines.push(h("div", {}, h("span", { class: "td-kind" }, next.channel_label),
        `Крок ${item.step_index + 1} з ${item.steps_total}: ${next.title}`));
      if (next.template_name) lines.push(h("div", { class: "muted small" }, `Шаблон: ${next.template_name}`));
      if (item.status === "ACTIVE" && item.next_due_at) {
        lines.push(h("div", { class: "small" }, item.is_due ? (overdue ? `Прострочено: ${C.whenLabel(item.next_due_at)}` : "На сьогодні")
          : `Заплановано: ${C.whenLabel(item.next_due_at)}`, h("span", { class: "muted" }, ` · ${C.relative(item.next_due_at)}`)));
      }
      if (item.status === "PAUSED" && item.paused_at) lines.push(h("div", { class: "muted small" }, `На паузі з ${C.whenLabel(item.paused_at)}`));
    }
    const actions = [];
    if (item.status === "ACTIVE" && next) {
      actions.push(btn("Зв'язатися", "btn--primary", () => document.dispatchEvent(new CustomEvent("ps:comms-open",
        { detail: { channel: next.channel, template_id: next.template_id } }))));
      actions.push(btn("Виконано", "btn--ghost", (el) => run(el, () => post(`${url}/complete`, expected), "Крок виконано")));
      actions.push(btn("Пропустити", "btn--ghost", (el) => run(el, () => post(`${url}/skip`, expected), "Крок пропущено")));
      actions.push(btn("Завтра", "btn--ghost", (el) => run(el, () => post(`${url}/postpone`, { days: 1 }), "Крок перенесено на завтра")));
      actions.push(btn("Пауза", "btn--ghost", (el) => run(el, () => post(`${url}/pause`), "Послідовність на паузі")));
    }
    if (item.status === "PAUSED") {
      actions.push(btn("Продовжити", "btn--primary", (el) => run(el, () => post(`${url}/resume`), "Послідовність продовжено")));
    }
    actions.push(btn("Зупинити", "btn--ghost", async (el) => {
      const ok = await PS.confirm(`Зупинити «${item.sequence_name}» для цього ліда? Наступні кроки не з'являтимуться в «Мій день».`,
        { title: "Зупинити послідовність", confirmLabel: "Зупинити", danger: true });
      if (ok) await run(el, () => post(`${url}/stop`), "Послідовність зупинено");
    }));
    return [h("div", { class: `sq-card__now${item.is_due ? (overdue ? " is-overdue" : " is-due") : ""}` }, lines),
      h("div", { class: "sq-card__actions" }, actions),
      h("p", { class: "muted small" }, "Запис результату в «Зв'язатися» сам відмічає крок виконаним, якщо він на сьогодні. Відповідь клієнта або зміна статусу зупиняє послідовність.")];
  }

  function enrollBlock(state) {
    if (!state.can_enroll) return [h("p", { class: "muted small" }, state.blocked_reason || "Цього ліда зараз не можна додати в послідовність.")];
    if (!state.sequences.length) {
      return [h("p", { class: "muted small" }, "Немає активних послідовностей. ", h("a", { href: "/leads/sequences" }, "Створити"))];
    }
    const category = S.lead && S.lead.category_id;
    const sorted = [...state.sequences].sort((a, b) => Number(b.category_id === category) - Number(a.category_id === category));
    const select = h("select", { "aria-label": "Послідовність" },
      sorted.map((s) => h("option", { value: s.id }, `${s.name} · ${s.steps} ${s.steps === 1 ? "крок" : s.steps < 5 ? "кроки" : "кроків"}`)));
    const add = btn("Додати", "btn--primary", (el) => run(el, async () => {
      const result = await post(`/api/sequences/${select.value}/enroll`, { business_ids: [leadId] });
      if (!result.enrolled) throw new Error("Лід не додано: він уже в послідовності, має статус-зупинку або «Не контактувати»");
    }, "Лід додано в послідовність"));
    return [h("p", { class: "muted small" }, "Лід не в послідовності. Додай — і кроки з'являтимуться в «Мій день» у свій день."),
      h("div", { class: "sq-card__enroll" }, h("label", { class: "field" }, h("span", {}, "Послідовність"), select), add)];
  }

  function historyBlock(history) {
    if (!history.length) return [];
    return [h("details", { class: "lc-details" }, h("summary", {}, `Попередні (${history.length})`),
      h("ul", { class: "sq-card__history" }, history.map((item) => h("li", {},
        `${item.sequence_name}: ${item.status_label}${item.stop_reason_label ? ` (${item.stop_reason_label})` : ""}`,
        ` · виконано ${item.steps_done} з ${item.steps_total}`,
        item.finished_at ? ` · ${C.whenLabel(item.finished_at)}` : ""))))];
  }

  function render() {
    card.hidden = false;
    if (!meta.sequences) {
      PS.fill(body, h("p", { class: "note note--warning" }, meta.sequences_hint || "Онови базу даних: alembic upgrade head"));
      return;
    }
    const state = S.state;
    if (!state) return;
    if (state.error) { PS.fill(body, h("p", { class: "muted small" }, state.error.message)); return; }
    const parts = state.current ? currentBlock(state.current) : enrollBlock(state);
    PS.fill(body, ...parts, ...historyBlock(state.history || []));
  }

  async function load() {
    if (!meta.sequences) { render(); return; }
    const id = ++S.requestId;
    let state;
    try {
      state = await PS.api(`/api/crm/leads/${leadId}/sequence?tz_offset=${C.tzOffset()}`);
    } catch (error) {
      state = { error };
    }
    if (id !== S.requestId) return;
    S.state = state;
    render();
  }

  document.addEventListener("ps:lead-loaded", (event) => { S.lead = event.detail; load(); });
})();
