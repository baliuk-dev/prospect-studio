/* Lead card: the central place of work with one lead. Data and rules come from /api/crm.
   Stage 12.2: the header carries the main facts and the quick actions (call, copy the phone,
   messengers, connect by template, demo, proposal, result, next action); «Оцінка ліда»,
   «Дані бізнесу», «Історія статусів» and «Технічна інформація» fold (kept in localStorage). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;

  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const leadId = Number(root.dataset.businessId);
  const els = {
    back: $("lc-back"), name: $("lc-name"), sub: $("lc-sub"), meta: $("lc-meta"), status: $("lc-status"),
    priority: $("lc-priority"), prev: $("lc-prev"), banner: $("lc-banner"),
    intCount: $("lc-int-count"), intOrder: $("lc-int-order"), intForm: $("lc-int-form"), timeline: $("lc-timeline"),
    statusHistory: $("lc-status-history"), activity: $("lc-activity"),
    remCount: $("lc-rem-count"), reminders: $("lc-reminders"), remForm: $("lc-rem-form"), remDue: $("lc-rem-due"),
    remPresets: $("lc-rem-presets"), remDnc: $("lc-rem-dnc"), doneWrap: $("lc-done-wrap"), doneTitle: $("lc-done-title"),
    done: $("lc-done"), contactCount: $("lc-contact-count"), contacts: $("lc-contacts"), contactForm: $("lc-contact-form"),
    site: $("lc-site"), facts: $("lc-facts"), sources: $("lc-sources"), editForm: $("lc-edit-form"),
    score: $("lc-score"), scoreBody: $("lc-score-body"), tags: $("lc-tags"),
    contactAdd: $("lc-contact-add"),
    phone: $("lc-phone"), badges: $("lc-badges"), quick: $("lc-quick"), intMore: $("lc-int-more"),
    scoreHint: $("lc-score-hint"), factsHint: $("lc-facts-hint"), historyHint: $("lc-history-hint"),
    techHint: $("lc-tech-hint"), intAdd: $("lc-int-add"),
  };
  const FOLD_KEY = "ps.card.sections";
  const TIMELINE_SHOWN = 8;
  const E164 = /^\+[1-9][0-9]{6,14}$/;
  let timelineAll = false;
  let demos = null;  /* { total, latest } once loaded: «Створити демо» or «Відкрити демо» */
  let allTags = null;  /* the tag list for the "add tag" suggestions, loaded on first use */
  const appName = document.title.split(" · ").pop();
  let lead = null;
  const ORDER_KEY = "ps.leads.timeline.newestFirst";
  let newestFirst = true;
  try {
    newestFirst = localStorage.getItem(ORDER_KEY) !== "0";
  } catch (_) { /* storage is unavailable */ }

  try {
    const saved = sessionStorage.getItem("ps.leads.url");
    if (saved) els.back.href = `/leads${saved}`;
  } catch (_) { /* storage is unavailable */ }

  const api = (path, method, body) =>
    PS.api(path, body === undefined ? { method } : { method, body: JSON.stringify(body) });
  const iconBtn = (label, text, onclick, extra = "") =>
    h("button", { type: "button", class: `ld-icon-btn ${extra}`.trim(), title: label, "aria-label": label, onclick }, text);
  const pct = (value) => (value === null || value === undefined ? "" : `${Math.round(value * 100)}%`);

  async function load() {
    try {
      lead = await PS.api(`/api/crm/leads/${leadId}`);
      render();
      document.dispatchEvent(new CustomEvent("ps:lead-loaded", { detail: lead }));
    } catch (error) {
      renderError(error);
    }
  }

  function renderError(error) {
    const merged = error.details && error.details.merged_into_id;
    /* Stage 12.2: the lead queue skips a deleted / merged lead (lead-queue.js). */
    if (error.status === 404 || merged) {
      document.dispatchEvent(new CustomEvent("ps:lead-missing", { detail: { id: leadId, merged_into_id: merged || null } }));
    }
    root.replaceChildren(h("article", { class: "card" },
      h("h1", {}, error.status === 404 ? "Лід не знайдено" : "Не вдалося відкрити картку"),
      h("p", { class: "muted" }, error.message),
      h("div", { class: "form__actions" },
        merged ? h("a", { class: "btn btn--primary btn--text", href: `/leads/${merged}` }, h("span", {}, `Відкрити #${merged}`)) : null,
        h("a", { class: "btn btn--ghost btn--text", href: "/leads" }, h("span", {}, "До списку лідів")))));
  }

  function render() {
    document.title = `${lead.name} · ${appName}`;
    renderHead();
    renderQuick();
    renderBanner();
    renderTimeline();
    renderReminders();
    renderContacts();
    renderSite();
    renderFacts();
    renderHistory();
    renderScore();
    renderTags();
  }

  /* ----- header: name, CRM status, priority ----- */
  function renderHead() {
    els.name.textContent = lead.name;
    els.sub.textContent = [lead.city_name, lead.category_name].filter(Boolean).join(" · ") || "Місто й категорію не вказано";
    renderPhone();
    renderBadges();
    els.techHint.textContent = `#${lead.id}`;
    els.meta.replaceChildren(
      h("span", {}, `#${lead.id}`),
      h("span", {}, `Створено ${C.fmtDateTime(lead.created_at)}`),
      h("span", {}, `Оновлено ${C.fmtDateTime(lead.updated_at)}`),
      h("span", {}, lead.last_interaction_at ? `Остання взаємодія ${C.relative(lead.last_interaction_at)}` : "Взаємодії ще не було"));
    C.fillOptions(els.status, C.meta.statuses, lead.crm_status);
    els.status.dataset.status = lead.crm_status;
    els.status.disabled = false;
    C.fillOptions(els.priority, C.meta.priorities, lead.priority);
    els.priority.dataset.priority = lead.priority;
    els.priority.disabled = false;
    els.prev.textContent = lead.previous_status
      ? `Попередній статус: ${C.statusLabel(lead.previous_status)} · змінено ${C.fmtDateTime(lead.status_changed_at)}`
      : "Статус ще не змінювався";
  }

  /* ----- header (stage 12.2): the primary phone, the marks, the quick actions ----- */
  const isDnc = () => lead.crm_status === C.DNC;

  function primaryPhone() {
    const phones = lead.contacts.filter((contact) => contact.type === "PHONE");
    return phones.find((contact) => contact.is_primary) || phones[0] || null;
  }

  const phoneLabel = (value) => (/^\+380\d{9}$/.test(value)
    ? `+380 ${value.slice(4, 6)} ${value.slice(6, 9)} ${value.slice(9, 11)} ${value.slice(11)}` : value);

  /* A disabled control keeps its reason in the tooltip. */
  function quickButton(id, label, iconName, { href = null, onclick = null, off = "", primary = false, title = null } = {}) {
    const cls = `btn ${primary ? "btn--primary" : "btn--ghost"} btn--sm btn--text`;
    const content = [iconName ? C.icon(iconName) : null, h("span", {}, label)];
    if (off) return h("button", { type: "button", class: `${cls} is-off`, id, disabled: true, title: off, "aria-label": `${label}: ${off}` }, content);
    if (href) return h("a", { class: cls, id, href, title, onclick }, content);
    return h("button", { type: "button", class: cls, id, title, onclick }, content);
  }

  function renderPhone() {
    const phone = primaryPhone();
    if (!phone) {
      PS.fill(els.phone, h("span", { class: "muted small" }, "Телефону немає"),
        quickButton("lc-q-call", "Подзвонити", "phone", { off: "У картці немає телефону" }),
        quickButton("lc-q-copy", "Копіювати телефон", "copy", { off: "У картці немає телефону" }));
      return;
    }
    const value = phone.value;
    PS.fill(els.phone,
      h("a", { class: "lc-phone__value", href: `tel:${value}` }, phoneLabel(value)),
      quickButton("lc-q-call", "Подзвонити", "phone", isDnc() ? { off: "Не контактувати: бізнес просив не дзвонити" } : {
        href: `tel:${value}`, primary: true, title: "Дзвінок з цього пристрою; після нього — «Як пройшло?»",
        onclick: () => document.dispatchEvent(new CustomEvent("ps:comms-log",
          { detail: { channel: "PHONE", contactId: phone.id, direction: "OUTBOUND" } })),
      }),
      quickButton("lc-q-copy", "Копіювати телефон", "copy", { onclick: () => C.copyText(value, "Телефон скопійовано") }));
  }

  function renderBadges() {
    const parts = [];
    if (C.stage11) {
      const detail = lead.score_detail;
      const badge = h("a", { class: "lc-badge-link", href: "#lc-score", title: "Чому такий бал",
        onclick: (event) => { event.preventDefault(); openScore(); } },
      h("span", { class: "muted small" }, "Бал "), C.scoreBadge(detail ? detail.score : null, detail ? detail.tier : null));
      parts.push(badge);
    }
    const website = (lead.website || {}).website_status;
    parts.push(h("a", { class: "lc-badge-link", href: "#lc-site-card", title: "Сайт і перевірка" },
      h("span", { class: "muted small" }, "Сайт "), C.websiteBadge(website)));
    PS.fill(els.badges, parts);
  }

  function messengerOk(channel) {
    const phone = lead.contacts.some((contact) => contact.type === "PHONE" && E164.test(contact.value || ""));
    if (channel === "TELEGRAM") return phone || lead.contacts.some((contact) => contact.type === "TELEGRAM");
    return phone;
  }

  const comms = (detail, name) => document.dispatchEvent(new CustomEvent(name, { detail }));

  function renderQuick() {
    const dnc = isDnc();
    const noComms = C.meta.comms ? "" : (C.meta.comms_hint || "Онови базу даних: alembic upgrade head");
    const dncText = "Не контактувати: контакти заблоковано";
    const messenger = (id, channel, label) => quickButton(id, label, "chat", {
      off: dnc ? dncText : noComms || (messengerOk(channel) ? "" : `Немає контакту для ${label}`),
      title: `${label}: текст за рекомендованим шаблоном, перегляд перед надсиланням`,
      onclick: () => comms({ channel, recommended: true }, "ps:comms-open"),
    });
    const contactable = lead.contacts.length > 0;
    const demo = demos && demos.latest;
    PS.fill(els.quick,
      messenger("lc-q-telegram", "TELEGRAM", "Telegram"),
      messenger("lc-q-viber", "VIBER", "Viber"),
      messenger("lc-q-whatsapp", "WHATSAPP", "WhatsApp"),
      quickButton("lc-q-connect", "Зв'язатися за шаблоном", "chat", {
        off: dnc ? dncText : noComms || (contactable ? "" : "Немає контактів: додай телефон, e-mail або профіль"),
        title: "Рекомендований шаблон і канал — у блоці «Зв'язатися»",
        onclick: () => comms({}, "ps:comms-recommended"),
      }),
      demo
        ? quickButton("lc-q-demo", "Відкрити демо", "arrow", { href: `/demo-studio/${demo.id}`, title: demo.title })
        : quickButton("lc-q-demo", "Створити демо", "star", { href: `/demo-studio?business_id=${leadId}`,
          off: demos && demos.error ? demos.error : "", onclick: createDemo }),
      quickButton("lc-q-proposal", "Підготувати КП", "edit", {
        href: `/proposals?business_id=${leadId}`,
        off: dnc ? dncText : (C.meta.sales ? "" : "Розділ «Продажі» з'явиться після оновлення бази"),
      }),
      quickButton("lc-q-result", "Записати результат", "check", {
        title: dnc ? "Можна записати лише вхідну відповідь" : "Як пройшов контакт: результат, статус, нагадування",
        onclick: () => {
          if (C.meta.comms) comms({ direction: dnc ? "INBOUND" : "OUTBOUND" }, "ps:comms-log");
          else openManualRecord();
        },
      }),
      quickButton("lc-q-plan", "Запланувати дію", "clock", {
        off: dnc ? "Не контактувати: нові дії не плануються" : "",
        onclick: () => {
          els.remForm.scrollIntoView({ block: "center", behavior: "smooth" });
          els.remForm.elements.text.focus({ preventScroll: true });
        },
      }));
  }

  function openManualRecord() {
    if (els.intAdd) els.intAdd.open = true;
    els.intForm.scrollIntoView({ block: "center", behavior: "smooth" });
    els.intForm.elements.text.focus({ preventScroll: true });
  }

  /* ----- folding sections (stage 12.2) ----- */
  function readFolds() {
    try { return JSON.parse(localStorage.getItem(FOLD_KEY) || "{}") || {}; } catch (_) { return {}; }
  }

  function setupFolds() {
    const saved = readFolds();
    document.querySelectorAll("details.lc-fold[data-fold]").forEach((fold) => {
      if (saved[fold.dataset.fold] === true) fold.open = true;
      fold.addEventListener("toggle", () => {
        if (fold.dataset.auto) { delete fold.dataset.auto; return; }  /* opened by a link: not a preference */
        const current = readFolds();
        current[fold.dataset.fold] = fold.open;
        try { localStorage.setItem(FOLD_KEY, JSON.stringify(current)); } catch (_) { /* storage is unavailable */ }
      });
    });
  }

  function openScore() {
    if (els.score.hidden) return;
    if (!els.score.open) {
      els.score.dataset.auto = "1";
      els.score.open = true;
    }
    els.score.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  async function changeStatus() {
    const value = els.status.value;
    const before = lead.crm_status;
    if (value === before) return;
    if (value === C.DNC && !(await PS.confirm("Масові дії пропускатимуть цей лід, нові нагадування не плануватимуться, а відкриті буде закрито.",
      { title: "Позначити «Не контактувати»?", confirmLabel: "Позначити", danger: true }))) {
      els.status.value = before;
      return;
    }
    if (before === C.DNC && !(await PS.confirm("Бізнес просив не контактувати з ним. Точно зняти позначку?",
      { title: "Зняти «Не контактувати»?", confirmLabel: "Зняти позначку" }))) {
      els.status.value = before;
      return;
    }
    await update({ crm_status: value, expected_crm_status: before }, els.status,
      `Статус: ${C.statusLabel(before)} → ${C.statusLabel(value)}`);
  }

  async function changePriority() {
    const value = els.priority.value;
    const before = lead.priority;
    if (value === before) return;
    await update({ priority: value, expected_priority: before }, els.priority, `Пріоритет: ${C.priorityLabel(value)}`);
  }

  async function update(body, control, message) {
    if (control) control.disabled = true;
    try {
      lead = await api(`/api/crm/leads/${leadId}`, "PATCH", body);
      render();
      PS.toast(message, "success");
    } catch (error) {
      PS.toast(error.message, "error");
      if (error.code === "stale_value") load();
      else render();
    } finally {
      if (control) control.disabled = false;
    }
  }

  /* ----- next action banner ----- */
  function openReminders() {
    return lead.reminders.filter((r) => !r.is_done);
  }

  function renderBanner() {
    const banner = els.banner;
    if (lead.crm_status === C.DNC) {
      banner.className = "lc-banner is-dnc";
      banner.replaceChildren(h("span", { class: "lc-banner__label" }, "Не контактувати"),
        h("span", { class: "lc-banner__text" }, "З цим бізнесом не зв'язуємося: масові дії пропускають цей лід, нагадування не плануються. Записи в історію додавати можна."));
      return;
    }
    const next = openReminders()[0];
    if (!next) {
      banner.className = "lc-banner is-empty";
      banner.replaceChildren(h("span", { class: "lc-banner__text" }, "Наступну дію не заплановано."),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => els.remForm.elements.text.focus() },
          h("span", {}, "Запланувати")));
      return;
    }
    banner.className = `lc-banner${next.overdue ? " is-overdue" : ""}`;
    const done = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Виконано"));
    done.addEventListener("click", () => C.busy(done, () => setReminder(next, { is_done: true }, "Дію виконано")));
    const tomorrow = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Перенести на завтра"));
    tomorrow.addEventListener("click", () => C.busy(tomorrow, () => {
      const due = new Date(next.due_at);
      const target = new Date();
      target.setDate(target.getDate() + 1);
      target.setHours(due.getHours(), due.getMinutes(), 0, 0);
      return setReminder(next, { due_at: target.toISOString() }, "Перенесено на завтра");
    }));
    banner.replaceChildren(
      h("span", { class: "lc-banner__label" }, next.overdue ? "Прострочено" : "Наступна дія"),
      h("span", { class: "lc-banner__when", title: C.fmtDateTime(next.due_at) }, `${C.whenLabel(next.due_at)} (${C.relative(next.due_at)})`),
      h("span", { class: "lc-banner__text" }, next.text),
      done, tomorrow);
  }

  /* ----- interaction history ----- */
  function renderTimeline() {
    const items = [...lead.interactions];
    if (newestFirst) items.reverse();
    els.intCount.textContent = items.length ? String(items.length) : "";
    els.intOrder.querySelector("span").textContent = newestFirst ? "Спочатку старі" : "Спочатку нові";
    const shown = timelineAll ? items : items.slice(0, TIMELINE_SHOWN);
    els.timeline.replaceChildren(...(items.length ? shown.map(interactionItem)
      : [h("li", { class: "muted small" }, "Ще немає записів. Додай першу розмову, повідомлення або нотатку.")]));
    /* Stage 12.2: a long history shows its first records (the card stays balanced). */
    els.intMore.hidden = items.length <= TIMELINE_SHOWN;
    if (!els.intMore.hidden) {
      PS.fill(els.intMore, h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text",
        onclick: () => { timelineAll = !timelineAll; renderTimeline(); } },
      h("span", {}, timelineAll ? "Згорнути" : `Показати всі записи (${items.length})`)));
    }
  }

  const CHANNEL = Object.fromEntries((C.meta.channels || []).map((c) => [c.key, c.label]));
  const OUTCOME = Object.fromEntries((C.meta.outcomes || []).map((c) => [c.key, c.label]));

  /* Stage 11.3: channel / direction / outcome of a record (absent for older records). */
  function interactionMarks(item) {
    const marks = [];
    if (item.channel) marks.push(h("span", { class: "cm-mark" }, `${item.direction === "INBOUND" ? "← " : item.direction === "OUTBOUND" ? "→ " : ""}${CHANNEL[item.channel] || item.channel}`));
    if (item.outcome) marks.push(h("span", { class: "cm-mark", "data-outcome": item.outcome }, OUTCOME[item.outcome] || item.outcome));
    return marks;
  }

  function interactionItem(item) {
    const edited = new Date(item.updated_at) - new Date(item.created_at) > 2000;
    const li = h("li", { class: "lc-tl", "data-kind": item.kind },
      h("div", { class: "lc-tl__head" },
        h("span", { class: "lc-tl__kind" }, C.KIND[item.kind] || item.kind),
        ...interactionMarks(item),
        h("time", { class: "lc-tl__time", datetime: item.occurred_at }, C.fmtDateTime(item.occurred_at)),
        edited ? h("span", { class: "lc-tl__edited" }, `змінено ${C.fmtDateTime(item.updated_at)}`) : null,
        h("span", { class: "lc-tl__actions" },
          iconBtn("Редагувати запис", C.icon("edit"), () => editInteraction(li, item)),
          iconBtn("Видалити запис", C.icon("trash"), () => deleteInteraction(item), "btn--danger"))),
      h("div", { class: "lc-tl__text" }, item.text));
    return li;
  }

  function editInteraction(li, item) {
    const kind = h("select", { name: "kind" });
    C.fillOptions(kind, C.meta.kinds, item.kind);
    const when = h("input", { type: "datetime-local", name: "occurred_at", value: C.toLocalInput(item.occurred_at) });
    const text = h("textarea", { class: "is-plain", name: "text", rows: 4, maxlength: 5000 });
    text.value = item.text;
    let channel = null;
    let outcome = null;
    if (C.meta.comms) {
      channel = h("select", { name: "channel" });
      C.fillOptions(channel, C.meta.channels || [], item.channel || "", "Не вказано");
      outcome = h("select", { name: "outcome" });
      C.fillOptions(outcome, C.meta.outcomes || [], item.outcome || "", "Не вказано");
    }
    const form = h("form", { class: "form" },
      h("div", { class: "grid grid--two" }, h("label", { class: "field" }, h("span", {}, "Тип"), kind),
        h("label", { class: "field" }, h("span", {}, "Коли"), when),
        channel ? h("label", { class: "field" }, h("span", {}, "Канал"), channel) : null,
        outcome ? h("label", { class: "field" }, h("span", {}, "Результат"), outcome) : null),
      h("label", { class: "field" }, h("span", {}, "Текст"), text),
      h("div", { class: "form__actions" },
        h("button", { type: "submit", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Зберегти")),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => renderTimeline() }, h("span", {}, "Скасувати"))));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!text.value.trim()) { PS.toast("Запис не може бути порожнім", "error"); return; }
      C.busy(form.querySelector('button[type="submit"]'), async () => {
        const body = { kind: kind.value, text: text.value.trim(), occurred_at: C.fromLocalInput(when.value) || undefined };
        if (channel) body.channel = channel.value || null;
        if (outcome) body.outcome = outcome.value || null;
        await api(`/api/crm/interactions/${item.id}`, "PATCH", body);
        PS.toast("Запис змінено", "success");
        await load();
      });
    });
    li.replaceChildren(form);
    text.focus();
  }

  async function deleteInteraction(item) {
    if (!(await PS.confirm(`«${C.KIND[item.kind] || item.kind}» від ${C.fmtDateTime(item.occurred_at)} буде видалено з історії.`,
      { title: "Видалити запис?", confirmLabel: "Видалити", danger: true }))) return;
    await C.busy(null, async () => {
      await api(`/api/crm/interactions/${item.id}`, "DELETE");
      PS.toast("Запис видалено", "success");
      await load();
    });
  }

  async function addInteraction(event) {
    event.preventDefault();
    const form = els.intForm.elements;
    const text = form.text.value.trim();
    if (!text) { PS.toast("Опиши, що сталося", "error"); form.text.focus(); return; }
    await C.busy(els.intForm.querySelector('button[type="submit"]'), async () => {
      const body = { kind: form.kind.value, text, occurred_at: C.fromLocalInput(form.occurred_at.value) || undefined };
      if (C.meta.comms && form.channel.value) body.channel = form.channel.value;
      await api(`/api/crm/leads/${leadId}/interactions`, "POST", body);
      form.channel.value = "";
      form.text.value = "";
      form.occurred_at.value = C.toLocalInput(new Date());
      PS.toast("Запис додано", "success");
      await load();
      document.dispatchEvent(new CustomEvent("ps:outcome-logged", { detail: { source: "manual" } }));
    });
  }

  /* ----- reminders ----- */
  async function setReminder(reminder, body, message) {
    await api(`/api/crm/reminders/${reminder.id}`, "PATCH", body);
    PS.toast(message, "success");
    await load();
  }

  function reminderItem(reminder) {
    const box = h("input", { type: "checkbox", checked: reminder.is_done,
      "aria-label": reminder.is_done ? "Позначити невиконаним" : "Позначити виконаним" });
    box.addEventListener("change", () => C.busy(box, () => setReminder(reminder, { is_done: box.checked },
      box.checked ? "Дію виконано" : "Нагадування знову відкрито")).then(() => { box.checked = reminder.is_done; }));
    const li = h("li", { class: `lc-rem${reminder.overdue ? " is-overdue" : ""}${reminder.is_done ? " is-done" : ""}` },
      box,
      h("div", {},
        h("div", { class: "lc-rem__when", title: C.fmtDateTime(reminder.due_at) },
          reminder.is_done ? `виконано ${C.fmtDateTime(reminder.done_at)}` : `${C.whenLabel(reminder.due_at)} · ${C.relative(reminder.due_at)}`),
        h("div", { class: "lc-rem__text" }, reminder.text)),
      h("div", { class: "lc-rem__actions" },
        reminder.is_done ? null : iconBtn("Перенести", C.icon("calendar"), () => toggleReschedule(li, reminder)),
        iconBtn("Видалити нагадування", C.icon("trash"), () => deleteReminder(reminder), "btn--danger")));
    return li;
  }

  function toggleReschedule(li, reminder) {
    const existing = li.querySelector(".lc-rem__resched");
    if (existing) { existing.remove(); return; }
    const input = h("input", { type: "datetime-local", value: C.toLocalInput(reminder.due_at), "aria-label": "Нова дата" });
    const save = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Перенести"));
    save.addEventListener("click", () => {
      const due = C.fromLocalInput(input.value);
      if (!due) { PS.toast("Вкажи дату й час", "error"); return; }
      C.busy(save, () => setReminder(reminder, { due_at: due }, "Нагадування перенесено"));
    });
    const shift = (days) => {
      const date = new Date(reminder.due_at);
      const base = date < new Date() ? new Date() : date;
      base.setDate(base.getDate() + days);
      input.value = C.toLocalInput(base);
    };
    li.append(h("div", { class: "lc-rem__resched" }, input,
      h("div", { class: "lc-quick-dates" },
        h("button", { type: "button", onclick: () => shift(1) }, "+1 день"),
        h("button", { type: "button", onclick: () => shift(3) }, "+3 дні"),
        h("button", { type: "button", onclick: () => shift(7) }, "+1 тиждень")),
      save));
    input.focus();
  }

  async function deleteReminder(reminder) {
    if (!(await PS.confirm(`«${reminder.text}» буде видалено.`, { title: "Видалити нагадування?", confirmLabel: "Видалити", danger: true }))) return;
    await C.busy(null, async () => {
      await api(`/api/crm/reminders/${reminder.id}`, "DELETE");
      PS.toast("Нагадування видалено", "success");
      await load();
    });
  }

  function renderReminders() {
    const open = openReminders();
    const done = lead.reminders.filter((r) => r.is_done);
    const dnc = lead.crm_status === C.DNC;
    els.remCount.textContent = open.length ? String(open.length) : "";
    els.reminders.replaceChildren(...(open.length ? open.map(reminderItem)
      : [h("li", { class: "muted small" }, dnc ? "Відкритих нагадувань немає." : "Немає запланованих дій.")]));
    els.remForm.hidden = dnc;
    els.remDnc.hidden = !dnc;
    els.doneWrap.hidden = done.length === 0;
    els.doneTitle.textContent = `Виконані (${done.length})`;
    els.done.replaceChildren(...done.map(reminderItem));
  }

  async function addReminder(event) {
    event.preventDefault();
    const form = els.remForm.elements;
    const text = form.text.value.trim();
    const due = C.fromLocalInput(form.due_at.value);
    if (!text) { PS.toast("Опиши наступну дію", "error"); form.text.focus(); return; }
    if (!due) { PS.toast("Вкажи дату й час", "error"); return; }
    await C.busy(els.remForm.querySelector('button[type="submit"]'), async () => {
      await api(`/api/crm/leads/${leadId}/reminders`, "POST", { due_at: due, text });
      form.text.value = "";
      PS.toast("Дію заплановано", "success");
      await load();
    });
  }

  /* ----- contacts ----- */
  function contactItem(contact) {
    const li = h("li", { class: `lc-contact${contact.is_primary ? " is-primary" : ""}` },
      h("div", {},
        h("div", { class: "lc-contact__type" }, C.CONTACT[contact.type] || contact.type),
        h("div", { class: "lc-contact__value" }, C.contactLink(contact))),
      h("div", { class: "lc-contact__actions" },
        contact.is_primary ? null : iconBtn("Зробити основним", C.icon("star"), () => patchContact(contact, { is_primary: true }, "Основний контакт змінено")),
        iconBtn(contact.verified ? "Зняти позначку «перевірено»" : "Позначити перевіреним", contact.verified ? C.icon("undo") : C.icon("check"),
          () => patchContact(contact, { verified: !contact.verified }, contact.verified ? "Позначку знято" : "Контакт перевірено"), "is-ok"),
        contact.editable ? iconBtn("Редагувати", C.icon("edit"), () => editContact(li, contact)) : null,
        iconBtn("Видалити контакт", C.icon("trash"), () => deleteContact(contact), "btn--danger")),
      h("div", { class: "lc-contact__tags" },
        contact.is_primary ? h("span", { class: "lc-pill lc-pill--primary" }, "Основний") : null,
        contact.verified ? h("span", { class: "lc-pill lc-pill--ok", title: C.fmtDateTime(contact.verified_at) }, "Перевірено") : null,
        h("span", {}, "джерело: ", contact.source_url && C.isHttp(contact.source_url)
          ? C.externalLink(contact.source_url, C.SOURCE[contact.source] || contact.source)
          : (C.SOURCE[contact.source] || contact.source)),
        contact.obtained_at ? h("span", {}, C.fmtDateTime(contact.obtained_at)) : null));
    return li;
  }

  async function patchContact(contact, body, message) {
    await C.busy(null, async () => {
      await api(`/api/crm/contacts/${contact.id}`, "PATCH", body);
      PS.toast(message, "success");
      await load();
    });
  }

  function editContact(li, contact) {
    const input = h("input", { type: "text", maxlength: 500, value: contact.value_raw || contact.value, "aria-label": "Значення" });
    const form = h("form", { class: "form" },
      h("label", { class: "field" }, h("span", {}, C.CONTACT[contact.type] || contact.type), input),
      h("div", { class: "form__actions" },
        h("button", { type: "submit", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Зберегти")),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => renderContacts() }, h("span", {}, "Скасувати"))));
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      if (!input.value.trim()) { PS.toast("Вкажи значення контакту", "error"); return; }
      patchContact(contact, { value: input.value.trim() }, "Контакт змінено");
    });
    li.append(form);
    input.focus();
  }

  async function deleteContact(contact) {
    const auto = contact.source !== "manual" ? " Автоматичний збір контактів не додасть його знову." : "";
    if (!(await PS.confirm(`${C.CONTACT[contact.type] || contact.type} ${contact.value} буде видалено з картки.${auto}`,
      { title: "Видалити контакт?", confirmLabel: "Видалити", danger: true }))) return;
    await C.busy(null, async () => {
      await api(`/api/crm/contacts/${contact.id}`, "DELETE");
      PS.toast("Контакт видалено", "success");
      await load();
    });
  }

  function renderContacts() {
    els.contactCount.textContent = lead.contacts.length ? String(lead.contacts.length) : "";
    els.contacts.replaceChildren(...(lead.contacts.length ? lead.contacts.map(contactItem)
      : [h("li", { class: "muted small" }, "Контактів ще немає. Додай телефон, email або соцмережу.")]));
  }

  async function addContact(event) {
    event.preventDefault();
    const form = els.contactForm.elements;
    const value = form.value.value.trim();
    if (!value) { PS.toast("Вкажи значення контакту", "error"); form.value.focus(); return; }
    await C.busy(els.contactForm.querySelector('button[type="submit"]'), async () => {
      await api(`/api/crm/leads/${leadId}/contacts`, "POST", {
        type: form.type.value, value, is_primary: form.is_primary.checked, verified: form.verified.checked });
      form.value.value = "";
      form.is_primary.checked = false;
      form.verified.checked = false;
      PS.toast("Контакт додано", "success");
      await load();
    });
  }

  /* ----- website (stage 6 data, read-only here) ----- */
  function renderSite() {
    const w = lead.website || {};
    const url = w.selected_url || w.website_url;
    const lines = [
      h("div", {}, C.websiteBadge(w.website_status),
        w.website_confidence !== null && w.website_confidence !== undefined ? h("span", { class: "muted small" }, ` впевненість ${pct(w.website_confidence)}`) : null),
    ];
    if (w.status_is_manual) lines.push(h("span", { class: "muted small" }, "Статус встановлено вручну: автоматична перевірка його не змінює."));
    if (url) lines.push(h("div", {}, C.externalLink(url, url.replace(/^https?:\/\//i, "")),
      w.selected_url ? null : h("span", { class: "muted small" }, " · з джерела")));
    if (w.website_checked_at) lines.push(h("span", { class: "muted small" }, `Статус оновлено ${C.fmtDateTime(w.website_checked_at)}`));
    if (w.last_check_id && w.last_triggered_by !== "MANUAL") {
      if (w.last_check_error) lines.push(h("span", { class: "muted small" }, "Остання перевірка не вдалася"));
      else if (w.last_check_status && w.last_check_status !== w.website_status) {
        lines.push(h("span", { class: "muted small" },
          `Остання перевірка: ${(C.WEBSITE[w.last_check_status] || w.last_check_status).toLowerCase()} ${pct(w.last_check_confidence)} — чинний статус не змінено`));
      }
    }
    lines.push(h("a", { href: `/verification?business=${leadId}` }, "Докази й перевірка в «Перевірці сайтів» →"));
    els.site.replaceChildren(...lines);
  }

  /* ----- business data and sources ----- */
  function fact(label, value) {
    return h("div", {}, h("dt", {}, label), h("dd", {}, value === null || value === undefined || value === "" ? "—" : value));
  }

  function renderFacts() {
    const coords = lead.lat !== null && lead.lon !== null && lead.lat !== undefined
      ? C.externalLink(`https://www.openstreetmap.org/?mlat=${lead.lat}&mlon=${lead.lon}#map=18/${lead.lat}/${lead.lon}`,
        `${Number(lead.lat).toFixed(5)}, ${Number(lead.lon).toFixed(5)}`)
      : null;
    els.facts.replaceChildren(
      fact("Категорія", lead.category_name), fact("Місто", lead.city_name), fact("Область", lead.region_name),
      fact("Адреса", lead.address), fact("Координати", coords));
    els.factsHint.textContent = lead.address || lead.region_name || "";
    els.sources.replaceChildren(...(lead.sources.length ? lead.sources.map((s) => h("li", {},
      s.source_url && C.isHttp(s.source_url) ? C.externalLink(s.source_url, `${C.SOURCE[s.source] || s.source} · ${s.source_id}`)
        : h("span", {}, s.source === "manual" ? "Додано вручну" : `${C.SOURCE[s.source] || s.source} · ${s.source_id}`),
      s.fetched_at ? h("span", { class: "muted small" }, ` · ${C.fmtDateTime(s.fetched_at)}`) : null))
      : [h("li", { class: "muted small" }, "Джерел немає")]));
    const form = els.editForm.elements;
    form.name.value = lead.name;
    C.fillOptions(form.category_id, C.meta.categories, lead.category_id || "", "Без категорії");
    form.city_name.value = lead.city_name || "";
    form.address.value = lead.address || "";
  }

  async function saveEdit(event) {
    event.preventDefault();
    const form = els.editForm.elements;
    const name = form.name.value.trim();
    if (!name) { PS.toast("Назва не може бути порожньою", "error"); return; }
    await C.busy(els.editForm.querySelector('button[type="submit"]'), async () => {
      lead = await api(`/api/crm/leads/${leadId}`, "PATCH", {
        name, category_id: form.category_id.value ? Number(form.category_id.value) : null,
        city_name: form.city_name.value, address: form.address.value });
      render();
      PS.toast("Дані збережено", "success");
    });
  }

  /* ----- history ----- */
  function activityItem(entry) {
    return h("li", {}, h("time", { datetime: entry.created_at }, C.fmtDateTime(entry.created_at)),
      h("span", {}, entry.summary, entry.actor !== "user" ? h("span", { class: "is-auto" }, "автоматично") : null));
  }

  function renderHistory() {
    els.historyHint.textContent = lead.status_history.length ? `змін: ${lead.status_history.length}` : "без змін";
    els.statusHistory.replaceChildren(...(lead.status_history.length ? lead.status_history.map(activityItem)
      : [h("li", { class: "muted small" }, `Статус «${C.statusLabel(lead.crm_status)}» з моменту створення`)]));
    els.activity.replaceChildren(...(lead.activity.length ? lead.activity.map(activityItem)
      : [h("li", { class: "muted small" }, "Змін ще немає")]));
  }

  /* ----- demo sites (Demo Studio, stage 9): read-only list, the card itself never changes ----- */
  async function loadDemos() {
    const list = $("lc-demos");
    const count = $("lc-demo-count");
    if (!list) return;
    try {
      const page = await PS.api(`/api/demo-studio/demos?business_id=${leadId}&limit=20&sort=updated&direction=desc`);
      demos = { total: page.total, latest: page.items[0] || null };
      if (lead) renderQuick();
      count.textContent = page.total ? String(page.total) : "";
      list.replaceChildren(...(page.items.length ? page.items.map((demo) => h("li", { class: "lc-demo" },
        h("a", { class: "lc-demo__title", href: `/demo-studio/${demo.id}` }, demo.title),
        h("span", { class: "lc-demo__meta small muted" },
          h("span", { class: "lc-pill" }, demo.design_label), h("span", { class: "lc-pill" }, demo.template_label),
          h("span", { title: C.fmtDateTime(demo.updated_at) }, `оновлено ${C.relative(demo.updated_at)}`))))
        : [h("li", { class: "muted small" }, "Для цього бізнесу ще немає демо-сайтів.")]));
      if (page.total > page.items.length) {
        list.append(h("li", { class: "small" }, h("a", { href: "/demo-studio" }, `Усі демо (${page.total}) — у Demo Studio →`)));
      }
    } catch (error) {
      demos = { total: 0, latest: null, error: error.code === "schema_outdated" ? error.message : "" };
      if (lead) renderQuick();
      count.textContent = "";
      list.replaceChildren(h("li", { class: error.code === "schema_outdated" ? "note note--warning" : "muted small" },
        error.code === "schema_outdated" ? error.message : `Не вдалося завантажити демо-сайти: ${error.message}`));
    }
  }

  /* ----- stage 7: «Створити демо» in one click (template by rules or by hand, data from this card) ----- */
  let smartPick = null;
  function createDemo(event) {
    if (!PS.smartDemo) return;               // no script: the link opens the Demo Studio dialog
    event.preventDefault();
    PS.smartDemo.start(leadId, { template: smartPick ? smartPick.select.value || null : null, button: event.currentTarget });
  }

  async function loadSmartDemo() {
    const box = $("lc-demo-smart");
    const header = $("lc-demo-create");
    if (header) header.addEventListener("click", createDemo);
    if (!box || !PS.smartDemo) return;
    try {
      const rec = await PS.smartDemo.recommendation(leadId);
      if (!rec.options.length) return;
      smartPick = PS.smartDemo.picker(rec);
      const button = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", id: "lc-demo-smart-create" },
        C.icon("spark"), h("span", {}, "Створити демо"));
      button.addEventListener("click", createDemo);
      box.replaceChildren(h("div", { class: "lc-demo-smart__row" },
        h("label", { class: "field" }, h("span", { class: "small" }, "Шаблон"), smartPick.select), button), smartPick.reason);
      box.hidden = false;
    } catch (_) {
      /* the library is unavailable: the old Demo Studio dialog still works */
    }
  }

  /* ----- lead score (stage 11.1): the number and why ----- */
  const fmtPoints = (value) => {
    const rounded = Math.round(value * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1).replace(".", ",");
  };

  function hintAction(hint) {
    if (hint === "verify_website") {
      return h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/verification?business=${leadId}` }, h("span", {}, "Перевірити сайт"));
    }
    if (hint === "add_contact") {
      return h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => {
        els.contactAdd.open = true;
        els.contactForm.elements.value.focus();
        els.contactAdd.scrollIntoView({ behavior: "smooth", block: "center" });
      } }, h("span", {}, "Додати контакт"));
    }
    if (hint === "log_interaction") {
      return h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => {
        const add = $("lc-int-add");  /* stage 12.1: the manual form is folded */
        if (add) add.open = true;
        els.intForm.elements.text.focus();
        els.intForm.scrollIntoView({ behavior: "smooth", block: "center" });
      } }, h("span", {}, "Записати взаємодію"));
    }
    if (hint === "set_niche") {
      return h("a", { class: "btn btn--ghost btn--sm btn--text", href: "/settings/scoring#niche" }, h("span", {}, "Оцінити нішу"));
    }
    return null;
  }

  function factorItem(factor) {
    const penalty = factor.kind === "penalty";
    const share = factor.max_points > 0 ? Math.max(0, Math.min(1, factor.points / factor.max_points)) : 0;
    const value = penalty
      ? h("span", { class: "lc-factor__pts is-penalty" }, `−${fmtPoints(factor.points)}`)
      : factor.known
        ? h("span", { class: "lc-factor__pts" }, `+${fmtPoints(factor.points)}`, h("span", { class: "muted" }, ` з ${fmtPoints(factor.max_points)}`))
        : h("span", { class: "lc-factor__pts is-unknown" }, "Невідомо");
    return h("li", { class: `lc-factor${penalty ? " is-penalty" : ""}${factor.known ? "" : " is-unknown"}` },
      h("div", { class: "lc-factor__head" }, h("span", { class: "lc-factor__label" }, factor.label), value),
      penalty ? null : h("span", { class: "lc-factor__bar", "aria-hidden": "true" }, h("span", { style: `width: ${Math.round(share * 100)}%` })),
      h("span", { class: "lc-factor__detail" }, factor.detail),
      factor.hint ? h("div", { class: "lc-factor__hint" }, hintAction(factor.hint)) : null);
  }

  function renderScore() {
    if (!C.stage11) return;
    els.score.hidden = false;
    const detail = lead.score_detail;
    if (!detail) {
      els.scoreBody.replaceChildren(h("p", { class: "muted small" }, "Оцінку ще не розраховано: вона з'явиться за хвилину."));
      return;
    }
    PS.fill(els.scoreHint, C.scoreBadge(detail.score, detail.tier), h("span", { class: "muted small" }, ` повнота ${detail.completeness}%`));
    const applied = detail.penalties.filter((penalty) => penalty.points > 0);
    const unknown = detail.factors.filter((factor) => !factor.known).length;
    PS.fill(els.scoreBody,
      h("div", { class: "lc-score__top", "data-tier": detail.tier },
        h("div", { class: "lc-score__num" },
          detail.tier === "EXCLUDED" ? h("strong", {}, "—") : h("strong", {}, String(detail.score)),
          detail.tier === "EXCLUDED" ? null : h("span", { class: "muted" }, "/100")),
        h("div", { class: "lc-score__meta" },
          C.scoreBadge(detail.score, detail.tier, { long: true }),
          h("span", { class: "lc-score__complete", title: "Яку частку факторів вдалося оцінити за наявними даними" },
            `Повнота даних ${detail.completeness}%`,
            h("span", { class: "lc-factor__bar", "aria-hidden": "true" }, h("span", { style: `width: ${detail.completeness}%` }))))),
      detail.excluded_reason ? h("p", { class: "note" }, detail.excluded_reason) : null,
      unknown && detail.tier !== "EXCLUDED"
        ? h("p", { class: "muted small" }, `Невідомо: ${unknown} з ${detail.factors.length} факторів — бал рахується лише з того, що відомо; дані не вигадуються.`)
        : null,
      h("ul", { class: "lc-factors" }, detail.factors.map(factorItem)),
      applied.length ? h("h3", { class: "lf-sub" }, "Штрафи") : null,
      applied.length ? h("ul", { class: "lc-factors" }, applied.map(factorItem)) : null,
      h("p", { class: "muted small lc-score__foot" },
        "Бал — підказка, з ким зв'язатися першим. Він не змінює пріоритет, CRM-статус чи статус сайту. ",
        detail.computed_at ? `Розраховано ${C.fmtDateTime(detail.computed_at)}` : "",
        detail.fresh ? "" : " · оновиться автоматично"));
  }

  /* ----- tags (stage 11.1): labels only, they never change the score or the status ----- */
  async function ensureTagList() {
    if (allTags) return allTags;
    try {
      allTags = await PS.api("/api/crm/tags");
    } catch (_) {
      allTags = [];
    }
    return allTags;
  }

  async function addTag(name, input, button) {
    const text = name.trim();
    if (!text) return;
    const known = (allTags || []).find((tag) => tag.name.toLocaleLowerCase("uk") === text.toLocaleLowerCase("uk"));
    await C.busy(button, async () => {
      lead.tags = await api(`/api/crm/leads/${leadId}/tags`, "POST", known ? { tag_id: known.id } : { name: text });
      if (!known) allTags = null;
      PS.toast(`Мітку «${text}» додано`, "success");
      renderTags();
    });
    if (input) input.value = "";
  }

  async function removeTag(tag, button) {
    await C.busy(button, async () => {
      lead.tags = await api(`/api/crm/leads/${leadId}/tags/${tag.id}`, "DELETE");
      PS.toast(`Мітку «${tag.name}» знято`, "success");
      renderTags();
    });
  }

  function openTagInput() {
    const listId = "lc-tag-options";
    const input = h("input", { type: "text", class: "lc-tags__input", maxlength: 40, list: listId, placeholder: "Назва мітки", "aria-label": "Нова мітка" });
    const datalist = h("datalist", { id: listId });
    const add = h("button", { type: "submit", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Додати"));
    const cancel = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => renderTags() }, h("span", {}, "Скасувати"));
    const form = h("form", { class: "lc-tags__form" }, input, datalist, add, cancel);
    form.addEventListener("submit", (event) => { event.preventDefault(); addTag(input.value, input, add); });
    input.addEventListener("keydown", (event) => { if (event.key === "Escape") { event.preventDefault(); renderTags(); } });
    els.tags.querySelector(".lc-tags__add").replaceWith(form);
    input.focus();
    ensureTagList().then((tags) => {
      const have = new Set(lead.tags.map((tag) => tag.id));
      datalist.replaceChildren(...tags.filter((tag) => !have.has(tag.id)).map((tag) => h("option", { value: tag.name })));
    });
  }

  function renderTags() {
    if (!C.stage11) return;
    els.tags.hidden = false;
    const tags = lead.tags || [];
    els.tags.replaceChildren(
      ...tags.map((tag) => C.tagChip(tag, { href: `/leads?tag=${tag.id}`, onRemove: removeTag })),
      h("button", { type: "button", class: "lc-tags__add", onclick: openTagInput }, tags.length ? "+ мітка" : "+ Додати мітку"));
  }

  /* ----- setup ----- */
  C.fillOptions($("lc-int-kind"), C.meta.kinds, "CALL");
  C.fillOptions($("lc-contact-type"), C.meta.contact_types, "PHONE");
  els.intForm.elements.occurred_at.value = C.toLocalInput(new Date());
  els.remDue.value = C.toLocalInput(new Date(Date.now() + 86400 * 1000));
  els.remPresets.replaceChildren(C.presetButtons(els.remDue));
  els.status.addEventListener("change", changeStatus);
  els.priority.addEventListener("change", changePriority);
  els.intOrder.addEventListener("click", () => {
    newestFirst = !newestFirst;
    try { localStorage.setItem(ORDER_KEY, newestFirst ? "1" : "0"); } catch (_) { /* storage is unavailable */ }
    renderTimeline();
  });
  els.intForm.addEventListener("submit", addInteraction);
  els.remForm.addEventListener("submit", addReminder);
  els.contactForm.addEventListener("submit", addContact);
  els.editForm.addEventListener("submit", saveEdit);
  if (C.meta.comms) {
    C.fillOptions($("lc-int-channel"), C.meta.channels || [], "", "Не вказано");
    $("lc-int-channel-field").hidden = false;
  }
  /* Other card parts (the "Connect" panel) ask for a reload after they changed the lead. */
  document.addEventListener("ps:lead-changed", () => load());
  setupFolds();
  load().then(() => {
    if (window.location.hash === "#lc-score") openScore();
  });
  loadDemos();
  loadSmartDemo();
})();
