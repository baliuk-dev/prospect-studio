/* Campaigns (stage 11.2): saved searches "places x categories" with a schedule and the
   pipeline search -> website verification -> score. DOM is built with PS.h only. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const root = document.getElementById("cp-root");
  if (!root || root.hidden) return;

  const els = {
    form: document.getElementById("cp-form"),
    title: document.getElementById("cp-form-title"),
    cats: document.getElementById("cp-categories"),
    plan: document.getElementById("cp-plan"),
    save: document.getElementById("cp-save"),
    cancelEdit: document.getElementById("cp-cancel-edit"),
    runNowWrap: document.getElementById("cp-run-now-wrap"),
    list: document.getElementById("cp-list"),
    refresh: document.getElementById("cp-refresh"),
  };
  const maxUnits = Number(root.dataset.maxUnits || 0);
  const SCHEDULE = { 1: "щодня", 3: "кожні 3 дні", 7: "щотижня", 14: "кожні 2 тижні", 30: "щомісяця" };
  const RUN_TONE = { RUNNING: "success", COMPLETED: "success", FAILED: "danger", CANCELLED: "muted" };
  const JOB_ACTIVE = new Set(["QUEUED", "RUNNING", "PAUSED", "CANCELLING"]);
  const JOB_LABEL = {
    QUEUED: "у черзі", RUNNING: "виконується", PAUSED: "призупинено", CANCELLING: "скасовується",
    COMPLETED: "завершено", FAILED: "помилка", CANCELLED: "скасовано",
  };

  let editing = null;
  let pollTimer = null;
  let selection = { allUkraine: false, places: [] };

  const fmt = (iso) => (iso ? new Date(iso).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" }) : "—");
  const chosenCategories = () => [...els.cats.querySelectorAll("input:checked")].map((input) => Number(input.value));

  const picker = PS.createGeoPicker(document.getElementById("cp-picker"), {
    onChange: (value) => { selection = value; updatePlan(); },
  });

  function updatePlan() {
    const units = selection.places.length * chosenCategories().length;
    const ready = units > 0 && els.form.elements.name.value.trim() !== "";
    els.save.disabled = !ready || (maxUnits > 0 && units > maxUnits);
    if (!units) els.plan.textContent = "Обери населені пункти і хоча б одну категорію";
    else if (maxUnits && units > maxUnits) els.plan.textContent = `Забагато запитів: ${PS.formatNumber(units)} (максимум ${PS.formatNumber(maxUnits)})`;
    else els.plan.textContent = `Запитів за один запуск: ${PS.formatNumber(units)} (місце × категорія)`;
  }

  async function loadCategories() {
    try {
      const items = await PS.api("/api/categories");
      const nodes = items.filter((cat) => cat.is_active !== false).map((cat) => {
        const hasTags = cat.tags.some((tag) => tag.source === "osm");
        return h("label", { class: "lf-cat" + (hasTags ? "" : " is-empty"), title: hasTags ? "" : "Немає тегів OSM" },
          h("input", { type: "checkbox", value: cat.id, disabled: !hasTags, onchange: updatePlan }),
          h("span", {}, cat.name_uk));
      });
      els.cats.replaceChildren(...(nodes.length ? nodes : [h("p", { class: "muted small" }, "Немає активних категорій")]));
    } catch (error) {
      els.cats.replaceChildren(h("p", { class: "muted small" }, error.message));
    }
  }

  function resetForm() {
    editing = null;
    els.form.reset();
    picker.clear();
    els.cats.querySelectorAll("input").forEach((input) => { input.checked = false; });
    els.title.textContent = "Нова кампанія";
    els.save.querySelector("span").textContent = "Створити кампанію";
    els.cancelEdit.hidden = true;
    els.runNowWrap.hidden = false;
    updatePlan();
  }

  function startEdit(campaign) {
    editing = campaign.id;
    const form = els.form.elements;
    form.name.value = campaign.name;
    form.schedule_days.value = campaign.schedule_days ? String(campaign.schedule_days) : "";
    form.verify.checked = campaign.verify;
    form.recheck.checked = campaign.recheck;
    form.note.value = campaign.note || "";
    const wanted = new Set(campaign.categories.map((c) => c.id));
    els.cats.querySelectorAll("input").forEach((input) => { input.checked = wanted.has(Number(input.value)); });
    picker.setPlaces(campaign.places);
    els.title.textContent = `Редагування: ${campaign.name}`;
    els.save.querySelector("span").textContent = "Зберегти зміни";
    els.cancelEdit.hidden = false;
    els.runNowWrap.hidden = true;
    updatePlan();
    els.form.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function submit(event) {
    event.preventDefault();
    const form = els.form.elements;
    const body = {
      name: form.name.value.trim(),
      place_ids: selection.places.map((p) => p.id),
      category_ids: chosenCategories(),
      verify: form.verify.checked,
      recheck: form.recheck.checked,
      schedule_days: form.schedule_days.value ? Number(form.schedule_days.value) : null,
      note: form.note.value,
    };
    if (!editing) body.run_now = form.run_now.checked;
    els.save.disabled = true;
    try {
      if (editing) {
        await PS.api(`/api/campaigns/${editing}`, { method: "PATCH", body: JSON.stringify(body) });
        PS.toast("Кампанію збережено", "success");
      } else {
        await PS.api("/api/campaigns", { method: "POST", body: JSON.stringify(body) });
        PS.toast(body.run_now ? "Кампанію створено й запущено" : "Кампанію створено", "success");
      }
      resetForm();
      await load();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      updatePlan();
    }
  }

  async function action(path, method, okText) {
    try {
      await PS.api(path, { method });
      if (okText) PS.toast(okText, "success");
    } catch (error) {
      PS.toast(error.message, "error");
    }
    await load();
  }

  function jobLine(label, job) {
    if (!job) return null;
    const total = job.progress_total || 0;
    return h("div", { class: "cp-job" },
      h("span", { class: "muted small" }, `${label}: ${JOB_LABEL[job.status] || job.status}`),
      total ? h("span", { class: "muted small" }, ` · ${PS.formatNumber(job.progress_done)} / ${PS.formatNumber(total)}`) : null,
      JOB_ACTIVE.has(job.status) ? h("div", { class: "lf-progress" }, h("div", { class: "lf-progress__bar", style: `width:${job.percent || 0}%` })) : null);
  }

  function stats(run) {
    const s = run.stats || {};
    const items = [
      ["Отримано з OSM", s.received], ["Нових", s.new], ["Бізнесів", s.businesses],
      ["Перевірено сайтів", s.verified], ["Сайт знайдено", s.sites_found], ["Без сайту", s.no_site],
      ["Гарячих", s.hot], ["Теплих", s.warm],
    ].filter(([, value]) => value !== undefined && value !== null);
    if (!items.length) return null;
    return h("div", { class: "lf-job__stats" }, items.map(([label, value]) => h("span", {}, `${label}: `, h("strong", {}, PS.formatNumber(value)))));
  }

  function campaignNode(campaign) {
    const run = campaign.last_run;
    const schedule = campaign.schedule_days
      ? `${SCHEDULE[campaign.schedule_days] || `кожні ${campaign.schedule_days} дн.`}${campaign.is_active ? "" : " (розклад на паузі)"}`
      : "лише вручну";
    const places = campaign.places.map((p) => p.name);
    const cats = campaign.categories.map((c) => c.name);
    const short = (list) => (list.length > 3 ? `${list.slice(0, 3).join(", ")} +${list.length - 3}` : list.join(", "));
    const buttons = [];
    if (campaign.running) {
      buttons.push(h("button", { type: "button", class: "btn btn--ghost btn--sm", onclick: () => action(`/api/campaigns/${campaign.id}/cancel`, "POST", "Запуск зупинено") }, "Зупинити"));
    } else {
      buttons.push(h("button", { type: "button", class: "btn btn--primary btn--sm", onclick: () => action(`/api/campaigns/${campaign.id}/run`, "POST", "Кампанію запущено") }, "Запустити зараз"));
    }
    buttons.push(h("button", { type: "button", class: "btn btn--ghost btn--sm", onclick: () => startEdit(campaign) }, "Редагувати"));
    if (campaign.schedule_days) {
      buttons.push(h("button", {
        type: "button", class: "btn btn--ghost btn--sm",
        onclick: async () => {
          try {
            await PS.api(`/api/campaigns/${campaign.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !campaign.is_active }) });
          } catch (error) { PS.toast(error.message, "error"); }
          load();
        },
      }, campaign.is_active ? "Пауза розкладу" : "Увімкнути розклад"));
    }
    if (!campaign.running) {
      buttons.push(h("button", {
        type: "button", class: "btn btn--ghost btn--sm cp-danger",
        onclick: () => {
          if (window.confirm(`Видалити кампанію «${campaign.name}»? Знайдені ліди залишаться в базі.`)) {
            action(`/api/campaigns/${campaign.id}`, "DELETE", "Кампанію видалено");
          }
        },
      }, "Видалити"));
    }
    return h("div", { class: "lf-job cp-item", "data-status": run ? run.status : "NONE" },
      h("div", { class: "lf-job__head" },
        h("span", { class: "lf-job__title" }, campaign.name),
        run ? h("span", { class: `badge badge--${RUN_TONE[run.status] || "muted"}` },
          run.status === "RUNNING" ? `${run.stage_label}…` : run.status_label) : h("span", { class: "badge badge--muted" }, "Ще не запускалась")),
      h("div", { class: "muted small" }, `${short(places)} × ${short(cats)} · запитів: ${campaign.units} · розклад: ${schedule}`),
      h("div", { class: "muted small" }, `Останній запуск: ${fmt(campaign.last_run_at)}`,
        campaign.next_run_at ? ` · наступний: ${fmt(campaign.next_run_at)}` : ""),
      run ? jobLine("Пошук", run.discovery_job) : null,
      run && run.discovery_job && run.discovery_job.processed_count > 0
        ? h("a", { class: "btn btn--ghost btn--sm btn--text cp-leads", href: `/leads?job_id=${run.discovery_job.id}`, "data-job-leads": run.discovery_job.id },
          h("span", {}, "Відкрити знайдені в Leads")) : null,
      run ? jobLine("Перевірка", run.verification_job) : null,
      run ? stats(run) : null,
      run && run.error_message ? h("div", { class: run.status === "COMPLETED" ? "muted small" : "lf-job__error" }, run.error_message) : null,
      h("div", { class: "lf-job__actions" }, buttons));
  }

  async function load() {
    window.clearTimeout(pollTimer);
    try {
      const items = await PS.api("/api/campaigns");
      els.list.replaceChildren(...(items.length ? items.map(campaignNode)
        : [h("p", { class: "muted" }, "Кампаній ще немає. Створи першу ліворуч.")]));
      if (items.some((c) => c.running)) pollTimer = window.setTimeout(load, 5000);
    } catch (error) {
      els.list.replaceChildren(h("p", { class: "muted" }, error.message));
    }
  }

  els.form.addEventListener("submit", submit);
  els.form.elements.name.addEventListener("input", updatePlan);
  els.cancelEdit.addEventListener("click", resetForm);
  els.refresh.addEventListener("click", load);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });

  loadCategories();
  load();
})();
