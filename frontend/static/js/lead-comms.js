/* Lead card (stage 11.3): "Connect" — templates with variables, deep links and the one-click
   log — and the pre-contact brief. Nothing is ever sent by the app: a link only opens the
   person's own phone / messenger / mail client with the text, "send" is pressed there.
   Stage 12.2: the recommended template (GET …/recommendation) is preselected with its reason
   and can be changed by hand («Повернути рекомендований» brings it back); Demo Studio's
   «Надіслати клієнту» opens ?intent=demo_ready&demo=ID with that demo's client link; a text
   with unresolved {{variables}} is not copied or opened. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const connect = $("cm-connect");
  const briefCard = $("cm-brief");
  if (!root || !connect) return;

  const leadId = Number(root.dataset.businessId);
  const meta = C.meta;
  const CHANNEL = Object.fromEntries((meta.channels || []).map((c) => [c.key, c.label]));
  const OUTCOME = Object.fromEntries((meta.outcomes || []).map((c) => [c.key, c.label]));
  const WRITTEN = new Set(meta.written_channels || []);
  const MAX_PREFILL = 1800;
  const els = { body: $("cm-connect-body"), brief: $("cm-brief-body"), copyBrief: $("cm-brief-copy") };

  const S = {
    lead: null, channel: null, templateId: "", compose: null, text: "", edited: false,
    log: null, /* { channel, contactId, direction, outcome, templateId, close } while the outcome panel is open */
    brief: null,
    /* Stage 12.1: the reminder the card was opened from (My day / agenda: ?reminder=ID). */
    focusReminder: null,
    /* Stage 12.2: the recommendation, the asked intent / demo (?intent=demo_ready&demo=ID). */
    rec: null, intent: null, demoId: null,
  };
  const INTENTS = new Set(["intro", "demo_ready", "follow_up"]);
  const MAX_CLOSE = 6;

  const api = (path, method, body) => PS.api(path, body === undefined ? { method } : { method, body: JSON.stringify(body) });
  const isDnc = () => S.lead && S.lead.crm_status === C.DNC;

  const copy = (text, okMessage) => C.copyText(text, okMessage);

  /* The server builds every link from normalized contacts; only these schemes are ever opened. */
  const SAFE = /^(tel:|sms:|viber:\/\/|mailto:|https:\/\/)/i;

  function withText(link, text, subject) {
    /* The person may edit the text: the links that carry the text are rebuilt with it. */
    if (!text || text.length > MAX_PREFILL) return { href: link.href.split("?")[0] + (link.channel === "EMAIL" && subject ? `?subject=${encodeURIComponent(subject)}` : ""), prefilled: false };
    const base = link.href.split("?")[0];
    const enc = encodeURIComponent(text);
    if (link.channel === "WHATSAPP") return { href: `${base}?text=${enc}`, prefilled: true };
    if (link.channel === "SMS") return { href: `${base}?body=${enc}`, prefilled: true };
    if (link.channel === "EMAIL") {
      const params = [];
      if (subject) params.push(`subject=${encodeURIComponent(subject)}`);
      params.push(`body=${enc}`);
      return { href: `${base}?${params.join("&")}`, prefilled: true };
    }
    return { href: link.href, prefilled: false };
  }

  function openLink(href) {
    if (!SAFE.test(href)) return;
    if (/^https:/i.test(href)) {
      window.open(href, "_blank", "noopener,noreferrer");
      return;
    }
    const a = h("a", { href, rel: "noopener noreferrer" });
    document.body.append(a);
    a.click();
    a.remove();
  }

  /* ----- "Connect" panel ----- */
  async function loadCompose() {
    const params = new URLSearchParams();
    if (S.channel) params.set("channel", S.channel);
    if (S.templateId) params.set("template_id", S.templateId);
    if (S.demoId) params.set("demo_id", String(S.demoId));
    try {
      S.compose = await PS.api(`/api/crm/leads/${leadId}/compose?${params}`);
      S.text = S.compose.text || "";
      S.edited = false;
    } catch (error) {
      if (S.demoId && error.status === 422 && !S.templateId) {
        S.demoId = null;
        PS.toast(error.message, "error");
        return loadCompose();
      }
      if (S.templateId && (error.status === 404 || error.status === 422)) {
        /* e.g. the template of a sequence step was deleted: open the channel without it */
        S.templateId = "";
        PS.toast(`Шаблон недоступний: ${error.message}`, "info");
        return loadCompose();
      }
      S.compose = { error };
    }
    renderConnect();
  }

  /* ----- stage 12.2: the recommended template ----- */
  async function loadRecommendation() {
    const params = new URLSearchParams();
    if (S.intent) params.set("intent", S.intent);
    if (S.demoId) params.set("demo_id", String(S.demoId));
    try {
      S.rec = await PS.api(`/api/crm/leads/${leadId}/recommendation${params.toString() ? `?${params}` : ""}`);
    } catch (error) {
      if (S.demoId && error.status === 422) {
        PS.toast(error.message, "error");
        S.demoId = null;
        S.intent = null;
        return loadRecommendation();
      }
      S.rec = null;
    }
    return S.rec;
  }

  /* Channel and template of the recommendation (the person may change both afterwards). */
  function applyRecommendation() {
    const rec = S.rec;
    if (!rec || !rec.contact_allowed || !rec.channel || !CHANNEL[rec.channel]) return false;
    S.channel = rec.channel;
    S.templateId = rec.template_id ? String(rec.template_id) : "";
    S.log = null;
    return true;
  }

  const recDiffers = () => Boolean(S.rec && S.rec.template_id && S.rec.channel
    && (S.channel !== S.rec.channel || String(S.templateId) !== String(S.rec.template_id)));

  function recommendationBox() {
    const rec = S.rec;
    if (!rec || rec.intent === "blocked") return null;
    const warnings = rec.warnings || [];
    if (rec.intent === "none") {
      return h("div", { class: `cm-rec is-none${rec.recontact_advised ? "" : " is-warn"}`, id: "cm-rec" },
        h("div", {}, h("span", { class: "cm-rec__label" }, "Шаблон не рекомендовано"), rec.reason ? h("span", { class: "muted small" }, ` — ${rec.reason}`) : null),
        warnings.length ? h("ul", { class: "cm-rec__warn small" }, warnings.map((w) => h("li", {}, w))) : null);
    }
    const back = recDiffers() ? h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", id: "cm-rec-back",
      onclick: async () => { applyRecommendation(); await loadCompose(); } }, h("span", {}, "Повернути рекомендований")) : null;
    return h("div", { class: `cm-rec${recDiffers() ? " is-changed" : ""}`, id: "cm-rec", "data-intent": rec.intent },
      h("div", { class: "cm-rec__head" },
        h("span", { class: "cm-rec__label" }, recDiffers() ? "Рекомендовано (обрано інше):" : "Рекомендовано:"),
        h("strong", {}, rec.template_name ? `«${rec.template_name}»` : rec.label),
        rec.channel_label ? h("span", { class: "muted" }, ` · ${rec.channel_label}`) : null, back),
      rec.reason ? h("p", { class: "muted small cm-rec__reason" }, `Чому: ${rec.reason}`) : null,
      warnings.length ? h("ul", { class: "cm-rec__warn small" }, warnings.map((w) => h("li", {}, w))) : null,
      rec.hint ? h("p", { class: "small cm-rec__hint" }, rec.hint, " ", h("a", { href: "/settings/templates" }, "Шаблони →")) : null);
  }

  /* The text of a written message must not carry {{variables}}: nothing to copy or open yet. */
  function unresolvedNote() {
    const vars = WRITTEN.has(S.channel) ? C.unresolvedVars(S.text) : [];
    if (!vars.length) return null;
    return h("p", { class: "note note--warning cm-unresolved", id: "cm-unresolved" },
      `У тексті лишилися змінні ${vars.map((v) => `{{${v}}}`).join(", ")}: заміни їх своїм текстом — до того текст не копіюється й не відкривається в месенджері.`);
  }

  const textBlocked = () => WRITTEN.has(S.channel) && C.unresolvedVars(S.text).length > 0;

  function channelChips(channels) {
    return h("div", { class: "cm-chips", role: "group", "aria-label": "Канал" },
      channels.map((channel) => h("button", {
        type: "button", class: "cm-chip", "aria-pressed": String(channel === S.channel),
        onclick: () => {
          if (S.channel === channel) return;
          S.channel = channel;
          S.templateId = "";
          S.log = null;
          loadCompose();
        },
      }, CHANNEL[channel] || channel)));
  }

  function templateSelect() {
    const list = (S.compose && S.compose.templates) || [];
    const select = h("select", { "aria-label": S.channel === "PHONE" ? "Скрипт дзвінка" : "Шаблон" },
      h("option", { value: "" }, S.channel === "PHONE" ? "Без скрипту" : "Без шаблону (свій текст)"),
      list.map((t) => h("option", { value: t.id, selected: String(t.id) === String(S.templateId) },
        t.category_name ? `${t.name} · ${t.category_name}` : t.name)));
    select.addEventListener("change", () => { S.templateId = select.value; S.log = null; loadCompose(); });
    return h("label", { class: "field" }, h("span", {}, S.channel === "PHONE" ? "Скрипт дзвінка" : "Шаблон"), select);
  }

  function missingBox(compose) {
    const link = compose.client_link;
    return h("div", { class: "note note--warning cm-missing" },
      h("strong", {}, "Текст ще не готовий: немає даних"),
      h("ul", {}, compose.missing.map((m) => h("li", {}, h("strong", {}, m.label), ` — ${m.hint}`,
        m.key === "demo_link" && link && link.demo_id ? h("span", {}, " ", h("a", { href: `/demo-studio/${link.demo_id}` }, "Відкрити демо")) : null))),
      h("pre", { class: "cm-preview__text" }, compose.preview));
  }

  /* Stage 12.1: which demo link the text carries — the same one the brief and the proposal show. */
  async function republish(demoId, button) {
    await C.busy(button, async () => {
      const current = await PS.api(`/api/demo-studio/demos/${demoId}/publication`);
      await api(`/api/demo-studio/demos/${demoId}/publication`, "POST", { feedback_enabled: current.feedback_enabled !== false });
      PS.toast("Публічну сторінку оновлено", "success");
      S.edited = false;
      await loadCompose();
      loadBrief();
    });
  }

  function clientLinkLine(link) {
    if (!link || !link.url) return null;
    const parts = [h("span", { class: "muted" }, "Посилання для клієнта: "), h("strong", {}, link.label)];
    if (link.kind === "publication") {
      parts.push(h("span", { class: `badge ${link.outdated ? "badge--warning" : "badge--success"}` }, link.outdated ? "застаріла" : "актуальна"));
    }
    parts.push(h("a", { href: link.url, target: "_blank", rel: "noopener noreferrer" }, "Відкрити"));
    const line = h("div", { class: "cm-client-link small" }, ...parts);
    if (link.outdated && link.demo_id) {
      const update = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Оновити публікацію"));
      update.addEventListener("click", () => republish(link.demo_id, update));
      return h("div", {}, line, h("p", { class: "note note--warning cm-client-link__note" }, link.hint || "Демо змінено після публікації: клієнт побачить попередню версію.", " ", update));
    }
    return line;
  }

  function linkButtons(compose) {
    const written = WRITTEN.has(S.channel);
    const subject = compose.subject || null;
    return compose.links.map((link, index) => {
      const built = written ? withText(link, S.text, subject) : { href: link.href, prefilled: false };
      const label = S.channel === "PHONE" ? `Подзвонити ${link.label.split(" · ").pop()}` : `Відкрити ${link.label}`;
      const blocked = textBlocked();
      return h("button", {
        type: "button", class: `btn ${index === 0 ? "btn--primary" : "btn--ghost"} btn--sm btn--text`, disabled: blocked,
        title: blocked ? "Спершу заміни змінні {{…}} у тексті" : written && S.text && !built.prefilled ? "Текст буде скопійовано: встав його в чат (Ctrl+V)" : link.label,
        onclick: async () => {
          if (textBlocked()) return;
          if (written && S.text && !built.prefilled) await copy(S.text, "Текст скопійовано — встав його в чат");
          openLink(built.href);
          openLog({ channel: S.channel, contactId: link.contact_id, direction: "OUTBOUND" });
        },
      }, h("span", {}, label));
    });
  }

  function renderConnect() {
    connect.hidden = false;
    if (!meta.comms) {
      PS.fill(els.body, h("p", { class: "note note--warning" }, meta.comms_hint || "Онови базу даних: alembic upgrade head"));
      return;
    }
    if (!S.lead) return;
    const parts = [];
    if (isDnc()) {
      parts.push(h("p", { class: "note note--warning" },
        "Бізнес просив не контактувати: дзвінки й повідомлення заблоковано. Можна лише записати вхідну відповідь."),
      h("div", { class: "form__actions" },
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text",
          onclick: () => openLog({ channel: "PHONE", direction: "INBOUND" }) }, h("span", {}, "Записати вхідну відповідь"))));
      if (S.log) parts.push(logPanel());
      PS.fill(els.body, parts);
      return;
    }
    const compose = S.compose;
    if (compose && compose.error) {
      PS.fill(els.body, h("p", { class: "muted small" }, compose.error.message));
      return;
    }
    const channels = (compose && compose.channels) || [];
    const recBox = recommendationBox();
    if (recBox) parts.push(recBox);
    if (!channels.length) {
      parts.push(h("p", { class: "muted small" },
        "Немає контактів, через які можна зв'язатися напряму. Додай телефон, e-mail або профіль у «Контакти»."));
    } else {
      parts.push(channelChips(channels));
    }
    if (S.channel && compose) {
      parts.push(h("div", { class: "cm-compose" }, templateSelect()));
      const written = WRITTEN.has(S.channel);
      if (compose.template_id && !compose.ready) {
        parts.push(missingBox(compose));
      } else if (written) {
        const linkLine = clientLinkLine(compose.client_link);
        if (linkLine) parts.push(linkLine);
        if (compose.subject) parts.push(h("p", { class: "cm-preview__subject" }, `Тема: ${compose.subject}`));
        const area = h("textarea", { class: "is-plain cm-text", rows: 6, maxlength: 5000,
          placeholder: "Текст повідомлення (або обери шаблон)", "aria-label": "Текст повідомлення" });
        area.value = S.text;
        area.addEventListener("input", () => { S.text = area.value; S.edited = true; refreshButtons(); });
        parts.push(area);
        parts.push(h("div", { id: "cm-unresolved-slot" }, unresolvedNote()));
      } else if (compose.text) {
        parts.push(h("pre", { class: "cm-preview__text cm-script" }, compose.text));
      }
      const ready = !compose.template_id || compose.ready;
      const actions = h("div", { class: "form__actions cm-actions", id: "cm-actions" },
        ready ? linkButtons(compose) : null,
        ready && written ? h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", id: "cm-copy-text", disabled: textBlocked(),
          title: textBlocked() ? "Спершу заміни змінні {{…}} у тексті" : null,
          onclick: () => {
            if (textBlocked()) return;
            if (S.text) copy(S.text, "Текст скопійовано");
            else PS.toast("Текст порожній", "info");
          } }, h("span", {}, "Скопіювати текст")) : null,
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text",
          onclick: () => openLog({ channel: S.channel, direction: "OUTBOUND" }) }, h("span", {}, "Записати результат")));
      parts.push(actions);
      parts.push(h("p", { class: "muted small" }, written
        ? "Застосунок нічого не надсилає сам: кнопка відкриває месенджер чи пошту, а «Надіслати» натискаєш ти. Viber, Telegram, Instagram і Facebook не приймають готовий текст у посиланні — він копіюється, встав його Ctrl+V."
        : "Кнопка відкриває дзвінок на цьому пристрої (або в застосунку для дзвінків)."));
    }
    parts.push(h("div", { class: "cm-inbound" },
      h("button", { type: "button", class: "btn btn--text btn--sm", onclick: () => openLog({ channel: S.channel || "PHONE", direction: "INBOUND" }) },
        h("span", {}, "Клієнт написав або подзвонив сам? Записати відповідь"))));
    if (S.log) parts.push(logPanel());
    PS.fill(els.body, parts);
  }

  function refreshButtons() {
    const box = $("cm-actions");
    if (!box || !S.compose || !S.compose.links) return;
    const fresh = linkButtons(S.compose);
    box.querySelectorAll("button").forEach((button, index) => { if (index < fresh.length) button.replaceWith(fresh[index]); });
    const copyButton = $("cm-copy-text");
    if (copyButton) {
      copyButton.disabled = textBlocked();
      copyButton.title = textBlocked() ? "Спершу заміни змінні {{…}} у тексті" : "";
    }
    const slot = $("cm-unresolved-slot");
    if (slot) PS.fill(slot, unresolvedNote());
    const rec = $("cm-rec");
    if (rec && S.edited) rec.classList.add("is-edited");
  }

  /* ----- one-click log ----- */
  /* Open reminders of the lead offered for closing with the logged result: the ones that
     are due (overdue or today) and the one the card was opened from are pre-checked. */
  function endOfToday() {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, 0, 0, 0);
  }

  function closable() {
    const open = ((S.lead && S.lead.reminders) || []).filter((r) => !r.is_done)
      .sort((a, b) => new Date(a.due_at) - new Date(b.due_at));
    const shown = open.slice(0, MAX_CLOSE);
    const focus = open.find((r) => r.id === S.focusReminder);
    if (focus && !shown.includes(focus)) shown.push(focus);
    return { shown, hidden: open.length - shown.length };
  }

  function defaultClose() {
    const limit = endOfToday();
    return new Set(closable().shown.filter((r) => r.id === S.focusReminder || new Date(r.due_at) < limit).map((r) => r.id));
  }

  function closeBox(log) {
    const { shown, hidden } = closable();
    if (!shown.length || log.outcome === "DO_NOT_CONTACT") return null;
    const limit = endOfToday();
    const items = shown.map((r) => {
      const box = h("input", { type: "checkbox", name: "close_reminder", value: String(r.id), checked: log.close.has(r.id) });
      box.addEventListener("change", () => { if (box.checked) log.close.add(r.id); else log.close.delete(r.id); });
      const due = new Date(r.due_at);
      const when = r.overdue ? "прострочено" : due < limit ? "сьогодні" : "заплановано";
      return h("label", { class: "check cm-close__item" }, box,
        h("span", {}, `Закрити нагадування «${r.text}» `, h("span", { class: "muted" }, `(${C.fmtDateTime(r.due_at)} · ${when})`)));
    });
    return h("fieldset", { class: "cm-close" }, h("legend", { class: "small muted" }, "Виконано цим контактом"), ...items,
      hidden > 0 ? h("p", { class: "muted small" }, `Ще ${hidden} відкритих нагадувань — у блоці «Наступні дії».`) : null);
  }

  function openLog(state) {
    S.log = { channel: state.channel || S.channel || "PHONE", contactId: state.contactId || null,
      direction: state.direction || "OUTBOUND", outcome: null, templateId: S.templateId || null,
      close: defaultClose() };
    renderConnect();
    const panel = $("cm-log");
    if (panel) panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function outcomesFor(log) {
    if (log.direction === "INBOUND") return meta.inbound_outcomes || [];
    if (log.channel === "PHONE" || log.channel === "IN_PERSON") {
      return ["NO_ANSWER", "CALLBACK", "INTERESTED", "NOT_INTERESTED", "MEETING", "WRONG_CONTACT", "DO_NOT_CONTACT"];
    }
    return ["SENT", "WRONG_CONTACT"];
  }

  function suggested(outcome) {
    const current = S.lead.crm_status;
    const target = (meta.outcome_status || {})[outcome];
    if (!target || target === current) return null;
    if (target === "DO_NOT_CONTACT" || target === "REJECTED") return ["CLIENT", C.DNC].includes(current) ? null : target;
    const funnel = meta.funnel || [];
    return funnel.includes(current) && funnel.indexOf(target) > funnel.indexOf(current) ? target : null;
  }

  const REMINDERS = [
    { key: "", label: "Без нагадування" },
    { key: "1", label: "Завтра 10:00", days: 1 },
    { key: "3", label: "Через 3 дні", days: 3 },
    { key: "7", label: "Через тиждень", days: 7 },
  ];
  const DEFAULT_REMINDER = { NO_ANSWER: "1", CALLBACK: "1", SENT: "3" };

  function logPanel() {
    const log = S.log;
    const outcomes = outcomesFor(log);
    const panel = h("form", { class: "cm-log", id: "cm-log", novalidate: true });
    const head = h("div", { class: "lf-head" },
      h("h3", { class: "lf-sub" }, log.direction === "INBOUND" ? "Відповідь клієнта" : `Як пройшло? · ${CHANNEL[log.channel] || log.channel}`),
      h("button", { type: "button", class: "btn btn--text btn--sm", onclick: () => { S.log = null; renderConnect(); } }, h("span", {}, "Закрити")));
    const channel = h("select", { "aria-label": "Канал" });
    C.fillOptions(channel, meta.channels || [], log.channel);
    channel.addEventListener("change", () => { log.channel = channel.value; log.contactId = null; log.outcome = null; renderConnect(); });
    const buttons = h("div", { class: "cm-chips cm-outcomes", role: "group", "aria-label": "Результат" },
      outcomes.filter((key) => !(isDnc() && log.direction === "OUTBOUND")).map((key) => h("button", {
        type: "button", class: "cm-chip", "data-outcome": key, "aria-pressed": String(key === log.outcome),
        onclick: () => { log.outcome = key; log.reminder = DEFAULT_REMINDER[key] || ""; renderConnect(); },
      }, OUTCOME[key] || key)));
    panel.append(head, h("label", { class: "field field--inline" }, h("span", {}, "Канал"), channel), buttons);
    if (log.outcome) {
      const target = suggested(log.outcome);
      const forced = log.outcome === "DO_NOT_CONTACT";
      if (forced) {
        panel.append(h("p", { class: "note note--warning" }, "Статус зміниться на «Не контактувати», відкриті нагадування буде закрито, подальші контакти заблоковано."));
      } else if (target) {
        const box = h("input", { type: "checkbox", name: "set_status", checked: log.outcome !== "NOT_INTERESTED" });
        panel.append(h("label", { class: "check" }, box, h("span", {}, `Змінити статус на «${C.statusLabel(target)}»`)));
      }
      const close = closeBox(log);
      if (close) panel.append(close);
      if (!forced) {
        const remind = h("div", { class: "cm-chips", role: "group", "aria-label": "Нагадування" },
          REMINDERS.map((r) => h("button", { type: "button", class: "cm-chip", "aria-pressed": String((log.reminder || "") === r.key),
            onclick: () => { log.reminder = r.key; renderConnect(); } }, r.label)));
        panel.append(h("div", { class: "field" }, h("span", {}, "Наступний крок"), remind));
      }
      panel.append(h("label", { class: "field" }, h("span", {}, "Коментар (необов'язково)"),
        h("textarea", { class: "is-plain", name: "comment", rows: 2, maxlength: 2000, placeholder: "Що сказали, що домовились" })));
      panel.append(h("div", { class: "form__actions" },
        h("button", { type: "submit", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Записати"))));
    }
    panel.addEventListener("submit", (event) => { event.preventDefault(); submitLog(panel); });
    return panel;
  }

  function atDays(days) {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() + days, 10, 0, 0);
  }

  async function submitLog(panel) {
    const log = S.log;
    if (!log || !log.outcome) return;
    if (log.outcome === "DO_NOT_CONTACT" && !(await PS.confirm("Бізнес отримає статус «Не контактувати»: дзвінки, повідомлення й нагадування для нього буде заблоковано.",
      { title: "Записати «Просять не контактувати»?", confirmLabel: "Записати", danger: true }))) return;
    const comment = panel.elements.comment ? panel.elements.comment.value.trim() : "";
    const body = { channel: log.channel, direction: log.direction, outcome: log.outcome, expected_crm_status: S.lead.crm_status };
    if (log.contactId) body.contact_id = log.contactId;
    const written = WRITTEN.has(log.channel) && log.direction === "OUTBOUND" && log.channel === S.channel;
    const useTemplate = written && S.templateId && S.compose && S.compose.ready && !S.edited;
    if (useTemplate) body.template_id = Number(S.templateId);
    const message = written && !useTemplate ? S.text.trim() : "";
    const text = [message, comment && (message || useTemplate) ? `Коментар: ${comment}` : comment].filter(Boolean).join("\n\n");
    if (useTemplate && comment) {
      body.text = `${S.compose.text}\n\nКоментар: ${comment}`;
    } else if (useTemplate && S.demoId) {
      body.text = S.compose.text;  /* the text carries the link of the demo chosen in Demo Studio */
    } else if (text) {
      body.text = text;
    }
    if (written && S.templateId && !useTemplate) body.template_id = Number(S.templateId);
    const target = suggested(log.outcome);
    if (target && panel.elements.set_status && panel.elements.set_status.checked) body.crm_status = target;
    const reminder = REMINDERS.find((r) => r.key === (log.reminder || ""));
    if (reminder && reminder.days) body.reminder_due_at = atDays(reminder.days).toISOString();
    const stillOpen = new Set(closable().shown.map((r) => r.id));
    const close = log.outcome === "DO_NOT_CONTACT" ? [] : [...log.close].filter((id) => stillOpen.has(id));
    if (close.length) body.close_reminder_ids = close;
    body.tz_offset = C.tzOffset();
    const button = panel.querySelector('button[type="submit"]');
    await C.busy(button, async () => {
      const result = await api(`/api/crm/leads/${leadId}/outreach`, "POST", body);
      const notes = [result.status_changed ? `Записано · статус «${C.statusLabel(result.crm_status)}»` : "Записано в історію"];
      const closed = result.closed_reminders || [];
      if (closed.length) notes.push(closed.length === 1 ? "нагадування закрито" : `закрито нагадувань: ${closed.length}`);
      if (result.reminder_reused) notes.push("таке нагадування на цей день уже є — нове не створено");
      PS.toast(notes.join(" · "), "success");
      if (S.focusReminder && closed.includes(S.focusReminder)) {
        S.focusReminder = null;
        const params = new URLSearchParams(location.search);
        params.delete("reminder");
        const query = params.toString();
        history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
      }
      if (S.intent || S.demoId) {
        /* Stage 12.2: «Надіслати клієнту» is done — F5 should not force the demo template again. */
        S.intent = null;
        S.demoId = null;
        const params = new URLSearchParams(location.search);
        params.delete("intent");
        params.delete("demo");
        const query = params.toString();
        history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
      }
      S.log = null;
      S.text = "";
      S.templateId = "";
      S.recApplied = false;
      document.dispatchEvent(new CustomEvent("ps:lead-changed"));
      /* Stage 12.2: the lead queue offers «Наступний лід →» (lead-queue.js). */
      document.dispatchEvent(new CustomEvent("ps:outcome-logged", { detail: { outcome: result.outcome || log.outcome } }));
    });
  }

  /* ----- brief ----- */
  async function loadBrief() {
    if (!briefCard || !meta.comms) return;
    try {
      S.brief = await PS.api(`/api/crm/leads/${leadId}/brief`);
      renderBrief();
    } catch (error) {
      briefCard.hidden = false;
      PS.fill(els.brief, h("p", { class: "muted small" }, error.message));
    }
  }

  function argumentList(items, objection) {
    return h("ul", { class: "cm-args" }, items.map((item) => h("li", {},
      h("strong", {}, objection ? `«${item.title}»` : item.title),
      item.category_name ? h("span", { class: "muted small" }, ` · ${item.category_name}`) : null,
      h("p", {}, objection ? `→ ${item.body}` : item.body))));
  }

  function renderBrief() {
    const b = S.brief;
    briefCard.hidden = false;
    const parts = [];
    if (b.warnings.length) parts.push(h("ul", { class: "note note--warning cm-warnings" }, b.warnings.map((w) => h("li", {}, w))));
    if (b.recommended_channel) {
      parts.push(h("p", { class: "cm-recommend" }, h("span", { class: "muted small" }, "Канал: "),
        h("button", { type: "button", class: "cm-chip", "aria-pressed": String(S.channel === b.recommended_channel),
          onclick: () => { S.channel = b.recommended_channel; S.templateId = ""; loadCompose(); connect.scrollIntoView({ block: "start", behavior: "smooth" }); } },
        CHANNEL[b.recommended_channel] || b.recommended_channel),
        h("span", { class: "muted small" }, ` ${b.recommended_reason || ""}`)));
    }
    parts.push(h("ul", { class: "cm-points" }, b.talking_points.map((p) => h("li", {}, p))));
    if (b.score !== null && b.score !== undefined) {
      parts.push(h("p", { class: "small" }, h("strong", {}, `Оцінка ${b.score} · ${b.score_tier_label || ""}`),
        b.score_reasons.length ? h("span", { class: "muted" }, ` — ${b.score_reasons.join("; ")}`) : null));
    }
    if (b.demo) {
      const link = b.demo.link;
      let state;
      if (b.demo.share_url) {
        state = link && link.kind === "publication" ? ` · ${link.label.toLowerCase()} ${link.outdated ? "застаріла — онови публікацію" : "актуальна"}`
          : " · посилання для клієнта активне";
      } else {
        state = link && link.state === "local_only" ? " · посилання лише для цього комп'ютера" : " · ще не опубліковано для клієнта";
      }
      parts.push(h("p", { class: "small" }, "Демо: ", h("a", { href: `/demo-studio/${b.demo.id}` }, b.demo.title),
        h("span", { class: link && link.outdated ? "cm-warn-text" : "muted" }, state)));
      if (!b.demo.share_url && link && link.hint) parts.push(h("p", { class: "muted small" }, link.hint));
    }
    if (b.arguments.length) parts.push(briefFold("arguments", `Аргументи (${b.arguments.length})`, argumentList(b.arguments, false)));
    if (b.objections.length) parts.push(briefFold("objections", `Заперечення (${b.objections.length})`, argumentList(b.objections, true)));
    parts.push(h("p", { class: "muted small" }, h("a", { href: "/settings/arguments" }, "Бібліотека аргументів")));
    PS.fill(els.brief, parts);
  }

  /* Stage 12.2: the long argument lists are folded by default (the card stays short); the choice
     is remembered together with the other card sections. */
  const FOLD_KEY = "ps.card.sections";
  function readFolds() {
    try { return JSON.parse(localStorage.getItem(FOLD_KEY) || "{}") || {}; } catch (_) { return {}; }
  }
  function briefFold(name, summary, body) {
    const fold = h("details", { class: "lc-details", "data-brief-fold": name, open: readFolds()["brief_" + name] === true },
      h("summary", {}, summary), body);
    fold.addEventListener("toggle", () => {
      const current = readFolds();
      current["brief_" + name] = fold.open;
      try { localStorage.setItem(FOLD_KEY, JSON.stringify(current)); } catch (_) { /* storage is unavailable */ }
    });
    return fold;
  }

  if (els.copyBrief) els.copyBrief.addEventListener("click", () => { if (S.brief) copy(S.brief.text, "Бриф скопійовано"); });

  /* Stage 11.4: "My day" and the sequence card open the card with a channel and a template:
     /leads/{id}?channel=VIBER&template=3#cm-connect (or the ps:comms-open event on the card). */
  function preselect(channel, templateId) {
    if (!channel || !CHANNEL[channel]) return false;
    S.channel = channel;
    S.templateId = templateId && /^\d+$/.test(String(templateId)) ? String(templateId) : "";
    S.log = null;
    return true;
  }

  function scrollToConnect() {
    requestAnimationFrame(() => connect.scrollIntoView({ block: "start", behavior: "smooth" }));
  }

  document.addEventListener("ps:comms-open", async (event) => {
    if (!meta.comms || !S.lead || isDnc()) return;
    const detail = event.detail || {};
    if (!preselect(detail.channel, detail.template_id)) return;
    await loadCompose();
    /* Stage 12.2 (the card header's messenger buttons): the recommended template when it fits. */
    const rec = S.rec;
    if (detail.recommended && !detail.template_id && rec && rec.template_id && S.compose && S.compose.templates
        && S.compose.templates.some((t) => String(t.id) === String(rec.template_id))) {
      S.templateId = String(rec.template_id);
      await loadCompose();
    }
    scrollToConnect();
  });

  /* Stage 12.2: the card header — «Зв'язатися за шаблоном» and «Записати результат».
     Stage 12.4: «Шлях продажу» may name the intent and the demo ({ intent, demoId }). */
  document.addEventListener("ps:comms-recommended", async (event) => {
    if (!meta.comms || !S.lead || isDnc()) return;
    const detail = event.detail || {};
    const intent = INTENTS.has(detail.intent) ? detail.intent : null;
    const demoId = detail.demoId && /^\d{1,10}$/.test(String(detail.demoId)) ? Number(detail.demoId) : null;
    if (intent && (intent !== S.intent || demoId !== S.demoId)) {
      S.intent = intent;
      S.demoId = demoId;
      S.rec = null;
    }
    if (!S.rec) await loadRecommendation();
    if (applyRecommendation()) await loadCompose();
    else renderConnect();
    scrollToConnect();
  });

  document.addEventListener("ps:comms-log", (event) => {
    if (!meta.comms || !S.lead) return;
    const detail = event.detail || {};
    const direction = isDnc() ? "INBOUND" : (detail.direction || "OUTBOUND");
    openLog({ channel: detail.channel || S.channel || "PHONE", contactId: detail.contactId || null, direction });
    scrollToConnect();
  });

  document.addEventListener("ps:lead-loaded", async (event) => {
    const first = !S.lead;
    S.lead = event.detail;
    if (!meta.comms) { renderConnect(); return; }
    if (first) {
      const focus = new URLSearchParams(location.search).get("reminder");
      S.focusReminder = focus && /^\d+$/.test(focus) ? Number(focus) : null;
    }
    if (first && !isDnc()) {
      const params = new URLSearchParams(location.search);
      const intent = params.get("intent");
      const demo = params.get("demo");
      S.intent = INTENTS.has(intent) ? intent : null;
      S.demoId = demo && /^\d{1,10}$/.test(demo) ? Number(demo) : null;
      await loadRecommendation();
      /* A channel / template from the link (My day, a sequence) wins over the recommendation. */
      if (!preselect(params.get("channel"), params.get("template"))) applyRecommendation();
      await loadCompose();
      if (location.hash === "#cm-connect") scrollToConnect();
    } else if (isDnc()) {
      S.channel = null;
      S.compose = null;
      renderConnect();
    } else {
      loadRecommendation().then(() => loadCompose());
    }
    loadBrief();
  });
})();
