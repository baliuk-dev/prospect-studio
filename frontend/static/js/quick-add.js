/* Quick add lead (stage 11.2): a small dialog available on every page (topbar "+ Лід",
   Ctrl+K action "Швидко додати лід", Alt+N). Uses POST /api/crm/leads: a possible duplicate
   is shown with links and is created only after "Додати все одно". textContent only. */
(() => {
  "use strict";

  const PS = window.PS;
  if (!PS) return;

  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    Object.entries(props || {}).forEach(([name, value]) => {
      if (value === null || value === undefined || value === false) return;
      if (name === "class") node.className = value;
      else if (name.startsWith("on") && typeof value === "function") node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? "" : String(value));
    });
    children.flat().forEach((child) => {
      if (child === null || child === undefined || child === false) return;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  let dialog = null;
  let form = null;
  let dups = null;
  let done = null;
  let save = null;
  let force = false;
  let categoriesLoaded = false;

  function field(label, input) {
    return el("label", { class: "field" }, el("span", {}, label), input);
  }

  function build() {
    const category = el("select", { name: "category_id" }, el("option", { value: "" }, "Без категорії"));
    save = el("button", { type: "submit", class: "btn btn--primary btn--text" }, el("span", {}, "Додати"));
    dups = el("div", { class: "note note--warning", hidden: true });
    done = el("div", { class: "note qa-done", hidden: true });
    form = el("form", { class: "form", novalidate: true },
      el("h2", {}, "Швидко додати лід"),
      el("p", { class: "dialog__lead" }, "Обов'язкова лише назва. Якщо схожий бізнес уже є в базі, буде показано посилання на нього."),
      field("Назва *", el("input", { type: "text", name: "name", maxlength: 255, required: true, autocomplete: "off" })),
      el("div", { class: "grid grid--two" },
        field("Телефон", el("input", { type: "tel", name: "phone", maxlength: 100, placeholder: "067 123 45 67" })),
        field("Місто", el("input", { type: "text", name: "city_name", maxlength: 255 }))),
      field("Категорія", category),
      field("Нотатка", el("textarea", { class: "is-plain", name: "note", rows: 2, maxlength: 5000 })),
      dups, done,
      el("div", { class: "form__actions" }, save,
        el("button", { type: "button", class: "btn btn--ghost btn--text", onclick: () => dialog.close() }, el("span", {}, "Закрити"))));
    form.addEventListener("submit", submit);
    form.addEventListener("input", () => {
      if (force) { force = false; dups.hidden = true; save.firstChild.textContent = "Додати"; }
    });
    dialog = el("dialog", { class: "dialog", id: "qa-dialog", "aria-label": "Швидко додати лід" }, form);
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    document.body.append(dialog);
  }

  async function loadCategories() {
    if (categoriesLoaded) return;
    categoriesLoaded = true;
    try {
      const items = await PS.api("/api/categories");
      const select = form.elements.category_id;
      items.forEach((cat) => select.append(el("option", { value: String(cat.id) }, cat.name_uk)));
    } catch (_) { categoriesLoaded = false; }
  }

  function reset() {
    form.reset();
    force = false;
    dups.hidden = true;
    done.hidden = true;
    save.firstChild.textContent = "Додати";
  }

  function open() {
    if (!dialog) build();
    reset();
    loadCategories();
    if (!dialog.open) dialog.showModal();
    form.elements.name.focus();
  }

  function showDuplicates(details) {
    const list = (details && details.duplicates) || [];
    dups.replaceChildren(
      el("p", {}, el("strong", {}, "Схожий бізнес уже є в базі:")),
      el("ul", { class: "dialog__dups" }, list.map((d) => el("li", {},
        el("a", { href: `/leads/${d.id}`, target: "_blank", rel: "noopener" }, `#${d.id} ${d.name}`),
        d.city_name ? ` · ${d.city_name}` : ""))),
      el("p", {}, "Якщо це інший бізнес, натисни «Додати все одно»."));
    dups.hidden = false;
    force = true;
    save.firstChild.textContent = "Додати все одно";
  }

  async function submit(event) {
    event.preventDefault();
    const f = form.elements;
    const body = {
      name: f.name.value.trim(), phone: f.phone.value, city_name: f.city_name.value, note: f.note.value,
      category_id: f.category_id.value ? Number(f.category_id.value) : null, force,
    };
    if (!body.name) { PS.toast("Вкажи назву бізнесу", "error"); f.name.focus(); return; }
    save.disabled = true;
    try {
      const lead = await PS.api("/api/crm/leads", { method: "POST", body: JSON.stringify(body) });
      reset();
      done.replaceChildren(`«${lead.name}» додано. `,
        el("a", { href: `/leads/${lead.id}` }, "Відкрити картку"), " · можна додати наступний.");
      done.hidden = false;
      f.name.focus();
      window.dispatchEvent(new CustomEvent("ps:lead-created", { detail: { id: lead.id } }));
    } catch (error) {
      if (error.code === "possible_duplicate") showDuplicates(error.details);
      else PS.toast(error.message, "error");
    } finally {
      save.disabled = false;
    }
  }

  document.querySelectorAll("[data-quick-add]").forEach((button) => button.addEventListener("click", open));
  window.addEventListener("ps:quick-add", open);
  document.addEventListener("keydown", (event) => {
    if (event.altKey && !event.ctrlKey && !event.metaKey && (event.key === "n" || event.key === "N" || event.code === "KeyN")) {
      event.preventDefault();
      open();
    }
  });
  if (window.location.hash === "#quick-add") {
    history.replaceState(null, "", window.location.pathname + window.location.search);
    open();
  }
  PS.quickAdd = open;
})();
