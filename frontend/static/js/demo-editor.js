/* Demo Studio editor (stages 9-10): sections, design, business data and photos of one
   demo; visual editing in the preview, undo / redo, version history, client mode, the
   client link and the ZIP export.

   The browser edits a copy of site_spec and posts it back: the server validates it,
   renders the preview (an isolated iframe: sandbox without allow-same-origin, its own
   strict CSP), adds sections and switches designs. Saving names the revision it started
   from, so a save never silently overwrites a newer one (409). Forms are built from the
   server catalog (field descriptors); user text only ever goes into value / textContent.

   Visual editing: the preview (editor.js inside the frame) reports clicks and inline text
   edits by postMessage with "<section>:<path>" names; PSModel checks every path against
   the catalog before the spec changes. Every change is a step of PSHistory (undo/redo,
   typing in one field within 1.2 s is one step). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const D = PS.demo;
  const crm = PS.crm;
  const $ = (id) => document.getElementById(id);

  const root = $("de-root");
  if (!root) return;

  const ID = Number(root.dataset.demoId);
  const API = `/api/demo-studio/demos/${ID}`;
  const DEVICES = { desktop: 1280, tablet: 820, mobile: 390 };
  const DEVICE_ICONS = { desktop: "desktop", tablet: "tablet", mobile: "mobile" };
  const SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox";
  const CLIENT_WIDTHS = { desktop: 0, tablet: 820, mobile: 390 };
  const VISUAL_KEY = "ps.demo.visual";
  const M = window.PSModel;

  function readVisual() {
    try { return window.localStorage.getItem(VISUAL_KEY) !== "0"; } catch (_) { return true; }
  }

  const S = {
    demo: null, spec: null, saved: "", revision: 0, catalog: null, types: {}, assets: [],
    tab: "sections", open: null, device: "desktop", scale: 1, scrollY: 0, seq: 0,
    saving: false, current: null, pending: null, scrollToAfter: null,
    // stage 10
    visual: readVisual(), inline: null, deferred: null, focusPath: "", trash: [],
    versions: null, versionsLoading: false, share: null, shareError: "", client: null,
  };
  const history = new window.PSHistory.History({ limit: 50, windowMs: 1200 });
  const groupIds = new WeakMap();
  let groupSeq = 0;

  const stage = $("de-stage");
  const saveBtn = $("de-save");
  const statusEl = $("de-status");
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const dirty = () => S.spec !== null && JSON.stringify(S.spec) !== S.saved;

  /* ---------- status, change tracking ---------- */

  function updateStatus(text) {
    const isDirty = dirty();
    saveBtn.disabled = S.saving || !isDirty;
    statusEl.className = `de-status${isDirty ? " is-dirty" : ""}`;
    statusEl.textContent = text || (S.saving ? "Збереження…" : isDirty ? "Є незбережені зміни" : "Усі зміни збережено");
  }

  const schedulePreview = PS.debounce(() => refreshPreview({ settle: true }), 450);

  /* ---------- undo / redo ---------- */

  // Changes made in one form control belong to one group (one undo step while typing).
  function groupKey() {
    const el = document.activeElement;
    if (!el || !root.contains(el) || !el.matches("input, textarea, select")) return null;
    if (!groupIds.has(el)) { groupSeq += 1; groupIds.set(el, `el${groupSeq}`); }
    return groupIds.get(el);
  }

  function track(key) {
    if (!S.spec) return;
    history.record(JSON.stringify(S.spec), key === undefined ? groupKey() : key);
    updateUndo();
  }

  function updateUndo() {
    $("de-undo").disabled = !S.spec || !history.canUndo();
    $("de-redo").disabled = !S.spec || !history.canRedo();
  }

  function applyHistory(state) {
    if (state === null || !S.spec) return;
    S.spec = JSON.parse(state);
    S.inline = null;
    if (S.open && !S.spec.sections.some((s) => s.id === S.open)) S.open = null;
    renderAll();
    if (S.tab === "history") renderHistory();
    updateStatus();
    updateUndo();
    refreshPreview({ settle: true });
  }

  const undo = () => applyHistory(history.undo());
  const redo = () => applyHistory(history.redo());

  function changed(options = {}) {
    track(Object.prototype.hasOwnProperty.call(options, "group") ? options.group : undefined);
    updateStatus();
    if (options.sections) renderSections();
    if (options.preview !== false) schedulePreview();
  }

  function renumber() {
    S.spec.sections.forEach((section, index) => { section.order = index + 1; });
  }

  /* ---------- small form builders ---------- */

  function iconButton(name, label, onClick, extra = {}) {
    const button = h("button", { type: "button", class: `de-icon-btn${extra.class ? ` ${extra.class}` : ""}`, title: label, "aria-label": label, disabled: extra.disabled }, D.icon(name, 16));
    button.addEventListener("click", onClick);
    return button;
  }

  function textInput({ label, value, max, placeholder, multiline, hint, onInput, type, required }) {
    const input = h(multiline ? "textarea" : "input", {
      type: multiline ? null : (type || "text"), maxlength: max || null, rows: multiline ? 3 : null,
      placeholder: placeholder || null, class: multiline ? "is-plain" : null, required: required || null,
    });
    input.value = value === null || value === undefined ? "" : String(value);
    const counter = max ? h("span", { class: "de-count faint" }) : null;
    const count = () => { if (counter) counter.textContent = `${input.value.length}/${max}`; };
    count();
    input.addEventListener("input", () => { count(); onInput(input.value); });
    return h("label", { class: "field" }, h("span", { class: "de-label" }, h("span", {}, label), counter), input,
      hint ? h("small", { class: "faint" }, hint) : null);
  }

  function checkInput(label, value, onChange) {
    const input = h("input", { type: "checkbox" });
    input.checked = Boolean(value);
    input.addEventListener("change", () => onChange(input.checked));
    return h("label", { class: "check small" }, input, h("span", {}, label));
  }

  function selectInput(label, options, value, onChange) {
    const select = h("select", {}, options.map((option) =>
      h("option", { value: String(option.key), selected: String(option.key) === String(value) }, option.label)));
    select.addEventListener("change", () => {
      const picked = options.find((option) => String(option.key) === select.value);
      onChange(picked ? picked.key : select.value);
    });
    return h("label", { class: "field" }, h("span", {}, label), select);
  }

  function group(title, ...children) {
    return h("section", { class: "de-group" }, title ? h("h3", { class: "de-group__title" }, title) : null, ...children);
  }

  /* Stage 7: a demo made from a lead in one click — why this template, what came from where, what is missing. */
  function autofillGroup(auto) {
    if (!auto) return null;
    const SOURCES = { crm: "картка ліда", category: "категорія CRM", osm: "OpenStreetMap" };
    return group("Дані з ліда",
      h("p", { class: "small", id: "de-autofill-reason" }, auto.choice.reason),
      h("p", { class: "small muted" }, `Перенесено ${auto.fields.length} значень із картки ліда ${crm.fmtDateTime(auto.taken_at)}. Це копія: зміни ліда не змінюють демо.`),
      auto.missing.length ? h("p", { class: "small faint", id: "de-autofill-missing" }, `У ліді немає: ${auto.missing.join(", ")}. У прев'ю на їхньому місці — підказки «Додайте…».`) : null,
      fold("Походження даних", false, h("ul", { class: "small muted" },
        auto.fields.map((f) => h("li", {}, `${f.path} ← ${SOURCES[f.source] || f.source}${f.ref ? ` (${f.ref})` : ""}`)))));
  }

  function fold(title, open, ...children) {
    return h("details", { class: "de-fold", open: open || null }, h("summary", {}, title), h("div", { class: "de-fold__body" }, ...children));
  }

  /* ---------- section content fields (from catalog descriptors) ---------- */

  function defaultValue(desc) {
    switch (desc.kind) {
      case "text": case "textarea": return "";
      case "bool": return desc.default === undefined ? true : Boolean(desc.default);
      case "select": case "icon": return desc.default === undefined ? desc.options[0].key : desc.default;
      case "image": return null;
      case "action": return { kind: "none", label: "", target: "" };
      case "list": return [];
      default: return null;
    }
  }

  const labelOf = (desc, ctx) => (ctx.labels && ctx.labels[desc.key]) || desc.label;

  /* A form control of a content field, marked with its "<section>:<path>" (data-path): the
     visual editor finds the control of a clicked element, and focusing a control lights
     the element up in the preview. */
  function field(desc, value, onChange, ctx) {
    const path = ctx.base === undefined ? undefined : `${ctx.base}${desc.key}`;
    const control = fieldControl(desc, value, onChange, { ...ctx, path });
    if (control && path) control.dataset.path = path;
    return control;
  }

  function fieldControl(desc, value, onChange, ctx) {
    const label = labelOf(desc, ctx);
    const placeholder = (ctx.placeholders || {})[desc.key] || "";
    switch (desc.kind) {
      case "text":
      case "textarea":
        return textInput({ label, value, max: desc.max_length, placeholder, multiline: desc.kind === "textarea", hint: desc.hint, onInput: onChange });
      case "bool":
        return checkInput(label, value, onChange);
      case "select":
        return selectInput(label, desc.options, value, onChange);
      case "icon":
        return iconField(desc, label, value, onChange);
      case "image":
        return imageField(label, value, onChange, placeholder);
      case "action":
        return actionField(label, value, onChange, ctx);
      case "list":
        return listField(desc, label, value || [], onChange, ctx, placeholder);
      default:
        return h("p", { class: "small faint" }, desc.label);
    }
  }

  function iconField(desc, label, value, onChange) {
    const preview = h("span", { class: "de-icon-preview" });
    const icons = Object.fromEntries(S.catalog.icons.map((item) => [item.key, item]));
    const draw = (key) => preview.replaceChildren(icons[key] ? D.siteIcon(icons[key].svg) : "");
    const control = selectInput(label, desc.options, value, (key) => { draw(key); onChange(key); });
    draw(value);
    control.classList.add("de-icon-field");
    control.append(preview);
    return control;
  }

  // S.trash: photos removed in this session that a saved version still needs (the server
  // keeps their files): an undo may bring them back into a section.
  function assetById(id) {
    return S.assets.find((asset) => asset.id === id) || S.trash.find((asset) => asset.id === id) || null;
  }

  async function syncAssets() {
    try {
      S.assets = await PS.api(`${API}/assets`);
      S.trash = S.trash.filter((item) => !S.assets.some((asset) => asset.id === item.id));
    } catch (_) { /* the list stays as it is */ }
  }

  function imageField(label, value, onChange, placeholder) {
    const body = h("div", { class: "de-image__body" });
    function draw(current) {
      const asset = assetById(current);
      const pick = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("image", 14), h("span", {}, asset ? "Змінити" : "Вибрати фото"));
      pick.addEventListener("click", () => pickAsset(current, (id) => { onChange(id); draw(id); }));
      const clear = asset ? h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Прибрати")) : null;
      if (clear) clear.addEventListener("click", () => { onChange(null); draw(null); });
      body.replaceChildren(
        h("span", { class: "de-image__thumb" }, asset ? h("img", { src: asset.url, alt: "", loading: "lazy" }) : D.icon("image", 20)),
        h("span", { class: "de-image__meta" },
          h("span", { class: "small muted de-image__name" }, asset ? asset.original_name : (placeholder || "Фото не вибрано")),
          h("span", { class: "de-row" }, pick, clear)));
    }
    draw(value);
    return h("div", { class: "field de-image" }, h("span", {}, label), body);
  }

  function actionField(label, value, onChange, ctx) {
    const action = Object.assign({ kind: "none", label: "", target: "" }, value || {});
    const targetBox = h("div", { class: "de-action__target" });
    const emit = () => onChange({ kind: action.kind, label: action.label,
      target: action.kind === "section" || action.kind === "link" ? action.target : "" });
    function drawTarget() {
      if (action.kind === "section") {
        const options = S.spec.sections.filter((s) => !ctx.section || s.id !== ctx.section.id)
          .map((s) => ({ key: s.id, label: `${s.title}${s.visible ? "" : " (прихована)"}` }));
        if (!options.some((o) => o.key === action.target)) action.target = options.length ? options[0].key : "";
        targetBox.replaceChildren(selectInput("Секція", options, action.target, (key) => { action.target = key; emit(); }));
      } else if (action.kind === "link") {
        targetBox.replaceChildren(textInput({ label: "Адреса (https://…)", value: action.target, max: 500, type: "url",
          placeholder: "https://", onInput: (text) => { action.target = text.trim(); emit(); } }));
      } else {
        targetBox.replaceChildren();
      }
    }
    const kind = selectInput("Дія", S.catalog.actions, action.kind, (key) => { action.kind = key; drawTarget(); emit(); });
    const text = textInput({ label: "Текст кнопки", value: action.label, max: 40, onInput: (t) => { action.label = t; emit(); } });
    if (ctx.path) text.dataset.path = `${ctx.path}.label`;
    drawTarget();
    return h("fieldset", { class: "de-action" }, h("legend", {}, label), h("div", { class: "de-grid2" }, kind, text), targetBox);
  }

  function listField(desc, label, items, onChange, ctx, placeholder) {
    const list = h("ol", { class: "de-list__items" });
    const counter = h("span", { class: "small faint" });
    const empty = h("p", { class: "small faint de-list__empty" },
      `${placeholder || "Список порожній"}. Поки він порожній, секція не потрапить на опублікований сайт.`);
    const add = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("plus", 14), h("span", {}, "Додати"));
    const itemCtx = { labels: ctx.labels, placeholders: {}, section: ctx.section };
    const itemBase = (index) => (ctx.base === undefined ? undefined : `${ctx.base}${desc.key}.${index}.`);
    function draw(focusIndex) {
      counter.textContent = `${items.length} з ${desc.max_items}`;
      add.disabled = items.length >= desc.max_items;
      empty.hidden = items.length > 0;
      list.replaceChildren(...items.map((item, index) => {
        const up = iconButton("up", "Вище", () => { [items[index - 1], items[index]] = [items[index], items[index - 1]]; onChange(items); draw(); }, { disabled: index === 0 });
        const down = iconButton("down", "Нижче", () => { [items[index + 1], items[index]] = [items[index], items[index + 1]]; onChange(items); draw(); }, { disabled: index === items.length - 1 });
        const remove = iconButton("trash", "Видалити", () => { items.splice(index, 1); onChange(items); draw(); }, { class: "is-danger" });
        return h("li", { class: "de-item" },
          h("div", { class: "de-item__bar" }, h("span", { class: "small faint" }, `№ ${index + 1}`), h("span", { class: "de-item__tools" }, up, down, remove)),
          ...desc.item.map((sub) => field(sub, item[sub.key], (value) => { item[sub.key] = value; onChange(items); }, { ...itemCtx, base: itemBase(index) })));
      }));
      if (focusIndex !== undefined) {
        const target = list.children[focusIndex] && list.children[focusIndex].querySelector("input, textarea, select");
        if (target) target.focus();
      }
    }
    add.addEventListener("click", () => {
      items.push(Object.fromEntries(desc.item.map((sub) => [sub.key, defaultValue(sub)])));
      onChange(items);
      draw(items.length - 1);
    });
    draw();
    return h("div", { class: "de-list" }, h("div", { class: "de-list__head" }, h("span", {}, label), counter), empty, list, add);
  }

  /* ---------- photos picker ---------- */

  function pickAsset(current, onPick) {
    const grid = h("div", { class: "de-picker" });
    const input = h("input", { type: "file", accept: S.catalog.limits.image_types.join(","), hidden: true });
    const uploadBtn = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("upload", 14), h("span", {}, "Завантажити нове"));
    const close = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Закрити"));
    const dialog = h("dialog", { class: "dialog de-picker-dialog", "aria-label": "Вибір фото" },
      h("h2", {}, "Фото демо"),
      h("p", { class: "dialog__lead" }, "Обери фото з уже завантажених або завантаж нове."),
      grid, h("div", { class: "form__actions" }, uploadBtn, input, close));
    function draw() {
      grid.replaceChildren(...(S.assets.length ? S.assets.map((asset) => {
        const button = h("button", { type: "button", class: `de-picker__item${asset.id === current ? " is-selected" : ""}`, title: asset.original_name },
          h("img", { src: asset.url, alt: asset.original_name, loading: "lazy" }), h("span", { class: "small" }, asset.original_name));
        button.addEventListener("click", () => { onPick(asset.id); dialog.close(); });
        return button;
      }) : [h("p", { class: "small muted" }, "Ще немає жодного фото.")]));
    }
    uploadBtn.addEventListener("click", () => input.click());
    input.addEventListener("change", async () => {
      const file = input.files && input.files[0];
      if (!file) return;
      const asset = await uploadOne(file, uploadBtn);
      input.value = "";
      if (asset) { onPick(asset.id); dialog.close(); renderPhotos(); }
    });
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => dialog.remove());
    draw();
    document.body.append(dialog);
    dialog.showModal();
  }

  async function uploadOne(file, button) {
    if (button) button.disabled = true;
    try {
      const asset = await D.upload(`${API}/assets`, file);
      S.assets.push(asset);
      return asset;
    } catch (error) {
      PS.toast(`${file.name}: ${error.message}`, "error");
      return null;
    } finally {
      if (button) button.disabled = false;
    }
  }

  /* ---------- sections tab ---------- */

  function sectionBody(section) {
    const type = S.types[section.type];
    const preset = section.preset ? (S.catalog.presets[section.preset] || {}) : {};
    const ctx = { labels: preset.labels || {}, placeholders: { ...type.placeholders, ...(preset.placeholders || {}) }, section, base: `${section.id}:` };
    const settings = section.settings;
    const animation = section.animation;
    const choices = S.catalog.settings;
    const anim = S.catalog.animation;

    const basics = group(null,
      textInput({ label: "Назва секції (пункт меню сайту)", value: section.title, max: 60, required: true,
        onInput: (value) => { section.title = value; const title = root.querySelector(`.de-sec[data-id="${section.id}"] .de-sec__title`); if (title) title.textContent = value || "Без назви"; changed(); } }),
      h("div", { class: "de-grid2" },
        type.variants.length > 1 ? selectInput("Макет секції", type.variants, section.variant, (key) => { section.variant = key; changed(); }) : null,
        type.nav ? h("div", { class: "de-check-cell" }, checkInput("Показувати в меню сайту", section.in_nav, (value) => { section.in_nav = value; changed(); })) : null));

    const content = group("Вміст", ...type.fields.map((desc) =>
      field(desc, section.content[desc.key], (value) => { section.content[desc.key] = value; changed(); }, ctx)));

    const look = fold("Оформлення", false,
      h("div", { class: "de-grid2" },
        selectInput("Фон", choices.background, settings.background, (v) => { settings.background = v; changed(); }),
        selectInput("Вирівнювання", choices.align, settings.align, (v) => { settings.align = v; changed(); }),
        selectInput("Ширина", choices.width, settings.width, (v) => { settings.width = v; changed(); }),
        selectInput("Відступи", choices.spacing, settings.spacing, (v) => { settings.spacing = v; changed(); }),
        selectInput("Колонок (комп'ютер)", choices.columns, settings.columns, (v) => { settings.columns = Number(v); changed(); })),
      checkInput("Показувати заголовок секції", settings.show_heading, (v) => { settings.show_heading = v; changed(); }));

    const delayValue = h("output", { class: "small faint" }, `${animation.delay} мс`);
    const delay = h("input", { type: "range", min: "0", max: "1000", step: "50" });
    delay.value = String(animation.delay);
    delay.addEventListener("input", () => { animation.delay = Number(delay.value); delayValue.textContent = `${delay.value} мс`; changed(); });
    const motion = fold("Анімація", false,
      h("div", { class: "de-grid2" },
        selectInput("Ефект появи", anim.effects, animation.effect, (v) => { animation.effect = v; changed(); }),
        selectInput("Тривалість", anim.durations, animation.duration, (v) => { animation.duration = v; changed(); }),
        selectInput("Наведення на картки", anim.hovers, animation.hover, (v) => { animation.hover = v; changed(); }),
        h("label", { class: "field" }, h("span", { class: "de-label" }, h("span", {}, "Затримка"), delayValue), delay)),
      checkInput("Поява елементів по черзі (stagger)", animation.stagger, (v) => { animation.stagger = v; changed(); }),
      h("p", { class: "small faint" }, "Анімації вимикаються автоматично, якщо в системі відвідувача увімкнено «Зменшити рух»."));

    const remove = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger" }, D.icon("trash", 14), h("span", {}, "Видалити секцію"));
    remove.addEventListener("click", async () => {
      const ok = await PS.confirm(`Видалити секцію «${section.title}» разом з її вмістом? Зміна стане остаточною після збереження демо.`,
        { title: "Видалити секцію", confirmLabel: "Видалити", danger: true });
      if (!ok) return;
      S.spec.sections = S.spec.sections.filter((s) => s.id !== section.id);
      renumber();
      S.open = null;
      changed({ sections: true });
    });

    const lib = S.catalog.library;     // Demo Studio 2.0: the template decides look and motion
    return h("div", { class: "de-sec__body" }, h("p", { class: "small muted" }, type.description), basics, content,
      lib ? null : look, lib ? null : motion,
      h("div", { class: "de-sec__foot" }, remove));
  }

  function moveSection(index, delta) {
    const sections = S.spec.sections;
    const target = index + delta;
    if (target < 0 || target >= sections.length) return;
    const [item] = sections.splice(index, 1);
    sections.splice(target, 0, item);
    renumber();
    changed({ sections: true });
  }

  function sectionItem(section, index, total) {
    const type = S.types[section.type];
    const open = S.open === section.id;
    const toggle = h("button", { type: "button", class: "de-sec__toggle", "aria-expanded": open ? "true" : "false" },
      h("span", { class: "de-sec__type" }, type.label.split(" — ")[0]),
      h("span", { class: "de-sec__title" }, section.title || "Без назви"),
      section.visible ? null : h("span", { class: "badge" }, "Приховано"),
      h("span", { class: "de-sec__chev" }, D.icon("chevron", 16)));
    toggle.addEventListener("click", () => {
      S.open = open ? null : section.id;
      renderSections();
      if (S.open) focusPreview(S.open);
      else highlight(null);
    });
    const visibility = iconButton(section.visible ? "eye" : "eyeOff", section.visible ? "Приховати секцію" : "Показати секцію", () => {
      section.visible = !section.visible;
      changed({ sections: true });
    });
    visibility.setAttribute("aria-pressed", section.visible ? "false" : "true");
    const grip = h("span", { class: "de-sec__grip", title: "Перетягни, щоб змінити порядок" }, D.icon("grip", 16));
    const li = h("li", { class: `de-sec${open ? " is-open" : ""}${section.visible ? "" : " is-hidden"}`, "data-id": section.id },
      h("div", { class: "de-sec__head" }, grip, toggle,
        h("span", { class: "de-sec__tools" }, visibility,
          iconButton("up", "Перемістити вище", () => moveSection(index, -1), { disabled: index === 0 }),
          iconButton("down", "Перемістити нижче", () => moveSection(index, 1), { disabled: index === total - 1 }))),
      open ? sectionBody(section) : null);
    grip.addEventListener("pointerdown", () => { li.draggable = true; });
    li.addEventListener("dragstart", (event) => { event.dataTransfer.setData("text/plain", section.id); event.dataTransfer.effectAllowed = "move"; li.classList.add("is-dragging"); });
    li.addEventListener("dragend", () => { li.draggable = false; li.classList.remove("is-dragging"); });
    li.addEventListener("dragover", (event) => { event.preventDefault(); li.classList.add("is-drop"); });
    li.addEventListener("dragleave", () => li.classList.remove("is-drop"));
    li.addEventListener("drop", (event) => {
      event.preventDefault();
      li.classList.remove("is-drop");
      const id = event.dataTransfer.getData("text/plain");
      const from = S.spec.sections.findIndex((s) => s.id === id);
      if (from < 0 || from === index) return;
      const [item] = S.spec.sections.splice(from, 1);
      S.spec.sections.splice(index, 0, item);
      renumber();
      changed({ sections: true });
    });
    return li;
  }

  function addSectionRow() {
    const used = new Set(S.spec.sections.map((s) => s.type));
    const full = S.spec.sections.length >= S.catalog.limits.sections;
    const lib = S.catalog.library;
    const options = S.catalog.sections.map((type) => ({ key: type.key, label: type.label,
      disabled: (type.key === "hero" && used.has("hero")) || (lib ? !lib.optional_types.includes(type.key) || used.has(type.key) : false) }));
    if (lib && !options.some((o) => !o.disabled)) {
      return h("div", { class: "de-add" }, h("p", { class: "small faint" }, "Усі секції шаблону вже додані: інші секції цей шаблон не передбачає."));
    }
    const select = h("select", { "aria-label": "Тип нової секції" }, options.map((o) => h("option", { value: o.key, disabled: o.disabled || null }, o.label)));
    select.value = options.find((o) => !o.disabled).key;
    const hint = h("p", { class: "small faint" });
    const describe = () => { const type = S.types[select.value]; hint.textContent = type ? type.description : ""; };
    describe();
    select.addEventListener("change", describe);
    const add = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", disabled: full || null }, D.icon("plus", 14), h("span", {}, "Додати секцію"));
    add.addEventListener("click", () => crm.busy(add, async () => {
      const result = await D.send("/api/demo-studio/spec/sections", "POST", { spec: S.spec, type: select.value, after: S.open || null });
      S.spec = result.spec;
      S.open = result.section_id;
      S.scrollToAfter = result.section_id;
      changed({ sections: true });
      PS.toast("Секцію додано: заповни її вміст", "success");
    }));
    return h("div", { class: "de-add" },
      h("div", { class: "de-add__row" }, h("label", { class: "field" }, h("span", {}, S.open ? "Нова секція після відкритої" : "Нова секція (перед «Контактами»)"), select), add),
      hint, full ? h("p", { class: "small faint" }, `Максимум секцій: ${S.catalog.limits.sections}.`) : null);
  }

  function renderSections() {
    const pane = $("de-pane-sections");
    const keepScroll = pane.scrollTop;
    const sections = S.spec.sections;
    const hidden = sections.filter((s) => !s.visible).length;
    pane.replaceChildren(
      h("p", { class: "small muted de-pane__intro" }, `Секцій: ${sections.length}${hidden ? `, прихованих: ${hidden}` : ""}. Відкрий секцію, щоб змінити тексти, макет, оформлення й анімацію; клік по секції в перегляді теж її відкриває.`),
      h("ol", { class: "de-secs" }, sections.map((section, index) => sectionItem(section, index, sections.length))),
      addSectionRow());
    pane.scrollTop = keepScroll;
    if (S.scrollToAfter) {
      const item = pane.querySelector(`.de-sec[data-id="${S.scrollToAfter}"]`);
      if (item) item.scrollIntoView({ block: "nearest" });
    }
  }

  /* ---------- design tab ---------- */

  function designOf(key) { return S.catalog.designs.find((d) => d.key === key); }

  async function switchDesign(key) {
    const design = designOf(key);
    const ok = await PS.confirm(`Перейти на дизайн-систему ${design.label}? Зміняться шрифти, кольори, компоненти, макети секцій та анімації. Тексти, фото, дані бізнесу й порядок секцій залишаться.`,
      { title: "Змінити дизайн-систему", confirmLabel: "Змінити" });
    if (!ok) return;
    try {
      const result = await D.send("/api/demo-studio/spec/design", "POST", { spec: S.spec, design: key });
      S.spec = result.spec;
      track(null);
      renderAll();
      updateStatus();
      refreshPreview({ settle: false });
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  /* Demo Studio 2.0: the template panel of a library demo (palette, colours, motion, 3D, SEO).
     The demo stays pinned to its template version; another template means a new demo. */
  function sceneParam(name, param) {
    const params = S.spec.scene.params;
    const value = name in params ? params[name] : param.default;
    const label = (param.label && param.label.uk) || name;
    if (param.kind === "bool") return checkInput(label, Boolean(value), (v) => { params[name] = v; changed(); });
    if (param.kind === "color") {
      const input = h("input", { type: "color", "aria-label": label });
      input.value = value;
      input.addEventListener("input", () => { params[name] = input.value; changed(); });
      return h("label", { class: "de-color" }, input, h("span", { class: "small" }, label));
    }
    const out = h("output", { class: "small faint" }, String(value));
    const range = h("input", { type: "range", min: String(param.min), max: String(param.max), step: String((param.max - param.min) / 100 || 0.01), "aria-label": label });
    range.value = String(value);
    range.addEventListener("input", () => { params[name] = Number(range.value); out.textContent = range.value; changed(); });
    return h("label", { class: "field" }, h("span", { class: "de-label" }, h("span", {}, label), out), range);
  }

  function renderLibraryDesign() {
    const spec = S.spec;
    const lib = S.catalog.library;
    const theme = spec.theme;
    const palettes = h("div", { class: "ds-palettes", role: "radiogroup", "aria-label": "Палітра" }, lib.palettes.map((palette) => {
      const active = theme.palette === palette.key;
      const button = h("button", { type: "button", class: `ds-palette${active ? " is-selected" : ""}`, role: "radio", "aria-checked": active ? "true" : "false" },
        D.swatches(palette.colors), h("span", { class: "small" }, palette.label));
      button.addEventListener("click", () => { theme.palette = palette.key; theme.colors = clone(palette.colors); renderDesign(); changed(); });
      return button;
    }));
    const COLOR_LABELS = { background: "Фон", surface: "Поверхні", text: "Текст", muted: "Другорядний текст", accent: "Акцент", accent_2: "Другий акцент", line: "Лінії" };
    const colors = h("div", { class: "de-colors" }, Object.keys(COLOR_LABELS).map((key) => {
      const input = h("input", { type: "color", "aria-label": COLOR_LABELS[key] });
      input.value = theme.colors[key];
      input.addEventListener("input", () => { theme.colors[key] = input.value; theme.palette = "custom"; changed(); });
      input.addEventListener("change", () => renderDesign());
      return h("label", { class: "de-color" }, input, h("span", { class: "small" }, COLOR_LABELS[key]));
    }));
    const QUALITY = { auto: "Автоматично", low: "Легка", high: "Висока" };
    const scene = lib.scene ? group("3D-сцена",
      checkInput("Показувати 3D-сцену (без WebGL або з «Зменшити рух» — статичне зображення)", spec.scene.enabled, (v) => { spec.scene.enabled = v; changed(); }),
      selectInput("Якість", lib.scene.quality.map((key) => ({ key, label: QUALITY[key] || key })), spec.scene.quality, (v) => { spec.scene.quality = v; changed(); }),
      ...Object.entries(lib.scene.params).map(([name, param]) => sceneParam(name, param))) : null;
    $("de-pane-design").replaceChildren(
      group("Шаблон бібліотеки", h("p", { class: "small muted" }, `${lib.title} · версія ${lib.version}`), h("p", { class: "small" }, lib.description),
        h("p", { class: "small faint" }, `Демо закріплене за цією версією шаблону (контрольна сума ${lib.package_hash.slice(0, 12)}…) і відкривається точно так само. Інший шаблон — нове демо.`)),
      autofillGroup(spec.autofill),
      group("Палітра", palettes, fold("Власні кольори", theme.palette === "custom", colors)),
      group("Анімації сайту",
        checkInput("Анімації шаблону", spec.motion.enabled, (v) => { spec.motion.enabled = v; changed(); }),
        selectInput("Інтенсивність", lib.intensities, spec.motion.intensity, (v) => { spec.motion.intensity = v; changed(); }),
        h("p", { class: "small faint" }, "Анімації вимикаються автоматично, якщо в системі відвідувача увімкнено «Зменшити рух».")),
      scene,
      group("Мобільна версія",
        checkInput("Панель «Зателефонувати» внизу екрана (якщо є телефон)", spec.responsive.call_bar, (v) => { spec.responsive.call_bar = v; changed(); })),
      group("SEO та позначки",
        textInput({ label: "Заголовок сторінки (title)", value: spec.meta.title, max: 120, onInput: (v) => { spec.meta.title = v; changed(); } }),
        textInput({ label: "Опис для пошукових систем", value: spec.meta.description, max: 300, multiline: true, onInput: (v) => { spec.meta.description = v; changed(); } }),
        checkInput("Позначка «Демонстраційна версія сайту»", spec.meta.show_demo_note, (v) => { spec.meta.show_demo_note = v; changed(); })));
  }

  function renderDesign() {
    if (S.catalog.library) { renderLibraryDesign(); return; }
    const spec = S.spec;
    const theme = spec.theme;
    const current = designOf(spec.design_system);
    const c = S.catalog;

    const designs = h("div", { class: "de-designs", role: "radiogroup", "aria-label": "Дизайн-система" }, c.designs.map((design) => {
      const selected = design.key === spec.design_system;
      const button = h("button", { type: "button", class: `ds-design${selected ? " is-selected" : ""}`, role: "radio", "aria-checked": selected ? "true" : "false" },
        D.mock(design.key, selected ? theme.colors : design.palettes[0].colors),
        h("span", { class: "ds-design__name" }, design.label), h("span", { class: "ds-design__tag small muted" }, design.tagline));
      button.addEventListener("click", () => { if (!selected) switchDesign(design.key); });
      return button;
    }));

    const palettes = h("div", { class: "ds-palettes", role: "radiogroup", "aria-label": "Палітра" }, current.palettes.map((palette) => {
      const active = theme.palette === palette.key;
      const button = h("button", { type: "button", class: `ds-palette${active ? " is-selected" : ""}`, role: "radio", "aria-checked": active ? "true" : "false" },
        D.swatches(palette.colors), h("span", { class: "small" }, palette.label));
      button.addEventListener("click", () => { theme.palette = palette.key; theme.colors = clone(palette.colors); renderDesign(); changed(); });
      return button;
    }));

    const COLOR_LABELS = { background: "Фон", surface: "Поверхні", text: "Текст", muted: "Другорядний текст", accent: "Акцент", accent_2: "Другий акцент", line: "Лінії" };
    const colors = h("div", { class: "de-colors" }, Object.keys(COLOR_LABELS).map((key) => {
      const input = h("input", { type: "color", "aria-label": COLOR_LABELS[key] });
      input.value = theme.colors[key];
      input.addEventListener("input", () => { theme.colors[key] = input.value; theme.palette = "custom"; changed(); });
      input.addEventListener("change", () => renderDesign());
      return h("label", { class: "de-color" }, input, h("span", { class: "small" }, COLOR_LABELS[key]));
    }));

    const t = c.theme;
    const comp = c.components;
    const resp = c.responsive;
    const pane = $("de-pane-design");
    pane.replaceChildren(
      group("Дизайн-система", h("p", { class: "small muted" }, `${current.label}: ${current.description}`), designs),
      group("Палітра", palettes, fold("Власні кольори", theme.palette === "custom", colors,
        h("p", { class: "small faint" }, "Контраст тексту перевіряється під час рендеру: занадто близькі кольори буде підправлено."))),
      group("Типографіка та простір",
        h("div", { class: "de-grid2" },
          selectInput("Шрифт заголовків", t.fonts, theme.fonts.heading, (v) => { theme.fonts.heading = v; changed(); }),
          selectInput("Шрифт тексту", t.fonts, theme.fonts.body, (v) => { theme.fonts.body = v; changed(); }),
          selectInput("Відступи", t.spacing, theme.spacing, (v) => { theme.spacing = v; changed(); }),
          selectInput("Кути", t.radius, theme.radius, (v) => { theme.radius = v; changed(); }),
          selectInput("Ширина контенту", t.container, theme.container, (v) => { theme.container = v; changed(); }))),
      group("Компоненти",
        h("div", { class: "de-grid2" },
          selectInput("Кнопки", comp.button, spec.components.button, (v) => { spec.components.button = v; changed(); }),
          selectInput("Картки", comp.card, spec.components.card, (v) => { spec.components.card = v; changed(); }),
          selectInput("Шапка", comp.header, spec.components.header, (v) => { spec.components.header = v; changed(); }),
          selectInput("Футер", comp.footer, spec.components.footer, (v) => { spec.components.footer = v; changed(); }))),
      group("Анімації сайту",
        checkInput("Анімації появи секцій", spec.animation.enabled, (v) => { spec.animation.enabled = v; changed(); }),
        selectInput("Інтенсивність", c.animation.intensity, spec.animation.intensity, (v) => { spec.animation.intensity = v; changed(); }),
        checkInput("Плавна прокрутка до секцій", spec.animation.smooth_scroll, (v) => { spec.animation.smooth_scroll = v; changed(); }),
        checkInput("Ефекти наведення", spec.animation.hover, (v) => { spec.animation.hover = v; changed(); }),
        h("p", { class: "small faint" }, "Ефект кожної секції налаштовується у вкладці «Секції» → «Анімація».")),
      group("Мобільна версія",
        h("div", { class: "de-grid2" },
          selectInput("Меню на телефоні", resp.mobile_menu, spec.responsive.mobile_menu, (v) => { spec.responsive.mobile_menu = v; changed(); }),
          selectInput("Колонок карток", resp.mobile_columns, spec.responsive.mobile_columns, (v) => { spec.responsive.mobile_columns = Number(v); changed(); })),
        checkInput("Панель «Зателефонувати» внизу екрана (якщо є телефон)", spec.responsive.call_bar, (v) => { spec.responsive.call_bar = v; changed(); }),
        checkInput("Менше декору на малих екранах", spec.responsive.reduce_decor, (v) => { spec.responsive.reduce_decor = v; changed(); })),
      group("SEO та позначки",
        textInput({ label: "Заголовок сторінки (title)", value: spec.meta.title, max: 120, onInput: (v) => { spec.meta.title = v; changed(); } }),
        textInput({ label: "Опис для пошукових систем", value: spec.meta.description, max: 300, multiline: true, onInput: (v) => { spec.meta.description = v; changed(); } }),
        checkInput("Позначка «Демонстраційна версія сайту»", spec.meta.show_demo_note, (v) => { spec.meta.show_demo_note = v; changed(); })));
  }

  /* ---------- business tab ---------- */

  function stringList(label, items, max, placeholder, type) {
    const list = h("div", { class: "de-strings" });
    const add = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("plus", 14), h("span", {}, "Додати"));
    function draw(focus) {
      add.disabled = items.length >= max;
      list.replaceChildren(...items.map((value, index) => {
        const input = h("input", { type: type || "text", maxlength: "255", placeholder, "aria-label": `${label} ${index + 1}` });
        input.value = value;
        input.addEventListener("input", () => { items[index] = input.value.trim(); changed(); });
        return h("div", { class: "de-strings__row" }, input,
          iconButton("trash", "Видалити", () => { items.splice(index, 1); changed(); draw(); }, { class: "is-danger" }));
      }));
      if (focus) { const last = list.lastElementChild && list.lastElementChild.querySelector("input"); if (last) last.focus(); }
    }
    add.addEventListener("click", () => { items.push(""); draw(true); });
    draw();
    return h("div", { class: "de-list" }, h("div", { class: "de-list__head" }, h("span", {}, label), h("span", { class: "small faint" }, `до ${max}`)), list, add);
  }

  function rowsList(label, items, max, columns, make) {
    const list = h("div", { class: "de-rows" });
    const add = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("plus", 14), h("span", {}, "Додати"));
    function draw() {
      add.disabled = items.length >= max;
      list.replaceChildren(...items.map((item, index) => h("div", { class: "de-rows__row" },
        ...columns.map((column) => column(item, index)),
        iconButton("trash", "Видалити", () => { items.splice(index, 1); changed(); draw(); }, { class: "is-danger" }))));
    }
    add.addEventListener("click", () => { items.push(make()); changed(); draw(); });
    draw();
    return h("div", { class: "de-list" }, h("div", { class: "de-list__head" }, h("span", {}, label), h("span", { class: "small faint" }, `до ${max}`)), list, add);
  }

  function cellInput(item, key, placeholder, max) {
    const input = h("input", { type: "text", maxlength: String(max || 120), placeholder, "aria-label": placeholder });
    input.value = item[key] || "";
    input.addEventListener("input", () => { item[key] = input.value; changed(); });
    return input;
  }

  async function refreshBusiness(button) {
    await crm.busy(button, async () => {
      const data = await PS.api(`${API}/business`);
      const ok = await PS.confirm("Замінити дані бізнесу в демо актуальними даними з картки (назва, категорія, місто, адреса, контакти, графік)? Ручні зміни на цій вкладці буде втрачено. Картка бізнесу при цьому не змінюється.",
        { title: "Оновити з картки бізнесу", confirmLabel: "Оновити" });
      if (!ok) return;
      S.spec.business = data.business;
      renderBusiness();
      changed();
      if (data.skipped && data.skipped.length) PS.toast(`Пропущено некоректні контакти: ${data.skipped.join(", ")}`, "info");
    });
  }

  function renderBusiness() {
    const b = S.spec.business;
    const refresh = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("refresh", 14), h("span", {}, "Оновити з картки бізнесу"));
    refresh.addEventListener("click", () => refreshBusiness(refresh));
    const platforms = S.catalog.social_platforms.map((key) => ({ key, label: key === "other" ? "Інше" : key === "x" ? "X (Twitter)" : key[0].toUpperCase() + key.slice(1) }));
    $("de-pane-business").replaceChildren(
      h("p", { class: "note de-note" }, "Це власна копія даних для демо. Зміни тут не змінюють картку бізнесу, CRM-статус чи статус сайту. Вигадані ціни, відгуки, рейтинги чи досягнення сюди не додаються — лише справжні факти."),
      h("div", { class: "de-row" }, refresh, S.demo.business_live ? h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/leads/${S.demo.business_id}` }, h("span", {}, "Картка бізнесу")) : null),
      group("Основне",
        textInput({ label: "Назва", value: b.name, max: 255, required: true, onInput: (v) => { b.name = v; changed(); } }),
        h("div", { class: "de-grid2" },
          textInput({ label: "Категорія (як показати на сайті)", value: b.category, max: 120, onInput: (v) => { b.category = v; changed(); } }),
          textInput({ label: "Місто", value: b.city, max: 255, onInput: (v) => { b.city = v; changed(); } }),
          textInput({ label: "Область", value: b.region, max: 255, onInput: (v) => { b.region = v; changed(); } }),
          textInput({ label: "Сайт або сторінка", value: b.website, max: 500, type: "url", placeholder: "https://", onInput: (v) => { b.website = v.trim(); changed(); } })),
        textInput({ label: "Адреса", value: b.address, max: 500, placeholder: "Лише справжня адреса", onInput: (v) => { b.address = v; changed(); } })),
      group("Контакти",
        stringList("Телефони", b.phones, 5, "+380 67 123 45 67", "tel"),
        stringList("Email", b.emails, 3, "name@example.com", "email"),
        rowsList("Соцмережі й месенджери", b.socials, 10, [
          (item) => { const field = selectInput("Платформа", platforms, item.platform, (v) => { item.platform = v; changed(); }); field.classList.add("de-cell"); return field; },
          (item) => cellInput(item, "url", "https://…", 500),
          (item) => cellInput(item, "label", "Підпис (необов'язково)", 60),
        ], () => ({ platform: "instagram", url: "", label: "" }))),
      group("Графік роботи",
        h("p", { class: "small faint" }, b.hours.length ? `Джерело: ${b.hours_source || "вручну"}.` : "Графіка в базі немає. Додай лише справжній графік — інакше секції покажуть «Додайте графік роботи»."),
        rowsList("Рядки графіка", b.hours, 10, [
          (item) => cellInput(item, "days", "Пн–Пт", 40),
          (item) => cellInput(item, "time", "09:00–18:00", 80),
        ], () => ({ days: "", time: "" })),
        textInput({ label: "Джерело графіка", value: b.hours_source, max: 40, placeholder: "Наприклад: OpenStreetMap або «зі слів власника»", onInput: (v) => { b.hours_source = v; changed(); } })),
      group("Факти з джерел",
        h("p", { class: "small faint" }, "Підтверджені ознаки (наприклад, з OpenStreetMap: Wi-Fi, тераса, доставка). Використовуються в секціях переваг і зручностей."),
        rowsList("Факти", b.facts, 12, [
          (item) => cellInput(item, "label", "Наприклад: Є Wi-Fi", 120),
          (item) => cellInput(item, "source", "Джерело", 40),
        ], () => ({ key: `user-${Date.now().toString(36)}`, label: "", source: "вручну" }))));
  }

  /* ---------- photos tab ---------- */

  function imagePaths() {
    const paths = {};
    for (const type of S.catalog.sections) {
      paths[type.key] = [];
      for (const desc of type.fields) {
        if (desc.kind === "image") paths[type.key].push([desc.key]);
        if (desc.kind === "list") desc.item.filter((sub) => sub.kind === "image").forEach((sub) => paths[type.key].push([desc.key, sub.key]));
      }
    }
    return paths;
  }

  function usage(assetId, removeIt) {
    const titles = [];
    const paths = imagePaths();
    for (const section of S.spec.sections) {
      let used = false;
      for (const path of paths[section.type] || []) {
        if (path.length === 1) {
          if (section.content[path[0]] === assetId) { used = true; if (removeIt) section.content[path[0]] = null; }
        } else {
          for (const item of section.content[path[0]] || []) {
            if (item[path[1]] === assetId) { used = true; if (removeIt) item[path[1]] = null; }
          }
          if (removeIt) section.content[path[0]] = (section.content[path[0]] || []).filter((item) => !(path[0] === "images" && item[path[1]] === null));
        }
      }
      if (used) titles.push(section.title);
    }
    return titles;
  }

  async function deleteAsset(asset, button) {
    const used = usage(asset.id, false);
    const message = used.length
      ? `Фото «${asset.original_name}» використовується в секціях: ${used.join(", ")}. Його буде прибрано з цих секцій, а демо — збережено. Видалити фото?`
      : `Видалити фото «${asset.original_name}»?`;
    const ok = await PS.confirm(message, { title: "Видалити фото", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await crm.busy(button, async () => {
      if (used.length) {
        usage(asset.id, true);
        track(null);
        renderSections();
        const saved = await save();
        if (!saved) return;
      }
      const result = await PS.api(`${API}/assets/${asset.id}`, { method: "DELETE" });
      S.assets = S.assets.filter((item) => item.id !== asset.id);
      if (result && result.hidden) S.trash.push(asset);
      renderPhotos();
      PS.toast("Фото видалено", "success");
      schedulePreview();
    });
  }

  function renderPhotos() {
    const limits = S.catalog.limits;
    const input = h("input", { type: "file", accept: limits.image_types.join(","), multiple: true, id: "de-upload" });
    const zone = h("label", { class: "de-drop", for: "de-upload" }, D.icon("upload", 22),
      h("strong", {}, "Завантажити фото"),
      h("span", { class: "small muted" }, `PNG, JPEG, WebP або GIF, до ${limits.upload_mb} МБ і ${limits.max_dimension} px; не більше ${limits.assets} фото. Перетягни файли сюди або натисни.`));
    async function uploadMany(files) {
      const list = [...files];
      if (!list.length) return;
      zone.classList.add("is-busy");
      let added = 0;
      for (const file of list) { if (await uploadOne(file)) added += 1; }
      zone.classList.remove("is-busy");
      if (added) PS.toast(`Завантажено фото: ${added}. Вибери їх у полях «Фото» секцій.`, "success");
      renderPhotos();
    }
    input.addEventListener("change", () => uploadMany(input.files));
    zone.addEventListener("dragover", (event) => { event.preventDefault(); zone.classList.add("is-over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("is-over"));
    zone.addEventListener("drop", (event) => { event.preventDefault(); zone.classList.remove("is-over"); uploadMany(event.dataTransfer.files); });

    const grid = h("div", { class: "de-assets" }, S.assets.map((asset) => {
      const used = usage(asset.id, false);
      const remove = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--danger", title: "Видалити фото", "aria-label": `Видалити ${asset.original_name}` }, D.icon("trash", 14));
      remove.addEventListener("click", () => deleteAsset(asset, remove));
      return h("figure", { class: "de-asset" },
        h("img", { src: asset.url, alt: asset.original_name, loading: "lazy" }),
        h("figcaption", {},
          h("span", { class: "de-asset__name small", title: asset.original_name }, asset.original_name),
          h("span", { class: "small faint" }, `${asset.width}×${asset.height} · ${D.formatBytes(asset.size)}`),
          h("span", { class: `small ${used.length ? "muted" : "faint"}` }, used.length ? `У секціях: ${used.join(", ")}` : "Ще не використано"),
          remove));
    }));
    $("de-pane-photos").replaceChildren(
      h("p", { class: "small muted de-pane__intro" }, "Фото зберігаються під випадковими іменами в папці цього демо. Використовуй лише фото, які бізнес дозволив показувати."),
      input, zone, S.assets.length ? grid : h("p", { class: "small faint" }, "Ще немає жодного фото."));
  }

  /* ---------- preview ---------- */

  function layoutStage() {
    const width = DEVICES[S.device];
    const available = Math.max(200, stage.clientWidth - 2);
    S.scale = Math.min(1, available / width);
    [S.current, S.pending].forEach((frame) => { if (frame) sizeFrame(frame); });
    $("de-preview-info").textContent = `${width} px${S.scale < 1 ? ` · масштаб ${Math.round(S.scale * 100)}%` : ""}`;
  }

  function sizeFrame(frame) {
    const width = DEVICES[S.device];
    frame.style.width = `${width}px`;
    frame.style.height = `${Math.round(stage.clientHeight / S.scale)}px`;
    frame.style.transform = `scale(${S.scale})`;
    frame.style.left = `${Math.max(0, Math.round((stage.clientWidth - width * S.scale) / 2))}px`;
  }

  function post(frame, message) {
    // The frame has an opaque origin (sandbox without allow-same-origin): "*" is the only
    // target that reaches it; the messages carry no data of the app.
    if (frame && frame.contentWindow) frame.contentWindow.postMessage(message, "*");
  }

  function highlight(id) { post(S.current, { type: "ps:highlight", id: id || "" }); }

  function focusPreview(id) {
    const section = S.spec.sections.find((s) => s.id === id);
    if (!section || !section.visible) { highlight(null); return; }
    post(S.current, { type: "ps:scrollTo", id });
    highlight(id);
  }

  function swap(frame) {
    if (frame !== S.pending) return;
    if (S.inline) {
      // The user is typing in the current frame: never replace it under the caret. The
      // edit's commit renders the preview again.
      frame.remove();
      S.pending = null;
      S.deferred = true;
      return;
    }
    S.pending = null;
    if (S.current && S.current !== frame) S.current.remove();
    S.current = frame;
    frame.classList.remove("is-loading");
    if (S.scrollToAfter) { focusPreview(S.scrollToAfter); S.scrollToAfter = null; }
    else if (S.open) highlight(S.open);
    if (S.focusPath) post(frame, { type: "ps:focusPath", path: S.focusPath });
  }

  function mount(html) {
    if (S.inline) { S.deferred = true; return; }
    if (S.pending) S.pending.remove();
    const frame = h("iframe", { class: "de-frame is-loading", title: "Попередній перегляд демо-сайту", sandbox: SANDBOX, referrerpolicy: "no-referrer" });
    S.pending = frame;
    sizeFrame(frame);
    frame.srcdoc = html;
    frame.addEventListener("load", () => window.setTimeout(() => swap(frame), 600));
    stage.append(frame);
  }

  function showError(error) {
    const box = $("de-error");
    if (!error) { box.hidden = true; box.replaceChildren(); return; }
    box.hidden = false;
    box.replaceChildren(D.icon("warning", 16), h("span", {}, error.message), h("span", { class: "faint" }, " Перегляд показує останній коректний стан; зберегти демо можна після виправлення."));
  }

  async function refreshPreview({ settle }) {
    const seq = ++S.seq;
    try {
      const result = await D.send(`${API}/preview`, "POST", { spec: S.spec, settle, editable: S.visual });
      if (seq !== S.seq) return;
      showError(null);
      mount(result.html);
    } catch (error) {
      if (seq === S.seq) showError(error);
    }
  }

  /* ---------- visual editing (messages from the preview) ---------- */

  function panelField(path) {
    const pane = $("de-pane-sections");
    return [...pane.querySelectorAll("[data-path]")].find((node) => node.dataset.path === path) || null;
  }

  /* Show the control of a path in the panel (opens folded groups); `focus` moves the
     keyboard there (never while the user types in the preview). */
  function revealField(path, { focus = false } = {}) {
    const holder = panelField(path);
    if (!holder) return null;
    for (let node = holder.parentElement; node && node !== root; node = node.parentElement) {
      if (node.tagName === "DETAILS") node.open = true;
    }
    holder.scrollIntoView({ block: "nearest" });
    holder.classList.remove("is-flash");
    void holder.offsetWidth;
    holder.classList.add("is-flash");
    if (focus) {
      const control = holder.matches("input, textarea, select") ? holder : holder.querySelector("input, textarea, select");
      if (control) control.focus({ preventScroll: true });
    }
    return holder;
  }

  function syncPanel(path) {
    const holder = panelField(path);
    if (!holder) return;
    const input = holder.matches("input, textarea") ? holder : holder.querySelector("input, textarea");
    if (!input || document.activeElement === input) return;
    input.value = M.getText(S.spec, S.types, path) || "";
    const counter = holder.querySelector(".de-count");
    if (counter && input.maxLength > 0) counter.textContent = `${input.value.length}/${input.maxLength}`;
  }

  function openSection(id) {
    if (!S.spec.sections.some((s) => s.id === id)) return false;
    selectTab("sections");
    if (S.open !== id) {
      S.open = id;
      S.scrollToAfter = id;
      renderSections();
      S.scrollToAfter = null;
    }
    return true;
  }

  const sectionOf = (path) => { const parsed = M.parse(path); return parsed ? parsed.id : ""; };

  function onSelect(data) {
    if (typeof data.id !== "string" || !openSection(data.id)) return;
    highlight(data.id);
    if (typeof data.path === "string" && M.resolve(S.spec, S.types, data.path)) revealField(data.path);
  }

  function startInline(path) {
    if (M.getText(S.spec, S.types, path) === null) return null;
    groupSeq += 1;
    history.breakGroup();
    S.inline = { path, key: `inline${groupSeq}`, frame: S.current };
    return S.inline;
  }

  function endInline() {
    S.inline = null;
    history.breakGroup();
  }

  function onInline(data, final) {
    if (typeof data.path !== "string" || typeof data.value !== "string") return;
    const inline = S.inline && S.inline.path === data.path ? S.inline : startInline(data.path);
    if (!inline) return;
    if (M.setText(S.spec, S.types, data.path, data.value)) {
      track(inline.key);
      updateStatus();
      syncPanel(data.path);
    }
    if (final) {
      endInline();
      S.deferred = false;
      refreshPreview({ settle: true });
    }
  }

  function onCancel() {
    const due = S.deferred;
    endInline();
    S.deferred = false;
    if (due) refreshPreview({ settle: true });
  }

  function pickImage(path) {
    const current = M.getImage(S.spec, S.types, path);
    if (current === undefined) return;
    openSection(sectionOf(path));
    revealField(path);
    pickAsset(current, (assetId) => {
      if (M.setImage(S.spec, S.types, path, assetId)) changed({ sections: true, group: null });
    });
  }

  function addGalleryPhoto(listPath) {
    const key = M.listImageKey(S.spec, S.types, listPath);
    if (!key) return;
    openSection(sectionOf(listPath));
    pickAsset(null, (assetId) => {
      if (M.addItem(S.spec, S.types, listPath, { [key]: assetId }) < 0) {
        PS.toast("У цьому списку вже максимальна кількість фото", "info");
        return;
      }
      changed({ sections: true, group: null });
    });
  }

  function onPlaceholder(data) {
    const kind = data.kind;
    if (kind === "business") {
      selectTab("business");
      const first = $("de-pane-business").querySelector("input");
      if (first) first.focus();
    } else if (kind === "image") {
      pickImage(data.path);
    } else if (kind === "image-add") {
      addGalleryPhoto(data.list);
    } else if (kind === "field") {
      if (M.resolve(S.spec, S.types, data.path) && openSection(sectionOf(data.path))) revealField(data.path, { focus: true });
    } else if (kind === "list") {
      if (!M.resolve(S.spec, S.types, data.list) || !openSection(sectionOf(data.list))) return;
      const holder = revealField(data.list);
      const add = holder && holder.querySelector(":scope > button");
      if (add) add.focus({ preventScroll: true });
    }
  }

  window.addEventListener("message", (event) => {
    const data = event.data;
    if (!data || typeof data !== "object" || data.source !== "ps-demo" || typeof data.type !== "string") return;
    if (S.client && S.client.frame && event.source === S.client.frame.contentWindow) {
      if (data.type === "ps:key" && data.key === "escape") closeClient();
      return;
    }
    const frame = [S.current, S.pending].find((f) => f && f.contentWindow === event.source);
    if (!frame || !S.spec) return;
    if (data.type === "ps:ready") {
      post(frame, { type: "ps:restore", y: S.scrollY });
      window.setTimeout(() => swap(frame), 40);
      return;
    }
    if (frame !== S.current) return;
    switch (data.type) {
      case "ps:scroll": if (typeof data.y === "number") S.scrollY = data.y; break;
      case "ps:select": onSelect(data); break;
      case "ps:deselect": if (S.open) { S.open = null; renderSections(); } break;
      case "ps:editstart": if (typeof data.path === "string") startInline(data.path); break;
      case "ps:input": onInline(data, false); break;
      case "ps:commit": onInline(data, true); break;
      case "ps:cancel": onCancel(); break;
      case "ps:image": if (typeof data.path === "string") pickImage(data.path); break;
      case "ps:placeholder": onPlaceholder(data); break;
      case "ps:key":
        if (data.key === "undo") undo();
        else if (data.key === "redo") redo();
        else if (data.key === "save" && dirty()) save();
        break;
      default: break;
    }
  });

  /* Focusing a field in the panel lights its element up in the preview. */
  function setupFocusSync() {
    const pane = $("de-pane-sections");
    pane.addEventListener("focusin", (event) => {
      const holder = event.target.closest("[data-path]");
      const path = holder ? holder.dataset.path : "";
      if (path === S.focusPath) return;
      S.focusPath = path;
      post(S.current, { type: "ps:focusPath", path });
    });
    pane.addEventListener("focusout", (event) => {
      history.breakGroup();
      if (event.relatedTarget && pane.contains(event.relatedTarget)) return;
      if (S.focusPath) { S.focusPath = ""; post(S.current, { type: "ps:focusPath", path: "" }); }
    });
    root.addEventListener("focusout", () => history.breakGroup());
  }

  function setupVisual() {
    const button = $("de-visual");
    button.prepend(D.icon("pen", 15));
    const draw = () => {
      button.setAttribute("aria-pressed", S.visual ? "true" : "false");
      $("de-preview-note").textContent = S.visual
        ? "Перегляд працює в ізольованій пісочниці. Клікни текст, щоб змінити його просто на сторінці (Enter — готово, Esc — скасувати), або фото — щоб замінити. Позначки «Додайте…» видно лише тут."
        : "Перегляд працює в ізольованій пісочниці. Клік по секції відкриває її в панелі. Позначки «Додайте…» видно лише тут; «Відкрити окремо» показує збережену версію без них.";
    };
    button.addEventListener("click", () => {
      S.visual = !S.visual;
      try { window.localStorage.setItem(VISUAL_KEY, S.visual ? "1" : "0"); } catch (_) { /* private mode */ }
      draw();
      if (S.spec) refreshPreview({ settle: true });
    });
    draw();
  }

  /* ---------- saving ---------- */

  async function staleDialog() {
    const reload = await PS.confirm("Це демо вже збережено з іншої вкладки або іншим збереженням. Щоб не перезаписати новішу версію, перезавантаж сторінку — незбережені зміни цієї вкладки буде втрачено.",
      { title: "Демо змінено в іншому місці", confirmLabel: "Перезавантажити" });
    if (reload) { S.saved = JSON.stringify(S.spec); window.location.reload(); }
  }

  /* A new version exists on the server: the history tab reloads its list. */
  function versionAdded(at) {
    S.demo.last_version_no = (S.demo.last_version_no || 0) + 1;
    S.demo.last_version_at = at || new Date().toISOString();
    S.versions = null;
    if (S.tab === "history") loadHistory();
  }

  async function save() {
    if (S.saving || !S.spec) return false;
    S.saving = true;
    updateStatus();
    const sent = JSON.stringify(S.spec);
    try {
      const result = await D.send(`${API}/spec`, "PUT", { spec: S.spec, revision: S.revision });
      const newVersion = result.demo.revision !== S.revision;
      S.revision = result.demo.revision;
      S.demo = { ...S.demo, ...result.demo };
      if (JSON.stringify(S.spec) === sent) {
        const normalized = JSON.stringify(result.spec);
        S.saved = normalized;
        if (normalized !== sent) { S.spec = result.spec; history.replacePresent(normalized); renderAll(); }
      } else {
        S.saved = JSON.stringify(result.spec);
      }
      if (newVersion) versionAdded(result.demo.updated_at);
      if (S.trash.length) { await syncAssets(); renderPhotos(); }
      renderHead();
      if (S.tab === "client") renderClient();
      return true;
    } catch (error) {
      if (error.code === "stale_revision") {
        await staleDialog();
      } else {
        PS.toast(error.message, "error");
      }
      return false;
    } finally {
      S.saving = false;
      updateStatus();
    }
  }

  /* ---------- history tab ---------- */

  const pad = (n) => String(n).padStart(2, "0");
  function stamp(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} — ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  async function loadHistory(force = false) {
    if (S.versionsLoading) return;
    if (S.versions && !force) { renderHistory(); return; }
    S.versionsLoading = true;
    if (!S.versions) $("de-pane-history").replaceChildren(h("p", { class: "small muted" }, "Завантаження історії…"));
    try {
      S.versions = await PS.api(`${API}/versions`);
    } catch (error) {
      $("de-pane-history").replaceChildren(h("p", { class: "note note--warning" }, error.message));
      return;
    } finally {
      S.versionsLoading = false;
    }
    renderHistory();
  }

  /* `current`: the newest version with the saved state's content (older identical ones
     only get a note: restoring them would change nothing). */
  function versionItem(version, current) {
    const view = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("eye", 14), h("span", {}, "Переглянути"));
    view.addEventListener("click", () => openVersion(version));
    const restore = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", disabled: version.is_current || null,
      title: version.is_current ? "Ця версія збігається з поточним збереженим станом" : "Зробити цю версію поточним станом демо" },
    D.icon("history", 14), h("span", {}, "Відновити"));
    restore.addEventListener("click", () => crm.busy(restore, () => restoreVersion(version)));
    return h("li", { class: `de-version${current ? " is-current" : ""}` },
      h("div", { class: "de-version__head" },
        h("strong", {}, `Версія ${version.version_no}`),
        current ? h("span", { class: "badge badge--success" }, "Поточна")
          : version.is_current ? h("span", { class: "small faint", title: "Вміст цієї версії такий самий, як у поточного збереженого стану" }, "= поточна") : null,
        h("span", { class: "small faint de-version__kind" }, version.kind_label)),
      h("span", { class: "small muted de-version__time" }, stamp(version.created_at)),
      version.note ? h("p", { class: "small de-version__note" }, version.note) : null,
      h("span", { class: "small faint" }, `${version.design_label || version.design_system || ""} · секцій: ${version.sections_total}`),
      h("div", { class: "de-row de-version__actions" }, view, restore));
  }

  function renderHistory() {
    const data = S.versions;
    if (!data) return;
    const current = data.items.find((version) => version.is_current);
    $("de-pane-history").replaceChildren(
      h("p", { class: "small muted de-pane__intro" },
        `Нова версія з'являється після кожного збереження, яке щось змінило. Зберігаються ${data.limit} останніх версій; відновлення нічого не видаляє — воно додає нову версію.`),
      dirty() ? h("p", { class: "note note--warning de-note" }, "Є незбережені зміни — їх ще немає в історії. Збережи демо, щоб вони стали новою версією.") : "",
      h("ol", { class: "de-versions" }, data.items.map((version) => versionItem(version, version === current))));
  }

  /* A saved version in a modal: the page as a client would see it, at a device width. */
  function openVersion(version) {
    const box = h("div", { class: "de-vframe" });
    const frame = h("iframe", { class: "de-vframe__frame", title: `Версія ${version.version_no}`, sandbox: SANDBOX,
      referrerpolicy: "no-referrer", src: `${API}/versions/${version.version_no}/preview` });
    box.append(frame);
    let device = "desktop";
    const size = () => {
      const width = DEVICES[device];
      const scale = Math.min(1, Math.max(0.2, box.clientWidth / width));
      frame.style.width = `${width}px`;
      frame.style.height = `${Math.round(box.clientHeight / scale)}px`;
      frame.style.transform = `scale(${scale})`;
      frame.style.left = `${Math.max(0, Math.round((box.clientWidth - width * scale) / 2))}px`;
    };
    const devices = h("div", { class: "de-devices", role: "group", "aria-label": "Ширина екрана" }, Object.keys(DEVICES).map((key) => {
      const button = h("button", { type: "button", class: "de-device", "aria-pressed": key === device ? "true" : "false", title: `${DEVICES[key]} px` },
        D.icon(DEVICE_ICONS[key], 16), h("span", {}, { desktop: "Комп'ютер", tablet: "Планшет", mobile: "Телефон" }[key]));
      button.addEventListener("click", () => {
        device = key;
        devices.querySelectorAll(".de-device").forEach((b) => b.setAttribute("aria-pressed", b === button ? "true" : "false"));
        size();
      });
      return button;
    }));
    const close = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Закрити"));
    const restore = version.is_current ? null
      : h("button", { type: "button", class: "btn btn--primary btn--text" }, D.icon("history", 14), h("span", {}, "Відновити цю версію"));
    const dialog = h("dialog", { class: "dialog de-version-dialog", "aria-label": `Перегляд версії ${version.version_no}` },
      h("div", { class: "de-version-dialog__head" },
        h("div", {}, h("h2", {}, `Версія ${version.version_no}`),
          h("p", { class: "small muted" }, `${stamp(version.created_at)} · ${version.kind_label}${version.note ? ` · ${version.note}` : ""}`)),
        devices),
      box,
      h("div", { class: "form__actions" }, restore, close));
    close.addEventListener("click", () => dialog.close());
    if (restore) {
      restore.addEventListener("click", () => crm.busy(restore, async () => {
        if (await restoreVersion(version)) dialog.close();
      }));
    }
    const observer = "ResizeObserver" in window ? new ResizeObserver(size) : null;
    dialog.addEventListener("close", () => { if (observer) observer.disconnect(); dialog.remove(); });
    document.body.append(dialog);
    dialog.showModal();
    if (observer) observer.observe(box);
    size();
  }

  async function restoreVersion(version) {
    const unsaved = dirty() ? " Незбережені зміни в редакторі теж буде замінено (до перезавантаження сторінки їх можна повернути кнопкою «Скасувати»)." : "";
    const ok = await PS.confirm(`Відновити версію ${version.version_no} від ${stamp(version.created_at)}? Поточний стан демо буде замінено її вмістом. Історія не зникне: з'явиться нова версія «Відновлено версію ${version.version_no}», тож повернутися можна будь-коли.${unsaved}`,
      { title: `Відновити версію ${version.version_no}`, confirmLabel: "Відновити" });
    if (!ok) return false;
    let result;
    try {
      result = await D.send(`${API}/versions/${version.version_no}/restore`, "POST", { revision: S.revision });
    } catch (error) {
      if (error.code === "stale_revision") { await staleDialog(); return false; }
      throw error;
    }
    S.revision = result.demo.revision;
    S.demo = { ...S.demo, ...result.demo };
    S.spec = result.spec;
    S.saved = JSON.stringify(result.spec);
    track(null);
    S.versions = { ...(S.versions || { limit: result.versions.length }), items: result.versions, revision: result.demo.revision };
    if (result.changed && result.versions.length) {
      S.demo.last_version_no = result.versions[0].version_no;
      S.demo.last_version_at = result.versions[0].created_at;
    }
    if (S.open && !S.spec.sections.some((s) => s.id === S.open)) S.open = null;
    await syncAssets();
    renderAll();
    renderHistory();
    updateStatus();
    refreshPreview({ settle: false });
    PS.toast(result.changed ? `Версію ${version.version_no} відновлено` : "Ця версія вже збігається з поточним станом", result.changed ? "success" : "info");
    return true;
  }

  /* ---------- client tab: client mode, link, ZIP ---------- */

  async function loadShare() {
    try {
      S.share = await PS.api(`${API}/share`);
      S.shareError = "";
    } catch (error) {
      S.share = null;
      S.shareError = error.message;
    }
    if (S.tab === "client") renderClient();
  }

  async function copyText(text, input) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        PS.toast("Посилання скопійовано", "success");
        return;
      }
    } catch (_) { /* fall back to selecting the field */ }
    input.focus();
    input.select();
    let copied = false;
    try { copied = document.execCommand("copy"); } catch (_) { copied = false; }
    PS.toast(copied ? "Посилання скопійовано" : "Не вдалося скопіювати автоматично: посилання виділено, натисни Ctrl+C", copied ? "success" : "info");
  }

  async function shareAction(button, method, suffix, message) {
    await crm.busy(button, async () => {
      S.share = await PS.api(`${API}/share${suffix}`, { method });
      S.demo.shared = S.share.active;
      renderClient();
      renderHead();
      PS.toast(message, "success");
    });
  }

  function shareBlock() {
    const share = S.share;
    if (!share) return [h("p", { class: "small muted" }, S.shareError || "Завантаження…")];
    const parts = [];
    const status = share.active ? `Посилання активне · створено ${stamp(share.created_at)}`
      : share.disabled_at ? `Посилання вимкнене ${stamp(share.disabled_at)}` : "Посилання ще не створено";
    parts.push(h("p", { class: `de-share__status small${share.active ? " is-on" : ""}` }, h("span", { class: "de-dot", "aria-hidden": "true" }), h("span", {}, status)));
    if (share.active) {
      const input = h("input", { type: "text", readonly: true, class: "de-share__url", "aria-label": "Посилання для клієнта" });
      input.value = share.url;
      input.addEventListener("focus", () => input.select());
      const copy = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, D.icon("copy", 14), h("span", {}, "Скопіювати"));
      copy.addEventListener("click", () => copyText(share.url, input));
      const open = h("a", { class: "btn btn--ghost btn--sm btn--text", href: share.url, target: "_blank", rel: "noopener noreferrer" }, D.icon("external", 14), h("span", {}, "Відкрити"));
      const rotate = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("refresh", 14), h("span", {}, "Створити нове посилання"));
      rotate.addEventListener("click", async () => {
        const ok = await PS.confirm("Старе посилання перестане працювати одразу, і клієнту треба буде надіслати нове. Створити нове посилання?",
          { title: "Нове посилання", confirmLabel: "Створити нове" });
        if (ok) shareAction(rotate, "POST", "/rotate", "Створено нове посилання; старе більше не працює");
      });
      const disable = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger" }, h("span", {}, "Вимкнути посилання"));
      disable.addEventListener("click", async () => {
        const ok = await PS.confirm("Вимкнути посилання? Клієнт більше не зможе відкрити демо за ним. Пізніше можна створити нове посилання (старе не повернеться).",
          { title: "Вимкнути посилання", confirmLabel: "Вимкнути", danger: true });
        if (ok) shareAction(disable, "DELETE", "", "Посилання вимкнено");
      });
      parts.push(h("div", { class: "de-share__row" }, input, copy), h("div", { class: "de-row de-share__actions" }, open, rotate, disable));
    } else {
      const create = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, D.icon("link", 14), h("span", {}, "Створити посилання"));
      create.addEventListener("click", () => shareAction(create, "POST", "", "Посилання створено"));
      parts.push(h("div", { class: "de-row" }, create));
    }
    parts.push(h("p", { class: "small faint" }, "Посилання показує останню збережену версію (не чернетку редактора) і лише те, що є на сайті: без CRM-статусу, пріоритету, нотаток і внутрішніх даних. Сторінку не індексують пошукові системи."));
    if (dirty()) parts.push(h("p", { class: "note note--warning de-note" }, "Є незбережені зміни: клієнт побачить їх лише після збереження демо."));
    parts.push(share.local_only
      ? h("p", { class: "note de-note" }, `PROSPECT STUDIO працює на твоєму комп'ютері (${share.base_url}), тож посилання відкривається лише тут або в локальній мережі. Щоб клієнт відкрив його зі свого пристрою, застосунок має бути доступний з інтернету, а в .env — вказано PUBLIC_BASE_URL (див. README). Клієнту надсилай публічну сторінку (вище) або сайт з «Експортувати ZIP».`)
      : h("p", { class: "small faint" }, `Адреса з PUBLIC_BASE_URL: ${share.base_url}. Посилання працює, поки PROSPECT STUDIO запущено й доступно за цією адресою.`));
    return parts;
  }

  /* Stage 11.6: the page on the separate public demo server (demo-publish.js). */
  function publishBlock() {
    if (!PS.publish) return h("p", { class: "small muted" }, "Модуль публікації не завантажено");
    if (!S.publish) {
      S.publish = PS.publish.block({ api: API, dirty, save });
      S.publishRevision = S.revision;
    } else if (S.publishRevision !== S.revision) {  // saved since: "outdated" may change
      S.publishRevision = S.revision;
      S.publish.reload();
    } else {
      S.publish.render();
    }
    return S.publish.element;
  }

  function shareFold() {
    if (S.shareOpen === undefined && S.share) S.shareOpen = Boolean(S.share.active && !S.share.local_only);
    const box = fold("Додатково: внутрішнє посилання застосунку (/p/…)", Boolean(S.shareOpen),
      h("p", { class: "small muted" }, "Відкриває демо безпосередньо з PROSPECT STUDIO. Клієнту воно підходить, лише якщо застосунок доступний з інтернету й у .env вказано PUBLIC_BASE_URL; тоді воно підставляється в повідомлення, коли демо не опубліковане."),
      ...shareBlock());
    box.addEventListener("toggle", () => { S.shareOpen = box.open; });
    return box;
  }

  function renderClient() {
    const pane = $("de-pane-client");
    if (!S.spec) return;
    const view = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("user", 14), h("span", {}, "Перегляд як клієнт"));
    view.addEventListener("click", () => openClient());
    const zip = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, D.icon("download", 14), h("span", {}, "Експортувати ZIP"));
    zip.addEventListener("click", () => exportZip(zip));
    pane.replaceChildren(
      group("Перегляд як клієнт",
        h("p", { class: "small muted" }, "Повноекранний перегляд поточного стану без панелей, рамок і позначок «Додайте…» — так сайт побачить клієнт. Вийти — Esc або кнопка «Вийти»."),
        h("div", { class: "de-row" }, view)),
      /* Stage 12.1: one link for the client — the published page. The same link goes into
         {{demo_link}}, the brief and the proposal; the app's own /p/ link is kept under
         "Додатково" (it reaches the client only with PUBLIC_BASE_URL). */
      group("Посилання для клієнта: публічна сторінка",
        h("p", { class: "small muted" }, "Саме це посилання підставляється в шаблони повідомлень ({{demo_link}}), бриф і комерційну пропозицію. Посилання, що відкривається лише на цьому комп'ютері, клієнту не надсилається."),
        publishBlock()),
      group("Експорт ZIP",
        h("p", { class: "small muted" }, "Готовий статичний сайт зі збереженої версії: index.html, стилі, скрипти, фото й README з інструкцією. Відкривається без PROSPECT STUDIO, Python і бази даних; його можна завантажити на будь-який хостинг."),
        h("div", { class: "de-row" }, zip)),
      shareFold());
  }

  async function exportZip(button) {
    if (dirty()) {
      const ok = await PS.confirm("ZIP створюється зі збереженої версії демо. Зберегти поточні зміни й експортувати?",
        { title: "Експорт ZIP", confirmLabel: "Зберегти й експортувати" });
      if (!ok || !(await save())) return;
    }
    await crm.busy(button, async () => {
      const file = await PS.download(`${API}/export`, { filename: "website.zip" });
      PS.toast(`ZIP завантажено: ${file.name} (${D.formatBytes(file.size)})`, "success");
    });
  }

  /* Client mode: the current state (saved or not) in public mode, full screen. */
  function openClient() {
    if (S.client || !S.spec) return;
    const opener = document.activeElement;
    const stageBox = h("div", { class: "de-client__stage" }, h("p", { class: "de-client__msg" }, "Завантаження…"));
    const exit = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", title: "Вийти (Esc)" }, D.icon("close", 14), h("span", {}, "Вийти"));
    const devices = h("div", { class: "de-devices", role: "group", "aria-label": "Ширина екрана" }, Object.keys(CLIENT_WIDTHS).map((key) => {
      const button = h("button", { type: "button", class: "de-device", "aria-pressed": key === "desktop" ? "true" : "false" },
        D.icon(DEVICE_ICONS[key], 16), h("span", {}, { desktop: "Комп'ютер", tablet: "Планшет", mobile: "Телефон" }[key]));
      button.addEventListener("click", () => {
        S.client.device = key;
        devices.querySelectorAll(".de-device").forEach((b) => b.setAttribute("aria-pressed", b === button ? "true" : "false"));
        sizeClient();
      });
      return button;
    }));
    const bar = h("div", { class: "de-client__bar" },
      h("span", { class: "de-client__label" }, h("strong", {}, "Перегляд як клієнт"),
        h("span", { class: "small" }, dirty() ? " · поточний стан, ще не збережений" : " · збережений стан")),
      devices, exit);
    const hot = h("div", { class: "de-client__hot", "aria-hidden": "true" });
    const overlay = h("div", { class: "de-client is-bar", role: "dialog", "aria-modal": "true", "aria-label": "Перегляд як клієнт", tabindex: "-1" }, hot, bar, stageBox);
    S.client = { overlay, stageBox, frame: null, device: "desktop", timer: 0, opener };
    const showBar = () => {
      overlay.classList.add("is-bar");
      window.clearTimeout(S.client.timer);
      S.client.timer = window.setTimeout(() => {
        if (S.client && !bar.matches(":hover") && !bar.contains(document.activeElement)) overlay.classList.remove("is-bar");
      }, 2600);
    };
    hot.addEventListener("mouseenter", showBar);
    bar.addEventListener("mousemove", showBar);
    bar.addEventListener("focusin", showBar);
    bar.addEventListener("mouseleave", showBar);
    exit.addEventListener("click", () => closeClient());
    document.body.append(overlay);
    document.body.classList.add("de-client-open");
    overlay.focus();
    showBar();
    if ("ResizeObserver" in window) { S.client.observer = new ResizeObserver(sizeClient); S.client.observer.observe(stageBox); }
    D.send(`${API}/preview`, "POST", { spec: S.spec, mode: "public" }).then((result) => {
      if (!S.client || S.client.overlay !== overlay) return;
      const frame = h("iframe", { class: "de-client__frame", title: "Демо-сайт очима клієнта", sandbox: SANDBOX, referrerpolicy: "no-referrer" });
      frame.srcdoc = result.html;
      S.client.frame = frame;
      stageBox.replaceChildren(frame);
      sizeClient();
    }).catch((error) => {
      if (S.client && S.client.overlay === overlay) stageBox.replaceChildren(h("p", { class: "de-client__msg" }, error.message));
    });
  }

  function sizeClient() {
    const client = S.client;
    if (!client || !client.frame) return;
    const available = client.stageBox.clientWidth;
    const width = CLIENT_WIDTHS[client.device] || available;
    const scale = Math.min(1, available / width);
    const frame = client.frame;
    frame.style.width = `${width}px`;
    frame.style.height = `${Math.round(client.stageBox.clientHeight / scale)}px`;
    frame.style.transform = `scale(${scale})`;
    frame.style.left = `${Math.max(0, Math.round((available - width * scale) / 2))}px`;
    frame.classList.toggle("is-device", width < available);
  }

  function closeClient() {
    const client = S.client;
    if (!client) return;
    S.client = null;
    window.clearTimeout(client.timer);
    if (client.observer) client.observer.disconnect();
    client.overlay.remove();
    document.body.classList.remove("de-client-open");
    if (client.opener && document.body.contains(client.opener)) client.opener.focus();
  }

  /* ---------- head, tabs, layout ---------- */

  function renderHead() {
    const demo = S.demo;
    const title = $("de-title");
    if (document.activeElement !== title) title.value = demo.title;
    const design = designOf(S.spec.design_system);
    const template = S.catalog.templates.find((t) => t.key === S.spec.category);
    $("de-sub").replaceChildren(
      demo.business_live ? h("a", { href: `/leads/${demo.business_id}` }, demo.business_name || `Бізнес #${demo.business_id}`)
        : h("span", { class: "faint" }, `${demo.business_name || "Бізнес"} (запис видалено)`),
      h("span", { class: "faint" }, " · "), h("span", {}, template ? template.label : S.spec.category),
      h("span", { class: "faint" }, " · "), h("span", { class: "ds-chip ds-chip--design" }, design ? design.label
        : S.catalog.library ? `${S.catalog.library.title} ${S.catalog.library.version}` : S.spec.design_system),
      h("span", { class: "faint" }, " · "), h("span", { class: "badge" }, demo.status_label),
      h("span", { class: "faint" }, demo.last_version_no
        ? ` · версія ${demo.last_version_no} · збережено ${crm.relative(demo.last_version_at || demo.updated_at)}`
        : ` · оновлено ${crm.relative(demo.updated_at)}`),
      demo.shared ? h("span", { class: "badge de-badge-link", title: "Клієнтське посилання увімкнене" }, D.icon("link", 12), h("span", {}, "посилання")) : "");
  }

  function renderAll() {
    renderSections();
    renderDesign();
    renderBusiness();
    renderPhotos();
    if (S.demo) renderHead();
  }

  function selectTab(name) {
    S.tab = name;
    root.querySelectorAll(".de-tab").forEach((tab) => {
      const active = tab.dataset.tab === name;
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.tabIndex = active ? 0 : -1;
    });
    root.querySelectorAll(".de-pane").forEach((pane) => { pane.hidden = pane.id !== `de-pane-${name}`; });
    if (!S.spec) return;
    if (name === "history") loadHistory();
    if (name === "client") { renderClient(); loadShare(); }
  }

  function setupTabs() {
    const tabs = [...root.querySelectorAll(".de-tab")];
    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => selectTab(tab.dataset.tab));
      tab.addEventListener("keydown", (event) => {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        event.preventDefault();
        const next = tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
        next.focus();
        selectTab(next.dataset.tab);
      });
    });
  }

  function setupDevices() {
    root.querySelectorAll(".de-device").forEach((button) => {
      button.prepend(D.icon(DEVICE_ICONS[button.dataset.device], 16));
      button.addEventListener("click", () => {
        S.device = button.dataset.device;
        root.querySelectorAll(".de-device").forEach((b) => b.setAttribute("aria-pressed", b === button ? "true" : "false"));
        layoutStage();
      });
    });
    if ("ResizeObserver" in window) new ResizeObserver(() => layoutStage()).observe(stage);
    else window.addEventListener("resize", layoutStage);
  }

  // Native undo stays in text fields (Ctrl+Z there undoes typing in the field).
  const isTextTarget = (el) => Boolean(el) && (el.isContentEditable || el.tagName === "TEXTAREA"
    || (el.tagName === "INPUT" && !/^(checkbox|radio|range|color|button|submit|file)$/i.test(el.type || "")));

  function setupActions() {
    saveBtn.addEventListener("click", () => save());
    $("de-replay").addEventListener("click", () => refreshPreview({ settle: false }));
    $("de-undo").prepend(D.icon("undo", 17));
    $("de-redo").prepend(D.icon("redo", 17));
    $("de-undo").addEventListener("click", undo);
    $("de-redo").addEventListener("click", redo);
    $("de-client").addEventListener("click", () => openClient());
    const exportBtn = $("de-export");
    exportBtn.addEventListener("click", () => exportZip(exportBtn));
    document.addEventListener("keydown", (event) => {
      if (S.client && event.key === "Escape") { event.preventDefault(); closeClient(); return; }
      if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
      const key = (event.key || "").toLowerCase();
      if (key === "s") {
        event.preventDefault();
        if (dirty()) save();
        return;
      }
      if (key !== "z" && key !== "y") return;
      if (!S.spec || S.client || isTextTarget(event.target) || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      if (key === "y" || event.shiftKey) redo();
      else undo();
    });
    window.addEventListener("beforeunload", (event) => {
      if (dirty()) { event.preventDefault(); event.returnValue = ""; }
    });

    const title = $("de-title");
    title.addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); title.blur(); } });
    title.addEventListener("change", async () => {
      const value = title.value.trim();
      if (!value) { title.value = S.demo.title; return; }
      if (value === S.demo.title) return;
      try {
        const row = await D.send(API, "PATCH", { title: value });
        S.demo = { ...S.demo, ...row };
        renderHead();
        PS.toast("Назву демо змінено", "success");
      } catch (error) {
        PS.toast(error.message, "error");
        title.value = S.demo.title;
      }
    });

    const duplicate = $("de-duplicate");
    duplicate.addEventListener("click", async () => {
      if (dirty()) {
        const ok = await PS.confirm("Копія створюється зі збереженої версії. Зберегти поточні зміни й створити копію?", { title: "Дублювати демо", confirmLabel: "Зберегти й дублювати" });
        if (!ok || !(await save())) return;
      }
      await crm.busy(duplicate, async () => {
        const copy = await D.send(`${API}/duplicate`, "POST", {});
        window.location.href = `/demo-studio/${copy.id}`;
      });
    });

    const remove = $("de-delete");
    remove.addEventListener("click", async () => {
      const ok = await PS.confirm(`Видалити демо «${S.demo.title}» разом з його фото? Картка бізнесу не зміниться. Дію не можна скасувати.`,
        { title: "Видалити демо-сайт", confirmLabel: "Видалити", danger: true });
      if (!ok) return;
      await crm.busy(remove, async () => {
        await PS.api(`${API}?confirm=true`, { method: "DELETE" });
        S.saved = JSON.stringify(S.spec);
        window.location.href = "/demo-studio";
      });
    });
  }

  /* Stage 12.2: «Режим фокусу» — the app's sidebar hides (its own attribute: the saved
     collapsed / expanded choice of the sidebar stays as it is), the panel narrows, the
     preview widens; the scale follows the new width through the stage's ResizeObserver. */
  const FOCUS_KEY = "ps.demo.focus";

  function setupFocus() {
    const button = $("de-focus");
    if (!button) return;
    const apply = (on) => {
      if (on) document.documentElement.dataset.focus = "on";
      else delete document.documentElement.dataset.focus;
      button.setAttribute("aria-pressed", on ? "true" : "false");
      button.querySelector("span").textContent = on ? "Вийти з режиму фокусу" : "Режим фокусу";
      button.title = on ? "Повернути бічне меню й звичайну ширину панелі" : "Сховати бічне меню застосунку й розширити редактор (повернути — цією ж кнопкою)";
      layoutStage();
    };
    let on = false;
    try { on = localStorage.getItem(FOCUS_KEY) === "1"; } catch (_) { /* storage is unavailable */ }
    apply(on);
    button.addEventListener("click", () => {
      on = !on;
      apply(on);
      try { localStorage.setItem(FOCUS_KEY, on ? "1" : "0"); } catch (_) { /* storage is unavailable */ }
    });
  }

  async function init() {
    setupTabs();
    setupDevices();
    setupFocus();
    setupActions();
    setupFocusSync();
    setupVisual();
    updateStatus(" ");
    if (root.dataset.ready !== "1") return;
    try {
      let [catalog, demo] = await Promise.all([PS.api("/api/demo-studio/catalog"), PS.api(API)]);
      // Demo Studio 2.0: a demo made from a template library version gets the catalog of its
      // pinned template (same shape + a "library" block). Old demos keep the catalog above.
      if (demo.site_spec && demo.site_spec.schema_version === 2) catalog = await PS.api(`${API}/editor-catalog`);
      S.catalog = catalog;
      S.types = Object.fromEntries(catalog.sections.map((type) => [type.key, type]));
      S.demo = demo;
      S.assets = demo.assets || [];
      S.revision = demo.revision;
      S.spec = clone(demo.site_spec);
      S.saved = JSON.stringify(S.spec);
      history.reset(S.saved);
    } catch (error) {
      $("de-state").replaceChildren(h("div", { class: "card empty" },
        h("h2", {}, error.status === 404 ? "Демо-сайт не знайдено" : "Не вдалося відкрити демо"),
        h("p", { class: "muted" }, error.message),
        h("a", { class: "btn btn--primary btn--text", href: "/demo-studio" }, h("span", {}, "До списку демо"))));
      return;
    }
    $("de-body").hidden = false;
    ["de-title", "de-duplicate", "de-delete", "de-client", "de-export"].forEach((id) => { $(id).disabled = false; });
    updateUndo();
    document.title = `${S.demo.title} · Demo Studio`;
    renderAll();
    updateStatus();
    layoutStage();
    refreshPreview({ settle: false });
  }

  init();
})();
