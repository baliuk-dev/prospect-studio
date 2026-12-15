/* "Пропозиції" (stage 11.5): the list of commercial proposals with status filters and search,
   and the "New proposal" dialog (a lead + services from the catalog -> a draft in the editor). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const S = PS.sales;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const PAGE = 50;
  const FILTERS = [["", "Усі"], ["OPEN", "Відкриті"], ["DRAFT", "Чернетки"], ["SENT", "Надіслані"], ["ACCEPTED", "Прийняті"],
    ["REJECTED", "Відхилені"], ["EXPIRED", "Прострочені"], ["CANCELLED", "Скасовані"]];

  const root = $("pr-root");
  const state = { filter: "", q: "", offset: 0, items: [], counts: {}, requestId: 0 };
  const params = new URLSearchParams(window.location.search);

  /* ---------- list ---------- */

  function count(key) {
    const counts = state.counts || {};
    if (!key) return Object.values(counts).reduce((a, b) => a + b, 0);
    if (key === "OPEN") return (counts.DRAFT || 0) + (counts.SENT || 0);
    return counts[key] || 0;
  }

  function renderFilter() {
    PS.fill($("pr-filter"), FILTERS.map(([key, label]) => h("button", {
      type: "button", class: "sl-chip", "aria-pressed": String(state.filter === key),
      onclick: () => { state.filter = key; load(true); },
    }, label, h("span", { class: "sl-chip__count" }, PS.formatNumber(count(key))))));
  }

  function row(item) {
    const link = `/proposals/${item.id}`;
    return h("tr", { class: item.is_overdue ? "is-overdue" : null },
      h("td", { class: "sl-nowrap" }, h("a", { href: link }, item.number)),
      h("td", {}, h("div", { class: "sl-strong" }, item.business_name || `#${item.business_id}`),
        h("div", { class: "muted small" }, item.title)),
      h("td", { class: "sl-num" }, item.total_label, item.monthly_label ? h("div", { class: "muted small" }, `+ ${item.monthly_label}`) : null),
      h("td", {}, S.statusBadge(item.status, item.status_label)),
      h("td", { class: "sl-nowrap" }, S.dateLabel(item.valid_until), item.is_overdue ? h("div", { class: "small sl-danger" }, "термін минув") : null),
      h("td", { class: "sl-nowrap muted small" }, C.whenLabel(item.updated_at)));
  }

  function render() {
    renderFilter();
    const body = $("pr-rows");
    if (!state.items.length) {
      const empty = state.q || state.filter ? "Нічого не знайдено." : "Ще немає пропозицій. Натисни «Нова пропозиція» або відкрий картку ліда.";
      PS.fill(body, h("tr", {}, h("td", { colspan: "6", class: "muted small" }, empty)));
    } else {
      PS.fill(body, state.items.map(row));
    }
    $("pr-more").hidden = state.items.length >= state.total;
    $("pr-total").textContent = state.total ? `Показано ${PS.formatNumber(state.items.length)} з ${PS.formatNumber(state.total)}` : "";
  }

  async function load(reset) {
    if (!root) return;
    if (reset) { state.offset = 0; state.items = []; }
    const id = ++state.requestId;
    const query = new URLSearchParams({ limit: String(PAGE), offset: String(state.offset) });
    if (state.filter) query.set("status", state.filter);
    if (state.q) query.set("q", state.q);
    try {
      const data = await PS.api(`/api/proposals?${query}`);
      if (id !== state.requestId) return;
      state.items = reset ? data.items : state.items.concat(data.items);
      state.total = data.total;
      state.counts = data.counts;
      render();
    } catch (error) {
      if (id === state.requestId) PS.fill($("pr-rows"), h("tr", {}, h("td", { colspan: "6", class: "muted small" }, error.message)));
    }
  }

  if (root) {
    $("pr-q").addEventListener("input", PS.debounce((event) => { state.q = event.target.value.trim(); load(true); }, 250));
    $("pr-more").addEventListener("click", () => { state.offset = state.items.length; load(false); });
    load(true);
  }

  /* ---------- "New proposal" dialog ---------- */

  const dialog = $("pr-dialog");
  const pick = { lead: null, services: [], requestId: 0 };

  function renderPicked() {
    const picked = $("pr-lead-picked");
    if (!pick.lead) { picked.hidden = true; $("pr-create").disabled = true; return; }
    const dnc = pick.lead.crm_status === "DO_NOT_CONTACT";
    PS.fill(picked, "Клієнт: ", h("strong", {}, pick.lead.name), pick.lead.city_name ? ` · ${pick.lead.city_name}` : "",
      dnc ? h("span", { class: "sl-danger" }, " · просив не контактувати") : null);
    picked.hidden = false;
    $("pr-create").disabled = dnc;
  }

  function choose(lead) {
    pick.lead = lead;
    $("pr-lead-q").value = lead.name;
    PS.fill($("pr-lead-results"));
    renderPicked();
  }

  const searchLeads = PS.debounce(async (q) => {
    const id = ++pick.requestId;
    if (q.length < 2) { PS.fill($("pr-lead-results")); return; }
    try {
      const data = await PS.api(`/api/crm/leads?${new URLSearchParams({ q, limit: "8", sort: "name", direction: "asc" })}`);
      if (id !== pick.requestId) return;
      PS.fill($("pr-lead-results"), data.items.length ? data.items.map((lead) => h("li", {},
        h("button", { type: "button", class: "sl-lead-option", role: "option", onclick: () => choose(lead) },
          h("span", { class: "sl-strong" }, lead.name),
          h("span", { class: "muted small" }, [lead.category_name, lead.city_name, C.statusLabel(lead.crm_status)].filter(Boolean).join(" · ")))))
        : h("li", { class: "muted small" }, "Нічого не знайдено"));
    } catch (error) {
      PS.fill($("pr-lead-results"), h("li", { class: "muted small" }, error.message));
    }
  }, 250);

  function renderServices() {
    const box = $("pr-services");
    if (!pick.services.length) {
      PS.fill(box, h("p", { class: "muted small" }, "Каталог порожній. ", h("a", { href: "/proposals/services" }, "Додати послуги")));
      return;
    }
    PS.fill(box, pick.services.map((service) => h("label", { class: "check small sl-pick" },
      h("input", { type: "checkbox", value: service.id }),
      h("span", {}, h("span", { class: "sl-strong" }, service.name), ` · ${service.price_label}`,
        service.kind !== "SERVICE" ? h("span", { class: "muted" }, ` · ${service.kind_label.toLowerCase()}`) : null))));
  }

  async function openDialog(leadId) {
    if (!dialog) return;
    $("pr-dialog-error").hidden = true;
    PS.fill($("pr-currency"), (S.meta.currencies || []).map((c) => h("option", { value: c.key }, c.label)));
    $("pr-currency").value = (S.meta.settings && S.meta.settings.default_currency) || "UAH";
    if (!dialog.open) dialog.showModal();
    try {
      pick.services = await PS.api("/api/services?active=true");
    } catch (error) {
      pick.services = [];
    }
    renderServices();
    if (leadId) {
      try { choose(await PS.api(`/api/crm/leads/${leadId}`)); } catch (error) { PS.toast(error.message, "error"); }
    } else {
      $("pr-lead-q").focus();
    }
  }

  async function create(event) {
    event.preventDefault();
    if (!pick.lead) return;
    const ids = [...$("pr-services").querySelectorAll("input:checked")].map((el) => Number(el.value));
    await C.busy($("pr-create"), async () => {
      try {
        const created = await PS.api("/api/proposals", { method: "POST", body: JSON.stringify({
          business_id: pick.lead.id, service_ids: ids, currency: $("pr-currency").value }) });
        window.location.assign(`/proposals/${created.id}`);
      } catch (error) {
        const note = $("pr-dialog-error");
        note.textContent = error.message;
        note.hidden = false;
      }
    });
  }

  if (dialog && S.meta.ready) {
    $("pr-lead-q").addEventListener("input", (event) => { pick.lead = null; renderPicked(); searchLeads(event.target.value.trim()); });
    $("pr-form").addEventListener("submit", create);
    $("pr-cancel").addEventListener("click", () => dialog.close());
    const button = $("pr-new");
    if (button) button.addEventListener("click", () => openDialog(null));
    const leadId = Number(params.get("business_id"));
    if (leadId) openDialog(leadId);
    else if (window.location.hash === "#new") openDialog(null);
    window.addEventListener("hashchange", () => { if (window.location.hash === "#new") openDialog(null); });
  }
})();
