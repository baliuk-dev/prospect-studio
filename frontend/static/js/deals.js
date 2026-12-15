/* "Пропозиції → Угоди" (stage 11.5): deals by stage with amounts and the weighted sum, moving a
   deal to another stage (with the stage it started from: 409 when it was moved meanwhile),
   creating and editing a deal. Amounts are integer minor units. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const S = PS.sales;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("dl-root");
  if (!root || !S.meta.ready) return;

  const STAGES = S.meta.stages || [];
  const st = { items: [], stages: [], q: "", closed: true, edit: null, lead: null, requestId: 0, leadRequest: 0 };
  const highlight = Number(new URLSearchParams(window.location.search).get("deal")) || null;
  const dialog = $("dl-dialog");
  const form = $("dl-form");

  const sums = (map) => {
    const entries = Object.entries(map || {}).filter(([, v]) => v);
    return entries.length ? entries.map(([cur, v]) => S.money(v, cur)).join(" + ") : S.money(0, "UAH");
  };

  function renderSummary() {
    const open = { amounts: {}, weighted: {} };
    let openCount = 0;
    let won = {};
    for (const stage of st.stages) {
      const info = STAGES.find((s) => s.key === stage.stage);
      if (info && info.open) {
        openCount += stage.count;
        for (const [cur, v] of Object.entries(stage.amounts)) open.amounts[cur] = (open.amounts[cur] || 0) + v;
        for (const [cur, v] of Object.entries(stage.weighted)) open.weighted[cur] = (open.weighted[cur] || 0) + v;
      }
      if (stage.stage === "WON") won = stage.amounts;
    }
    const tile = (label, value, hint) => h("div", { class: "sl-tile" }, h("span", { class: "sl-tile__label" }, label), h("strong", {}, value), hint ? h("span", { class: "muted small" }, hint) : null);
    PS.fill($("dl-summary"), tile("Відкриті угоди", PS.formatNumber(openCount)), tile("У роботі", sums(open.amounts)),
      tile("Зважений прогноз", sums(open.weighted), "сума × шанс"), tile("Виграно", sums(won)));
  }

  function card(deal) {
    const stageSelect = h("select", { "aria-label": `Етап угоди «${deal.title}»` },
      STAGES.map((s) => h("option", { value: s.key, selected: s.key === deal.stage }, s.label)));
    stageSelect.addEventListener("change", () => move(deal, stageSelect.value, stageSelect));
    return h("li", { class: `dl-card${deal.is_late ? " is-late" : ""}${deal.id === highlight ? " is-highlight" : ""}`, id: `deal-${deal.id}` },
      h("button", { type: "button", class: "dl-card__title", onclick: () => openDialog(deal) }, deal.title),
      h("a", { class: "small", href: `/leads/${deal.business_id}` }, deal.business_name || `#${deal.business_id}`),
      h("div", { class: "dl-card__amount" }, deal.amount_label,
        deal.is_open ? h("span", { class: "muted small" }, ` · ${deal.probability_effective}% → ${S.money(deal.weighted_minor, deal.currency)}`) : null),
      deal.expected_close_on ? h("div", { class: `small ${deal.is_late ? "sl-danger" : "muted"}` }, `${deal.is_late ? "Прострочено: " : "Рішення: "}${S.dateLabel(deal.expected_close_on)}`) : null,
      deal.lost_reason && deal.stage === "LOST" ? h("div", { class: "small muted" }, `Причина: ${deal.lost_reason}`) : null,
      deal.proposals.length ? h("div", { class: "dl-card__props" }, deal.proposals.slice(0, 3).map((p) =>
        h("a", { href: `/proposals/${p.id}`, class: "small" }, `${p.number} · ${p.status_label}`))) : null,
      h("label", { class: "field dl-card__stage" }, h("span", { class: "small muted" }, "Етап"), stageSelect));
  }

  function render() {
    renderSummary();
    const columns = STAGES.filter((s) => st.closed || s.open);
    PS.fill($("dl-board"), columns.map((stage) => {
      const deals = st.items.filter((d) => d.stage === stage.key);
      const info = st.stages.find((s) => s.stage === stage.key) || { count: 0, amounts: {} };
      return h("section", { class: `dl-col dl-col--${stage.key.toLowerCase()}`, "aria-label": stage.label },
        h("header", { class: "dl-col__head" }, S.stageBadge(stage.key, stage.label), h("span", { class: "muted small" }, `${PS.formatNumber(info.count)} · ${sums(info.amounts)}`)),
        h("ul", { class: "dl-col__list" }, deals.length ? deals.map(card) : h("li", { class: "muted small dl-empty" }, "Порожньо")));
    }));
    if (highlight) {
      const el = document.getElementById(`deal-${highlight}`);
      if (el) el.scrollIntoView({ block: "center" });
    }
  }

  async function load() {
    const id = ++st.requestId;
    const query = new URLSearchParams({ limit: "500" });
    if (st.q) query.set("q", st.q);
    if (!st.closed) query.set("stage", "OPEN");
    try {
      const data = await PS.api(`/api/deals?${query}`);
      if (id !== st.requestId) return;
      st.items = data.items;
      st.stages = data.stages;
      render();
    } catch (error) {
      PS.fill($("dl-board"), h("p", { class: "muted small" }, error.message));
    }
  }

  async function move(deal, stage, select) {
    if (stage === "LOST") {
      openDialog(deal, "LOST");
      select.value = deal.stage;
      return;
    }
    await C.busy(select, async () => {
      try {
        await S.api(`/api/deals/${deal.id}`, "PATCH", { stage, expected_stage: deal.stage });
        PS.toast(`«${deal.title}»: ${(S.STAGE[stage] || {}).label || stage}`, "success");
      } catch (error) {
        select.value = deal.stage;
        throw error;
      } finally {
        load();
      }
    });
  }

  /* ---------- dialog ---------- */

  function renderPicked() {
    const picked = $("dl-lead-picked");
    picked.hidden = !st.lead;
    if (st.lead) PS.fill(picked, "Клієнт: ", h("strong", {}, st.lead.name), st.lead.city_name ? ` · ${st.lead.city_name}` : "");
  }

  const searchLeads = PS.debounce(async (q) => {
    const id = ++st.leadRequest;
    if (q.length < 2) { PS.fill($("dl-lead-results")); return; }
    try {
      const data = await PS.api(`/api/crm/leads?${new URLSearchParams({ q, limit: "8", sort: "name", direction: "asc" })}`);
      if (id !== st.leadRequest) return;
      PS.fill($("dl-lead-results"), data.items.filter((l) => l.crm_status !== "DO_NOT_CONTACT").map((lead) => h("li", {},
        h("button", { type: "button", class: "sl-lead-option", role: "option", onclick: () => {
          st.lead = lead; $("dl-lead-q").value = lead.name; PS.fill($("dl-lead-results")); renderPicked();
          if (!form.elements.title.value) form.elements.title.value = `Сайт для «${lead.name}»`;
        } }, h("span", { class: "sl-strong" }, lead.name), h("span", { class: "muted small" }, [lead.city_name, C.statusLabel(lead.crm_status)].filter(Boolean).join(" · "))))));
    } catch (error) {
      PS.fill($("dl-lead-results"), h("li", { class: "muted small" }, error.message));
    }
  }, 250);

  function syncLost() {
    $("dl-lost-wrap").hidden = form.elements.stage.value !== "LOST";
  }

  function openDialog(deal, stage) {
    st.edit = deal || null;
    st.lead = null;
    const f = form.elements;
    $("dl-dialog-title").textContent = deal ? "Угода" : "Нова угода";
    $("dl-lead-wrap").hidden = Boolean(deal);
    $("dl-lead-q").value = "";
    PS.fill($("dl-lead-results"));
    renderPicked();
    f.title.value = deal ? deal.title : "";
    f.stage.value = stage || (deal ? deal.stage : "NEW");
    f.amount.value = deal ? S.moneyInput(deal.amount_minor) : "";
    f.currency.value = deal ? deal.currency : ((S.meta.settings && S.meta.settings.default_currency) || "UAH");
    f.probability.value = deal && deal.probability !== null && deal.probability !== undefined ? deal.probability : "";
    f.expected_close_on.value = deal && deal.expected_close_on ? deal.expected_close_on : "";
    f.note.value = deal && deal.note ? deal.note : "";
    f.lost_reason.value = deal && deal.lost_reason ? deal.lost_reason : "";
    $("dl-delete").hidden = !deal;
    $("dl-error").hidden = true;
    syncLost();
    dialog.showModal();
    (deal ? f.title : $("dl-lead-q")).focus();
  }

  async function submit(event) {
    event.preventDefault();
    const f = form.elements;
    const amount = f.amount.value.trim() === "" ? 0 : S.parseMoney(f.amount.value);
    const error = $("dl-error");
    const fail = (message) => { error.textContent = message; error.hidden = false; };
    if (amount === null) return fail("Сума: число на кшталт 8000 або 8 000,50");
    if (!st.edit && !st.lead) return fail("Обери клієнта");
    const probability = f.probability.value === "" ? null : Number(f.probability.value);
    const body = { title: f.title.value.trim() || null, stage: f.stage.value, amount_minor: amount, currency: f.currency.value,
      probability, expected_close_on: f.expected_close_on.value || null, note: f.note.value.trim() || null };
    await C.busy($("dl-save"), async () => {
      try {
        if (st.edit) {
          await S.api(`/api/deals/${st.edit.id}`, "PATCH", { ...body, title: body.title || st.edit.title, expected_stage: st.edit.stage,
            lost_reason: f.lost_reason.value.trim() || null });
        } else {
          await S.api("/api/deals", "POST", { ...body, business_id: st.lead.id });
        }
        dialog.close();
        PS.toast("Угоду збережено", "success");
        load();
      } catch (err) {
        fail(err.message);
      }
    });
  }

  async function destroy() {
    if (!st.edit) return;
    const ok = await PS.confirm(`Видалити угоду «${st.edit.title}»? Пропозиції залишаться без угоди.`, { title: "Видалити угоду", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await C.busy($("dl-delete"), async () => {
      await S.api(`/api/deals/${st.edit.id}`, "DELETE");
      dialog.close();
      load();
    });
  }

  PS.fill($("dl-stage"), STAGES.map((s) => h("option", { value: s.key }, s.label)));
  PS.fill($("dl-currency"), (S.meta.currencies || []).map((c) => h("option", { value: c.key }, c.label)));
  form.elements.stage.addEventListener("change", syncLost);
  form.addEventListener("submit", submit);
  $("dl-cancel").addEventListener("click", () => dialog.close());
  $("dl-delete").addEventListener("click", destroy);
  $("dl-lead-q").addEventListener("input", (event) => { st.lead = null; renderPicked(); searchLeads(event.target.value.trim()); });
  const add = $("dl-new");
  if (add) add.addEventListener("click", () => openDialog(null));
  $("dl-q").addEventListener("input", PS.debounce((event) => { st.q = event.target.value.trim(); load(); }, 250));
  $("dl-closed").addEventListener("change", (event) => { st.closed = event.target.checked; load(); });
  load();
})();
