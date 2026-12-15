/* Demo Studio 2.0, stage 7: «Створити демо» in one click — the template is picked by deterministic
   rules (or by hand), the lead's data is transferred, the editor opens with a ready preview.
   Questions are asked only when needed: no template fits the lead (pick one) or the lead already
   has demos (open one, or confirm a NEW demo — an existing demo is never overwritten).
   Used by the lead card and Demo Studio: window.PS.smartDemo. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const API = "/api/demo-studio/library";

  function ask(title, text, actions) {
    const dialog = h("dialog", { class: "dialog sd-dialog", "aria-labelledby": "sd-title" });
    const close = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
    close.addEventListener("click", () => dialog.close());
    dialog.append(h("div", { class: "form" }, h("h2", { id: "sd-title" }, title), h("p", { class: "dialog__lead" }, text),
      h("div", { class: "form__actions sd-actions" }, ...actions.map(({ label, hint, sub, primary, run }) => {
        const button = h("button", { type: "button", class: `btn ${primary ? "btn--primary" : "btn--ghost"} btn--text${sub ? " sd-option" : ""}`,
          title: hint || null }, h("span", {}, label), sub ? h("small", { class: "muted" }, sub) : null);
        button.addEventListener("click", () => { dialog.close(); run(); });
        return button;
      }), close)));
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
    return dialog;
  }

  function recommendation(businessId) {
    return PS.api(`${API}/recommendation?business_id=${encodeURIComponent(businessId)}`);
  }

  /* One click. template: a manual choice (null = the recommendation). */
  async function start(businessId, { template = null, confirmNew = false, button = null } = {}) {
    if (button) { button.disabled = true; button.classList.add("is-loading"); }
    try {
      const created = await PS.api(`${API}/smart-demos`, { method: "POST",
        body: JSON.stringify({ business_id: businessId, template, confirm_new: confirmNew }) });
      window.location.href = `/demo-studio/${created.demo.id}`;
      return;
    } catch (error) {
      if (error.code === "demo_exists" && error.details) {
        const latest = error.details.demos[0];
        ask("У ліда вже є демо", `${error.message} Останнє: «${latest.title}».`, [
          { label: "Відкрити наявне", primary: true, run: () => { window.location.href = `/demo-studio/${latest.id}`; } },
          { label: "Створити нове демо", hint: "Наявні демо залишаться без змін", run: () => start(businessId, { template, confirmNew: true, button }) },
        ]);
      } else if (error.code === "template_choice_needed" && error.details) {
        ask("Оберіть шаблон", error.message, error.details.options.map((o) => ({
          label: o.title, sub: o.for, hint: `${o.title} ${o.version}: ${o.tagline}`,
          run: () => start(businessId, { template: o.id, confirmNew, button }),
        })));
      } else {
        PS.toast(error.message, "error");
      }
    } finally {
      if (button) { button.disabled = false; button.classList.remove("is-loading"); }
    }
  }

  /* «Шаблон: [Рекомендовано: … ▾]» + the reason; returns { select } (value "" = the recommendation). */
  function picker(rec) {
    const select = h("select", { name: "smart-template", "aria-label": "Шаблон демо" },
      h("option", { value: "" }, rec.template ? `Рекомендовано: ${rec.options.find((o) => o.id === rec.template).title}` : "Оберіть під час створення"),
      ...rec.options.map((o) => h("option", { value: o.id }, `${o.title} — ${o.for}`)));
    const reason = h("p", { class: "small muted sd-reason" }, rec.reason);
    select.addEventListener("change", () => {
      const picked = rec.options.find((o) => o.id === select.value);
      reason.textContent = picked ? `Обрано вручну: ${picked.title} (${picked.for}). ${rec.template ? "" : rec.reason}`.trim() : rec.reason;
    });
    return { select, reason };
  }

  PS.smartDemo = { start, recommendation, picker };
})();
