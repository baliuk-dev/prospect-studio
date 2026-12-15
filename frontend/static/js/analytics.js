/* Sales analytics (stage 11.6): the funnel from search to a client, contact channels, the
   deal forecast and monthly goals. Period and filters live in the URL, as on /reports. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const CH = PS.charts;
  const S = PS.sales;
  const root = document.getElementById("an-report");
  if (!root) return; /* the database is not upgraded: the page shows the hint only */

  const FILTERS = ["region", "city", "category_id"];
  const PERIODS = [
    ["7d", "7 днів"], ["30d", "30 днів"], ["90d", "90 днів"], ["all", "Увесь час"], ["custom", "Свій період"],
  ];
  const DEFAULT_PERIOD = "90d";
  const GOAL_KEYS = ["contacts", "demos", "proposals", "clients", "revenue"];

  const $ = (id) => document.getElementById(id);
  const els = {
    form: $("an-filters"), chips: $("an-period-chips"), custom: $("an-custom"),
    dateFrom: $("an-date-from"), dateTo: $("an-date-to"), region: $("an-region"), city: $("an-city"),
    category: $("an-category"), reset: $("an-reset"), applied: $("an-applied"), state: $("an-state"),
    report: root, funnel: $("an-funnel"), channels: $("an-channels"), outcomes: $("an-outcomes"),
    forecast: $("an-forecast"), forecastSub: $("an-forecast-sub"), goals: $("an-goals"),
    goalsSub: $("an-goals-sub"), goalsEdit: $("an-goals-edit"), goalsForm: $("an-goals-form"),
    goalsCancel: $("an-goals-cancel"), revenueLabel: $("an-revenue-label"),
    notes: $("an-notes"), generated: $("an-generated"),
  };
  const controls = { region: els.region, city: els.city, category_id: els.category };
  const state = { period: DEFAULT_PERIOD, date_from: "", date_to: "", filters: {}, options: null, data: null, seq: 0 };

  const fmt = (value) => PS.formatNumber(value || 0);
  const pct = CH.percent;
  const isoDate = (date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;

  /* ----- URL <-> state ----- */
  function readUrl() {
    const params = new URLSearchParams(window.location.search);
    const period = params.get("period");
    state.period = PERIODS.some(([key]) => key === period) ? period : DEFAULT_PERIOD;
    state.date_from = params.get("date_from") || "";
    state.date_to = params.get("date_to") || "";
    FILTERS.forEach((name) => { state.filters[name] = params.get(name) || ""; });
  }

  function periodParams(params) {
    params.set("period", state.period);
    if (state.period === "custom") {
      if (state.date_from) params.set("date_from", state.date_from);
      if (state.date_to) params.set("date_to", state.date_to);
    }
  }

  function writeUrl() {
    const params = new URLSearchParams();
    if (state.period !== DEFAULT_PERIOD || state.period === "custom") periodParams(params);
    FILTERS.forEach((name) => { if (state.filters[name]) params.set(name, state.filters[name]); });
    const search = params.toString();
    window.history.replaceState(null, "", search ? `?${search}` : window.location.pathname);
  }

  function query() {
    const params = new URLSearchParams();
    FILTERS.forEach((name) => { if (state.filters[name]) params.set(name, state.filters[name]); });
    periodParams(params);
    params.set("tz_offset", C.tzOffset());
    return params.toString();
  }

  /* ----- filters ----- */
  function renderChips() {
    els.chips.replaceChildren(...PERIODS.map(([key, label]) => h("button", {
      type: "button", class: "rp-chip", "aria-pressed": String(state.period === key),
      onclick: () => {
        if (state.period === key) return;
        state.period = key;
        if (key === "custom" && !state.date_from && !state.date_to) {
          const today = new Date();
          state.date_to = isoDate(today);
          state.date_from = isoDate(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 29));
        }
        changed();
      },
    }, label)));
    els.custom.hidden = state.period !== "custom";
    els.dateFrom.value = state.date_from;
    els.dateTo.value = state.date_to;
  }

  function fillRegions() {
    const regions = state.options ? state.options.regions : [];
    const current = state.filters.region;
    const items = regions.map((r) => ({ key: r.name, label: `${r.name} (${fmt(r.count)})` }));
    if (current && !items.some((item) => item.key === current)) items.unshift({ key: current, label: current });
    C.fillOptions(els.region, items, current, "Усі області");
  }

  function fillCities() {
    const cities = state.options ? state.options.cities : [];
    const region = state.filters.region;
    const byName = new Map();
    cities.filter((c) => !region || c.region === region).forEach((c) => byName.set(c.name, (byName.get(c.name) || 0) + c.count));
    const current = state.filters.city;
    const items = [...byName].map(([name, count]) => ({ key: name, label: `${name} (${fmt(count)})` }));
    if (current && !byName.has(current)) items.unshift({ key: current, label: current });
    C.fillOptions(els.city, items, current, region ? "Усі міста області" : "Усі міста");
  }

  function syncControls() {
    renderChips();
    FILTERS.forEach((name) => { controls[name].value = state.filters[name]; });
  }

  function changed() {
    writeUrl();
    syncControls();
    load();
  }

  function resetFilters() {
    state.period = DEFAULT_PERIOD;
    state.date_from = "";
    state.date_to = "";
    FILTERS.forEach((name) => { state.filters[name] = ""; });
    fillRegions();
    fillCities();
    changed();
  }

  /* ----- money ----- */
  function moneyText(value) {
    if (!value) return "—";
    const parts = [S.money(value.amount_minor, value.currency)];
    Object.entries(value.other || {}).forEach(([code, minor]) => parts.push(S.money(minor, code)));
    return parts.join(" + ");
  }

  /* ----- sections ----- */
  /* Steps are counted on their own: "від попереднього" only when it is a real narrowing. */
  function stepNote(step) {
    const parts = [`${pct(step.share)} від знайдених`];
    if (step.conversion !== null && step.conversion <= 1) parts.unshift(`${pct(step.conversion)} від попереднього`);
    return parts.join(" · ");
  }

  function renderFunnel(data) {
    const steps = data.funnel;
    const found = steps[0].count;
    if (!found) {
      els.funnel.replaceChildren(CH.empty("За цей період нових лідів немає — зміни період або фільтри."));
      return;
    }
    els.funnel.replaceChildren(h("ol", { class: "an-funnel", role: "list" }, steps.map((step, index) => {
      const width = Math.max(0, Math.min(100, (step.count * 100) / Math.max(1, found)));
      return h("li", { class: `an-step${step.count ? "" : " is-zero"}`, title: step.hint },
        h("span", { class: "an-step__label" }, step.label, h("span", { class: "an-step__hint" }, step.hint)),
        h("span", { class: "an-step__track", "aria-hidden": "true" },
          h("span", { class: "an-step__fill", style: `width: ${width.toFixed(2)}%` })),
        h("span", { class: "an-step__num" }, fmt(step.count),
          h("small", {}, index ? stepNote(step) : "100 %")));
    })));
  }

  function renderChannels(data) {
    if (!data.channels.length) {
      els.channels.replaceChildren(CH.empty("За період взаємодій із лідами немає."));
    } else {
      const head = ["Канал", "Взаємодій", "Вихідні", "Вхідні", "Лідів", "Відповіли", "Частка відповідей", "Зацікавлені / зустрічі"];
      els.channels.replaceChildren(h("div", { class: "lf-table-wrap an-table-wrap" },
        h("table", { class: "lf-table an-table" },
          h("thead", {}, h("tr", {}, head.map((text, index) => h("th", { scope: "col", class: index ? "num" : null }, text)))),
          h("tbody", {}, data.channels.map((row) => h("tr", {},
            h("th", { scope: "row" }, row.label),
            h("td", { class: "num" }, fmt(row.interactions)),
            h("td", { class: "num" }, fmt(row.outbound)),
            h("td", { class: "num" }, fmt(row.inbound)),
            h("td", { class: "num" }, fmt(row.leads)),
            h("td", { class: "num" }, fmt(row.replied_leads)),
            h("td", { class: "num" }, pct(row.response_rate)),
            h("td", { class: "num" }, fmt(row.positive))))))));
    }
    const total = data.outcomes.reduce((sum, item) => sum + item.count, 0);
    els.outcomes.replaceChildren(CH.bars(data.outcomes.map((item) => ({
      label: item.label, count: item.count, share: total ? item.count / total : null,
    })), { unit: "взаємодій", empty: "Результатів за період немає.", label: "Результати взаємодій" }));
  }

  function renderForecast(data) {
    const f = data.forecast;
    const nodes = [];
    if (f.missing_rates.length) {
      nodes.push(h("p", { class: "note note--warning" },
        `Немає курсу ${f.missing_rates.join(", ")} — суми в цих валютах показані окремо. Курс задається в «Продажі → Послуги й пакети → Налаштування».`));
    }
    nodes.push(h("div", { class: "rp-tiles an-money-tiles" },
      tile("Відкриті угоди", fmt(f.open_deals)),
      tile("Сума відкритих", moneyText(f.open_amount)),
      tile("Зважена сума", moneyText(f.open_weighted), "Сума × ймовірність"),
      tile("Виграно за період", fmt(f.won), moneyText(f.won_amount), f.won ? "success" : null),
      tile("Програно за період", fmt(f.lost)),
      tile("Частка виграних", pct(f.win_rate), "Виграні серед закритих за період"),
      tile("Середня виграна угода", f.average_won ? moneyText(f.average_won) : "—"),
      tile("Середній цикл угоди", f.average_cycle_days === null ? "—" : `${f.average_cycle_days.toLocaleString("uk-UA")} дн.`,
        "Від створення до виграшу")));
    const head = ["Очікуване закриття", "Угод", "Сума", "Зважена сума"];
    nodes.push(h("h3", { class: "rp-sub" }, "Відкриті угоди за місяцями"));
    nodes.push(f.open_deals ? h("div", { class: "lf-table-wrap an-table-wrap" },
      h("table", { class: "lf-table an-table" },
        h("thead", {}, h("tr", {}, head.map((text, index) => h("th", { scope: "col", class: index ? "num" : null }, text)))),
        h("tbody", {}, f.months.map((row) => h("tr", { class: row.deals ? null : "is-zero" },
          h("th", { scope: "row" }, row.label),
          h("td", { class: "num" }, fmt(row.deals)),
          h("td", { class: "num" }, row.deals ? moneyText(row.amount) : "—"),
          h("td", { class: "num" }, row.deals ? moneyText(row.weighted) : "—")))))) : CH.empty("Відкритих угод немає."));
    nodes.push(h("h3", { class: "rp-sub" }, `Виграні угоди за місяцями, ${S.SUFFIX[f.currency] || f.currency}`));
    nodes.push(CH.columns(f.won_months.map((row) => ({ label: row.label, value: Math.round(row.amount.amount_minor / 100) })),
      { key: "value", unit: S.SUFFIX[f.currency] || f.currency, label: "Виграні угоди", empty: "За останні місяці виграних угод немає." }));
    els.forecast.replaceChildren(...nodes);
  }

  function tile(label, value, hint, tone) {
    return h("div", { class: "rp-tile", "data-tone": tone || null },
      h("span", { class: "rp-tile__label" }, label),
      h("strong", { class: "rp-tile__value" }, value),
      hint ? h("span", { class: "rp-tile__hint" }, hint) : null);
  }

  function goalValue(item, value) {
    return item.unit === "money" ? S.money(value, state.data.goals.currency) : fmt(value);
  }

  function renderGoals(data) {
    const g = data.goals;
    els.goalsSub.textContent = `${g.label}: минуло ${g.days_passed} з ${g.days_total} днів · уся база, без фільтрів`;
    els.revenueLabel.textContent = `Виграні угоди, сума (${S.SUFFIX[g.currency] || g.currency})`;
    const any = g.items.some((item) => item.target);
    const list = h("ul", { class: "an-goals", role: "list" }, g.items.map((item) => {
      const done = item.target ? Math.min(100, (item.actual * 100) / item.target) : 0;
      const pace = item.target ? Math.min(100, (item.expected * 100) / item.target) : 0;
      const behind = item.target && item.actual < item.expected;
      const extra = Object.entries(item.other || {}).map(([code, minor]) => ` + ${S.money(minor, code)} (без курсу)`).join("");
      return h("li", { class: `an-goal${item.target ? "" : " is-unset"}`, "data-tone": item.target ? (item.actual >= item.target ? "success" : behind ? "warning" : "accent") : null },
        h("span", { class: "an-goal__label" }, item.label),
        h("span", { class: "an-goal__value" }, goalValue(item, item.actual) + extra,
          h("small", {}, item.target ? ` з ${goalValue(item, item.target)} · ${pct(item.share)}` : " · ціль не задана")),
        item.target ? h("span", { class: "an-goal__track", role: "progressbar", "aria-label": item.label,
          "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(Math.round(done)) },
          h("span", { class: "an-goal__fill", style: `width: ${done.toFixed(2)}%` }),
          h("span", { class: "an-goal__pace", style: `left: ${pace.toFixed(2)}%`, title: "Де треба бути сьогодні, щоб встигнути" })) : null);
    }));
    els.goals.replaceChildren(list, ...(any ? [] : [h("p", { class: "small muted" }, "Задай цілі кнопкою «Змінити цілі» — тут з'явиться прогрес і темп.")]));
  }

  function renderNotes(data) {
    els.notes.replaceChildren(...data.notes.map((text) => h("li", {}, text)));
    els.generated.textContent = `Сформовано: ${C.fmtDateTime(data.generated_at)} · межі днів за часовим поясом ${data.period.zone}`;
  }

  function render(data) {
    state.data = data;
    els.applied.replaceChildren(h("span", { class: "muted" }, "Застосовано: "),
      ...data.filters.map((f, index) => h("span", { class: "rp-applied__item" },
        index ? " · " : "", h("span", { class: "muted" }, `${f.label}: `), f.value)));
    renderGoals(data);
    renderFunnel(data);
    renderChannels(data);
    renderForecast(data);
    renderNotes(data);
    showState(null);
    els.report.hidden = false;
    els.report.classList.remove("is-loading");
  }

  function showState(node) {
    els.state.replaceChildren(...(node ? [node] : []));
  }

  async function load() {
    const seq = ++state.seq;
    if (state.period === "custom") {
      if (!state.date_from && !state.date_to) {
        showState(h("p", { class: "note note--warning", role: "alert" }, "Для власного періоду вкажи дату «від» або «до»."));
        return;
      }
      if (state.date_from && state.date_to && state.date_from > state.date_to) {
        showState(h("p", { class: "note note--warning", role: "alert" }, "Дата «від» пізніша за дату «до»."));
        return;
      }
    }
    if (state.data) els.report.classList.add("is-loading");
    else showState(h("article", { class: "card rp-loading", "aria-busy": "true" },
      h("div", { class: "rp-skeleton" }, ...Array.from({ length: 6 }, () => h("span", {}))),
      h("p", { class: "muted small" }, "Рахуємо показники…")));
    try {
      const data = await PS.api(`/api/analytics?${query()}`);
      if (seq !== state.seq) return;
      render(data);
    } catch (error) {
      if (seq !== state.seq) return;
      state.data = null;
      els.report.hidden = true;
      els.report.classList.remove("is-loading");
      els.applied.replaceChildren();
      const retry = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => load() }, h("span", {}, "Спробувати ще раз"));
      showState(h("article", { class: "card rp-error", role: "alert" },
        h("h2", { class: "card__title" }, error.code === "schema_outdated" ? "Потрібно оновити базу даних" : "Не вдалося порахувати аналітику"),
        h("p", { class: "muted" }, error.message), h("div", { class: "form__actions" }, retry)));
    }
  }

  /* ----- goals form ----- */
  async function openGoals() {
    try {
      const goals = await PS.api("/api/analytics/goals");
      GOAL_KEYS.forEach((key) => { els.goalsForm.elements[key].value = goals[key] === null ? "" : String(goals[key]); });
    } catch (error) {
      PS.toast(error.message, "error");
      return;
    }
    els.goalsForm.hidden = false;
    els.goalsEdit.setAttribute("aria-expanded", "true");
    els.goalsForm.elements.contacts.focus();
  }

  function closeGoals() {
    els.goalsForm.hidden = true;
    els.goalsEdit.setAttribute("aria-expanded", "false");
    els.goalsEdit.focus();
  }

  async function saveGoals(event) {
    event.preventDefault();
    const body = {};
    for (const key of GOAL_KEYS) {
      const raw = els.goalsForm.elements[key].value.trim();
      if (!raw) { body[key] = null; continue; }
      if (!/^\d{1,13}$/.test(raw)) {
        PS.toast("Ціль — ціле невід'ємне число або порожньо", "error");
        els.goalsForm.elements[key].focus();
        return;
      }
      body[key] = Number(raw);
    }
    const button = els.goalsForm.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      await PS.api("/api/analytics/goals", { method: "PUT", body: JSON.stringify(body) });
      PS.toast("Цілі збережено", "success");
      closeGoals();
      load();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  /* ----- events ----- */
  FILTERS.forEach((name) => {
    controls[name].addEventListener("change", () => {
      state.filters[name] = controls[name].value;
      if (name === "region") {
        const keep = !state.options || state.options.cities.some((c) => c.name === state.filters.city
          && (!state.filters.region || c.region === state.filters.region));
        if (state.filters.city && !keep) state.filters.city = "";
        fillCities();
      }
      changed();
    });
  });
  const onDate = () => {
    state.date_from = els.dateFrom.value;
    state.date_to = els.dateTo.value;
    changed();
  };
  els.dateFrom.addEventListener("change", onDate);
  els.dateTo.addEventListener("change", onDate);
  els.form.addEventListener("submit", (event) => event.preventDefault());
  els.reset.addEventListener("click", resetFilters);
  els.goalsEdit.addEventListener("click", () => (els.goalsForm.hidden ? openGoals() : closeGoals()));
  els.goalsCancel.addEventListener("click", closeGoals);
  els.goalsForm.addEventListener("submit", saveGoals);

  async function start() {
    readUrl();
    C.fillOptions(els.category, C.meta.categories, state.filters.category_id, "Усі категорії");
    fillRegions();
    fillCities();
    syncControls();
    load();
    try {
      state.options = await PS.api("/api/reports/options");
      fillRegions();
      fillCities();
      syncControls();
    } catch (_) {
      /* the analytics request shows the error itself */
    }
  }

  start();
})();
