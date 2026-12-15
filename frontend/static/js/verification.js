/* Website Verification: choose businesses, run checks, review evidence, manual decisions, contacts.
   Stage 12.4: city / category filters, «Без рішення» (not checked or uncertain) and the Quick
   Review mode — the list and the business side by side, «1» no own site, «2» has a site (the
   URL field gets the focus), «→» the next undetermined business. Decisions are saved only on
   an explicit button / key press; a decision made by a person is never replaced silently. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const WEBSITE = {
    WEBSITE_FOUND: ["Сайт знайдено", "success"],
    WEBSITE_NOT_FOUND: ["Сайт не знайдено", "muted"],
    MANUAL_CONFIRMED_NO_WEBSITE: ["Без сайту (вручну)", "muted"],
    UNCERTAIN: ["Невизначено", "warning"],
    WEBSITE_BROKEN: ["Сайт не працює", "danger"],
  };
  const JOB = {
    QUEUED: ["У черзі", "muted"],
    RUNNING: ["Виконується", "success"],
    PAUSED: ["Призупинено", "warning"],
    CANCELLING: ["Скасовується", "warning"],
    COMPLETED: ["Завершено", "success"],
    FAILED: ["Помилка", "danger"],
    CANCELLED: ["Скасовано", "muted"],
  };
  const ACTIVE = new Set(["QUEUED", "RUNNING", "CANCELLING"]);
  const TRIGGER = { AUTO: "Автоматично", RECHECK: "Повторно", MANUAL: "Вручну" };
  const STEP = {
    SOURCE_FIELDS: "Поле джерела", SEARCH_NAME: "Пошук за назвою", SEARCH_NAME_CITY: "Пошук за назвою й містом",
    SEARCH_PHONE: "Пошук за телефоном", SEARCH_NAME_VARIANTS: "Варіанти назви", DOMAIN_PROBE: "Перевірка домену",
    CLASSIFY: "Класифікація", AGGREGATE: "Підсумок", MANUAL: "Ручне рішення",
  };
  const KIND = { OWN_SITE: "власний сайт", SOCIAL: "соцмережа", DIRECTORY: "каталог", MAP: "карта", OTHER: "інше" };
  const MATCH = { name: "назва", phone: "телефон", address: "адреса", city: "місто" };
  const CONTACT = {
    PHONE: "Телефон", EMAIL: "Email", INSTAGRAM: "Instagram", FACEBOOK: "Facebook",
    TELEGRAM: "Telegram", TIKTOK: "TikTok", OTHER: "Інше",
  };
  const SOURCE = { osm: "OpenStreetMap", website: "сайт", manual: "вручну" };
  const PAGE = 50;

  const $ = (id) => document.getElementById(id);
  const els = {
    status: $("vf-status"), q: $("vf-q"), jobFilter: $("vf-job-filter"), count: $("vf-count"),
    selected: $("vf-selected"), selectAll: $("vf-select-all"), clear: $("vf-clear"),
    recheck: $("vf-recheck"), contacts: $("vf-contacts"), start: $("vf-start"),
    pageAll: $("vf-page-all"), rows: $("vf-rows"), prev: $("vf-prev"), next: $("vf-next"),
    detail: $("vf-detail"), dTitle: $("vf-d-title"), dMeta: $("vf-d-meta"), dClose: $("vf-d-close"),
    dCheck: $("vf-d-check"), dCollect: $("vf-d-collect"), dHint: $("vf-d-hint"), dResult: $("vf-d-result"),
    dContacts: $("vf-d-contacts"), dManual: $("vf-d-manual"), dUrlField: $("vf-d-url-field"),
    dChecks: $("vf-d-checks"), dDataBody: $("vf-d-data-body"), dManualState: $("vf-d-manual-state"), jobs: $("vf-jobs"), refresh: $("vf-refresh"),
    logWrap: $("vf-log-wrap"), logTitle: $("vf-log-title"), log: $("vf-log"),
    city: $("vf-city"), category: $("vf-category"), review: $("vf-review"), work: $("vf-work"),
    tableWrap: $("vf-table-wrap"), quick: $("vf-quick"), qGoogle: $("vf-q-google"), qMaps: $("vf-q-maps"),
    qNo: $("vf-q-no"), qYes: $("vf-q-yes"), qNext: $("vf-q-next"), qUrlForm: $("vf-q-url-form"),
    qUrl: $("vf-q-url"), qUrlCancel: $("vf-q-url-cancel"), qAuto: $("vf-q-auto"), qLeft: $("vf-q-left"),
  };
  const REVIEW_KEY = "ps.verification.review";
  const AUTO_KEY = "ps.verification.autoNext";

  const params = new URLSearchParams(window.location.search);
  const parsedJob = Number(params.get("job"));
  const state = {
    status: "", q: "", jobId: Number.isInteger(parsedJob) && parsedJob > 0 ? parsedJob : null,
    offset: 0, total: 0, items: [], selected: new Set(), openId: null,
    logJobId: null, lastEventId: 0, jobs: [], pollTimer: null, progress: "",
    city: "", categoryId: "", review: false, detail: null, saving: false, remaining: null, urlFor: null,
  };
  const stored = (key) => { try { return localStorage.getItem(key); } catch (_) { return null; } };
  const store = (key, value) => { try { localStorage.setItem(key, value); } catch (_) { /* unavailable */ } };

  const fmtTime = (iso) =>
    iso ? new Date(iso).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" }) : "—";
  const pct = (value) => (value === null || value === undefined ? "" : `${Math.round(value * 100)}%`);
  const isHttp = (url) => typeof url === "string" && /^https?:\/\//i.test(url);

  function badge(map, status, fallback) {
    const [label, tone] = map[status] || [fallback || status || "—", "muted"];
    return h("span", { class: `badge badge--${tone}` }, label);
  }

  /* Current status vs latest check: the business's website_status is the only "status".
     The latest check (last_check_*) is history: after a manual decision a re-check may
     end with UNCERTAIN, but the current status stays manual. Never mix the two. */
  function lastCheckNote(b) {
    if (!b.last_check_id || b.last_triggered_by === "MANUAL") return null;
    if (b.last_check_error) return h("span", { class: "vf-conf vf-last is-error" }, "остання перевірка не вдалася");
    if (!b.last_check_status || b.last_check_status === b.website_status) return null;
    const [label] = WEBSITE[b.last_check_status] || [b.last_check_status];
    return h("span", { class: "vf-conf vf-last", title: "Результат останньої перевірки, не чинний статус" },
      `остання перевірка: ${label.toLowerCase()} ${pct(b.last_check_confidence)}`.trim());
  }

  function link(url, text) {
    if (!isHttp(url)) return h("span", {}, text || url || "—");
    return h("a", { href: url, target: "_blank", rel: "noopener noreferrer nofollow" }, text || url);
  }

  function contactValue(c) {
    if (c.type === "PHONE") return h("a", { href: `tel:${c.value}` }, c.value);
    if (c.type === "EMAIL") return h("a", { href: `mailto:${c.value}` }, c.value);
    return link(c.value, c.value.replace(/^https:\/\//, ""));
  }

  /* ----- Business list ----- */
  function query(extra = {}) {
    const search = new URLSearchParams();
    if (state.status) search.set("status", state.status);
    if (state.q) search.set("q", state.q);
    if (state.jobId) search.set("job_id", state.jobId);
    if (state.city) search.set("city", state.city);
    if (state.categoryId) search.set("category_id", state.categoryId);
    Object.entries(extra).forEach(([key, value]) => search.set(key, value));
    return search.toString();
  }

  function updateSelection() {
    const count = state.selected.size;
    els.selected.textContent = `Вибрано: ${PS.formatNumber(count)}`;
    els.start.disabled = count === 0;
    els.clear.disabled = count === 0;
    const onPage = state.items.map((b) => b.id);
    els.pageAll.checked = onPage.length > 0 && onPage.every((id) => state.selected.has(id));
  }

  /* A compact card of the list (UX sandbox): name, place, current status, site, main contact.
     The status badge is the business's current status only; the latest check stays a
     separate history note (lastCheckNote), a person's decision is marked on its own. */
  function card(b) {
    const open = b.id === state.openId && !els.detail.hidden;
    const box = h("input", {
      type: "checkbox", "aria-label": `Вибрати ${b.name}`, checked: state.selected.has(b.id),
      onchange: (event) => {
        if (event.target.checked) state.selected.add(b.id);
        else state.selected.delete(b.id);
        event.target.closest(".vf-card").classList.toggle("is-selected", event.target.checked);
        updateSelection();
      },
    });
    const site = b.selected_url || b.website_url;
    const place = [b.city_name, b.category_name].filter(Boolean).join(" · ");
    const status = badge(WEBSITE, b.website_status, "Не перевірено");
    return h("article", {
      class: `vf-card${open ? " is-open" : ""}${state.selected.has(b.id) ? " is-selected" : ""}`,
      role: "listitem", "data-id": String(b.id), "data-status": b.website_status || "UNCHECKED",
      onclick: (event) => {
        if (event.target.closest("a, input, label")) return;  // links and the checkbox keep their own action
        toggleBusiness(b.id);
      },
    },
    h("div", { class: "vf-card__top" },
      h("label", { class: "vf-card__pick", title: "Вибрати для групових дій" }, box),
      h("div", { class: "vf-card__status" }, status,
        b.status_is_manual ? h("span", { class: "vf-card__manual", title: "Рішення людини: автоматичні перевірки його не змінюють" }, "рішення людини") : null)),
    h("button", { type: "button", class: "vf-card__main", "aria-expanded": open ? "true" : "false", "aria-controls": "vf-detail" },
      h("strong", { class: "vf-card__name" }, b.name),
      h("span", { class: "vf-card__place" }, place || "—"),
      b.website_confidence !== null && b.website_confidence !== undefined
        ? h("span", { class: "vf-conf" }, `впевненість ${pct(b.website_confidence)}`) : null,
      lastCheckNote(b)),
    h("dl", { class: "vf-card__facts" },
      h("div", {}, h("dt", {}, "Сайт"),
        h("dd", {}, site ? link(site, site.replace(/^https?:\/\//, "")) : h("span", { class: "muted" }, "—"),
          b.selected_url ? null : (b.website_url ? h("span", { class: "vf-conf" }, "з джерела") : null))),
      h("div", {}, h("dt", {}, "Контакт"),
        h("dd", {}, b.main_contact ? contactValue(b.main_contact) : h("span", { class: "muted" }, "—"),
          b.contacts_count > 1 ? h("span", { class: "vf-conf" }, `усього ${b.contacts_count}`) : null))),
    h("p", { class: "vf-card__foot" }, `Перевірено: ${fmtTime(b.website_checked_at)}`));
  }

  const cardOf = (id) => els.rows.querySelector(`.vf-card[data-id="${Number(id)}"]`);

  /* The detail panel lives in one of two places: in the grid right below the row of the open
     card (normal mode: the card «expands» on the page), or in its home next to the list
     (Quick Review: the sticky side panel; also when the business is not on this page). */
  function parkDetail() {
    if (els.detail.parentElement !== els.work) els.work.append(els.detail);
    els.detail.classList.remove("vf-detail--inline");
  }

  /* Moving the panel in the DOM drops the focus: keep the field (and the caret) the person
     was typing in, e.g. when a job poll re-renders the list. */
  function holdFocus() {
    const focused = els.detail.contains(document.activeElement) ? document.activeElement : null;
    if (!focused) return () => {};
    let caret = null;
    try { if (typeof focused.selectionStart === "number") caret = [focused.selectionStart, focused.selectionEnd]; } catch (_) { /* no caret */ }
    return () => {
      if (document.activeElement === focused || !document.body.contains(focused)) return;
      focused.focus({ preventScroll: true });
      if (caret) { try { focused.setSelectionRange(caret[0], caret[1]); } catch (_) { /* not a text field */ } }
    };
  }

  function placeDetail() {
    const restore = holdFocus();
    const cardEl = state.openId && !els.detail.hidden && !state.review ? cardOf(state.openId) : null;
    if (!cardEl) {
      parkDetail();
    } else {
      const cards = [...els.rows.querySelectorAll(".vf-card")];
      const columns = Math.max(1, getComputedStyle(els.rows).gridTemplateColumns.split(" ").filter(Boolean).length);
      const index = cards.indexOf(cardEl);
      const rowEnd = cards[Math.min(cards.length - 1, Math.floor(index / columns) * columns + columns - 1)];
      if (rowEnd.nextElementSibling !== els.detail) rowEnd.after(els.detail);
      els.detail.classList.add("vf-detail--inline");
      const gridLeft = els.rows.getBoundingClientRect().left;
      const box = cardEl.getBoundingClientRect();
      els.detail.style.setProperty("--vf-notch", `${Math.round(box.left - gridLeft + box.width / 2)}px`);
    }
    restore();
  }

  /* A click on the open card folds it (normal mode); otherwise the card opens. */
  function toggleBusiness(id) {
    if (!state.review && state.openId === id && !els.detail.hidden) closeDetail({ focusCard: true });
    else openBusiness(id);
  }

  function renderJobFilter() {
    if (!state.jobId) {
      els.jobFilter.replaceChildren();
      return;
    }
    els.jobFilter.replaceChildren(
      h("span", { class: "chip" }, `Знайдені пошуком #${state.jobId}`,
        h("button", {
          type: "button", class: "chip__x", "aria-label": "Прибрати фільтр пошуку",
          onclick: () => {
            state.jobId = null;
            window.history.replaceState(null, "", window.location.pathname);
            renderJobFilter();
            reload();
          },
        }, "×"))
    );
  }

  async function loadBusinesses() {
    try {
      const data = await PS.api(`/api/verification/businesses?${query({ limit: PAGE, offset: state.offset })}`);
      state.items = data.items;
      state.total = data.total;
      els.count.textContent = `Знайдено: ${PS.formatNumber(data.total)}`;
      const restore = holdFocus();
      parkDetail();
      els.rows.replaceChildren(
        ...(data.items.length
          ? data.items.map(card)
          : [h("p", { class: "vf-empty muted" },
              "Немає бізнесів за цим фільтром. Бізнеси з'являються після пошуку в Lead Finder.")])
      );
      els.prev.disabled = state.offset === 0;
      els.next.disabled = state.offset + PAGE >= data.total;
      updateSelection();
      fitList();
      placeDetail();
      restore();
    } catch (error) {
      parkDetail();
      els.rows.replaceChildren(h("p", { class: "vf-empty muted" }, error.message));
    }
  }

  function reload() {
    state.offset = 0;
    loadBusinesses();
  }

  async function selectAllMatching() {
    try {
      const data = await PS.api(`/api/verification/businesses/ids?${query()}`);
      data.ids.forEach((id) => state.selected.add(id));
      updateSelection();
      loadBusinesses();
      if (data.truncated) {
        PS.toast(`Вибрано перші ${PS.formatNumber(data.ids.length)} із ${PS.formatNumber(data.total)}: це максимум для одного завдання`, "info");
      }
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  async function startJob(ids, recheck, collect) {
    const job = await PS.api("/api/verification/jobs", {
      method: "POST",
      body: JSON.stringify({ business_ids: ids, recheck, collect_contacts: collect }),
    });
    PS.toast("Перевірку додано в чергу", "success");
    showLog(job.id);
    await loadJobs();
    return job;
  }

  async function startSelected() {
    els.start.disabled = true;
    els.start.classList.add("is-loading");
    try {
      await startJob([...state.selected], els.recheck.checked, els.contacts.checked);
      state.selected.clear();
      loadBusinesses();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.start.classList.remove("is-loading");
      updateSelection();
    }
  }

  /* ----- Business detail ----- */
  function contactsTable(contacts) {
    if (!contacts.length) return h("p", { class: "muted small" }, "Контактів ще немає. Збір нічого не вигадує: зберігаються лише опубліковані значення.");
    return h("div", { class: "lf-table-wrap" },
      h("table", { class: "lf-table" },
        h("thead", {}, h("tr", {}, h("th", {}, "Тип"), h("th", {}, "Значення"), h("th", {}, "Джерело"))),
        h("tbody", {}, contacts.map((c) =>
          h("tr", {},
            h("td", {}, CONTACT[c.type] || c.type, c.is_primary ? h("span", { class: "vf-conf" }, "основний") : null),
            h("td", {}, contactValue(c)),
            h("td", {}, c.source_url ? link(c.source_url, SOURCE[c.source] || c.source) : (SOURCE[c.source] || c.source),
              h("span", { class: "vf-conf" }, fmtTime(c.obtained_at)))
          )))
      ));
  }

  function evidenceItem(e) {
    const matches = Object.entries(e.matches || {})
      .filter(([key, value]) => MATCH[key] && typeof value === "boolean")
      .map(([key, value]) => `${MATCH[key]} ${value ? "✓" : "✗"}`).join(", ");
    const tone = e.error ? "is-error" : e.classification === "OWN_SITE" ? "is-own" : "";
    return h("li", { class: tone },
      h("strong", {}, STEP[e.step] || e.step,
        e.classification ? ` · ${KIND[e.classification] || e.classification}` : "",
        e.http_status ? ` · HTTP ${e.http_status}` : ""),
      e.url ? link(e.final_url || e.url) : null,
      e.query ? h("span", { class: "muted small" }, `Запит: ${e.query}`) : null,
      matches ? h("span", { class: "small" }, `Збіги: ${matches}`) : null,
      e.snippet ? h("span", { class: "muted small" }, e.snippet) : null,
      e.error ? h("span", { class: "vf-check__error small" }, e.error) : null
    );
  }

  /* One check of the history as a card of the vertical timeline (UX sandbox). The card shows
     the check's own result; the business's current status is shown elsewhere and never here. */
  const dateOf = (iso) => (iso ? new Date(iso).toLocaleDateString("uk-UA", { day: "numeric", month: "short", year: "numeric" }) : "—");
  const timeOf = (iso) => (iso ? new Date(iso).toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" }) : "");

  function checkCard(c, index) {
    const holder = h("div", { class: "vf-check__evidence" });
    const toggle = h("button", {
      type: "button", class: "btn btn--ghost btn--sm btn--text vf-check__toggle", "aria-expanded": "false",
      onclick: async () => {
        if (holder.childElementCount) {
          holder.replaceChildren();
          toggle.setAttribute("aria-expanded", "false");
          return;
        }
        try {
          const detail = await PS.api(`/api/verification/checks/${c.id}`);
          holder.replaceChildren(detail.evidence.length
            ? h("ol", { class: "vf-evidence" }, detail.evidence.map(evidenceItem))
            : h("p", { class: "muted small" }, "Доказів немає"));
          toggle.setAttribute("aria-expanded", "true");
        } catch (error) {
          PS.toast(error.message, "error");
        }
      },
    }, h("span", {}, "Докази"));
    const when = c.finished_at || c.started_at;
    const tone = !c.finished_at ? "muted" : c.error_message ? "danger" : (WEBSITE[c.status] || [null, "muted"])[1];
    const hasConfidence = c.confidence !== null && c.confidence !== undefined;
    const meter = hasConfidence
      ? h("span", { class: "vf-check__conf", title: `Впевненість ${pct(c.confidence)}` },
        h("span", { class: "vf-meter", "aria-hidden": "true" }, h("span", { style: `width:${Math.round(c.confidence * 100)}%` })),
        h("span", {}, "впевненість ", h("strong", {}, pct(c.confidence))))
      : null;
    return h("li", { class: `vf-tl__item is-${tone}${index === 0 ? " is-latest" : ""}`, "data-check": String(c.id) },
      h("span", { class: "vf-tl__dot", "aria-hidden": "true" }),
      h("div", { class: "vf-check" },
        h("div", { class: "vf-check__head" },
          c.finished_at ? badge(WEBSITE, c.status, "Без статусу") : h("span", { class: "badge" }, "Не завершено"),
          h("span", { class: `vf-check__kind is-${String(c.triggered_by || "").toLowerCase()}` }, TRIGGER[c.triggered_by] || c.triggered_by || "—"),
          index === 0 ? h("span", { class: "vf-check__latest" }, "остання") : null,
          h("span", { class: "vf-check__when" }, h("strong", {}, dateOf(when)), h("span", {}, timeOf(when)))),
        h("div", { class: "vf-check__meta" },
          meter,
          h("span", { class: "vf-check__id" }, `#${c.id}`),
          c.job_id ? h("span", { class: "vf-check__id" }, `завдання #${c.job_id}`) : null),
        c.reason ? h("p", { class: "vf-check__reason" }, c.reason) : null,
        c.selected_url ? h("p", { class: "vf-check__site" }, "Сайт: ", link(c.selected_url)) : null,
        c.error_message ? h("p", { class: "vf-check__error" }, c.error_message) : null,
        h("div", { class: "vf-check__foot" }, toggle),
        holder));
  }

  function currentStatusLine(d) {
    const extra = [];
    if (d.website_confidence !== null && d.website_confidence !== undefined) extra.push(`впевненість ${pct(d.website_confidence)}`);
    if (d.website_status) {
      extra.push(d.status_is_manual
        ? `встановлено вручну ${fmtTime(d.website_checked_at)}, автоматичні перевірки його не змінюють`
        : `від ${fmtTime(d.website_checked_at)}`);
    }
    return h("span", { class: "vf-d-line", "data-role": "current-status" }, "Чинний статус: ",
      badge(WEBSITE, d.website_status, "Не перевірено"), extra.length ? ` ${extra.join(" · ")}` : "");
  }

  function lastCheckLines(d) {
    if (!d.last_check_id) return [h("span", { class: "vf-d-line" }, "Остання перевірка: ще не було")];
    const extra = [];
    if (d.last_check_confidence !== null && d.last_check_confidence !== undefined) extra.push(`впевненість ${pct(d.last_check_confidence)}`);
    extra.push(TRIGGER[d.last_triggered_by] || d.last_triggered_by || "");
    extra.push(fmtTime(d.last_check_at));
    if (d.last_check_kept_manual) extra.push("чинний статус не змінено");
    const result = d.last_check_error
      ? h("span", { class: "badge badge--danger" }, "Не вдалася")
      : badge(WEBSITE, d.last_check_status, "Без статусу");
    return [
      h("span", { class: "vf-d-line", "data-role": "last-check" }, "Остання перевірка: ", result,
        ` ${extra.filter(Boolean).join(" · ")}`),
      d.last_check_error ? h("span", { class: "vf-check__error" }, d.last_check_error) : null,
      d.last_reason ? h("span", {}, `Причина: ${d.last_reason}`) : null,
    ];
  }

  function renderDetail(d) {
    state.detail = d;
    els.detail.hidden = false;
    renderQuick(d);
    // The title shows the current status of the business, never the latest check.
    els.dTitle.replaceChildren(`${d.name} `, badge(WEBSITE, d.website_status, "Не перевірено"));
    const place = [d.category_name, d.city_name, d.address].filter(Boolean).join(" · ");
    els.dMeta.replaceChildren(...[
      h("span", {}, place || "—"),
      currentStatusLine(d),
      ...lastCheckLines(d),
      d.website_url ? h("span", {}, "Сайт у джерелі: ", link(d.website_url)) : null,
      d.selected_url ? h("span", {}, "Підтверджений сайт: ", link(d.selected_url)) : null,
      ...d.source_urls.map((url) => h("span", {}, "Джерело: ", link(url))),
    ].filter(Boolean));
    els.dHint.textContent = d.website_status === "WEBSITE_FOUND"
      ? "Контакти: дані джерела й підтверджений сайт"
      : "Контакти: лише дані джерела (сайт не підтверджено)";
    els.dContacts.replaceChildren(contactsTable(d.contacts));
    renderManualState(d);
  }

  /* Above the manual form: whether a person's decision is already in force. The form itself and
     the way it is saved are unchanged. */
  function renderManualState(d) {
    const box = els.dManualState;
    if (!d.status_is_manual) { box.hidden = true; box.replaceChildren(); return; }
    const [label] = WEBSITE[d.website_status] || [d.website_status];
    box.replaceChildren("Чинне рішення людини: ", h("strong", {}, label), ` · ${fmtTime(d.website_checked_at)}. Нове рішення замінить його.`);
    box.hidden = false;
  }

  /* ----- «Дані бізнесу»: everything stored about the business (UX sandbox) -----
     Read-only view of /api/crm/leads/{id}: nothing is guessed or generated, an empty field is
     «Не вказано». The current status and the checks are NOT part of this block. */
  const EMPTY = "Не вказано";
  const empty = () => h("span", { class: "vf-data__empty" }, EMPTY);
  const textOr = (value) => (value === null || value === undefined || String(value).trim() === "" ? empty() : h("span", {}, String(value)));

  function dataField(label, content, wide = false) {
    return h("div", { class: `vf-data__field${wide ? " is-wide" : ""}` }, h("dt", {}, label), h("dd", {}, content));
  }

  function dataGroup(title, ...fields) {
    return h("section", { class: "vf-data__group" }, h("h4", {}, title), h("dl", {}, fields.flat().filter(Boolean)));
  }

  function contactLine(c) {
    const marks = [];
    if (c.is_primary) marks.push(h("span", { class: "vf-tag" }, "основний"));
    if (c.verified) marks.push(h("span", { class: "vf-tag vf-tag--ok", title: "Людина підтвердила, що контакт робочий" }, "перевірений"));
    let value;
    if (c.type === "PHONE") value = h("a", { href: `tel:${c.value}` }, c.value_raw || c.value);
    else if (c.type === "EMAIL") value = h("a", { href: `mailto:${c.value}` }, c.value);
    else if (isHttp(c.value)) value = link(c.value, c.value.replace(/^https?:\/\/(www\.)?/, ""));
    else if (isHttp(`https://${c.value}`) && /\.[a-z]{2,}\//i.test(c.value)) value = link(`https://${c.value}`, c.value.replace(/^www\./, ""));
    else value = h("span", {}, c.value);
    const source = c.source_url ? link(c.source_url, SOURCE[c.source] || c.source) : (SOURCE[c.source] || c.source || "");
    return h("li", {}, value, ...marks, source ? h("span", { class: "vf-data__src" }, source) : null);
  }

  function contactList(items) {
    return items.length ? h("ul", { class: "vf-data__list" }, items.map(contactLine)) : empty();
  }

  function renderData(lead) {
    const contacts = lead.contacts || [];
    const of = (...types) => contacts.filter((c) => types.includes(c.type));
    const social = of("INSTAGRAM", "FACEBOOK", "TELEGRAM", "TIKTOK");
    const other = of("OTHER");
    const hasCoords = typeof lead.lat === "number" && typeof lead.lon === "number";
    const osm = hasCoords
      ? `https://www.openstreetmap.org/?mlat=${lead.lat}&mlon=${lead.lon}#map=18/${lead.lat}/${lead.lon}` : null;
    const sources = lead.sources || [];
    const socialByType = ["INSTAGRAM", "FACEBOOK", "TELEGRAM", "TIKTOK"]
      .filter((type) => social.some((c) => c.type === type))
      .map((type) => dataField(CONTACT[type] || type, contactList(social.filter((c) => c.type === type))));
    els.dDataBody.replaceChildren(
      dataGroup("Основне",
        dataField("Назва", textOr(lead.name), true),
        dataField("Категорія", textOr(lead.category_name))),
      dataGroup("Розташування",
        dataField("Місто", textOr(lead.city_name)),
        dataField("Область", textOr(lead.region_name)),
        dataField("Адреса", textOr(lead.address), true),
        dataField("Координати", hasCoords
          ? h("span", {}, `${lead.lat.toFixed(6)}, ${lead.lon.toFixed(6)} `, link(osm, "на OpenStreetMap"))
          : empty(), true)),
      dataGroup("Контакти",
        dataField("Телефони", contactList(of("PHONE")), true),
        dataField("Email", contactList(of("EMAIL")), true),
        socialByType.length ? socialByType : dataField("Соціальні мережі", empty(), true),
        other.length ? dataField("Інше", contactList(other), true) : null),
      dataGroup("Джерела",
        dataField("Джерела інформації", sources.length
          ? h("ul", { class: "vf-data__list" }, sources.map((s) => h("li", {},
            s.source_url ? link(s.source_url, SOURCE[s.source] || s.source) : (SOURCE[s.source] || s.source),
            s.source_id ? h("span", { class: "vf-data__src" }, s.source_id) : null,
            s.fetched_at ? h("span", { class: "vf-data__src" }, `отримано ${fmtTime(s.fetched_at)}`) : null)))
          : empty(), true)));
  }

  async function loadData(id) {
    try {
      const lead = await PS.api(`/api/crm/leads/${id}`);
      if (state.openId !== id) return;  // another business was opened meanwhile
      renderData(lead);
    } catch (error) {
      if (state.openId === id) {
        els.dDataBody.replaceChildren(h("p", { class: "muted small" }, `Не вдалося завантажити дані: ${error.message}`));
      }
    }
  }

  async function loadChecks(id) {
    try {
      const data = await PS.api(`/api/verification/businesses/${id}/checks?limit=20`);
      // Newest first, whatever order the API returns them in.
      const when = (c) => Date.parse(c.finished_at || c.started_at || 0) || 0;
      const items = [...data.items].sort((a, b) => when(b) - when(a) || b.id - a.id);
      els.dChecks.replaceChildren(items.length
        ? h("ol", { class: "vf-tl" }, items.map(checkCard))
        : h("p", { class: "muted small" }, "Перевірок ще не було"));
    } catch (error) {
      els.dChecks.replaceChildren(h("p", { class: "muted small" }, error.message));
    }
  }

  async function openBusiness(id, { keepResult = false } = {}) {
    const changed = state.openId !== id;
    state.openId = id;
    if (changed && !keepResult) els.dResult.hidden = true;
    if (changed) els.dDataBody.replaceChildren(h("p", { class: "muted small" }, "Завантаження…"));
    try {
      const detail = await PS.api(`/api/verification/businesses/${id}`);
      if (state.openId !== id) return;  // another business was opened meanwhile (fast «→»)
      renderDetail(detail);
      markOpenRow(id);
      if (changed) {
        if (state.review) revealPanel();
        else (cardOf(id) || els.detail).scrollIntoView({ behavior: PS.animationsOn() ? "smooth" : "auto", block: "start" });
      }
      loadData(id);  // the data block fills in on its own; it never blocks the rest
      await loadChecks(id);
    } catch (error) {
      PS.toast(error.message, "error");
      if (changed) closeDetail();
    }
  }

  function markOpenRow(id) {
    els.rows.querySelectorAll(".vf-card").forEach((el) => {
      const open = Number(el.dataset.id) === id;
      el.classList.toggle("is-open", open);
      const main = el.querySelector(".vf-card__main");
      if (main) main.setAttribute("aria-expanded", open ? "true" : "false");
    });
    placeDetail();
    if (state.review) revealRow(id);
  }

  /* Quick Review: keep the open card visible inside the list's own scroll area (the page
     itself does not jump). */
  function revealRow(id) {
    const tr = cardOf(id);
    const wrap = els.tableWrap;
    if (!tr || !wrap || wrap.scrollHeight <= wrap.clientHeight + 2) return;
    const delta = tr.getBoundingClientRect().top - wrap.getBoundingClientRect().top;
    if (delta < 40 || delta + tr.offsetHeight > wrap.clientHeight) {
      wrap.scrollTop = Math.max(0, wrap.scrollTop + delta - wrap.clientHeight / 3);
    }
  }

  /* Quick Review on a wide screen: the list's own scroll area ends at the bottom of the
     window, so the whole work area fits without scrolling the page. */
  const stacked = window.matchMedia("(max-width: 1180px)");
  function fitList() {
    const wrap = els.tableWrap;
    if (!wrap) return;
    if (!state.review || stacked.matches) {
      wrap.style.maxHeight = "";
      return;
    }
    const top = wrap.getBoundingClientRect().top + window.scrollY;
    const pager = wrap.nextElementSibling;
    const below = (pager ? pager.offsetHeight : 0) + 44;
    wrap.style.maxHeight = `${Math.max(280, Math.floor(window.innerHeight - top - below))}px`;
  }
  let fitFrame = 0;
  window.addEventListener("resize", () => {
    cancelAnimationFrame(fitFrame);
    fitFrame = requestAnimationFrame(() => { fitList(); placeDetail(); });  // the number of columns may change
  });

  /* On narrow screens the panel is above the list: bring it into view only when hidden. */
  function revealPanel() {
    const rect = els.detail.getBoundingClientRect();
    if (rect.top < 0 || rect.top > window.innerHeight - 120) {
      els.detail.scrollIntoView({ behavior: "auto", block: "start" });
    }
  }

  function closeDetail({ focusCard = false } = {}) {
    const openCard = state.openId ? cardOf(state.openId) : null;
    state.openId = null;
    state.detail = null;
    hideUrlForm();
    els.detail.hidden = true;
    els.rows.querySelectorAll(".vf-card.is-open").forEach((el) => {
      el.classList.remove("is-open");
      const main = el.querySelector(".vf-card__main");
      if (main) main.setAttribute("aria-expanded", "false");
    });
    parkDetail();
    if (focusCard && openCard && document.body.contains(openCard)) {
      const main = openCard.querySelector(".vf-card__main");
      if (main) main.focus({ preventScroll: true });
    }
  }

  function renderCollection(r) {
    const lines = [h("strong", {}, `Знайдено ${r.found}: нових ${r.added}, уже відомих ${r.known}`)];
    if (r.site_url) {
      lines.push(h("span", {}, "Сайт: ", link(r.site_url), ` · запитів ${r.requests_made}`));
      r.pages.forEach((p) => lines.push(h("span", { class: p.error ? "is-error" : "muted" },
        `${p.url}: ${p.error ? p.error : `HTTP ${p.status}, контактів ${p.contacts}`}`)));
    } else if (r.site_skipped_reason) {
      lines.push(h("span", { class: "muted" }, `Сайт не читався: ${r.site_skipped_reason}`));
    }
    if (r.skipped_over_limit) lines.push(h("span", { class: "muted" }, `Понад ліміт на тип пропущено: ${r.skipped_over_limit}`));
    r.errors.forEach((e) => lines.push(h("span", { class: "is-error" }, e)));
    els.dResult.replaceChildren(...lines);
    els.dResult.hidden = false;
  }

  async function collectNow() {
    if (!state.openId) return;
    els.dCollect.disabled = true;
    els.dCollect.classList.add("is-loading");
    try {
      const result = await PS.api(`/api/verification/businesses/${state.openId}/contacts/collect`, { method: "POST" });
      renderCollection(result);
      PS.toast(result.added ? `Додано контактів: ${result.added}` : "Нових контактів немає", "success");
      await openBusiness(state.openId, { keepResult: true });
      loadBusinesses();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.dCollect.disabled = false;
      els.dCollect.classList.remove("is-loading");
    }
  }

  async function checkNow() {
    if (!state.openId) return;
    els.dCheck.disabled = true;
    try {
      await startJob([state.openId], true, true);
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.dCheck.disabled = false;
    }
  }

  async function saveManual(event) {
    event.preventDefault();
    if (!state.openId) return;
    const form = new FormData(els.dManual);
    const body = { decision: form.get("decision"), note: form.get("note") || null };
    if (body.decision === "HAS_WEBSITE") body.url = form.get("url");
    if (state.detail && state.detail.id === state.openId) body.expected_status = state.detail.website_status || "UNCHECKED";
    // A person's decision is already in force: replacing it needs an explicit confirmation
    // (same rule as in Quick Review). Cancel: nothing is saved, no request is sent.
    if (state.detail && state.detail.id === state.openId && state.detail.status_is_manual) {
      const d = state.detail;
      const [currentLabel] = WEBSITE[d.website_status] || [d.website_status];
      const currentSite = d.selected_url || d.website_url;
      const newSite = body.decision === "HAS_WEBSITE" ? (body.url || "").trim() : "";
      const line = (title, text) => h("span", { class: "vf-confirm__line" }, h("small", {}, title), h("strong", {}, text));
      const ok = await PS.confirm(h("span", { class: "vf-confirm" },
        h("span", {}, `Для «${d.name}» уже є рішення людини. Замінити його?`),
        line("Поточне рішення", currentSite ? `${currentLabel}: ${currentSite}` : currentLabel),
        line("Нове рішення", newSite ? `${LABEL[body.decision]}: ${newSite}` : LABEL[body.decision])),
      { title: "Замінити ручне рішення?", confirmLabel: "Замінити рішення" });
      if (!ok || state.openId !== d.id) return;  // cancelled (or another business was opened meanwhile)
    }
    try {
      const detail = await PS.api(`/api/verification/businesses/${state.openId}/manual`, {
        method: "POST", body: JSON.stringify(body),
      });
      renderDetail(detail);
      await loadChecks(state.openId);
      els.dManual.reset();
      els.dUrlField.hidden = true;
      PS.toast("Рішення збережено", "success");
      loadBusinesses();
      if (state.review) refreshRemaining();
    } catch (error) {
      PS.toast(error.message, "error");
      if (error.code === "stale_status") openBusiness(state.openId, { keepResult: true });
    }
  }

  /* ----- Stage 12.4: Quick Review ----- */
  const searchText = (d) => [d.name, d.city_name].filter(Boolean).join(" ");
  const mapsText = (d) => [d.name, d.address, d.city_name].filter(Boolean).join(", ");

  function renderQuick(d) {
    els.qGoogle.href = `https://www.google.com/search?q=${encodeURIComponent(searchText(d))}`;
    els.qMaps.href = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(mapsText(d))}`;
    els.qGoogle.title = `Пошук у Google: ${searchText(d)} (відкриється в новій вкладці)`;
    els.qMaps.title = `Google Maps: ${mapsText(d)} (відкриється в новій вкладці)`;
    if (state.urlFor !== d.id) hideUrlForm();
  }

  function renderRemaining() {
    els.qLeft.textContent = state.remaining === null ? ""
      : state.remaining ? `Без рішення за фільтром: ${PS.formatNumber(state.remaining)}` : "Усі бізнеси за фільтром мають рішення";
  }

  async function fetchNext(afterId) {
    const extra = afterId ? { after_id: afterId } : {};
    return PS.api(`/api/verification/businesses/next?${query(extra)}`);
  }

  async function refreshRemaining() {
    try {
      state.remaining = (await fetchNext(null)).remaining;
    } catch (_) {
      state.remaining = null;
    }
    renderRemaining();
  }

  async function goNext() {
    if (state.saving) return;
    els.qNext.disabled = true;
    try {
      const found = await fetchNext(state.openId);
      state.remaining = found.remaining;
      renderRemaining();
      if (!found.id) {
        PS.toast("Невизначених бізнесів за цим фільтром більше немає", "success");
        return;
      }
      if (found.id === state.openId) {
        PS.toast("Це останній невизначений бізнес за фільтром", "info");
        return;
      }
      if (found.position !== null && found.position !== undefined) {
        const page = Math.floor(found.position / PAGE) * PAGE;
        if (page !== state.offset) {
          state.offset = page;
          await loadBusinesses();
        }
      }
      if (found.wrapped) PS.toast("Початок списку: далі — бізнеси, пропущені раніше", "info");
      await openBusiness(found.id);
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.qNext.disabled = false;
    }
  }

  function showUrlForm() {
    if (!state.detail) return;
    state.urlFor = state.detail.id;
    els.qUrlForm.hidden = false;
    els.qUrl.value = state.detail.selected_url || state.detail.website_url || "";
    els.qUrl.focus();
    els.qUrl.select();
  }

  function hideUrlForm() {
    state.urlFor = null;
    if (els.qUrlForm) els.qUrlForm.hidden = true;
  }

  const LABEL = { NO_WEBSITE: "Власного сайту немає", HAS_WEBSITE: "Сайт є" };

  async function decide(decision, url) {
    const d = state.detail;
    if (!d || state.saving || d.id !== state.openId) return;
    if (decision === "HAS_WEBSITE" && !(url || "").trim()) {
      PS.toast("Встав адресу сайту", "error");
      els.qUrl.focus();
      return;
    }
    if (d.status_is_manual) {
      const [label] = WEBSITE[d.website_status] || [d.website_status];
      const ok = await PS.confirm(`Для «${d.name}» уже є рішення людини: «${label}». Замінити його на «${LABEL[decision]}»?`,
        { title: "Замінити ручне рішення?", confirmLabel: "Замінити" });
      if (!ok) return;
    }
    state.saving = true;
    [els.qNo, els.qYes].forEach((b) => { b.disabled = true; });
    const body = { decision, expected_status: d.website_status || "UNCHECKED" };
    if (decision === "HAS_WEBSITE") body.url = url.trim();
    try {
      const detail = await PS.api(`/api/verification/businesses/${d.id}/manual`, { method: "POST", body: JSON.stringify(body) });
      hideUrlForm();
      if (state.openId === d.id) renderDetail(detail);
      PS.toast(`${d.name}: ${LABEL[decision].toLowerCase()} — збережено`, "success");
      await loadBusinesses();
      state.saving = false;
      if (els.qAuto.checked) await goNext();
      else refreshRemaining();
    } catch (error) {
      PS.toast(error.message, "error");
      if (error.code === "stale_status") openBusiness(d.id, { keepResult: true });
      else if (decision === "HAS_WEBSITE") els.qUrl.focus();
    } finally {
      state.saving = false;
      [els.qNo, els.qYes].forEach((b) => { b.disabled = false; });
    }
  }

  function setReview(on, { save = true } = {}) {
    state.review = on;
    els.work.classList.toggle("is-review", on);
    els.review.setAttribute("aria-pressed", on ? "true" : "false");
    els.review.classList.toggle("is-active", on);
    els.quick.hidden = !on;
    if (!on) hideUrlForm();
    if (save) store(REVIEW_KEY, on ? "1" : "0");
    placeDetail();  // review: the sticky side panel; otherwise: right below the open card
    fitList();
    if (on) {
      refreshRemaining();
      if (!state.openId) goNext();
      else revealRow(state.openId);
    }
  }

  /* Keys typed into a field stay there (checkboxes and buttons do not count as typing). */
  const typing = (target) => Boolean(target && (target.isContentEditable
    || target.tagName === "TEXTAREA" || target.tagName === "SELECT"
    || (target.tagName === "INPUT" && !["checkbox", "radio", "button", "submit"].includes(target.type))));

  function onKey(event) {
    if (!state.review || !state.openId || event.defaultPrevented) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (document.querySelector("dialog[open]")) return;
    if (typing(event.target)) return;
    if (event.key === "1") {
      event.preventDefault();
      decide("NO_WEBSITE");
    } else if (event.key === "2") {
      event.preventDefault();
      showUrlForm();
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      goNext();
    } else if (event.key === "Escape" && !els.qUrlForm.hidden) {
      event.preventDefault();
      hideUrlForm();
    }
  }

  /* Normal mode (not Quick Review): Esc folds the open card and returns the focus to it. */
  function onCardKey(event) {
    if (state.review || !state.openId || event.defaultPrevented || event.key !== "Escape") return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    if (document.querySelector("dialog[open]")) return;
    if (typing(event.target)) return;
    event.preventDefault();
    closeDetail({ focusCard: true });
  }

  async function loadFilters() {
    const linkedCity = params.get("city");
    const linkedCategory = params.get("category_id");
    try {
      const [cities, categories] = await Promise.all([PS.api("/api/crm/cities"), PS.api("/api/categories")]);
      els.city.append(...cities.map((city) => h("option", { value: city }, city)));
      els.category.append(...categories.filter((c) => c.is_active !== false)
        .map((c) => h("option", { value: String(c.id) }, c.name_uk)));
    } catch (_) { /* the filters stay «Усі» */ }
    let changed = false;
    if (linkedCity && [...els.city.options].some((o) => o.value === linkedCity)) {
      els.city.value = linkedCity; state.city = linkedCity; changed = true;
    }
    if (linkedCategory && [...els.category.options].some((o) => o.value === linkedCategory)) {
      els.category.value = linkedCategory; state.categoryId = linkedCategory; changed = true;
    }
    return changed;
  }

  /* ----- Jobs ----- */
  async function control(job, action) {
    try {
      // Shared job routes: they work for every job type.
      await PS.api(`/api/discovery/jobs/${job.id}/${action}`, { method: "POST" });
      await loadJobs();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  function button(label, onclick, tone = "ghost") {
    return h("button", { type: "button", class: `btn btn--${tone} btn--sm btn--text`, onclick }, h("span", {}, label));
  }

  function jobCard(job) {
    const s = job.stats || {};
    const actions = [];
    if (job.can_pause) actions.push(button("Пауза", () => control(job, "pause")));
    if (job.can_resume) actions.push(button("Продовжити", () => control(job, "resume")));
    if (job.can_cancel) actions.push(button("Скасувати", () => control(job, "cancel"), "danger"));
    actions.push(button("Журнал", () => showLog(job.id)));
    const bar = h("div", { class: "lf-progress__bar" });
    bar.style.width = `${job.percent}%`;
    const stat = (label, value) => h("span", {}, `${label}: `, h("strong", {}, PS.formatNumber(value || 0)));
    return h("div", { class: "lf-job" + (job.id === state.logJobId ? " is-selected" : ""), "data-status": job.status },
      h("div", { class: "lf-job__head" },
        h("span", { class: "lf-job__title" }, `#${job.id} · ${job.title || "Перевірка"}`),
        badge(JOB, job.status),
        job.pause_requested && job.status === "RUNNING" ? h("span", { class: "muted small" }, "пауза після поточного бізнесу") : null),
      h("div", { class: "lf-progress", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": job.percent }, bar),
      h("div", { class: "lf-job__stats" },
        h("span", {}, "Бізнеси: ", h("strong", {}, `${job.progress_done}/${job.progress_total}`)),
        stat("Сайт знайдено", s.WEBSITE_FOUND),
        stat("Не знайдено", s.WEBSITE_NOT_FOUND),
        stat("Невизначено", s.UNCERTAIN),
        stat("Не працює", s.WEBSITE_BROKEN),
        stat("Пропущено перевірок", s.check_skipped),
        s.manual_kept ? stat("Ручний статус збережено", s.manual_kept) : null,
        stat("Нових контактів", s.contacts_added),
        stat("Помилки", job.error_count),
        h("span", {}, "Створено: ", h("strong", {}, fmtTime(job.created_at)))),
      job.error_message ? h("p", { class: "lf-job__error" }, job.error_message) : null,
      h("div", { class: "lf-job__actions" }, actions));
  }

  async function loadEvents() {
    const jobId = state.logJobId;
    if (!jobId) return;
    try {
      const events = await PS.api(`/api/discovery/jobs/${jobId}/events?after_id=${state.lastEventId}`);
      if (jobId !== state.logJobId) return; // another journal was opened meanwhile
      events.forEach((event) => {
        // Polls can overlap (start + poll): never show the same line twice.
        if (event.id <= state.lastEventId) return;
        state.lastEventId = event.id;
        const tone = event.level === "ERROR" ? "is-error" : event.level === "WARNING" ? "is-warning" : "";
        els.log.append(h("li", { class: tone }, `${fmtTime(event.created_at)}  ${event.message}`));
      });
      if (events.length) els.log.scrollTop = els.log.scrollHeight;
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  function showLog(jobId) {
    if (state.logJobId !== jobId) {
      state.logJobId = jobId;
      state.lastEventId = 0;
      els.log.replaceChildren();
    }
    els.logWrap.hidden = false;
    els.logTitle.textContent = `Журнал завдання #${jobId}`;
    loadJobs();
  }

  async function loadJobs() {
    try {
      const data = await PS.api("/api/verification/jobs?limit=20");
      const justFinished = data.items.some((job) => !ACTIVE.has(job.status)
        && state.jobs.some((old) => old.id === job.id && ACTIVE.has(old.status)));
      // Reload the list only when a running job has moved on, not on every poll.
      const progress = data.items.filter((job) => ACTIVE.has(job.status))
        .map((job) => `${job.id}:${job.progress_done}`).join(",");
      const moved = progress !== state.progress;
      state.progress = progress;
      state.jobs = data.items;
      els.jobs.replaceChildren(...(data.items.length
        ? data.items.map(jobCard)
        : [h("p", { class: "muted" }, "Перевірок ще не було. Вибери бізнеси вище й натисни «Перевірити вибрані».")]));
      await loadEvents();
      if (moved || justFinished) loadBusinesses();
      if (justFinished && state.openId) openBusiness(state.openId, { keepResult: true });
    } catch (error) {
      els.jobs.replaceChildren(h("p", { class: "muted" }, error.message));
    }
    schedulePoll();
  }

  function schedulePoll() {
    window.clearTimeout(state.pollTimer);
    const busy = state.jobs.some((job) => ACTIVE.has(job.status));
    state.pollTimer = window.setTimeout(loadJobs, busy ? 3000 : 20000);
  }

  /* ----- Init ----- */
  els.status.addEventListener("change", () => { state.status = els.status.value; reload(); if (state.review) refreshRemaining(); });
  els.q.addEventListener("input", PS.debounce(() => { state.q = els.q.value.trim(); reload(); }, 300));
  els.pageAll.addEventListener("change", () => {
    state.items.forEach((b) => (els.pageAll.checked ? state.selected.add(b.id) : state.selected.delete(b.id)));
    loadBusinesses();
  });
  els.selectAll.addEventListener("click", selectAllMatching);
  els.clear.addEventListener("click", () => { state.selected.clear(); loadBusinesses(); });
  els.start.addEventListener("click", startSelected);
  els.prev.addEventListener("click", () => { state.offset = Math.max(0, state.offset - PAGE); loadBusinesses(); });
  els.next.addEventListener("click", () => { state.offset += PAGE; loadBusinesses(); });
  els.dClose.addEventListener("click", () => closeDetail({ focusCard: true }));
  els.dCheck.addEventListener("click", checkNow);
  els.dCollect.addEventListener("click", collectNow);
  els.dManual.addEventListener("submit", saveManual);
  els.dManual.addEventListener("change", () => {
    els.dUrlField.hidden = new FormData(els.dManual).get("decision") !== "HAS_WEBSITE";
  });
  els.refresh.addEventListener("click", () => { loadJobs(); loadBusinesses(); });
  els.city.addEventListener("change", () => { state.city = els.city.value; reload(); if (state.review) refreshRemaining(); });
  els.category.addEventListener("change", () => { state.categoryId = els.category.value; reload(); if (state.review) refreshRemaining(); });
  els.review.addEventListener("click", () => setReview(!state.review));
  els.qNo.addEventListener("click", () => decide("NO_WEBSITE"));
  els.qYes.addEventListener("click", showUrlForm);
  els.qNext.addEventListener("click", goNext);
  els.qUrlForm.addEventListener("submit", (event) => { event.preventDefault(); decide("HAS_WEBSITE", els.qUrl.value); });
  els.qUrlCancel.addEventListener("click", hideUrlForm);
  els.qUrl.addEventListener("keydown", (event) => {
    if (event.key === "Escape") { event.preventDefault(); hideUrlForm(); els.qYes.focus(); }
  });
  els.qAuto.checked = stored(AUTO_KEY) !== "0";
  els.qAuto.addEventListener("change", () => store(AUTO_KEY, els.qAuto.checked ? "1" : "0"));
  document.addEventListener("keydown", onKey);
  document.addEventListener("keydown", onCardKey);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) loadJobs(); });

  /* Stage 12.2: the Dashboard card «Потребують перевірки» opens the list filtered
     (/verification?status=UNCERTAIN); only a status of the select is accepted. */
  const linkedStatus = params.get("status");
  if (linkedStatus && [...els.status.options].some((option) => option.value === linkedStatus)) {
    state.status = linkedStatus;
    els.status.value = linkedStatus;
  }

  renderJobFilter();
  loadJobs();

  /* /verification?business=<id> (link from the lead card) opens that business;
     ?review=1 (stage 12.4, «Шлях продажу») turns the Quick Review on for this visit. */
  const linked = Number(params.get("business"));
  const reviewLinked = params.get("review") === "1";
  (async () => {
    await loadFilters();
    await loadBusinesses();
    if (Number.isInteger(linked) && linked > 0) await openBusiness(linked);
    setReview(reviewLinked || stored(REVIEW_KEY) === "1", { save: false });
  })();
})();
