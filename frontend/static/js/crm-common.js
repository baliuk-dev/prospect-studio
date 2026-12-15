/* CRM shared helpers: labels from the server, status marks, dates, contacts, confirmation. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const metaEl = document.getElementById("crm-meta");
  const meta = metaEl
    ? JSON.parse(metaEl.textContent)
    : { statuses: [], in_work: [], priorities: [], kinds: [], contact_types: [], website: {}, categories: [],
      stage11: false, tiers: [], tag_colors: [] };
  const toMap = (items) => Object.fromEntries(items.map((item) => [item.key, item.label]));
  const STATUS = toMap(meta.statuses);
  const PRIORITY = toMap(meta.priorities);
  const KIND = toMap(meta.kinds);
  const CONTACT = toMap(meta.contact_types);
  const WEBSITE = meta.website || {};
  const WEBSITE_TONE = {
    WEBSITE_FOUND: "success", WEBSITE_NOT_FOUND: "muted", MANUAL_CONFIRMED_NO_WEBSITE: "muted",
    UNCERTAIN: "warning", WEBSITE_BROKEN: "danger",
  };
  const SOURCE = { osm: "OpenStreetMap", website: "сайт бізнесу", manual: "вручну" };
  /* Stage 11.1: score tiers and tag colours (labels from the server). */
  const TIER = toMap(meta.tiers || []);
  const TAG_COLORS = meta.tag_colors || [];
  const stage11 = Boolean(meta.stage11);
  const DNC = "DO_NOT_CONTACT";

  const tzOffset = () => new Date().getTimezoneOffset();
  const isHttp = (url) => typeof url === "string" && /^https?:\/\//i.test(url);

  /* ----- dates ----- */
  const sameDay = (a, b) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

  function fmtDateTime(iso) {
    if (!iso) return "—";
    return new Date(iso).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" });
  }

  function fmtTime(date) {
    return date.toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" });
  }

  /* "сьогодні, 14:00", "завтра, 10:00", "вчора, 09:30" or a date. */
  function whenLabel(iso) {
    if (!iso) return "—";
    const date = new Date(iso);
    const today = new Date();
    const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (sameDay(date, today)) return `сьогодні, ${fmtTime(date)}`;
    if (sameDay(date, tomorrow)) return `завтра, ${fmtTime(date)}`;
    if (sameDay(date, yesterday)) return `вчора, ${fmtTime(date)}`;
    return fmtDateTime(iso);
  }

  const RTF = typeof Intl.RelativeTimeFormat === "function" ? new Intl.RelativeTimeFormat("uk", { numeric: "auto" }) : null;

  function relative(iso) {
    if (!iso) return "—";
    const seconds = (new Date(iso).getTime() - Date.now()) / 1000;
    if (!RTF) return fmtDateTime(iso);
    const abs = Math.abs(seconds);
    if (abs < 60) return RTF.format(Math.round(seconds), "second");
    if (abs < 3600) return RTF.format(Math.round(seconds / 60), "minute");
    if (abs < 86400) return RTF.format(Math.round(seconds / 3600), "hour");
    if (abs < 86400 * 30) return RTF.format(Math.round(seconds / 86400), "day");
    if (abs < 86400 * 365) return RTF.format(Math.round(seconds / (86400 * 30)), "month");
    return RTF.format(Math.round(seconds / (86400 * 365)), "year");
  }

  const pad = (value) => String(value).padStart(2, "0");

  /* Date -> value of <input type="datetime-local"> in local time. */
  function toLocalInput(date) {
    const d = date instanceof Date ? date : new Date(date);
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  /* <input type="datetime-local"> value (local time) -> ISO in UTC, or null. */
  function fromLocalInput(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date.toISOString();
  }

  function atHour(daysAhead, hour) {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() + daysAhead, hour, 0, 0);
  }

  const PRESETS = [
    { label: "Через годину", date: () => new Date(Date.now() + 3600 * 1000) },
    { label: "Завтра 10:00", date: () => atHour(1, 10) },
    { label: "Через 3 дні", date: () => atHour(3, 10) },
    { label: "Через тиждень", date: () => atHour(7, 10) },
  ];

  function presetButtons(input, presets = PRESETS) {
    return h("div", { class: "lc-quick-dates" },
      presets.map((preset) => h("button", {
        type: "button",
        onclick: () => { input.value = toLocalInput(preset.date()); input.dispatchEvent(new Event("change")); },
      }, preset.label)));
  }

  /* ----- marks ----- */
  const statusLabel = (status) => STATUS[status] || status || "—";
  const priorityLabel = (priority) => PRIORITY[priority] || priority || "—";

  const statusBadge = (status) => h("span", { class: "crm-st", "data-status": status }, statusLabel(status));
  const priorityBadge = (priority) => h("span", { class: "crm-pr", "data-priority": priority }, priorityLabel(priority));

  function websiteBadge(status) {
    const key = status || "UNCHECKED";
    return h("span", { class: `badge badge--${WEBSITE_TONE[key] || "muted"}` }, WEBSITE[key] || key);
  }

  /* Lead score (stage 11.1): number + tier colour; "—" while not calculated. */
  function scoreBadge(score, tier, options = {}) {
    if (score === null || score === undefined || !tier) {
      return h("span", { class: "sc-badge is-none", title: "Оцінку ще не розраховано" }, "—");
    }
    const label = TIER[tier] || tier;
    if (tier === "EXCLUDED") {
      return h("span", { class: "sc-badge", "data-tier": tier, title: options.title || label }, options.long ? label : "—");
    }
    return h("span", { class: "sc-badge", "data-tier": tier, title: options.title || `${label} · ${score} зі 100` },
      h("strong", {}, String(score)), options.long ? h("span", {}, label) : null);
  }

  /* A tag chip: a link (filter the list by the tag) or a label, with an optional remove button. */
  function tagChip(tag, options = {}) {
    const name = options.href
      ? h("a", { class: "ps-tag__name", href: options.href, title: `Ліди з міткою «${tag.name}»` }, tag.name)
      : h("span", { class: "ps-tag__name" }, tag.name);
    const remove = options.onRemove
      ? h("button", { type: "button", class: "ps-tag__x", title: `Зняти мітку «${tag.name}»`, "aria-label": `Зняти мітку «${tag.name}»`,
        onclick: (event) => { event.preventDefault(); options.onRemove(tag, event.currentTarget); } }, "×")
      : null;
    return h("span", { class: "ps-tag", "data-color": tag.color || "gray" }, name, remove);
  }

  function fillOptions(select, items, current, placeholder) {
    select.replaceChildren(
      ...(placeholder ? [h("option", { value: "" }, placeholder)] : []),
      ...items.map((item) => h("option", { value: item.key ?? item.id, selected: String(item.key ?? item.id) === String(current) }, item.label ?? item.name))
    );
  }

  function statusSelect(current, onChange, label) {
    const select = h("select", { class: "crm-select", "data-status": current, "aria-label": label || "CRM-статус" });
    fillOptions(select, meta.statuses, current);
    select.addEventListener("change", () => onChange(select.value, select));
    return select;
  }

  function prioritySelect(current, onChange, label) {
    const select = h("select", { class: "crm-select", "data-priority": current, "aria-label": label || "Пріоритет" });
    fillOptions(select, meta.priorities, current);
    select.addEventListener("change", () => onChange(select.value, select));
    return select;
  }

  /* ----- contacts ----- */
  function contactLink(contact) {
    if (!contact) return h("span", { class: "muted" }, "—");
    const value = contact.value;
    if (contact.type === "PHONE") return h("a", { href: `tel:${value}` }, value);
    if (contact.type === "EMAIL") return h("a", { href: `mailto:${value}` }, value);
    if (isHttp(value)) {
      return h("a", { href: value, target: "_blank", rel: "noopener noreferrer nofollow" },
        value.replace(/^https?:\/\/(www\.)?/i, ""));
    }
    return h("span", {}, value);
  }

  function externalLink(url, text) {
    if (!isHttp(url)) return h("span", {}, text || url || "—");
    return h("a", { href: url, target: "_blank", rel: "noopener noreferrer nofollow" }, text || url);
  }

  /* ----- icons: inline SVG built from constant shapes (no innerHTML) ----- */
  const SVG_NS = "http://www.w3.org/2000/svg";
  const ICONS = {
    edit: [["path", { d: "M12 20h9" }], ["path", { d: "M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" }]],
    clock: [["circle", { cx: 12, cy: 12, r: 9 }], ["path", { d: "M12 7v5l3 2" }]],
    arrow: [["path", { d: "M5 12h14" }], ["path", { d: "M12 5l7 7-7 7" }]],
    check: [["path", { d: "M20 6L9 17l-5-5" }]],
    trash: [["path", { d: "M3 6h18" }], ["path", { d: "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" }],
      ["path", { d: "M10 11v6M14 11v6" }], ["path", { d: "M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" }]],
    star: [["path", { d: "M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z" }]],
    calendar: [["rect", { x: 3, y: 4, width: 18, height: 17, rx: 2 }], ["path", { d: "M16 2v4M8 2v4M3 10h18" }]],
    undo: [["path", { d: "M3 7v6h6" }], ["path", { d: "M21 17a9 9 0 0 0-15-6.7L3 13" }]],
    /* stage 12.2: quick actions of the list and the card */
    chat: [["path", { d: "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12z" }]],
    phone: [["path", { d: "M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2" }]],
    copy: [["rect", { x: 9, y: 9, width: 12, height: 12, rx: 2 }], ["path", { d: "M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" }]],
  };

  function icon(name, size = 16) {
    const svg = document.createElementNS(SVG_NS, "svg");
    const attrs = { class: "icon", width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
      "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" };
    Object.entries(attrs).forEach(([key, value]) => svg.setAttribute(key, String(value)));
    (ICONS[name] || []).forEach(([tag, shape]) => {
      const node = document.createElementNS(SVG_NS, tag);
      Object.entries(shape).forEach(([key, value]) => node.setAttribute(key, String(value)));
      svg.append(node);
    });
    return svg;
  }

  /* ----- confirmation dialog (instead of window.confirm) ----- */
  function confirmDialog(message, options = {}) {
    return new Promise((resolve) => {
      const ok = h("button", { type: "submit", class: `btn ${options.danger ? "btn--ghost btn--danger" : "btn--primary"} btn--text` },
        h("span", {}, options.confirmLabel || "Підтвердити"));
      const cancel = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
      const form = h("form", { class: "form", method: "dialog" },
        h("h2", {}, options.title || "Підтвердь дію"),
        h("p", { class: "dialog__lead" }, message),
        h("div", { class: "form__actions" }, ok, cancel));
      const dialog = h("dialog", { class: "dialog", "data-confirm": "" }, form);
      let answer = false;
      form.addEventListener("submit", (event) => { event.preventDefault(); answer = true; dialog.close(); });
      cancel.addEventListener("click", () => dialog.close());
      dialog.addEventListener("close", () => { dialog.remove(); resolve(answer); });
      document.body.append(dialog);
      dialog.showModal();
      ok.focus();
    });
  }

  /* Run an async action with the button disabled; errors become toasts. */
  async function busy(button, action) {
    if (button) button.disabled = true;
    try {
      return await action();
    } catch (error) {
      PS.toast(error.message, "error");
      return undefined;
    } finally {
      if (button) button.disabled = false;
    }
  }

  function bulkSummary(result, verb) {
    const parts = [`${verb}: ${PS.formatNumber(result.updated)}`];
    if (result.unchanged) parts.push(`без змін: ${PS.formatNumber(result.unchanged)}`);
    if (result.skipped_dnc) parts.push(`пропущено «Не контактувати»: ${PS.formatNumber(result.skipped_dnc)}`);
    if (result.skipped_duplicate) parts.push(`уже заплановано на цей день: ${PS.formatNumber(result.skipped_duplicate)}`);
    if (result.not_found) parts.push(`не знайдено: ${PS.formatNumber(result.not_found)}`);
    return parts.join(" · ");
  }

  /* Stage 12.2: template variables left in a text ({{name}}, {{ demo_link }}): such a text is
     not copied or opened in a messenger until they are replaced. */
  function unresolvedVars(text) {
    const found = [];
    String(text || "").replace(/\{\{\s*([^{}\s]{1,60})\s*\}\}/g, (_, name) => {
      if (!found.includes(name)) found.push(name);
      return "";
    });
    return found;
  }

  /* Stage 12.2: copy to the clipboard (the card header, the "Connect" panel). */
  async function copyText(text, okMessage) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        if (okMessage) PS.toast(okMessage, "success");
        return true;
      }
    } catch (_) { /* fall back below */ }
    const area = h("textarea", { class: "cm-offscreen", "aria-hidden": "true",
      style: "position:fixed;left:-9999px;top:0;width:1px;height:1px;opacity:0" });
    area.value = text;
    document.body.append(area);
    area.select();
    let copied = false;
    try { copied = document.execCommand("copy"); } catch (_) { copied = false; }
    area.remove();
    if (copied && okMessage) PS.toast(okMessage, "success");
    if (!copied) PS.toast("Не вдалося скопіювати автоматично: виділи текст і натисни Ctrl+C", "info");
    return copied;
  }

  PS.confirm = confirmDialog;
  PS.crm = {
    meta, STATUS, PRIORITY, KIND, CONTACT, WEBSITE, SOURCE, DNC, TIER, TAG_COLORS, stage11, scoreBadge, tagChip,
    icon, tzOffset, isHttp, fmtDateTime, whenLabel, relative, toLocalInput, fromLocalInput, presetButtons,
    statusLabel, priorityLabel, statusBadge, priorityBadge, websiteBadge, fillOptions,
    statusSelect, prioritySelect, contactLink, externalLink, busy, bulkSummary, copyText,
    unresolvedVars,
  };
})();
