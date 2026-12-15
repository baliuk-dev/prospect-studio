/* Dashboard: refresh KPI cards and the CRM block from /api/dashboard. Stage 12.2: the system
   status moved to Налаштування (the API still returns it); KPI cards are links. */
(() => {
  "use strict";

  const PS = window.PS;
  const button = document.querySelector("[data-refresh]");
  const updated = document.querySelector("[data-updated]");

  function setUpdated(isoString) {
    if (!updated) return;
    const date = new Date(isoString);
    if (!Number.isNaN(date.getTime())) {
      updated.textContent = date.toLocaleTimeString("uk-UA");
    }
  }

  function renderKpis(kpis) {
    kpis.forEach((kpi) => {
      const card = document.querySelector(`[data-kpi="${kpi.key}"]`);
      if (!card) return;
      const valueEl = card.querySelector("[data-kpi-value]");
      const hintEl = card.querySelector("[data-kpi-hint]");

      card.classList.toggle("is-muted", kpi.value === null);
      if (hintEl) hintEl.textContent = kpi.hint;
      if (!valueEl) return;

      if (kpi.value === null) {
        valueEl.textContent = "—";
      } else {
        PS.countUp(valueEl, kpi.value);
      }
    });
  }

  /* ----- CRM block (absent until migration 0005 is applied) ----- */
  const crmRoot = document.querySelector("[data-crm]");

  function localTime(element) {
    const date = new Date(element.getAttribute("datetime"));
    if (Number.isNaN(date.getTime())) return;
    element.textContent = date.toLocaleString("uk-UA", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    element.title = date.toLocaleString("uk-UA");
  }

  function renderFeed(items) {
    const feed = crmRoot.querySelector("[data-crm-feed]");
    if (!feed || !PS.h) return;
    const h = PS.h;
    if (!items.length) {
      feed.replaceChildren(h("li", { class: "muted" }, "Поки що змін немає: зміни статусів, взаємодії й нагадування з'являться тут."));
      return;
    }
    feed.replaceChildren(...items.map((item) => {
      const time = h("time", { datetime: item.created_at }, "");
      localTime(time);
      return h("li", {},
        h("div", {},
          item.business_id ? h("a", { href: `/leads/${item.business_id}` }, item.business_name || `Лід #${item.business_id}`) : null,
          h("div", { class: "crm-feed__text" }, item.summary)),
        time);
    }));
  }

  function renderCrm(crm) {
    if (!crmRoot || !crm) return;
    crmRoot.querySelectorAll("[data-crm-kpi]").forEach((card) => {
      const value = crm[card.dataset.crmKpi];
      const strong = card.querySelector("strong");
      if (strong && typeof value === "number") strong.textContent = PS.formatNumber(value);
      if (card.dataset.crmKpi === "overdue_reminders") card.classList.toggle("is-alert", value > 0);
    });
    const max = Math.max(0, ...crm.priorities.map((item) => item.count));
    crm.priorities.forEach((item) => {
      const bar = crmRoot.querySelector(`.crm-bar[data-priority="${item.key}"]`);
      if (!bar) return;
      bar.querySelector(".crm-bar__fill").style.width = `${max ? (item.count * 100) / max : 0}%`;
      bar.querySelector(".crm-bar__num").textContent = PS.formatNumber(item.count);
    });
    renderFeed(crm.recent_activity);
  }

  const dashboardUrl = () => `/api/dashboard?tz_offset=${new Date().getTimezoneOffset()}`;

  async function refresh() {
    button.disabled = true;
    button.classList.add("is-loading");
    try {
      const data = await PS.api(dashboardUrl());
      renderKpis(data.kpis);
      renderCrm(data.crm);
      setUpdated(data.generated_at);
      PS.toast("Дані оновлено", "success");
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      button.disabled = false;
      button.classList.remove("is-loading");
    }
  }

  if (updated) setUpdated(updated.getAttribute("datetime"));
  if (crmRoot) {
    crmRoot.querySelectorAll("[data-crm-feed] time").forEach(localTime);
    /* Stage 12.3: the page is counted with the browser's time zone (the ps_tz cookie) and says
       which one; the numbers are loaded again only when this browser's offset differs (the
       first visit without the cookie, a time zone change). */
    if (crmRoot.dataset.tzOffset !== String(new Date().getTimezoneOffset())) {
      PS.api(dashboardUrl()).then((data) => renderCrm(data.crm)).catch(() => { /* the server numbers stay */ });
    }
  }
  if (button) button.addEventListener("click", refresh);
  /* Back / forward from the browser's cache: the page may be old, so refresh it quietly. */
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    PS.api(dashboardUrl()).then((data) => {
      renderKpis(data.kpis);
      renderCrm(data.crm);
      setUpdated(data.generated_at);
    }).catch(() => { /* the shown numbers stay */ });
  });

  /* ----- stage 11.1: leads to contact first (NEW / TO_CONTACT, hot and warm, by score) ----- */
  const topList = document.getElementById("dash-top-leads");
  const TIERS = { HOT: "Гарячий", WARM: "Теплий", COLD: "Холодний", EXCLUDED: "Виключено" };
  const TOP_QUERY = "crm_status=NEW&crm_status=TO_CONTACT&score_tier=HOT&score_tier=WARM&sort=score&direction=desc&limit=8";

  function contactText(contact) {
    if (!contact) return null;
    return contact.value;
  }

  async function loadTopLeads() {
    if (!topList || !PS.h) return;
    const h = PS.h;
    try {
      const page = await PS.api(`/api/crm/leads?${TOP_QUERY}&tz_offset=${new Date().getTimezoneOffset()}`);
      if (!page.items.length) {
        topList.replaceChildren(h("li", { class: "muted small" },
          "Гарячих і теплих лідів серед нових поки немає. Бали з'являються після пошуку в Lead Finder і перевірки сайтів; цінність ніш задається в Налаштування → Оцінка лідів."));
        return;
      }
      topList.replaceChildren(...page.items.map((lead) => h("li", { class: "top-leads__item" },
        h("span", { class: "sc-badge", "data-tier": lead.score_tier, title: `${TIERS[lead.score_tier] || ""} · ${lead.score} зі 100` },
          h("strong", {}, String(lead.score))),
        h("div", { class: "top-leads__main" },
          h("a", { class: "ld-name", href: `/leads/${lead.id}` }, lead.name),
          h("span", { class: "ld-dim" }, [lead.category_name, lead.city_name, contactText(lead.main_contact)].filter(Boolean).join(" · ") || "—")),
        h("div", { class: "top-leads__actions" },
          /* Stage 12.2: straight to the card's «Зв'язатися» block (the card picks the template). */
          h("a", { class: "btn btn--primary btn--sm btn--text", href: `/leads/${lead.id}#cm-connect`, title: "Відкрити картку з блоком «Зв'язатися»" }, h("span", {}, "Зв'язатися")),
          h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/leads/${lead.id}#lc-score`, title: "Чому такий бал" }, h("span", {}, "Чому"))))));
    } catch (error) {
      topList.replaceChildren(h("li", { class: "muted small" }, error.message));
    }
  }

  loadTopLeads();
  if (button) button.addEventListener("click", loadTopLeads);
})();

