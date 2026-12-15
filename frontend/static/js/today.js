/* "My day" (stage 11.4): overdue, today (reminders + sequence steps), replies, hot leads.
   Stage 12.2: «Почати чергу» goes through the shown leads one card after another.
   Stage 12.1: the counters are real totals; a long list shows its first part with
   "Показати ще" (the limit of that list grows by STEP, up to MAX). */
(() => {
  "use strict";

  const PS = window.PS;
  const C = PS.crm;
  const h = PS.h;
  const $ = (id) => document.getElementById(id);

  const els = {
    date: $("td-date"), counts: $("td-counts"), refresh: $("td-refresh"),
    overdue: $("td-overdue"), today: $("td-today"), replies: $("td-replies"), hot: $("td-hot"),
    overdueCount: $("td-overdue-count"), todayCount: $("td-today-count"),
    repliesCount: $("td-replies-count"), hotCount: $("td-hot-count"), overdueCard: $("td-overdue-card"),
    queueStart: $("td-queue-start"), queueHint: $("td-queue-hint"),
  };
  let lastData = null;
  let requestId = 0;
  const STEP = 100;
  const MAX = 1000;
  const limits = { overdue: STEP, today: STEP };

  const post = (path, body) => PS.api(path, { method: "POST", body: JSON.stringify(body || {}) });
  const tomorrowAt = (hour) => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1, hour, 0, 0).toISOString();
  };

  function connectHref(item) {
    const query = new URLSearchParams();
    if (item.channel) query.set("channel", item.channel);
    if (item.template_id) query.set("template", String(item.template_id));
    const text = query.toString();
    return `/leads/${item.lead.id}${text ? `?${text}` : ""}#cm-connect`;
  }

  function leadLine(lead) {
    return h("div", { class: "ag-item__lead" },
      h("a", { href: `/leads/${lead.id}` }, lead.name),
      lead.city_name ? h("span", {}, lead.city_name) : null,
      C.statusBadge(lead.crm_status),
      lead.main_contact ? h("span", {}, C.contactLink(lead.main_contact)) : null);
  }

  function whenBlock(iso, label) {
    return h("div", { class: "ag-item__when", title: C.fmtDateTime(iso) },
      label || C.whenLabel(iso), h("small", {}, C.relative(iso)));
  }

  async function act(button, action, message) {
    await C.busy(button, async () => {
      await action();
      PS.toast(message, "success");
      await load();
    });
  }

  function button(label, kind, onClick) {
    const el = h("button", { type: "button", class: `btn ${kind} btn--sm btn--text` }, h("span", {}, label));
    el.addEventListener("click", () => onClick(el));
    return el;
  }

  function reminderRow(item) {
    const li = h("li", { class: `ag-item${item.overdue ? " is-overdue" : ""}` });
    const actions = h("div", { class: "ag-item__actions" },
      button("Виконано", "btn--primary", (el) => act(el,
        () => PS.api(`/api/crm/reminders/${item.id}`, { method: "PATCH", body: JSON.stringify({ is_done: true }) }),
        "Дію виконано")),
      button("Завтра", "btn--ghost", (el) => act(el,
        () => PS.api(`/api/crm/reminders/${item.id}`, { method: "PATCH", body: JSON.stringify({ due_at: tomorrowAt(10) }) }),
        "Перенесено на завтра, 10:00")),
      h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/leads/${item.lead.id}?reminder=${item.id}`,
        title: "Відкрити картку: після запису результату це нагадування можна закрити" }, h("span", {}, "Картка")));
    li.append(whenBlock(item.due_at),
      h("div", {}, h("div", { class: "ag-item__text" }, h("span", { class: "td-kind" }, "Нагадування"), item.title), leadLine(item.lead)),
      actions);
    return li;
  }

  function stepRow(item) {
    const li = h("li", { class: `ag-item td-step${item.overdue ? " is-overdue" : ""}` });
    const expected = { expected_step: item.step_index };
    const url = `/api/sequences/enrollments/${item.id}`;
    const actions = h("div", { class: "ag-item__actions" },
      h("a", { class: "btn btn--primary btn--sm btn--text", href: connectHref(item) }, h("span", {}, "Зв'язатися")),
      button("Виконано", "btn--ghost", (el) => act(el, () => post(`${url}/complete`, expected), "Крок виконано")),
      button("Пропустити", "btn--ghost", (el) => act(el, () => post(`${url}/skip`, expected), "Крок пропущено")),
      button("Завтра", "btn--ghost", (el) => act(el, () => post(`${url}/postpone`, { days: 1 }), "Крок перенесено на завтра")));
    li.append(whenBlock(item.due_at, item.overdue ? null : "сьогодні"),
      h("div", {},
        h("div", { class: "ag-item__text" }, h("span", { class: "td-kind" }, item.channel_label || "Крок"), item.title),
        h("div", { class: "muted small" }, item.detail || ""),
        leadLine(item.lead)),
      actions);
    return li;
  }

  function replyRow(item) {
    return h("li", { class: "ag-item" },
      whenBlock(item.at, `відповів ${C.whenLabel(item.at)}`),
      h("div", {}, h("div", { class: "ag-item__text" }, item.reason || "Клієнт відповів"), leadLine(item.lead)),
      h("div", { class: "ag-item__actions" },
        h("a", { class: "btn btn--primary btn--sm btn--text", href: `/leads/${item.lead.id}#cm-connect` }, h("span", {}, "Відповісти"))));
  }

  function hotRow(item) {
    return h("li", { class: "ag-item td-hot" },
      h("div", { class: "ag-item__when" }, C.scoreBadge(item.score, item.tier, { long: true })),
      h("div", {}, h("div", { class: "ag-item__text" }, item.reason || ""), leadLine(item.lead)),
      h("div", { class: "ag-item__actions" },
        h("a", { class: "btn btn--primary btn--sm btn--text", href: `/leads/${item.lead.id}#cm-connect` }, h("span", {}, "Зв'язатися"))));
  }

  const row = (item) => (item.type === "step" ? stepRow(item) : reminderRow(item));
  const empty = (text) => [h("li", { class: "muted small" }, text)];

  /* "Показано 100 з 405 · Показати ще" under a list that does not show everything. */
  function moreRow(key, shown, total) {
    if (shown >= total) return [];
    const parts = [h("span", {}, `Показано ${PS.formatNumber(shown)} з ${PS.formatNumber(total)}`)];
    if (limits[key] < MAX) {
      const more = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Показати ще"));
      more.addEventListener("click", () => {
        limits[key] = Math.min(MAX, limits[key] + STEP);
        more.disabled = true;
        load();
      });
      parts.push(more);
    } else {
      parts.push(h("a", { href: key === "overdue" ? "/leads/agenda?scope=overdue" : "/leads/agenda" }, "Усі — у «Заплановані дії»"));
    }
    return [h("li", { class: "td-more muted small" }, ...parts)];
  }

  function counter(label, value, tone) {
    return h("div", { class: `td-count${tone && value ? ` is-${tone}` : ""}` },
      h("strong", {}, PS.formatNumber(value || 0)), h("span", {}, label));
  }

  function render(data) {
    const date = new Date(`${data.date}T12:00:00`);
    els.date.textContent = `${date.toLocaleDateString("uk-UA", { weekday: "long", day: "numeric", month: "long" })}.`;
    const c = data.counts;
    PS.fill(els.counts,
      counter("прострочено", c.overdue, "danger"),
      counter("на сьогодні", c.today, "accent"),
      counter("кроків послідовностей", c.steps),
      counter("відповіли", c.replies, "accent"),
      counter("гарячих без плану", c.hot),
      counter("контактів сьогодні", c.touches_today, "success"));
    els.overdueCount.textContent = c.overdue ? ` · ${PS.formatNumber(c.overdue)}` : "";
    els.todayCount.textContent = c.today ? ` · ${PS.formatNumber(c.today)}` : "";
    els.repliesCount.textContent = c.replies ? ` · ${c.replies}` : "";
    els.hotCount.textContent = c.hot ? ` · ${c.hot}` : "";
    els.overdueCard.classList.toggle("is-empty", !data.overdue.length);
    PS.fill(els.overdue, data.overdue.length ? [...data.overdue.map(row), ...moreRow("overdue", data.overdue.length, c.overdue)]
      : empty("Нічого не прострочено."));
    PS.fill(els.today, data.today.length ? [...data.today.map(row), ...moreRow("today", data.today.length, c.today)]
      : empty("На сьогодні більше нічого не заплановано."));
    PS.fill(els.replies, data.replies.length ? data.replies.map(replyRow) : empty("Нових відповідей немає."));
    PS.fill(els.hot, data.hot.length ? data.hot.map(hotRow) : empty("Гарячих лідів без плану немає."));
  }

  /* Stage 12.2: the queue of the shown items — a reminder opens the card with ?reminder=ID (so
     the logged result can close it), a sequence step with its channel and template. */
  function queueItems(data) {
    const items = [];
    for (const item of [...data.overdue, ...data.today]) {
      if (item.type === "step") {
        const query = new URLSearchParams();
        if (item.channel) query.set("channel", item.channel);
        if (item.template_id) query.set("template", String(item.template_id));
        items.push({ id: item.lead.id, q: query.toString() });
      } else {
        items.push({ id: item.lead.id, q: `reminder=${item.id}` });
      }
    }
    data.replies.forEach((item) => items.push({ id: item.lead.id, q: "" }));
    data.hot.forEach((item) => items.push({ id: item.lead.id, q: "" }));
    return PS.queue ? PS.queue.normalize(items) : [];
  }

  function renderQueue(data) {
    const count = queueItems(data).length;
    els.queueStart.disabled = count === 0;
    els.queueStart.querySelector("span").textContent = count ? `Почати чергу (${PS.formatNumber(count)})` : "Почати чергу";
  }

  function startQueue() {
    if (!lastData || !PS.queue) return;
    PS.queue.start(queueItems(lastData), { label: "Мій день", back: window.location.pathname });
  }

  async function load() {
    const id = ++requestId;
    els.refresh.disabled = true;
    try {
      const query = new URLSearchParams({ tz_offset: String(C.tzOffset()) });
      if (limits.overdue !== STEP) query.set("overdue_limit", String(limits.overdue));
      if (limits.today !== STEP) query.set("today_limit", String(limits.today));
      const data = await PS.api(`/api/today?${query}`);
      if (id === requestId) {
        lastData = data;
        render(data);
        renderQueue(data);
      }
    } catch (error) {
      if (id !== requestId) return;
      PS.fill(els.overdue, h("li", { class: "note note--warning" }, `Не вдалося завантажити: ${error.message}`));
    } finally {
      if (id === requestId) els.refresh.disabled = false;
    }
  }

  els.refresh.addEventListener("click", load);
  els.queueStart.addEventListener("click", startQueue);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
  document.addEventListener("ps:notifications", load);
  load();
})();
