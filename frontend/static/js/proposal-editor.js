/* Proposal editor (stage 11.5): lines from the catalog or typed, quantity × price − discount,
   a discount on the whole, a tax, live totals (sales-common.js repeats the server's rules),
   save with the revision (409 = changed elsewhere), status changes, print, copy, currency. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const S = PS.sales;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("pe-root");
  if (!root || !S.meta.ready) return;

  const id = Number(root.dataset.proposalId);
  const form = $("pe-form");
  const st = { p: null, items: [], dirty: false, catalog: [], demos: [], saving: false };
  const MAX_ITEMS = 100;
  const DANGER = new Set(["CANCELLED", "REJECTED"]);
  const KIND_LABEL = Object.fromEntries((S.meta.item_kinds || []).map((k) => [k.key, k.label]));
  const BILLING_LABEL = Object.fromEntries((S.meta.billing || []).map((k) => [k.key, k.label]));

  const editable = () => Boolean(st.p && st.p.editable);
  const currency = () => form.elements.currency.value || (st.p && st.p.currency) || "UAH";

  /* Stage 12.1: the same client link as {{demo_link}} and the brief (the published page first). */
  function demoHint(p) {
    if (!p.demo) return st.demos.length ? "" : "У цього ліда ще немає демо-сайту.";
    const link = p.demo.link;
    if (p.demo.share_url) {
      const outdated = link && link.outdated ? " Демо змінено після публікації — онови публікацію в Demo Studio." : "";
      return `У PDF буде посилання (${link ? link.label.toLowerCase() : "для клієнта"}): ${p.demo.share_url}.${outdated}`;
    }
    return `Посилання на демо в PDF не буде: ${(link && link.hint) || "опублікуй демо в Demo Studio → «Клієнту» → «Опублікувати»"}.`;
  }

  function setDirty(value) {
    st.dirty = value;
    $("pe-save-hint").textContent = value ? "Є незбережені зміни · Ctrl+S" : "Збережено";
  }

  /* ---------- items ---------- */

  function fromServer(item) {
    return { kind: item.kind, service_id: item.service_id, name: item.name, description: item.description || "", unit: item.unit,
      quantity_milli: item.quantity_milli, unit_price_minor: item.unit_price_minor, discount_bp: item.discount_bp, billing: item.billing,
      q: S.quantityInput(item.quantity_milli), price: S.moneyInput(item.unit_price_minor), disc: item.discount_bp ? S.percentInput(item.discount_bp) : "" };
  }

  function select(options, value, onChange, label) {
    const el = h("select", { "aria-label": label, disabled: !editable() },
      options.map(([key, text]) => h("option", { value: key, selected: key === value }, text)));
    el.addEventListener("change", () => onChange(el.value));
    return el;
  }

  function numberInput(value, label, onInput, width) {
    const el = h("input", { type: "text", inputmode: "decimal", value, "aria-label": label, class: width || "", autocomplete: "off", disabled: !editable() });
    el.addEventListener("input", () => onInput(el));
    return el;
  }

  function validateItem(item) {
    const q = S.parseQuantity(item.q);
    const price = S.parseMoney(item.price);
    const disc = item.disc === "" ? 0 : S.parsePercent(item.disc);
    item.valid = { q: q !== null && q > 0, price: price !== null, disc: disc !== null && disc <= 10000 };
    if (item.valid.q) item.quantity_milli = q;
    if (item.valid.price) item.unit_price_minor = price;
    if (item.valid.disc) item.discount_bp = disc;
    return item.valid.q && item.valid.price && item.valid.disc && item.name.trim() !== "";
  }

  function itemRow(item, index) {
    const total = h("output", { class: "pe-item__total" });
    const updateTotal = () => {
      const ok = validateItem(item);
      total.textContent = ok ? S.money(Number(S.lineTotal(item.quantity_milli, item.unit_price_minor, item.discount_bp)), currency()) : "—";
    };
    const change = () => { setDirty(true); updateTotal(); renderTotals(); };
    const mark = (el, ok) => el.setAttribute("aria-invalid", String(!ok));
    const name = h("input", { type: "text", value: item.name, maxlength: "200", "aria-label": "Назва позиції", placeholder: "Назва послуги", disabled: !editable() });
    name.addEventListener("input", () => { item.name = name.value; mark(name, name.value.trim() !== ""); change(); });
    const lines = (item.description || "").split("\n").length;
    const description = h("textarea", { class: "is-plain", rows: String(Math.min(6, Math.max(2, lines))), maxlength: "2000", "aria-label": "Опис позиції", placeholder: "Що входить (необов'язково)", disabled: !editable() }, item.description);
    description.addEventListener("input", () => { item.description = description.value; setDirty(true); });
    const qty = numberInput(item.q, "Кількість", (el) => { item.q = el.value; change(); mark(el, item.valid.q); }, "pe-in--qty");
    const unit = h("input", { type: "text", value: item.unit, maxlength: "30", "aria-label": "Одиниця", class: "pe-in--unit", disabled: !editable() });
    unit.addEventListener("input", () => { item.unit = unit.value; setDirty(true); });
    const price = numberInput(item.price, "Ціна за одиницю", (el) => { item.price = el.value; change(); mark(el, item.valid.price); }, "pe-in--price");
    price.addEventListener("blur", () => { if (item.valid && item.valid.price) price.value = item.price = S.moneyInput(item.unit_price_minor); });
    const disc = numberInput(item.disc, "Знижка на рядок, %", (el) => { item.disc = el.value; change(); mark(el, item.valid.disc); }, "pe-in--disc");
    const kind = select(Object.entries(KIND_LABEL), item.kind, (value) => { item.kind = value; change(); }, "Тип позиції");
    const billing = select(Object.entries(BILLING_LABEL), item.billing, (value) => { item.billing = value; change(); }, "Оплата");
    const tools = editable() ? h("div", { class: "pe-item__tools" },
      h("button", { type: "button", class: "btn btn--ghost btn--sm", "aria-label": "Вище", title: "Вище", disabled: index === 0, onclick: () => move(index, -1) }, "↑"),
      h("button", { type: "button", class: "btn btn--ghost btn--sm", "aria-label": "Нижче", title: "Нижче", disabled: index === st.items.length - 1, onclick: () => move(index, 1) }, "↓"),
      h("button", { type: "button", class: "btn btn--ghost btn--sm btn--danger", "aria-label": "Прибрати позицію", title: "Прибрати", onclick: () => remove(index) }, "×")) : null;
    updateTotal();
    const field = (label, control, cls) => h("label", { class: `field ${cls || ""}` }, h("span", {}, label), control);
    return h("li", { class: "pe-item" },
      h("span", { class: "pe-item__num", "aria-hidden": "true" }, String(index + 1)),
      h("div", { class: "pe-item__main" }, field("Назва", name, "pe-item__name"), field("Опис", description, "pe-item__desc")),
      h("div", { class: "pe-item__nums" },
        field("К-сть", qty), field("Од.", unit), field(`Ціна, ${S.SUFFIX[currency()] || ""}`, price), field("Знижка, %", disc),
        field("Тип", kind), field("Оплата", billing)),
      h("div", { class: "pe-item__foot" }, h("span", { class: "muted small" }, "Сума: "), total, tools));
  }

  function renderItems() {
    $("pe-items-count").textContent = st.items.length ? ` · ${st.items.length}` : "";
    PS.fill($("pe-items"), st.items.length ? st.items.map(itemRow)
      : h("li", { class: "muted small" }, editable() ? "Додай послугу з каталогу або порожній рядок." : "Немає позицій."));
    const full = st.items.length >= MAX_ITEMS;
    $("pe-add-line").disabled = !editable() || full;
    $("pe-add-catalog").disabled = !editable() || full || !$("pe-catalog").value;
    $("pe-catalog").disabled = !editable();
  }

  function move(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= st.items.length) return;
    [st.items[index], st.items[target]] = [st.items[target], st.items[index]];
    setDirty(true);
    renderItems();
    renderTotals();
  }

  function remove(index) {
    st.items.splice(index, 1);
    setDirty(true);
    renderItems();
    renderTotals();
  }

  function addLine() {
    st.items.push(fromServer({ kind: "SERVICE", name: "", description: "", unit: "послуга", quantity_milli: 1000, unit_price_minor: 0, discount_bp: 0, billing: "ONE_TIME" }));
    setDirty(true);
    renderItems();
    renderTotals();
    const inputs = $("pe-items").querySelectorAll(".pe-item__name input");
    if (inputs.length) inputs[inputs.length - 1].focus();
  }

  function addFromCatalog() {
    const service = st.catalog.find((s) => String(s.id) === $("pe-catalog").value);
    if (!service) return;
    if (service.currency !== currency()) {
      PS.toast(`Ціна «${service.name}» у ${service.currency}: додано без перерахунку — перевір ціну або скористайся «Перерахувати за курсом» після збереження`, "info");
    }
    const description = [service.description || "", ...(service.includes || []).map((line) => `• ${line}`)].filter(Boolean).join("\n");
    st.items.push(fromServer({ kind: service.kind === "EXTRA" ? "EXTRA" : "SERVICE", service_id: service.id, name: service.name, description,
      unit: service.unit, quantity_milli: 1000, unit_price_minor: service.price_minor, discount_bp: 0, billing: service.billing }));
    $("pe-catalog").value = "";
    setDirty(true);
    renderItems();
    renderTotals();
  }

  /* ---------- discount, tax, totals ---------- */

  function options() {
    const kind = form.elements.discount_kind.value;
    const raw = form.elements.discount_value.value;
    let value = 0;
    let ok = true;
    if (kind === "PERCENT") { value = raw === "" ? 0 : S.parsePercent(raw); ok = value !== null && value <= 10000; }
    if (kind === "AMOUNT") { value = raw === "" ? 0 : S.parseMoney(raw); ok = value !== null; }
    const rate = S.parsePercent(form.elements.tax_rate.value || "0");
    return { ok: ok && rate !== null && rate <= 10000, discount_kind: kind, discount_value: ok ? value : 0,
      tax_mode: form.elements.tax_mode.value, tax_label: form.elements.tax_label.value.trim() || "ПДВ", tax_rate_bp: rate === null ? 0 : rate };
  }

  function renderDiscount() {
    const kind = form.elements.discount_kind.value;
    $("pe-discount-wrap").hidden = kind === "NONE";
    $("pe-discount-label").textContent = kind === "PERCENT" ? "Відсоток" : `Сума, ${S.SUFFIX[currency()] || ""}`;
  }

  function renderTotals() {
    const opts = options();
    const valid = st.items.every((item) => validateItem(item));
    const t = S.totals(st.items.filter((item) => item.valid && item.valid.q && item.valid.price && item.valid.disc), opts);
    const cur = currency();
    const rows = [];
    const add = (label, value, cls) => rows.push(h("div", { class: cls || "" }, h("dt", {}, label), h("dd", {}, value)));
    if (t.discount || (t.extras && t.subtotal)) add("Послуги", S.money(t.subtotal, cur));
    if (t.discount) add(opts.discount_kind === "PERCENT" ? `Знижка ${S.percent(opts.discount_value)}` : "Знижка", `−${S.money(t.discount, cur)}`);
    if (t.extras && (t.subtotal || t.discount)) add("Додаткові витрати", S.money(t.extras, cur));
    if (opts.tax_mode === "ADDED") {
      add(`Без ${opts.tax_label}`, S.money(t.base, cur));
      add(`${opts.tax_label} ${S.percent(opts.tax_rate_bp)}`, S.money(t.tax, cur));
    }
    add("Разом", S.money(t.total, cur), "is-grand");
    if (opts.tax_mode === "INCLUDED") add(`у т. ч. ${opts.tax_label} ${S.percent(opts.tax_rate_bp)}`, S.money(t.tax, cur), "is-small");
    if (t.monthly) add("Щомісяця", S.money(t.monthly_total, cur), "is-monthly");
    PS.fill($("pe-totals"), rows);
    const saved = st.p && !st.dirty;
    $("pe-words").textContent = !valid || !opts.ok ? "Виправ позначені поля: числа на кшталт 1500 або 1 500,50."
      : saved && st.p.totals.total_in_words ? `Прописом: ${st.p.totals.total_in_words}` : st.dirty ? "Підсумок оновиться в PDF після збереження." : "";
  }

  /* ---------- header, history ---------- */

  function renderHead() {
    const p = st.p;
    $("pe-number").textContent = p.number;
    PS.fill($("pe-status"), S.statusBadge(p.status, p.status_label), p.is_overdue ? h("span", { class: "badge badge--warning" }, "термін минув") : null);
    PS.fill($("pe-client"), "Клієнт: ", h("a", { href: `/leads/${p.business.id}` }, p.business.name),
      p.business.city_name ? ` · ${p.business.city_name}` : "", ` · ${C.statusLabel(p.business.crm_status)}`);
    PS.fill($("pe-deal"), p.deal ? ["Угода: ", h("a", { href: `/proposals/deals?deal=${p.deal.id}` }, p.deal.title), " · ", S.stageBadge(p.deal.stage, p.deal.stage_label),
      ` · ${p.deal.amount_label}`] : "Без угоди");
    $("pe-print").href = `/proposals/${p.id}/print`;
    $("pe-delete").hidden = p.status === "SENT" || p.status === "ACCEPTED";
    $("pe-locked").hidden = p.editable;
    const dnc = p.business.crm_status === "DO_NOT_CONTACT";
    $("pe-dnc").hidden = !dnc;
    $("pe-duplicate").disabled = dnc;
    PS.fill($("pe-transitions"), p.transitions.map((t) => h("button", {
      type: "button", class: `btn ${t.key === "SENT" || t.key === "ACCEPTED" ? "btn--primary" : "btn--ghost"} btn--sm btn--text${DANGER.has(t.key) ? " btn--danger" : ""}`,
      disabled: t.key === "SENT" && dnc, onclick: (event) => transition(t, event.currentTarget),
    }, h("span", {}, t.label))));
    document.title = `${p.number} · ${p.business.name}`;
  }

  function renderHistory() {
    PS.fill($("pe-history"), st.p.history.map((item) => h("li", {},
      h("div", {}, item.from_label ? `${item.from_label} → ` : "", h("strong", {}, item.to_label), item.actor === "system" ? h("span", { class: "muted" }, " · автоматично") : null),
      h("div", { class: "muted small" }, C.whenLabel(item.created_at), item.note ? ` · ${item.note}` : ""))));
  }

  function fillForm() {
    const p = st.p;
    const f = form.elements;
    f.title.value = p.title;
    f.issued_on.value = p.issued_on;
    f.valid_until.value = p.valid_until || "";
    f.currency.value = p.currency;
    f.discount_kind.value = p.discount_kind;
    f.discount_value.value = p.discount_kind === "PERCENT" ? S.percentInput(p.discount_value) : p.discount_kind === "AMOUNT" ? S.moneyInput(p.discount_value) : "";
    f.tax_mode.value = p.tax_mode;
    f.tax_label.value = p.tax_label;
    f.tax_rate.value = S.percentInput(p.tax_rate_bp);
    f.intro.value = p.intro || "";
    f.terms.value = p.terms || "";
    PS.fill($("pe-demo"), h("option", { value: "0" }, "Без демо"),
      st.demos.map((d) => h("option", { value: d.id }, `${d.title} · ${d.design_label}`)));
    $("pe-demo").value = p.demo ? String(p.demo.id) : "0";
    $("pe-demo-hint").textContent = demoHint(p);
    for (const el of form.elements) {
      if (el.id !== "pe-save") el.disabled = !p.editable;
    }
    $("pe-save-bar").hidden = !p.editable;
    $("pe-convert").disabled = !p.editable;
    renderDiscount();
  }

  function apply(p) {
    st.p = p;
    st.items = p.items.map(fromServer);
    $("pe-loading").hidden = true;
    $("pe-head").hidden = false;
    $("pe-body").hidden = false;
    renderHead();
    fillForm();
    renderItems();
    renderHistory();
    setDirty(false);
    renderTotals();
    if (!p.editable) $("pe-save-hint").textContent = "";
  }

  /* ---------- server ---------- */

  function payload() {
    const f = form.elements;
    const opts = options();
    if (!f.title.value.trim()) throw new Error("Вкажи назву пропозиції");
    if (!opts.ok) throw new Error("Перевір знижку й ставку податку");
    for (const [index, item] of st.items.entries()) {
      if (!validateItem(item)) throw new Error(`Позиція ${index + 1}: перевір назву, кількість, ціну й знижку`);
    }
    return {
      revision: st.p.revision, title: f.title.value.trim(), issued_on: f.issued_on.value || st.p.issued_on,
      valid_until: f.valid_until.value || null, currency: f.currency.value, intro: f.intro.value, terms: f.terms.value,
      discount_kind: opts.discount_kind, discount_value: opts.discount_value, tax_mode: opts.tax_mode, tax_label: opts.tax_label,
      tax_rate_bp: opts.tax_rate_bp, demo_site_id: Number($("pe-demo").value) || 0,
      items: st.items.map((item) => ({ kind: item.kind, service_id: item.service_id || null, name: item.name.trim(), description: item.description.trim() || null,
        unit: item.unit.trim() || "послуга", quantity_milli: item.quantity_milli, unit_price_minor: item.unit_price_minor, discount_bp: item.discount_bp, billing: item.billing })),
    };
  }

  async function save() {
    if (!editable() || st.saving) return true;
    let body;
    try {
      body = payload();
    } catch (error) {
      PS.toast(error.message, "error");
      return false;
    }
    st.saving = true;
    try {
      apply(await S.api(`/api/proposals/${id}`, "PATCH", body));
      PS.toast("Пропозицію збережено", "success");
      return true;
    } catch (error) {
      if (error.code === "stale_revision" || error.code === "proposal_locked") {
        const reload = await PS.confirm(`${error.message}. Завантажити актуальну версію? Твої незбережені зміни буде втрачено.`,
          { title: "Пропозицію змінили", confirmLabel: "Завантажити" });
        if (reload) await load();
      } else {
        PS.toast(error.message, "error");
      }
      return false;
    } finally {
      st.saving = false;
    }
  }

  /* ---------- stage 12.4: «Позначити надісланою» ---------- */
  const CHANNEL_LABEL = {
    SMS: "SMS", VIBER: "Viber", TELEGRAM: "Telegram", WHATSAPP: "WhatsApp", INSTAGRAM: "Instagram",
    FACEBOOK: "Facebook", EMAIL: "Email", IN_PERSON: "Особисто", OTHER: "Інше",
  };

  /* What was done by the person (the program sends nothing): the channel, a record in the lead's
     history and a follow-up reminder (+3 / +7 days / none; an open reminder for the next
     7 days is kept instead of a new one). Resolves to the request fields or null. */
  function sendDialog(preview) {
    return new Promise((resolve) => {
      const channels = [...new Set([...(preview.channels || []), "IN_PERSON", "OTHER"])].filter((c) => CHANNEL_LABEL[c]);
      const channel = h("select", { name: "channel", id: "pe-send-channel" },
        h("option", { value: "" }, "Не вказано"), channels.map((c) => h("option", { value: c }, CHANNEL_LABEL[c])));
      const record = h("input", { type: "checkbox", name: "record", id: "pe-send-record", checked: true });
      const existing = preview.existing_reminder;
      const radio = (value, text) => h("label", { class: "check" },
        h("input", { type: "radio", name: "follow", value, checked: String(preview.default_follow_up || 3) === value ? true : null }), h("span", {}, text));
      const follow = existing
        ? h("p", { class: "note", id: "pe-send-existing" }, "Уже заплановано: ", h("strong", {}, `«${existing.text}»`),
          ` на ${C.fmtDateTime(existing.due_at)}. Нове нагадування не створюється.`)
        : h("fieldset", { class: "pe-send__follow", id: "pe-send-follow" }, h("legend", { class: "small muted" }, "Нагадування"),
          ...preview.follow_up_options.map((days) => radio(String(days), `Нагадати через ${days} ${days === 3 ? "дні" : "днів"}`)),
          radio("", "Не нагадувати"));
      const crm = $("pe-crm").checked;
      const ok = h("button", { type: "submit", class: "btn btn--primary btn--text", id: "pe-send-ok" }, h("span", {}, "Позначити надісланою"));
      const cancel = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
      const form = h("form", { class: "form pe-send", method: "dialog" },
        h("h2", {}, `Позначити ${preview.number} надісланою`),
        h("p", { class: "dialog__lead" }, "Програма нічого не надсилає сама: познач, що ти вже надіслав пропозицію клієнту."),
        h("label", { class: "field" }, h("span", {}, "Як надіслано"), channel),
        h("label", { class: "check" }, record, h("span", {}, "Записати надсилання в історію ліда")),
        follow,
        h("p", { class: "muted small" }, crm
          ? "Угода перейде в «Пропозиція», лід — у «Переговори» (якщо ще не далі)."
          : "CRM-статус і угода не зміняться (прапорець під кнопками статусу вимкнено)."),
        h("div", { class: "form__actions" }, ok, cancel));
      const dialog = h("dialog", { class: "dialog pe-send-dialog", "data-send": "" }, form);
      let answer = null;
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const chosen = form.querySelector("input[name='follow']:checked");
        const days = existing ? 3 : (chosen && chosen.value ? Number(chosen.value) : null);
        answer = { record_interaction: record.checked, follow_up_days: days, channel: channel.value || null };
        dialog.close();
      });
      cancel.addEventListener("click", () => dialog.close());
      dialog.addEventListener("close", () => { dialog.remove(); resolve(answer); });
      document.body.append(dialog);
      dialog.showModal();
      ok.focus();
    });
  }

  function sentSummary(p) {
    const parts = [`${p.number}: ${p.status_label.toLowerCase()}`];
    const follow = p.follow_up;
    if (follow && follow.interaction_id) parts.push("записано в історію ліда");
    if (follow && follow.reminder) {
      parts.push(follow.reminder_existing
        ? `нагадування вже є на ${C.fmtDateTime(follow.reminder.due_at)}`
        : `нагадування на ${C.fmtDateTime(follow.reminder.due_at)}`);
    }
    return parts.join(" · ");
  }

  async function markSent(choice, button) {
    let preview;
    try {
      preview = await PS.api(`/api/proposals/${id}/send-preview?tz_offset=${C.tzOffset()}`);
    } catch (error) {
      PS.toast(error.message, "error");
      return;
    }
    if (!preview.can_send) {
      PS.toast(preview.blocked_reason || "Пропозицію не можна позначити надісланою", "error");
      return;
    }
    const options = await sendDialog(preview);
    if (!options) return;
    await C.busy(button, async () => {
      const p = await S.api(`/api/proposals/${id}/status`, "POST", {
        status: choice.key, expected_status: st.p.status, update_crm: $("pe-crm").checked,
        tz_offset: C.tzOffset(), ...options,
      });
      apply(p);
      PS.toast(sentSummary(p), "success");
    });
  }

  async function transition(choice, button) {
    if (DANGER.has(choice.key)) {
      const ok = await PS.confirm(`${choice.label}: ${st.p.number}?`, { title: choice.label, confirmLabel: choice.label, danger: true });
      if (!ok) return;
    }
    if (st.dirty && !(await save())) return;
    if (choice.key === "SENT") {
      await markSent(choice, button);
      return;
    }
    await C.busy(button, async () => {
      const p = await S.api(`/api/proposals/${id}/status`, "POST", { status: choice.key, expected_status: st.p.status, update_crm: $("pe-crm").checked });
      apply(p);
      PS.toast(`${p.number}: ${p.status_label.toLowerCase()}`, "success");
    });
  }

  async function convert() {
    const target = form.elements.currency.value;
    if (target === st.p.currency) {
      PS.toast("Обери іншу валюту в полі «Валюта», а тоді натисни «Перерахувати»", "info");
      return;
    }
    const ok = await PS.confirm(`Перерахувати всі ціни з ${st.p.currency} у ${target} за курсом із «Послуги й пакети → Налаштування»?`,
      { title: "Перерахунок валюти", confirmLabel: "Перерахувати" });
    if (!ok) return;
    form.elements.currency.value = st.p.currency;
    if (st.dirty && !(await save())) return;
    await C.busy($("pe-convert"), async () => {
      apply(await S.api(`/api/proposals/${id}/convert`, "POST", { revision: st.p.revision, currency: target }));
      PS.toast("Ціни перераховано", "success");
    });
  }

  async function duplicate() {
    await C.busy($("pe-duplicate"), async () => {
      const copy = await S.api(`/api/proposals/${id}/duplicate`, "POST");
      st.dirty = false;
      window.location.assign(`/proposals/${copy.id}`);
    });
  }

  async function destroy() {
    const ok = await PS.confirm(`Видалити ${st.p.number}? Номер більше не використовуватиметься.`, { title: "Видалити пропозицію", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await C.busy($("pe-delete"), async () => {
      await S.api(`/api/proposals/${id}`, "DELETE");
      st.dirty = false;
      window.location.assign("/proposals");
    });
  }

  async function load() {
    try {
      const p = await PS.api(`/api/proposals/${id}`);
      try {
        st.demos = (await PS.api(`/api/demo-studio/demos?business_id=${p.business.id}&limit=50`)).items || [];
      } catch (_) {
        st.demos = [];
      }
      apply(p);
    } catch (error) {
      PS.fill($("pe-loading"), error.status === 404 ? "Пропозицію не знайдено. " : `${error.message} `, h("a", { href: "/proposals" }, "До списку"));
    }
  }

  async function loadCatalog() {
    try {
      st.catalog = await PS.api("/api/services?active=true");
    } catch (_) {
      st.catalog = [];
    }
    PS.fill($("pe-catalog"), h("option", { value: "" }, st.catalog.length ? "Обери послугу…" : "Каталог порожній"),
      st.catalog.map((s) => h("option", { value: s.id }, `${s.name} · ${s.price_label}`)));
  }

  /* ---------- wiring ---------- */

  PS.fill($("pe-currency"), (S.meta.currencies || []).map((c) => h("option", { value: c.key }, c.label)));
  PS.fill($("pe-tax-mode"), (S.meta.tax_modes || []).map((m) => h("option", { value: m.key }, m.label)));
  form.addEventListener("input", (event) => {
    if (event.target.closest(".pe-item")) return;
    setDirty(true);
    renderTotals();
  });
  form.addEventListener("change", (event) => {
    if (event.target === form.elements.discount_kind || event.target === form.elements.currency) {
      renderDiscount();
      renderItems();
    }
    if (!event.target.closest(".pe-item")) { setDirty(true); renderTotals(); }
  });
  form.addEventListener("submit", (event) => { event.preventDefault(); save(); });
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && editable()) { event.preventDefault(); save(); }
  });
  window.addEventListener("beforeunload", (event) => {
    if (st.dirty && editable()) { event.preventDefault(); event.returnValue = ""; }
  });
  $("pe-catalog").addEventListener("change", () => { $("pe-add-catalog").disabled = !editable() || !$("pe-catalog").value; });
  $("pe-add-catalog").addEventListener("click", addFromCatalog);
  $("pe-add-line").addEventListener("click", addLine);
  $("pe-convert").addEventListener("click", convert);
  $("pe-duplicate").addEventListener("click", duplicate);
  $("pe-delete").addEventListener("click", destroy);
  loadCatalog().then(load);
})();
