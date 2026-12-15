/* Leads list (stage 11.5): demo sites for the selected leads. The selection is sent in chunks
   of 25 (the server takes at most 50 per request) with progress and "Stop"; leads that already
   have a demo or asked not to be contacted are skipped by the server. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const button = document.getElementById("ld-bulk-demo");
  if (!button || !C) return;

  const CHUNK = 25;
  let ids = [];
  let designs = [{ key: "apple_glass", label: "Apple Glass" }];

  const refresh = () => { button.disabled = !ids.length; };

  async function loadDesigns() {
    try {
      const items = await PS.api("/api/demo-studio/designs");
      if (Array.isArray(items) && items.length) designs = items.map((d) => ({ key: d.key, label: d.label }));
    } catch (_) {
      /* the default design is enough */
    }
  }

  function openDialog() {
    if (!ids.length) return;
    const selected = [...ids];
    const design = h("select", { "aria-label": "Дизайн" }, designs.map((d) => h("option", { value: d.key }, d.label)));
    const skip = h("input", { type: "checkbox", checked: true });
    const bar = h("span", { style: "width:0%" });
    const progress = h("div", { class: "sl-progress", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(selected.length), "aria-valuenow": "0", hidden: true }, bar);
    const status = h("p", { class: "small", "aria-live": "polite" });
    const start = h("button", { type: "submit", class: "btn btn--primary btn--text" }, h("span", {}, "Створити"));
    const close = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
    const form = h("form", { class: "form", method: "dialog" },
      h("h2", {}, "Демо-сайти для вибраних"),
      h("p", { class: "dialog__lead" }, `Вибрано лідів: ${PS.formatNumber(selected.length)}. Для кожного буде згенеровано окреме демо з даних картки (картка й CRM-статус не змінюються).`),
      h("label", { class: "field" }, h("span", {}, "Дизайн"), design),
      h("label", { class: "check small" }, skip, h("span", {}, "Пропускати лідів, у яких уже є демо")),
      progress, status, h("div", { class: "form__actions" }, start, close));
    const dialog = h("dialog", { class: "dialog" }, form);
    let running = false;
    let stopped = false;
    const total = { created: 0, skipped_existing: 0, skipped_dnc: 0, skipped_missing: 0, failed: 0, errors: [] };

    const summary = () => {
      const parts = [`Створено: ${PS.formatNumber(total.created)}`];
      if (total.skipped_existing) parts.push(`уже з демо: ${PS.formatNumber(total.skipped_existing)}`);
      if (total.skipped_dnc) parts.push(`«Не контактувати»: ${PS.formatNumber(total.skipped_dnc)}`);
      if (total.skipped_missing) parts.push(`не знайдено: ${PS.formatNumber(total.skipped_missing)}`);
      if (total.failed) parts.push(`помилок: ${PS.formatNumber(total.failed)}`);
      return parts.join(" · ");
    };

    async function run(event) {
      event.preventDefault();
      if (running) return;
      running = true;
      start.disabled = true;
      design.disabled = true;
      skip.disabled = true;
      close.querySelector("span").textContent = "Зупинити";
      progress.hidden = false;
      let done = 0;
      for (let i = 0; i < selected.length && !stopped; i += CHUNK) {
        const chunk = selected.slice(i, i + CHUNK);
        try {
          const result = await PS.api("/api/demo-studio/bulk", { method: "POST", body: JSON.stringify({ business_ids: chunk, design: design.value, skip_existing: skip.checked }) });
          for (const key of ["created", "skipped_existing", "skipped_dnc", "skipped_missing", "failed"]) total[key] += result[key] || 0;
          total.errors.push(...(result.errors || []));
        } catch (error) {
          total.failed += chunk.length;
          total.errors.push(error.message);
          if (error.status === 503) break;
        }
        done += chunk.length;
        bar.style.width = `${Math.round((done / selected.length) * 100)}%`;
        progress.setAttribute("aria-valuenow", String(done));
        status.textContent = `Оброблено ${PS.formatNumber(done)} з ${PS.formatNumber(selected.length)}. ${summary()}`;
      }
      running = false;
      status.textContent = `${stopped ? "Зупинено. " : "Готово. "}${summary()}${total.errors.length ? `. ${total.errors.slice(0, 3).join("; ")}` : ""}`;
      close.querySelector("span").textContent = "Закрити";
      if (total.created) {
        form.querySelector(".form__actions").prepend(h("a", { class: "btn btn--primary btn--text", href: "/demo-studio" }, h("span", {}, "Відкрити Demo Studio")));
      }
      PS.toast(summary(), total.created ? "success" : "info");
    }

    form.addEventListener("submit", run);
    close.addEventListener("click", () => {
      if (running) { stopped = true; close.disabled = true; status.textContent = "Зупиняю після поточної частини…"; return; }
      dialog.close();
    });
    dialog.addEventListener("cancel", (event) => { if (running) event.preventDefault(); });
    dialog.addEventListener("close", () => dialog.remove());
    document.body.append(dialog);
    dialog.showModal();
  }

  document.addEventListener("ps:leads-selection", (event) => { ids = (event.detail && event.detail.ids) || []; refresh(); });
  button.addEventListener("click", openDialog);
  loadDesigns();
})();
