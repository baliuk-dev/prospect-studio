/* Settings → Arguments (stage 11.3): selling points and answers to objections per niche. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const root = document.getElementById("ar-root");
  if (!root || root.hidden) return;

  const $ = (id) => document.getElementById(id);
  const meta = JSON.parse($("crm-meta").textContent || "{}");
  const els = {
    list: $("ar-list"), count: $("ar-count"), filter: $("ar-filter"), add: $("ar-new"), form: $("ar-form"),
    category: $("ar-category"), cancel: $("ar-cancel"), titleLabel: $("ar-title-label"), bodyLabel: $("ar-body-label"),
  };
  let items = [];
  let editing = null;

  (meta.categories || []).forEach((c) => {
    els.filter.append(h("option", { value: c.id }, c.name));
    els.category.append(h("option", { value: c.id }, c.name));
  });

  async function load() {
    try {
      const value = els.filter.value;
      const params = value && value !== "common" ? `?category_id=${encodeURIComponent(value)}&only_category=true` : "";
      items = await PS.api(`/api/comms/arguments${params}`);
      if (value === "common") items = items.filter((item) => item.category_id === null);
      render();
    } catch (error) {
      PS.fill(els.list, h("p", { class: "muted small" }, error.message));
    }
  }

  function card(item) {
    const objection = item.kind === "OBJECTION";
    return h("li", { class: `cm-item${item.is_active ? "" : " is-off"}` },
      h("div", { class: "cm-item__head" },
        h("strong", {}, objection ? `«${item.title}»` : item.title),
        h("span", { class: `badge ${objection ? "badge--warning" : "badge--success"}` }, objection ? "Заперечення" : "Аргумент"),
        item.is_active ? null : h("span", { class: "badge badge--muted" }, "Прихований"),
        h("span", { class: "cm-item__actions" },
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => open(item) }, h("span", {}, "Змінити")),
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger", onclick: () => remove(item) }, h("span", {}, "Видалити")))),
      h("p", { class: "cm-item__body" }, objection ? `Відповідь: ${item.body}` : item.body));
  }

  function render() {
    els.count.textContent = items.length ? String(items.length) : "";
    if (!items.length) {
      PS.fill(els.list, h("p", { class: "muted small" }, "Тут ще порожньо. «Додати» — новий аргумент або заперечення."));
      return;
    }
    const groups = new Map();
    items.forEach((item) => {
      const key = item.category_name || "Загальні (для всіх ніш)";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    });
    PS.fill(els.list, [...groups.entries()].map(([name, list]) => h("section", { class: "cm-group" },
      h("h3", { class: "lf-sub" }, name), h("ul", { class: "cm-list" }, list.map(card)))));
  }

  function labels() {
    const objection = els.form.elements.kind.value === "OBJECTION";
    els.titleLabel.textContent = objection ? "Що каже клієнт" : "Аргумент";
    els.bodyLabel.textContent = objection ? "Як відповісти" : "Як сказати";
  }

  function open(item) {
    editing = item || null;
    const f = els.form.elements;
    f.kind.value = editing ? editing.kind : "ARGUMENT";
    els.category.value = editing && editing.category_id ? String(editing.category_id)
      : (els.filter.value && els.filter.value !== "common" ? els.filter.value : "");
    f.title.value = editing ? editing.title : "";
    f.body.value = editing ? editing.body : "";
    f.is_active.checked = editing ? editing.is_active : true;
    labels();
    els.form.hidden = false;
    f.title.focus();
  }

  async function save(event) {
    event.preventDefault();
    const f = els.form.elements;
    const body = { kind: f.kind.value, category_id: els.category.value ? Number(els.category.value) : null,
      title: f.title.value.trim(), body: f.body.value.trim(), is_active: f.is_active.checked };
    if (!body.title || !body.body) { PS.toast("Заповни обидва поля", "error"); return; }
    const button = els.form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      if (editing) await PS.api(`/api/comms/arguments/${editing.id}`, { method: "PATCH", body: JSON.stringify(body) });
      else await PS.api("/api/comms/arguments", { method: "POST", body: JSON.stringify(body) });
      PS.toast("Збережено", "success");
      els.form.hidden = true;
      editing = null;
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  async function remove(item) {
    if (!(await PS.confirm(`«${item.title}» буде видалено з бібліотеки.`, { title: "Видалити?", confirmLabel: "Видалити", danger: true }))) return;
    try {
      await PS.api(`/api/comms/arguments/${item.id}`, { method: "DELETE" });
      PS.toast("Видалено", "success");
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  els.filter.addEventListener("change", load);
  els.add.addEventListener("click", () => open(null));
  els.cancel.addEventListener("click", () => { els.form.hidden = true; editing = null; });
  els.form.addEventListener("submit", save);
  els.form.elements.kind.addEventListener("change", labels);
  load();
})();
