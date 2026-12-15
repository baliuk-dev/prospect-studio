/* Settings → Templates (stage 11.3): message templates with {{variables}}, live check on sample data. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const root = document.getElementById("cm-templates");
  if (!root || root.hidden) return;

  const $ = (id) => document.getElementById(id);
  const meta = JSON.parse($("crm-meta").textContent || "{}");
  const CHANNEL = Object.fromEntries((meta.template_channels || []).map((c) => [c.key, c.label]));
  const els = {
    list: $("cm-list"), count: $("cm-count"), filter: $("cm-filter-channel"), add: $("cm-new"),
    editor: $("cm-editor"), title: $("cm-editor-title"), form: $("cm-form"), channel: $("cm-channel"),
    category: $("cm-category"), subjectField: $("cm-subject-field"), body: $("cm-body"), vars: $("cm-vars"),
    errors: $("cm-errors"), preview: $("cm-preview"), previewSubject: $("cm-preview-subject"),
    missing: $("cm-missing"), cancel: $("cm-cancel"),
  };
  let templates = [];
  let editing = null;  /* the template being edited, null = a new one */
  let variables = [];
  let lastFocus = els.body;

  const option = (value, label, selected) => h("option", { value, selected: String(value) === String(selected) }, label);

  function fillSelects() {
    (meta.template_channels || []).forEach((c) => {
      els.filter.append(option(c.key, c.label));
      els.channel.append(option(c.key, c.label));
    });
    (meta.categories || []).forEach((c) => els.category.append(option(c.id, c.name)));
  }

  async function load() {
    try {
      const params = els.filter.value ? `?channel=${encodeURIComponent(els.filter.value)}` : "";
      templates = await PS.api(`/api/comms/templates${params}`);
      render();
    } catch (error) {
      PS.fill(els.list, h("li", { class: "muted small" }, error.message));
    }
  }

  function render() {
    els.count.textContent = templates.length ? String(templates.length) : "";
    if (!templates.length) {
      PS.fill(els.list, h("li", { class: "muted small" }, "Шаблонів ще немає. Створи перший — «Новий шаблон»."));
      return;
    }
    PS.fill(els.list, templates.map((t) => h("li", { class: `cm-item${t.is_active ? "" : " is-off"}` },
      h("div", { class: "cm-item__head" },
        h("strong", {}, t.name),
        h("span", { class: "badge badge--muted" }, CHANNEL[t.channel] || t.channel),
        t.category_name ? h("span", { class: "badge" }, t.category_name) : null,
        t.is_active ? null : h("span", { class: "badge badge--warning" }, "Прихований"),
        h("span", { class: "muted small" }, t.usage_count ? `використано ${PS.formatNumber(t.usage_count)}` : "ще не використовувався"),
        h("span", { class: "cm-item__actions" },
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => open(t) }, h("span", {}, "Змінити")),
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger", onclick: () => remove(t) }, h("span", {}, "Видалити")))),
      t.subject ? h("p", { class: "cm-item__subject" }, `Тема: ${t.subject}`) : null,
      h("p", { class: "cm-item__body" }, t.body))));
  }

  function renderVars() {
    const groups = [["lead", "З картки ліда"], ["profile", "З профілю"]];
    PS.fill(els.vars, groups.map(([group, label]) => h("div", { class: "cm-vars__group" },
      h("span", { class: "muted small" }, label),
      variables.filter((v) => v.group === group).map((v) => h("button", {
        type: "button", class: "cm-var", title: `${v.label}. Немає значення → ${v.hint}`,
        onclick: () => insert(`{{${v.key}}}`),
      }, v.label)))));
  }

  function insert(text) {
    const target = lastFocus && lastFocus.form === els.form ? lastFocus : els.body;
    const start = target.selectionStart ?? target.value.length;
    const end = target.selectionEnd ?? target.value.length;
    target.value = target.value.slice(0, start) + text + target.value.slice(end);
    target.focus();
    target.selectionStart = target.selectionEnd = start + text.length;
    check();
  }

  const isEmail = () => els.channel.value === "EMAIL";

  function open(template) {
    editing = template || null;
    const f = els.form.elements;
    els.title.textContent = editing ? `Шаблон «${editing.name}»` : "Новий шаблон";
    f.name.value = editing ? editing.name : "";
    els.channel.value = editing ? editing.channel : "ANY";
    els.category.value = editing && editing.category_id ? String(editing.category_id) : "";
    f.subject.value = editing && editing.subject ? editing.subject : "";
    f.body.value = editing ? editing.body : "";
    f.is_active.checked = editing ? editing.is_active : true;
    els.subjectField.hidden = !isEmail();
    els.editor.hidden = false;
    els.editor.scrollIntoView({ block: "start", behavior: "smooth" });
    f.name.focus();
    check();
  }

  function close() {
    els.editor.hidden = true;
    editing = null;
  }

  const check = PS.debounce(async () => {
    const f = els.form.elements;
    try {
      const result = await PS.api("/api/comms/templates/check", { method: "POST", body: JSON.stringify({
        body: f.body.value, subject: isEmail() ? f.subject.value : null }) });
      els.errors.hidden = !result.errors.length;
      PS.fill(els.errors, result.errors.map((e) => h("li", {}, e)));
      els.preview.textContent = result.preview || "—";
      els.previewSubject.hidden = !result.subject_preview;
      els.previewSubject.textContent = result.subject_preview ? `Тема: ${result.subject_preview}` : "";
      els.missing.hidden = !result.missing.length;
      els.missing.textContent = result.missing.length
        ? `Немає значень у профілі: ${result.missing.map((m) => m.label).join(", ")}. У картці ліда такий шаблон не буде готовий, доки їх не заповниш.`
        : "";
    } catch (error) {
      els.errors.hidden = false;
      PS.fill(els.errors, h("li", {}, error.message));
    }
  }, 250);

  async function save(event) {
    event.preventDefault();
    const f = els.form.elements;
    const body = {
      name: f.name.value.trim(), channel: els.channel.value, body: f.body.value,
      category_id: els.category.value ? Number(els.category.value) : null,
      subject: isEmail() ? (f.subject.value.trim() || null) : null, is_active: f.is_active.checked,
    };
    if (!body.name) { PS.toast("Вкажи назву шаблону", "error"); f.name.focus(); return; }
    if (!body.body.trim()) { PS.toast("Текст шаблону не може бути порожнім", "error"); f.body.focus(); return; }
    const button = els.form.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      if (editing) await PS.api(`/api/comms/templates/${editing.id}`, { method: "PATCH", body: JSON.stringify(body) });
      else await PS.api("/api/comms/templates", { method: "POST", body: JSON.stringify(body) });
      PS.toast("Шаблон збережено", "success");
      close();
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  async function remove(template) {
    if (!(await PS.confirm(`Шаблон «${template.name}» буде видалено. Записи в історії лідів, зроблені з ним, залишаться.`,
      { title: "Видалити шаблон?", confirmLabel: "Видалити", danger: true }))) return;
    try {
      await PS.api(`/api/comms/templates/${template.id}`, { method: "DELETE" });
      PS.toast("Шаблон видалено", "success");
      if (editing && editing.id === template.id) close();
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  fillSelects();
  els.filter.addEventListener("change", load);
  els.add.addEventListener("click", () => open(null));
  els.cancel.addEventListener("click", close);
  els.form.addEventListener("submit", save);
  els.channel.addEventListener("change", () => { els.subjectField.hidden = !isEmail(); check(); });
  els.form.addEventListener("input", check);
  els.form.addEventListener("focusin", (event) => {
    if (event.target === els.body || event.target === els.form.elements.subject) lastFocus = event.target;
  });
  PS.api("/api/comms/variables").then((list) => { variables = list; renderVars(); }).catch(() => {});
  load();
})();
