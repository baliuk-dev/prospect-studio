/* Lead Finder: start discovery jobs, follow progress, control jobs, review duplicates. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const STATUS = {
    QUEUED: ["У черзі", "muted"],
    RUNNING: ["Виконується", "success"],
    PAUSED: ["Призупинено", "warning"],
    CANCELLING: ["Скасовується", "warning"],
    COMPLETED: ["Завершено", "success"],
    FAILED: ["Помилка", "danger"],
    CANCELLED: ["Скасовано", "muted"],
  };
  const ACTIVE = new Set(["QUEUED", "RUNNING", "CANCELLING"]);
  const CONTACT_LABEL = {
    PHONE: "Тел.", EMAIL: "Email", INSTAGRAM: "Instagram", FACEBOOK: "Facebook",
    TELEGRAM: "Telegram", TIKTOK: "TikTok", OTHER: "Інше",
  };
  const PAGE = 50;

  const els = {
    cats: document.getElementById("lf-categories"),
    start: document.getElementById("lf-start"),
    plan: document.getElementById("lf-plan"),
    jobs: document.getElementById("lf-jobs"),
    refresh: document.getElementById("lf-refresh"),
    detail: document.getElementById("lf-detail"),
    detailTitle: document.getElementById("lf-detail-title"),
    detailCount: document.getElementById("lf-detail-count"),
    detailLeads: document.getElementById("lf-detail-leads"),
    businesses: document.getElementById("lf-businesses"),
    prev: document.getElementById("lf-prev"),
    next: document.getElementById("lf-next"),
    log: document.getElementById("lf-log"),
    dups: document.getElementById("lf-dups"),
    dupsCount: document.getElementById("lf-dups-count"),
  };

  let selection = { allUkraine: false, places: [] };
  let selectedJobId = null;
  let offset = 0;
  let lastEventId = 0;
  let pollTimer = null;
  let lastJobs = [];

  const fmtTime = (iso) =>
    iso ? new Date(iso).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" }) : "—";

  function badge(status) {
    const [label, tone] = STATUS[status] || [status, "muted"];
    return h("span", { class: `badge badge--${tone}` }, label);
  }

  /* ----- Form ----- */
  function chosenCategories() {
    return [...els.cats.querySelectorAll("input:checked")].map((input) => Number(input.value));
  }

  function updatePlan() {
    const cats = chosenCategories().length;
    const places = selection.allUkraine ? null : selection.places.length;
    const ready = cats > 0 && (selection.allUkraine || places > 0);
    els.start.disabled = !ready;
    if (!ready) {
      els.plan.textContent = "Обери місце і хоча б одну категорію";
    } else if (selection.allUkraine) {
      els.plan.textContent = `Уся Україна × ${cats} категорій: по одному запиту на область і категорію`;
    } else {
      els.plan.textContent = `Буде виконано запитів: ${PS.formatNumber(places * cats)}`;
    }
  }

  async function loadCategories() {
    try {
      const items = await PS.api("/api/categories");
      const nodes = items.map((cat) => {
        const hasTags = cat.tags.some((tag) => tag.source === "osm");
        return h(
          "label",
          {
            class: "lf-cat" + (hasTags ? "" : " is-empty"),
            title: hasTags ? cat.tags.map((t) => `${t.key}=${t.value}`).join(", ") : "Немає тегів OSM",
          },
          h("input", { type: "checkbox", value: cat.id, disabled: !hasTags, onchange: updatePlan }),
          h("span", {}, cat.name_uk)
        );
      });
      els.cats.replaceChildren(...(nodes.length ? nodes : [h("p", { class: "muted small" }, "Немає активних категорій")]));
    } catch (error) {
      els.cats.replaceChildren(h("p", { class: "muted small" }, error.message));
    }
  }

  async function startSearch() {
    els.start.disabled = true;
    els.start.classList.add("is-loading");
    try {
      const job = await PS.api("/api/discovery/jobs", {
        method: "POST",
        body: JSON.stringify({
          all_ukraine: selection.allUkraine,
          place_ids: selection.places.map((p) => p.id),
          category_ids: chosenCategories(),
        }),
      });
      PS.toast("Завдання додано в чергу", "success");
      selectJob(job.id);
      await loadJobs();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.start.classList.remove("is-loading");
      updatePlan();
    }
  }

  /* ----- Jobs ----- */
  async function control(job, action) {
    try {
      await PS.api(`/api/discovery/jobs/${job.id}/${action}`, { method: "POST" });
      await loadJobs();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  function actionButton(label, action, job, tone = "ghost") {
    return h(
      "button",
      {
        type: "button",
        class: `btn btn--${tone} btn--sm btn--text`,
        onclick: (event) => {
          event.stopPropagation();
          control(job, action);
        },
      },
      h("span", {}, label)
    );
  }

  function jobCard(job) {
    const actions = [];
    if (job.can_pause) actions.push(actionButton("Пауза", "pause", job));
    if (job.can_resume) actions.push(actionButton("Продовжити", "resume", job));
    if (job.can_cancel) actions.push(actionButton("Скасувати", "cancel", job, "danger"));
    actions.push(
      h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => selectJob(job.id) },
        h("span", {}, "Результати"))
    );
    if (job.processed_count > 0) {
      /* Stage 12.4: the leads of this search only (each lead once, merged ones in the kept lead). */
      actions.push(
        h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/leads?job_id=${job.id}`, "data-job-leads": job.id },
          h("span", {}, "Відкрити знайдені в Leads")),
        h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/verification?job=${job.id}` },
          h("span", {}, "Перевірити сайти"))
      );
    }

    const bar = h("div", { class: "lf-progress__bar" });
    bar.style.width = `${job.percent}%`;

    return h(
      "div",
      { class: "lf-job" + (job.id === selectedJobId ? " is-selected" : ""), "data-status": job.status },
      h("div", { class: "lf-job__head" },
        h("span", { class: "lf-job__title" }, `#${job.id} · ${job.title || "Пошук"}`),
        badge(job.status),
        job.pause_requested && job.status === "RUNNING" ? h("span", { class: "muted small" }, "пауза після пакета") : null
      ),
      h("div", { class: "lf-progress", role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": job.percent }, bar),
      h("div", { class: "lf-job__stats" },
        h("span", {}, "Запити: ", h("strong", {}, `${job.progress_done}/${job.progress_total}`)),
        h("span", {}, "Нових бізнесів: ", h("strong", {}, PS.formatNumber(job.found_count))),
        h("span", {}, "Отримано записів: ", h("strong", {}, PS.formatNumber(job.processed_count))),
        h("span", {}, "Дублікати: ", h("strong", {}, PS.formatNumber(job.duplicate_count))),
        h("span", {}, "Помилки: ", h("strong", {}, PS.formatNumber(job.error_count))),
        h("span", {}, "Створено: ", h("strong", {}, fmtTime(job.created_at)))
      ),
      job.error_message ? h("p", { class: "lf-job__error" }, job.error_message) : null,
      h("div", { class: "lf-job__actions" }, actions)
    );
  }

  async function loadJobs() {
    try {
      const data = await PS.api("/api/discovery/jobs?limit=30");
      lastJobs = data.items;
      els.jobs.replaceChildren(
        ...(data.items.length
          ? data.items.map(jobCard)
          : [h("p", { class: "muted" }, "Ще немає жодного пошуку. Обери місце й категорії вище.")])
      );
      if (selectedJobId) await refreshDetail();
    } catch (error) {
      els.jobs.replaceChildren(h("p", { class: "muted" }, error.message));
    }
    schedulePoll();
  }

  function schedulePoll() {
    window.clearTimeout(pollTimer);
    const busy = lastJobs.some((job) => ACTIVE.has(job.status));
    pollTimer = window.setTimeout(() => {
      loadJobs();
      if (busy) loadDuplicates();
    }, busy ? 3000 : 20000);
  }

  /* ----- Job detail ----- */
  function contactNodes(contacts) {
    if (!contacts.length) return h("span", { class: "muted" }, "—");
    return h("div", { class: "lf-contacts" },
      contacts.map((c) => {
        const label = `${CONTACT_LABEL[c.type] || c.type}: `;
        if (c.value.startsWith("https://")) {
          return h("span", {}, label, h("a", { href: c.value, target: "_blank", rel: "noopener noreferrer" }, c.value.replace("https://", "")));
        }
        return h("span", {}, label + c.value);
      })
    );
  }

  function businessRow(b) {
    const source = b.source_urls[0];
    return h("tr", {},
      h("td", {}, source ? h("a", { href: source, target: "_blank", rel: "noopener noreferrer", title: "Відкрити в OpenStreetMap" }, b.name) : b.name),
      h("td", {}, b.category_name || "—"),
      h("td", {}, b.city_name || "—"),
      h("td", {}, b.address || h("span", { class: "muted" }, "—")),
      h("td", {}, contactNodes(b.contacts)),
      h("td", {}, b.website_url
        ? h("a", { href: b.website_url, target: "_blank", rel: "noopener noreferrer nofollow" }, b.website_url)
        : h("span", { class: "muted" }, "немає"))
    );
  }

  async function refreshDetail() {
    if (!selectedJobId) return;
    try {
      const [list, events] = await Promise.all([
        PS.api(`/api/discovery/jobs/${selectedJobId}/businesses?limit=${PAGE}&offset=${offset}`),
        PS.api(`/api/discovery/jobs/${selectedJobId}/events?after_id=${lastEventId}`),
      ]);
      els.detail.hidden = false;
      els.detailTitle.textContent = `Результати завдання #${selectedJobId}`;
      els.detailCount.textContent = `Унікальних бізнесів: ${PS.formatNumber(list.total)}`;
      if (els.detailLeads) {
        els.detailLeads.href = `/leads?job_id=${selectedJobId}`;
        els.detailLeads.hidden = list.total === 0;
      }
      els.businesses.replaceChildren(
        ...(list.items.length
          ? list.items.map(businessRow)
          : [h("tr", {}, h("td", { colspan: 6, class: "muted" }, "Поки що нічого не знайдено"))])
      );
      els.prev.disabled = offset === 0;
      els.next.disabled = offset + PAGE >= list.total;
      events.forEach((event) => {
        lastEventId = Math.max(lastEventId, event.id);
        const tone = event.level === "ERROR" ? "is-error" : event.level === "WARNING" ? "is-warning" : "";
        els.log.append(h("li", { class: tone }, `${fmtTime(event.created_at)}  ${event.message}`));
      });
      if (events.length) els.log.scrollTop = els.log.scrollHeight;
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  function selectJob(id) {
    if (selectedJobId !== id) {
      selectedJobId = id;
      offset = 0;
      lastEventId = 0;
      els.log.replaceChildren();
    }
    loadJobs();
  }

  /* ----- Duplicates ----- */
  function side(b) {
    return h("div", { class: "lf-dup__side" },
      h("strong", {}, `#${b.id} · ${b.name}`),
      h("span", { class: "muted small" }, [b.category_name, b.city_name, b.address].filter(Boolean).join(" · ") || "—"),
      contactNodes(b.contacts)
    );
  }

  async function resolveDup(id, action, keepId) {
    try {
      await PS.api(`/api/discovery/duplicates/${id}/${action}`, {
        method: "POST",
        body: action === "merge" ? JSON.stringify({ keep_id: keepId }) : undefined,
      });
      PS.toast(action === "merge" ? "Об'єднано" : "Позначено як різні бізнеси", "success");
      loadDuplicates();
      refreshDetail();
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  async function loadDuplicates() {
    try {
      const data = await PS.api("/api/discovery/duplicates?limit=20");
      els.dupsCount.textContent = data.total ? `На перевірку: ${PS.formatNumber(data.total)}` : "";
      els.dups.replaceChildren(
        ...(data.items.length
          ? data.items.map((d) =>
              h("div", { class: "lf-dup" },
                side(d.business_a),
                side(d.business_b),
                h("div", { class: "lf-dup__foot" },
                  h("span", { class: "badge" }, `Схожість ${Math.round(d.score * 100)}%`),
                  h("span", { class: "muted small" }, d.reasons.map((r) => r.text).join(" · ")),
                  h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => resolveDup(d.id, "merge", d.business_a.id) }, h("span", {}, "Залишити лівий")),
                  h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => resolveDup(d.id, "merge", d.business_b.id) }, h("span", {}, "Залишити правий")),
                  h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => resolveDup(d.id, "reject") }, h("span", {}, "Це різні бізнеси"))
                )
              )
            )
          : [h("p", { class: "muted" }, "Немає пар для перевірки")])
      );
    } catch (error) {
      els.dups.replaceChildren(h("p", { class: "muted" }, error.message));
    }
  }

  /* ----- Init ----- */
  PS.createGeoPicker(document.getElementById("lf-picker"), {
    onChange: (value) => {
      selection = value;
      updatePlan();
    },
  });
  document.querySelector("#lf-picker [data-pk-all]").addEventListener("change", (event) => {
    selection = { ...selection, allUkraine: event.target.checked };
    updatePlan();
  });

  els.start.addEventListener("click", startSearch);
  els.refresh.addEventListener("click", () => { loadJobs(); loadDuplicates(); });
  els.prev.addEventListener("click", () => { offset = Math.max(0, offset - PAGE); refreshDetail(); });
  els.next.addEventListener("click", () => { offset += PAGE; refreshDetail(); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) loadJobs(); });

  loadCategories();
  loadJobs();
  loadDuplicates();
})();

