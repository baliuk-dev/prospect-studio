/* Settings → «Оцінка лідів» (stage 11.1): factor weights, penalties, tier thresholds, the value of
   each niche, and the state of the background recalculation. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const $ = (id) => document.getElementById(id);
  const els = {
    root: $("sc-root"), upgrade: $("sc-upgrade"), status: $("sc-status"), recalc: $("sc-recalc"),
    form: $("sc-form"), factors: $("sc-factors"), penalties: $("sc-penalties"), hot: $("sc-hot"), warm: $("sc-warm"),
    tiersHint: $("sc-tiers-hint"), niche: $("sc-niche"), nicheQ: $("sc-niche-q"), nicheLeads: $("sc-niche-leads"),
    nicheCount: $("sc-niche-count"), save: $("sc-save"), reset: $("sc-reset"), dirty: $("sc-dirty"),
  };
  const TIERS = [
    { key: "HOT", label: "Гарячі" }, { key: "WARM", label: "Теплі" }, { key: "COLD", label: "Холодні" },
    { key: "EXCLUDED", label: "Виключено" },
  ];
  const NICHE = [
    { key: "", label: "Не задано" }, { key: "LOW", label: "Низька" }, { key: "MEDIUM", label: "Середня" },
    { key: "HIGH", label: "Висока" },
  ];
  const POLL_MS = 2000;

  let data = null;
  let draft = null;
  let savedKey = "";
  let pollTimer = null;

  const clone = (value) => JSON.parse(JSON.stringify(value));
  const clamp = (value, min, max) => Math.min(max, Math.max(min, Math.round(Number(value)) || 0));
  const keyOf = (rules) => JSON.stringify({
    weights: rules.weights, penalties: rules.penalties, thresholds: rules.thresholds,
    niche_values: Object.fromEntries(Object.entries(rules.niche_values).filter(([, v]) => v).sort()),
  });

  /* ----- status ----- */
  function renderStatus(status) {
    if (!status.ready) {
      els.status.replaceChildren(h("p", { class: "muted small" }, "Таблиці оцінки ще не створено."));
      return;
    }
    const done = Math.max(0, status.total - status.stale);
    const share = status.total ? Math.round((done * 100) / status.total) : 100;
    const tiers = status.tiers || {};
    els.status.replaceChildren(
      h("div", { class: "sc-status__row" },
        h("strong", { class: "sc-status__big" }, `${PS.formatNumber(done)} з ${PS.formatNumber(status.total)}`),
        h("span", { class: "muted" }, "лідів з актуальним балом"),
        status.stale ? h("span", { class: "badge badge--warning" }, `оновлюється: ${PS.formatNumber(status.stale)}`)
          : h("span", { class: "badge badge--success" }, "усі бали актуальні")),
      h("span", { class: "sc-progress", "aria-hidden": "true" }, h("span", { style: `width: ${share}%` })),
      h("div", { class: "sc-status__tiers" }, TIERS.map((tier) => h("a", { class: "sc-tier-link", href: `/leads?score_tier=${tier.key}&sort=score:desc` },
        h("span", { class: "sc-badge", "data-tier": tier.key }, tier.label), h("strong", {}, PS.formatNumber(tiers[tier.key] || 0))))),
      h("p", { class: "muted small" },
        `Версія правил ${status.rules_version || "—"}`,
        status.background ? " · фонове оновлення увімкнено" : " · фонове оновлення вимкнено (бали оновлюються під час змін і кнопкою)",
        status.last_run_at ? ` · остання перевірка ${new Date(status.last_run_at).toLocaleString("uk-UA")}` : ""));
    if (status.stale > 0 && status.background) schedulePoll();
  }

  function schedulePoll() {
    if (pollTimer) return;
    pollTimer = window.setTimeout(async () => {
      pollTimer = null;
      try {
        renderStatus(await PS.api("/api/scoring/status"));
      } catch (_) { /* the next action shows the error */ }
    }, POLL_MS);
  }

  async function recalc() {
    els.recalc.disabled = true;
    try {
      const status = await PS.api("/api/scoring/recalculate", { method: "POST" });
      renderStatus(status);
      PS.toast(status.stale ? "Перерахунок запущено у фоні" : "Усі бали актуальні", "success");
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.recalc.disabled = false;
    }
  }

  /* ----- weights and penalties ----- */
  function weightRow(info, group, max, penalty) {
    const value = draft[group][info.key];
    const range = h("input", { type: "range", min: 0, max, step: 1, value, "aria-label": info.label });
    const number = h("input", { type: "number", min: 0, max, step: 1, value, class: "sc-weight__num", "aria-label": `${info.label}: значення` });
    const share = h("span", { class: "sc-weight__share" });
    const sync = (raw) => {
      const next = clamp(raw, 0, max);
      draft[group][info.key] = next;
      range.value = next;
      if (document.activeElement !== number) number.value = next;
      refreshShares();
      markDirty();
    };
    range.addEventListener("input", () => sync(range.value));
    number.addEventListener("input", () => { if (number.value !== "") sync(number.value); });
    number.addEventListener("change", () => { number.value = draft[group][info.key]; });
    return h("div", { class: `sc-weight${penalty ? " is-penalty" : ""}`, "data-key": info.key, "data-group": group },
      h("div", { class: "sc-weight__head" }, h("strong", {}, info.label), share),
      h("div", { class: "sc-weight__controls" }, range, number),
      h("p", { class: "muted small" }, info.help));
  }

  function refreshShares() {
    const total = Object.values(draft.weights).reduce((sum, value) => sum + value, 0);
    els.factors.querySelectorAll(".sc-weight").forEach((row) => {
      const weight = draft.weights[row.dataset.key];
      const points = total ? (100 * weight) / total : 0;
      row.querySelector(".sc-weight__share").textContent = weight ? `до ${Math.round(points * 10) / 10} балів` : "вимкнено";
      row.classList.toggle("is-off", !weight);
    });
    els.penalties.querySelectorAll(".sc-weight").forEach((row) => {
      const value = draft.penalties[row.dataset.key];
      row.querySelector(".sc-weight__share").textContent = value ? `−${value} балів` : "вимкнено";
      row.classList.toggle("is-off", !value);
    });
    const hot = draft.thresholds.hot;
    const warm = draft.thresholds.warm;
    els.tiersHint.textContent = warm < hot
      ? `Гарячий: ${hot}–100 · теплий: ${warm}–${hot - 1} · холодний: 0–${Math.max(0, warm - 1)}`
      : "Поріг «теплий» має бути меншим за поріг «гарячий».";
    els.tiersHint.classList.toggle("is-error", warm >= hot);
    if (!total) els.tiersHint.textContent = "Хоча б один фактор має мати вагу більше 0.";
  }

  /* ----- niches ----- */
  function nicheRow(category) {
    const current = draft.niche_values[String(category.id)] || "";
    const name = `niche-${category.id}`;
    const group = h("div", { class: "sc-seg", role: "radiogroup", "aria-label": `Цінність: ${category.name}` },
      NICHE.map((option) => {
        const input = h("input", { type: "radio", name, value: option.key, checked: option.key === current });
        input.addEventListener("change", () => {
          if (option.key) draft.niche_values[String(category.id)] = option.key;
          else delete draft.niche_values[String(category.id)];
          markDirty();
          updateNicheCount();
        });
        return h("label", { "data-value": option.key || "NONE" }, input, h("span", {}, option.label));
      }));
    return h("div", { class: `sc-niche__row${category.is_active ? "" : " is-off"}`, role: "listitem" },
      h("div", { class: "sc-niche__name" }, h("strong", {}, category.name),
        h("span", { class: "muted small" }, `${PS.formatNumber(category.leads)} лідів${category.is_active ? "" : " · категорія вимкнена"}`)),
      group);
  }

  function updateNicheCount() {
    const set = Object.values(draft.niche_values).filter(Boolean).length;
    els.nicheCount.textContent = `Задано для ${PS.formatNumber(set)} з ${PS.formatNumber(data.categories.length)} категорій`;
  }

  function renderNiches() {
    const q = els.nicheQ.value.trim().toLocaleLowerCase("uk");
    const onlyLeads = els.nicheLeads.checked;
    const items = data.categories.filter((category) =>
      (!q || category.name.toLocaleLowerCase("uk").includes(q)) && (!onlyLeads || category.leads > 0
        || draft.niche_values[String(category.id)]));
    items.sort((a, b) => b.leads - a.leads || a.name.localeCompare(b.name, "uk"));
    els.niche.replaceChildren(...(items.length ? items.map(nicheRow)
      : [h("p", { class: "muted small" }, data.categories.length ? "Немає категорій за цим пошуком." : "Категорій ще немає.")]));
    updateNicheCount();
  }

  /* ----- form ----- */
  function markDirty() {
    const dirty = keyOf(draft) !== savedKey;
    els.dirty.textContent = dirty ? "Є незбережені зміни" : "";
    els.save.disabled = !dirty;
  }

  function render(response) {
    data = response;
    draft = clone({ weights: data.rules.weights, penalties: data.rules.penalties, thresholds: data.rules.thresholds,
      niche_values: data.rules.niche_values || {} });
    savedKey = keyOf(draft);
    els.factors.replaceChildren(...data.factors.map((info) => weightRow(info, "weights", 100, false)));
    els.penalties.replaceChildren(...data.penalties.map((info) => weightRow(info, "penalties", 100, true)));
    els.hot.value = draft.thresholds.hot;
    els.warm.value = draft.thresholds.warm;
    refreshShares();
    renderNiches();
    renderStatus(data.status);
    markDirty();
    els.root.hidden = false;
  }

  function readThreshold(input, key, min, max) {
    input.addEventListener("input", () => {
      if (input.value === "") return;
      draft.thresholds[key] = clamp(input.value, min, max);
      refreshShares();
      markDirty();
    });
    input.addEventListener("change", () => { input.value = draft.thresholds[key]; });
  }

  async function save(event) {
    event.preventDefault();
    const total = Object.values(draft.weights).reduce((sum, value) => sum + value, 0);
    if (!total) { PS.toast("Хоча б один фактор має мати вагу більше 0", "error"); return; }
    if (draft.thresholds.warm >= draft.thresholds.hot) { PS.toast("Поріг «теплий» має бути меншим за «гарячий»", "error"); return; }
    els.save.disabled = true;
    try {
      render(await PS.api("/api/scoring/rules", { method: "PUT", body: JSON.stringify(draft) }));
      PS.toast("Правила збережено: бали всієї бази оновлюються у фоні", "success");
    } catch (error) {
      PS.toast(error.message, "error");
      markDirty();
    }
  }

  async function reset() {
    if (!(await PS.confirm("Ваги факторів, штрафи й пороги повернуться до типових значень. Цінності ніш збережуться.",
      { title: "Відновити типові ваги?", confirmLabel: "Відновити" }))) return;
    els.reset.disabled = true;
    try {
      render(await PS.api("/api/scoring/rules/reset", { method: "POST" }));
      PS.toast("Типові ваги відновлено", "success");
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.reset.disabled = false;
    }
  }

  async function init() {
    if (document.body.dataset.stage11 === "off") return; // the note is rendered by the server
    try {
      render(await PS.api("/api/scoring/rules"));
      if (window.location.hash === "#niche") $("niche").scrollIntoView({ block: "start" });
    } catch (error) {
      els.upgrade.textContent = error.message;
      els.upgrade.hidden = false;
    }
  }

  readThreshold(els.hot, "hot", 1, 100);
  readThreshold(els.warm, "warm", 0, 99);
  els.form.addEventListener("submit", save);
  els.reset.addEventListener("click", reset);
  els.recalc.addEventListener("click", recalc);
  els.nicheQ.addEventListener("input", PS.debounce(renderNiches, 200));
  els.nicheLeads.addEventListener("change", renderNiches);
  window.addEventListener("beforeunload", (event) => {
    if (draft && keyOf(draft) !== savedKey) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  init();
})();
