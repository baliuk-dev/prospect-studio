/* Lead card (stage 12.4): «Шлях продажу» — seven steps of the sale from the stored facts only
   (GET /api/crm/leads/{id}/progress) and the next action with one button.
   Read only: the stepper never changes the CRM status or anything else; every button either
   opens a page or a part of this card (the person then acts there). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const box = $("lc-progress");
  if (!root || !box) return;

  const leadId = Number(root.dataset.businessId);
  const MARK = { done: "✓", probable: "≈", lost: "✕" };
  let requestId = 0;
  let data = null;
  let lastLoad = 0;

  function stepItem(step, index) {
    const evidence = step.evidence || "";
    return h("li", {
      class: "wf-step", "data-state": step.state, "data-key": step.key,
      "aria-current": step.current ? "step" : null,
      title: evidence ? `${step.label} — ${step.state_label}: ${evidence}` : `${step.label} — ${step.state_label}`,
    },
    h("span", { class: "wf-step__dot", "aria-hidden": "true" }, MARK[step.state] || String(index + 1)),
    h("span", { class: "wf-step__body" },
      h("span", { class: "wf-step__label" }, step.label),
      h("span", { class: "wf-step__state" }, step.state_label, step.current ? h("span", { class: "wf-step__now" }, " · зараз") : null),
      evidence ? h("span", { class: "wf-step__evidence" }, evidence) : null));
  }

  function focusSoon(element) {
    if (!element) return;
    requestAnimationFrame(() => {
      element.scrollIntoView({ block: "center", behavior: "smooth" });
      element.focus({ preventScroll: true });
    });
  }

  /* The card's own parts: the actions run only after this click and only open a form. */
  function runAction(action) {
    const comms = PS.crm && PS.crm.meta && PS.crm.meta.comms;
    if (action.action === "connect" || action.action === "send_demo") {
      if (!comms) { PS.toast("Модуль комунікацій недоступний: онови базу даних", "error"); return; }
      document.dispatchEvent(new CustomEvent("ps:comms-recommended",
        { detail: { intent: action.intent || null, demoId: action.demo_id || null } }));
      return;
    }
    if (action.action === "log_result") {
      if (comms) {
        document.dispatchEvent(new CustomEvent("ps:comms-log", { detail: { direction: "INBOUND" } }));
      } else {
        const add = $("lc-int-add");
        if (add) add.open = true;
        focusSoon(add && add.querySelector("textarea"));
      }
      return;
    }
    if (action.action === "plan") {
      const input = document.querySelector("#lc-rem-form input[name='text']");
      if (input && !input.value && action.proposal_id) input.value = "Нагадати про КП: чи переглянув клієнт пропозицію";
      focusSoon(input);
      return;
    }
    if (action.action === "reminders") {
      const card = $("lc-reminders-card");
      if (card) requestAnimationFrame(() => card.scrollIntoView({ block: "start", behavior: "smooth" }));
    }
  }

  function nextBox(action) {
    if (!action) return null;
    let button = null;
    if (action.button && action.href) {
      button = h("a", { class: "btn btn--primary btn--sm btn--text", href: action.href, id: "wf-next-btn" }, h("span", {}, action.button));
    } else if (action.button) {
      button = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", id: "wf-next-btn", onclick: () => runAction(action) },
        h("span", {}, action.button));
    }
    return h("div", { class: `wf-next${action.action === "none" ? " is-quiet" : ""}`, "data-action": action.action },
      h("div", { class: "wf-next__text" },
        h("span", { class: "wf-next__label" }, "Наступна дія"),
        h("strong", { class: "wf-next__title" }, action.label),
        action.reason ? h("span", { class: "wf-next__reason" }, action.reason) : null),
      button);
  }

  function render() {
    const done = data.steps.filter((s) => s.state === "done").length;
    const closed = data.closed === "won" ? " · угоду закрито" : data.closed ? " · відмова" : "";
    PS.fill(box,
      h("div", { class: "wf-progress__head" },
        h("h2", { class: "card__title", id: "wf-progress-title" }, "Шлях продажу"),
        h("span", { class: "wf-progress__count muted small" }, `Підтверджено ${done} з ${data.steps.length}${closed}`),
        h("span", { class: "wf-progress__note muted small" }, "Лише за записаними фактами · CRM-статус не змінюється автоматично")),
      nextBox(data.next_action),  // first: visible without scrolling even on 1366×768
      h("ol", { class: "wf-steps", "aria-label": "Етапи продажу" }, data.steps.map(stepItem)));
  }

  async function load(force = false) {
    if (!force && Date.now() - lastLoad < 600) return;  // ps:lead-loaded and ps:outcome-logged together
    lastLoad = Date.now();
    const id = ++requestId;
    box.hidden = false;
    box.setAttribute("aria-busy", "true");
    if (!data) PS.fill(box, h("h2", { class: "card__title", id: "wf-progress-title" }, "Шлях продажу"), h("p", { class: "muted small" }, "Завантаження…"));
    try {
      const fresh = await PS.api(`/api/crm/leads/${leadId}/progress`);
      if (id !== requestId) return;
      data = fresh;
      render();
    } catch (error) {
      if (id !== requestId) return;
      if (error.status === 404) { box.hidden = true; return; }
      PS.fill(box, h("h2", { class: "card__title", id: "wf-progress-title" }, "Шлях продажу"),
        h("p", { class: "note note--warning" }, `Не вдалося завантажити етапи: ${error.message}`),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => load(true) }, h("span", {}, "Спробувати ще раз")));
    } finally {
      if (id === requestId) box.removeAttribute("aria-busy");
    }
  }

  document.addEventListener("ps:lead-loaded", () => load(true));
  document.addEventListener("ps:outcome-logged", () => load());
  document.addEventListener("ps:lead-progress-refresh", () => load(true));
  /* Back from the proposal / demo page in another tab: the facts may have changed there. */
  document.addEventListener("visibilitychange", () => { if (!document.hidden && data) load(); });
})();
