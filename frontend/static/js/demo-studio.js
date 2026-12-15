/* Demo Studio (stage 9): the list of demo sites and the "new demo" dialog.
   Everything is decided by the server (template suggestion, generation, validation);
   this page only collects the choice and shows results. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const D = PS.demo;
  const crm = PS.crm;
  const $ = (id) => document.getElementById(id);

  const root = $("ds-root");
  if (!root) return;

  const ready = root.dataset.ready === "1";
  const PAGE = 24;
  const state = { designs: [], templates: [], library: [], items: [], total: 0, offset: 0, loading: false, seq: 0 };
  const listEl = $("ds-list");
  const stateEl = $("ds-state");
  const moreBtn = $("ds-more");
  const filters = $("ds-filters");
  const summary = $("ds-summary");

  const designOf = (key) => state.designs.find((d) => d.key === key);
  const templateOf = (key) => state.templates.find((t) => t.key === key);

  function errorNote(error) {
    return h("p", { class: "note note--warning", role: "alert" }, error.message || String(error));
  }

  /* ---------- list ---------- */

  function params(offset) {
    const data = new FormData(filters);
    const query = new URLSearchParams();
    for (const key of ["q", "design", "template", "sort"]) {
      const value = String(data.get(key) || "").trim();
      if (value) query.set(key, value);
    }
    const sort = query.get("sort") || "updated";
    query.set("direction", sort === "title" || sort === "business" ? "asc" : "desc");
    query.set("limit", String(PAGE));
    query.set("offset", String(offset));
    return query;
  }

  async function load(reset) {
    const seq = ++state.seq;
    const offset = reset ? 0 : state.offset;
    state.loading = true;
    moreBtn.disabled = true;
    try {
      const page = await PS.api(`/api/demo-studio/demos?${params(offset)}`);
      if (seq !== state.seq) return;
      state.items = reset ? page.items : state.items.concat(page.items);
      state.total = page.total;
      state.offset = offset + page.items.length;
      render();
    } catch (error) {
      if (seq === state.seq) stateEl.replaceChildren(errorNote(error));
    } finally {
      if (seq === state.seq) { state.loading = false; moreBtn.disabled = false; }
    }
  }

  function filtered() {
    const data = new FormData(filters);
    return ["q", "design", "template"].some((key) => String(data.get(key) || "").trim());
  }

  function render() {
    stateEl.replaceChildren();
    listEl.replaceChildren(...state.items.map(card));
    moreBtn.hidden = state.offset >= state.total;
    summary.textContent = state.total
      ? `Демо-сайтів: ${PS.formatNumber(state.total)}${state.items.length < state.total ? ` · показано ${PS.formatNumber(state.items.length)}` : ""}`
      : "";
    $("ds-showcase").hidden = state.total > 0 || filtered();
    if (!state.total) {
      stateEl.append(filtered()
        ? h("div", { class: "card empty" }, h("p", { class: "muted" }, "Нічого не знайдено за цими фільтрами."))
        : h("div", { class: "card empty ds-empty" },
          h("div", { class: "empty__icon" }, D.icon("spark", 28)),
          h("h2", {}, "Ще немає жодного демо-сайту"),
          h("p", { class: "muted" }, "Відкрий картку бізнесу в розділі «Ліди» і натисни «Створити демо-сайт» або створи демо тут: обери бізнес, шаблон категорії та дизайн-систему."),
          h("button", { type: "button", class: "btn btn--primary btn--text", onclick: () => openCreate() },
            D.icon("plus", 16), h("span", {}, "Створити демо"))));
    }
  }

  function card(item) {
    const href = `/demo-studio/${item.id}`;
    const business = item.business_live
      ? h("a", { href: `/leads/${item.business_id}` }, item.business_name || `Бізнес #${item.business_id}`)
      : h("span", { class: "faint" }, `${item.business_name || "Бізнес"} (запис видалено)`);
    const duplicate = h("button", { type: "button", class: "btn btn--ghost btn--sm", title: "Дублювати", "aria-label": `Дублювати «${item.title}»` }, D.icon("copy", 16));
    const remove = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--danger", title: "Видалити", "aria-label": `Видалити «${item.title}»` }, D.icon("trash", 16));
    duplicate.addEventListener("click", () => crm.busy(duplicate, async () => {
      const copy = await D.send(`/api/demo-studio/demos/${item.id}/duplicate`, "POST", {});
      PS.toast(`Створено копію «${copy.title}»`, "success");
      await load(true);
    }));
    remove.addEventListener("click", () => removeDemo(item, remove));
    return h("article", { class: "card ds-card", "data-id": item.id },
      h("a", { class: "ds-card__thumb", href, tabindex: "-1", "aria-hidden": "true" }, D.mock(item.design_system, item.colors)),
      h("div", { class: "ds-card__body" },
        h("h2", { class: "ds-card__title" }, h("a", { href }, item.title)),
        h("p", { class: "ds-card__biz small" }, D.icon("building", 14), business, item.business_city ? h("span", { class: "faint" }, ` · ${item.business_city}`) : null),
        h("div", { class: "ds-card__chips" },
          h("span", { class: "ds-chip" }, item.template_label),
          h("span", { class: "ds-chip ds-chip--design", "data-design": item.design_system }, item.design_label),
          h("span", { class: "badge" }, item.status_label)),
        h("dl", { class: "ds-card__meta small" },
          h("div", {}, h("dt", {}, "Створено"), h("dd", {}, crm.fmtDateTime(item.created_at))),
          h("div", {}, h("dt", {}, "Оновлено"), h("dd", { title: crm.fmtDateTime(item.updated_at) }, crm.relative(item.updated_at))),
          h("div", {}, h("dt", {}, "Секції"), h("dd", {}, `${item.sections_visible} з ${item.sections_total}`))),
        h("div", { class: "ds-card__actions" },
          h("a", { class: "btn btn--primary btn--sm btn--text", href }, h("span", {}, "Редагувати")),
          h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/api/demo-studio/demos/${item.id}/preview`, target: "_blank", rel: "noopener noreferrer" },
            D.icon("external", 14), h("span", {}, "Перегляд")),
          h("span", { class: "ds-card__spacer" }), duplicate, remove)));
  }

  async function removeDemo(item, button) {
    const ok = await PS.confirm(`Видалити демо «${item.title}»? Разом із ним буде видалено його фото. Картка бізнесу не зміниться. Дію не можна скасувати.`,
      { title: "Видалити демо-сайт", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await crm.busy(button, async () => {
      await PS.api(`/api/demo-studio/demos/${item.id}?confirm=true`, { method: "DELETE" });
      PS.toast("Демо-сайт видалено", "success");
      await load(true);
    });
  }

  function fillFilters() {
    crm.fillOptions($("ds-f-design"), state.designs.map((d) => ({ key: d.key, label: d.label })), "", "Усі");
    crm.fillOptions($("ds-f-template"), state.templates.map((t) => ({ key: t.key, label: t.label })), "", "Усі");
  }

  function renderShowcase() {
    $("ds-showcase-grid").replaceChildren(...state.designs.map((design) =>
      h("article", { class: "ds-show" },
        D.mock(design.key, design.palettes[0] && design.palettes[0].colors),
        h("h3", {}, design.label),
        h("p", { class: "small muted" }, design.tagline),
        h("ul", { class: "ds-show__traits small" }, design.traits.slice(0, 4).map((trait) => h("li", {}, trait))))));
  }

  /* ---------- create dialog ---------- */

  function leadLine(lead) {
    return [lead.category_name, lead.city_name].filter(Boolean).join(" · ") || "Категорія й місто не вказані";
  }

  async function openCreate(businessId) {
    if (!ready || !state.designs.length) return;
    const choice = { business: null, template: "", suggested: null, design: "apple_glass", palette: null, all: false };

    const title = h("h2", { id: "ds-create-title" }, "Новий демо-сайт");
    const businessBox = h("div", { class: "ds-create__business" });
    const search = h("input", { type: "search", maxlength: "100", placeholder: "Назва бізнесу, телефон або email", "aria-label": "Пошук бізнесу" });
    const results = h("ul", { class: "ds-results", role: "listbox", "aria-label": "Знайдені бізнеси" });
    const searchWrap = h("div", { class: "ds-create__search" }, h("label", { class: "field" }, h("span", {}, "Бізнес із бази"), search), results);
    const templateSelect = h("select", { name: "template" });
    const templateHint = h("p", { class: "small muted ds-hint" });
    const designGrid = h("div", { class: "ds-designs", role: "radiogroup", "aria-label": "Дизайн-система" });
    const paletteRow = h("div", { class: "ds-palettes", role: "radiogroup", "aria-label": "Палітра" });
    const allCheck = h("input", { type: "checkbox", name: "all" });
    const nameInput = h("input", { type: "text", name: "title", maxlength: "200" });
    const submit = h("button", { type: "submit", class: "btn btn--primary btn--text", disabled: true }, D.icon("spark", 16), h("span", {}, "Створити демо"));
    const cancel = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
    const errorBox = h("div", { "aria-live": "polite" });
    const librarySelect = h("select", { name: "library" });
    const libraryReason = h("p", { class: "small ds-hint", id: "ds-library-reason" });
    const libraryStep = state.library.length ? h("fieldset", { class: "ds-step" }, h("legend", {}, h("b", {}, "4"), "Шаблон бібліотеки (новий формат)"),
      h("label", { class: "field" }, h("span", {}, "Замість дизайн-системи можна взяти конкретну версію шаблону бібліотеки"), librarySelect),
      libraryReason,
      h("p", { class: "small muted ds-hint" }, "Демо буде закріплене за цією версією шаблону, дані бізнесу перенесуться автоматично. Старі демо не змінюються.")) : null;

    const form = h("form", { class: "form ds-create__form", novalidate: true },
      title,
      h("p", { class: "dialog__lead" }, "Демо збирається з даних картки бізнесу: назва, категорія, місто, адреса, телефони, email і соцмережі. Відгуки, ціни, графік, працівники й досягнення не вигадуються: на їхньому місці редактор покаже «Додайте…»."),
      h("fieldset", { class: "ds-step" }, h("legend", {}, h("b", {}, "1"), "Бізнес"), businessBox, searchWrap),
      h("fieldset", { class: "ds-step" }, h("legend", {}, h("b", {}, "2"), "Шаблон категорії"),
        h("label", { class: "field" }, h("span", {}, "Набір секцій під тип бізнесу"), templateSelect), templateHint),
      h("fieldset", { class: "ds-step" }, h("legend", {}, h("b", {}, "3"), "Дизайн-система"), designGrid,
        h("div", { class: "ds-palette-wrap" }, h("span", { class: "small muted" }, "Палітра"), paletteRow),
        h("label", { class: "check small" }, allCheck, h("span", {}, "Створити одразу 4 варіанти — по одному в кожній дизайн-системі"))),
      libraryStep,
      h("label", { class: "field" }, h("span", {}, "Назва демо (необов'язково)"), nameInput),
      errorBox,
      h("div", { class: "form__actions" }, submit, cancel));
    const dialog = h("dialog", { class: "dialog ds-create", "aria-labelledby": "ds-create-title" }, form);

    crm.fillOptions(templateSelect, state.templates.map((t) => ({ key: t.key, label: t.label })), "", "Автоматично за категорією");
    if (libraryStep) {
      crm.fillOptions(librarySelect, state.library.map((t) => ({ key: t.id, label: `${t.title.uk} · версія ${t.version}` })), "", "Не використовувати");
      librarySelect.addEventListener("change", () => {
        const on = Boolean(librarySelect.value);
        form.querySelectorAll(".ds-step").forEach((step, index) => { if (index === 1 || index === 2) step.hidden = on; });
      });
    }

    function namePlaceholder() {
      const name = choice.business ? choice.business.name : "Назва бізнесу";
      nameInput.placeholder = choice.all ? `${name} · (назва дизайну)` : `${name} · ${(designOf(choice.design) || {}).label || ""}`;
    }

    function renderTemplateHint() {
      const picked = templateSelect.value;
      const effective = picked || choice.suggested || "shop";
      const template = templateOf(effective);
      const parts = [];
      if (!picked) {
        parts.push(choice.suggested
          ? (choice.category
            ? `Рекомендовано для категорії «${choice.category}»: ${templateOf(choice.suggested).label}.`
            : `Рекомендовано за назвою бізнесу: ${templateOf(choice.suggested).label}.`)
          : choice.business ? "Для категорії бізнесу немає точного шаблону: буде використано «Магазин» — обери інший, якщо він ближчий." : "Шаблон підбирається за категорією бізнесу.");
      }
      if (template) parts.push(`Секції: ${template.sections.map((s) => s.title).join(", ")}.`);
      templateHint.textContent = parts.join(" ");
    }

    function renderDesigns() {
      designGrid.replaceChildren(...state.designs.map((design) => {
        const selected = !choice.all && design.key === choice.design;
        const palette = design.palettes.find((p) => p.key === choice.palette) || design.palettes[0];
        const button = h("button", { type: "button", class: `ds-design${selected || choice.all ? " is-selected" : ""}`, role: "radio",
          "aria-checked": selected || choice.all ? "true" : "false", "data-design": design.key },
          D.mock(design.key, (selected ? palette : design.palettes[0]).colors),
          h("span", { class: "ds-design__name" }, design.label),
          h("span", { class: "ds-design__tag small muted" }, design.tagline));
        button.addEventListener("click", () => {
          if (choice.all) { choice.all = false; allCheck.checked = false; }
          if (choice.design !== design.key) choice.palette = null;
          choice.design = design.key;
          renderDesigns();
        });
        return button;
      }));
      const design = designOf(choice.design);
      paletteRow.closest(".ds-palette-wrap").hidden = choice.all;
      paletteRow.replaceChildren(...design.palettes.map((palette, index) => {
        const active = choice.palette ? palette.key === choice.palette : index === 0;
        const button = h("button", { type: "button", class: `ds-palette${active ? " is-selected" : ""}`, role: "radio",
          "aria-checked": active ? "true" : "false", title: palette.label }, D.swatches(palette.colors), h("span", { class: "small" }, palette.label));
        button.addEventListener("click", () => { choice.palette = palette.key; renderDesigns(); });
        return button;
      }));
      namePlaceholder();
    }

    function contactsLine(lead) {
      const counts = {};
      for (const contact of lead.contacts || []) counts[contact.type] = (counts[contact.type] || 0) + 1;
      const parts = [];
      if (counts.PHONE) parts.push(`телефонів: ${counts.PHONE}`);
      if (counts.EMAIL) parts.push(`email: ${counts.EMAIL}`);
      const social = Object.entries(counts).filter(([type]) => !["PHONE", "EMAIL"].includes(type)).reduce((sum, [, n]) => sum + n, 0);
      if (social) parts.push(`соцмереж і посилань: ${social}`);
      return parts.length ? `У демо потраплять ${parts.join(", ")}.` : "Контактів немає: кнопки дзвінка й листа з'являться, коли додаси контакти в демо або в картці.";
    }

    async function selectBusiness(lead) {
      choice.business = lead;
      submit.disabled = false;
      const change = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Змінити"));
      change.addEventListener("click", () => {
        choice.business = null; choice.suggested = null; submit.disabled = true;
        businessBox.replaceChildren(); searchWrap.hidden = false; search.focus(); renderTemplateHint(); namePlaceholder();
      });
      const contacts = h("p", { class: "small muted" }, lead.contacts ? contactsLine(lead) : "");
      businessBox.replaceChildren(h("div", { class: "ds-picked" },
        h("div", {}, h("strong", {}, lead.name), h("p", { class: "small muted" }, leadLine(lead)), contacts), change));
      searchWrap.hidden = true;
      namePlaceholder();
      try {
        const [templates, detail] = await Promise.all([
          PS.api(`/api/demo-studio/templates?business_id=${lead.id}`),
          lead.contacts ? Promise.resolve(lead) : PS.api(`/api/crm/leads/${lead.id}`),
        ]);
        if (choice.business !== lead) return;
        choice.suggested = templates.suggested;
        choice.category = templates.business_category;
        contacts.textContent = contactsLine(detail);
        const template = templateOf(choice.suggested);
        if (template && template.recommended_design && !choice.touchedDesign) {
          choice.design = template.recommended_design; choice.palette = null; renderDesigns();
        }
      } catch (error) {
        errorBox.replaceChildren(errorNote(error));
      }
      renderTemplateHint();
      // Stage 7: the library template recommended for this business (deterministic rules), with the reason.
      if (libraryStep && PS.smartDemo) {
        libraryReason.textContent = "";
        try {
          const rec = await PS.smartDemo.recommendation(lead.id);
          if (choice.business !== lead) return;
          libraryReason.textContent = rec.reason;
          if (rec.template && state.library.some((t) => t.id === rec.template)) {
            librarySelect.value = rec.template;
            librarySelect.dispatchEvent(new Event("change"));
          }
        } catch (_) { /* no recommendation: the dialog works as before */ }
      }
    }

    const runSearch = PS.debounce(async () => {
      const q = search.value.trim();
      if (q.length < 2) { results.replaceChildren(); return; }
      try {
        const page = await PS.api(`/api/crm/leads?q=${encodeURIComponent(q)}&limit=8`);
        if (search.value.trim() !== q) return;
        results.replaceChildren(...(page.items.length ? page.items.map((lead) => {
          const option = h("li", {}, h("button", { type: "button", class: "ds-result", role: "option" },
            h("strong", {}, lead.name), h("span", { class: "small muted" }, leadLine(lead))));
          option.firstChild.addEventListener("click", () => selectBusiness(lead));
          return option;
        }) : [h("li", { class: "small muted ds-results__none" }, "Нічого не знайдено")]));
      } catch (error) {
        results.replaceChildren(h("li", { class: "small" }, error.message));
      }
    }, 250);

    search.addEventListener("input", runSearch);
    templateSelect.addEventListener("change", renderTemplateHint);
    designGrid.addEventListener("click", () => { choice.touchedDesign = true; });
    allCheck.addEventListener("change", () => { choice.all = allCheck.checked; renderDesigns(); });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => dialog.remove());

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!choice.business) { search.focus(); return; }
      if (librarySelect.value) {           // Demo Studio 2.0: a demo from a library template version
        const picked = state.library.find((t) => t.id === librarySelect.value);
        errorBox.replaceChildren();
        submit.disabled = true;
        try {
          // Stage 7: the same path as the one-click button (the business data with its origin);
          // this dialog is an explicit «new demo», so existing demos are confirmed (never changed).
          const made = await D.send("/api/demo-studio/library/smart-demos", "POST",
            { business_id: choice.business.id, template: picked.id, confirm_new: true, title: nameInput.value.trim() || null });
          window.location.href = `/demo-studio/${made.demo.id}`;
        } catch (error) {
          errorBox.replaceChildren(errorNote(error));
          submit.disabled = false;
        }
        return;
      }
      const body = { business_id: choice.business.id, template: templateSelect.value || null, title: nameInput.value.trim() || null };
      if (choice.all) body.designs = state.designs.map((d) => d.key);
      else { body.design = choice.design; body.palette = choice.palette; }
      errorBox.replaceChildren();
      submit.disabled = true;
      submit.classList.add("is-loading");
      try {
        const created = await D.send("/api/demo-studio/demos", "POST", body);
        if (created.length === 1) { window.location.href = `/demo-studio/${created[0].id}`; return; }
        dialog.close();
        PS.toast(`Створено ${created.length} демо-сайти: по одному в кожній дизайн-системі`, "success");
        await load(true);
      } catch (error) {
        errorBox.replaceChildren(errorNote(error));
        submit.disabled = false;
      } finally {
        submit.classList.remove("is-loading");
      }
    });

    renderDesigns();
    renderTemplateHint();
    document.body.append(dialog);
    dialog.showModal();

    if (businessId) {
      searchWrap.hidden = true;
      businessBox.replaceChildren(h("p", { class: "small muted" }, "Завантаження даних бізнесу…"));
      try {
        await selectBusiness(await PS.api(`/api/crm/leads/${businessId}`));
      } catch (error) {
        businessBox.replaceChildren(errorNote(error));
        searchWrap.hidden = false;
      }
    } else {
      search.focus();
    }
  }

  /* ---------- start ---------- */

  async function init() {
    $("ds-create-open").addEventListener("click", () => openCreate());
    if (!ready) return;
    try {
      // Demo Studio 2.0: templates of the library load together with the designs (none yet:
      // the dialog step stays hidden); a failure there never blocks the old demos.
      const [designs, templates, library] = await Promise.all([PS.api("/api/demo-studio/designs"), PS.api("/api/demo-studio/templates"),
        PS.api("/api/demo-studio/library/templates").then((r) => r.items).catch(() => [])]);
      state.designs = designs;
      state.library = library;
      state.templates = templates.items;
    } catch (error) {
      stateEl.replaceChildren(errorNote(error));
      return;
    }
    fillFilters();
    renderShowcase();
    filters.addEventListener("input", PS.debounce(() => load(true), 250));
    filters.addEventListener("change", () => load(true));
    filters.addEventListener("submit", (event) => { event.preventDefault(); load(true); });
    moreBtn.addEventListener("click", () => load(false));
    await load(true);

    const businessId = Number(root.dataset.businessId);
    if (businessId) {
      const url = new URL(window.location.href);
      url.searchParams.delete("business_id");
      window.history.replaceState(null, "", url.pathname + url.search);
      openCreate(businessId);
    }
  }

  init();
})();
