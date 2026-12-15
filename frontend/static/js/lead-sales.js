/* Lead card (stage 11.5): deals and commercial proposals of this lead, "New proposal". */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const S = PS.sales;
  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const card = $("sl-card");
  const body = $("sl-card-body");
  if (!root || !card || !body || !S) return;

  const leadId = Number(root.dataset.businessId);
  let requestId = 0;

  function render(data) {
    const parts = [];
    const open = data.deals.filter((d) => d.is_open);
    for (const deal of open.slice(0, 2)) {
      parts.push(h("div", { class: "sl-card__deal" },
        h("div", {}, h("a", { class: "sl-strong", href: `/proposals/deals?deal=${deal.id}` }, deal.title), " ", S.stageBadge(deal.stage, deal.stage_label)),
        h("div", { class: "small" }, deal.amount_label, h("span", { class: "muted" }, ` · шанс ${deal.probability_effective}%`),
          deal.expected_close_on ? h("span", { class: deal.is_late ? "sl-danger" : "muted" }, ` · рішення ${S.dateLabel(deal.expected_close_on)}`) : null)));
    }
    const closed = data.deals.filter((d) => !d.is_open);
    if (closed.length) {
      parts.push(h("p", { class: "muted small" }, closed.slice(0, 3).map((d) => `${d.title}: ${d.stage_label.toLowerCase()} (${d.amount_label})`).join(" · ")));
    }
    if (data.proposals.length) {
      parts.push(h("ul", { class: "sl-card__list" }, data.proposals.slice(0, 6).map((p) => h("li", {},
        h("a", { href: `/proposals/${p.id}` }, p.number), " ", S.statusBadge(p.status, p.status_label),
        h("span", { class: "small" }, ` ${p.total_label}`), p.is_overdue ? h("span", { class: "small sl-danger" }, " · термін минув") : null))));
    } else if (!data.deals.length) {
      parts.push(h("p", { class: "muted small" }, "Ще немає угод і пропозицій."));
    }
    if (data.blocked_reason) {
      parts.push(h("p", { class: "note note--warning" }, data.blocked_reason));
    } else {
      parts.push(h("div", { class: "form__actions" },
        h("a", { class: "btn btn--primary btn--sm btn--text", href: `/proposals?business_id=${leadId}` }, h("span", {}, "Нова пропозиція")),
        h("a", { class: "btn btn--ghost btn--sm btn--text", href: "/proposals/deals" }, h("span", {}, "Угоди"))));
    }
    PS.fill(body, parts);
  }

  async function load() {
    card.hidden = false;
    if (!C.meta.sales) {
      PS.fill(body, h("p", { class: "note note--warning" }, C.meta.sales_hint || "Онови базу даних: alembic upgrade head"));
      return;
    }
    const id = ++requestId;
    try {
      const data = await PS.api(`/api/crm/leads/${leadId}/sales`);
      if (id === requestId) render(data);
    } catch (error) {
      if (id === requestId) PS.fill(body, h("p", { class: "muted small" }, error.message));
    }
  }

  document.addEventListener("ps:lead-loaded", load);
})();
