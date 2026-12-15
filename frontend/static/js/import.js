/* Lead import (stage 11.2): upload -> column mapping -> preview -> apply -> report.
   DOM is built with PS.h only; the file goes to the server as multipart/form-data. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const root = document.getElementById("im-root");
  if (!root || root.hidden) return;

  const els = {
    uploadForm: document.getElementById("im-upload-form"),
    file: document.getElementById("im-file"),
    upload: document.getElementById("im-upload"),
    stepMap: document.getElementById("im-step-map"),
    fileInfo: document.getElementById("im-file-info"),
    columns: document.getElementById("im-columns"),
    options: document.getElementById("im-options"),
    category: document.getElementById("im-category"),
    tag: document.getElementById("im-tag"),
    preview: document.getElementById("im-preview"),
    discard: document.getElementById("im-discard"),
    stepPreview: document.getElementById("im-step-preview"),
    resultTitle: document.getElementById("im-result-title"),
    reportCsv: document.getElementById("im-report-csv"),
    summary: document.getElementById("im-summary"),
    rows: document.getElementById("im-rows"),
    rowsNote: document.getElementById("im-rows-note"),
    applyWrap: document.getElementById("im-apply-wrap"),
    apply: document.getElementById("im-apply"),
    history: document.getElementById("im-history"),
    historyRefresh: document.getElementById("im-history-refresh"),
  };
  const FIELDS = [
    ["", "— не імпортувати —"], ["name", "Назва *"], ["phone", "Телефон"], ["email", "Email"],
    ["website", "Сайт"], ["city", "Місто"], ["region", "Область"], ["address", "Адреса"],
    ["category", "Категорія"], ["instagram", "Instagram"], ["facebook", "Facebook"],
    ["telegram", "Telegram"], ["note", "Нотатка"],
  ];
  const ACTIONS = {
    create: ["Буде створено", "success"], skip: ["Пропуск: уже є", "muted"],
    add_contacts: ["Додати контакти", "warning"], file_duplicate: ["Повтор у файлі", "muted"],
    error: ["Помилка", "danger"], created: ["Створено", "success"], skipped: ["Пропущено: уже є", "muted"],
    contacts_added: ["Доповнено", "warning"], unchanged: ["Без змін", "muted"],
  };
  const STATUS = { UPLOADED: "Очікує імпорту", APPLIED: "Імпортовано", FAILED: "Помилка" };
  let batch = null;
  let previewed = null;

  const fmt = (iso) => (iso ? new Date(iso).toLocaleString("uk-UA", { dateStyle: "short", timeStyle: "short" }) : "—");

  async function uploadFile(file) {
    const body = new FormData();
    body.append("file", file);
    const response = await fetch("/api/imports", { method: "POST", body, headers: { Accept: "application/json" } });
    let payload = null;
    try { payload = await response.json(); } catch (_) { /* not JSON */ }
    if (!response.ok) {
      const error = payload && payload.error ? payload.error : {};
      throw new Error(error.message || `Помилка завантаження (${response.status})`);
    }
    return payload;
  }

  function mappingSelect(column, current) {
    const select = h("select", { "data-index": column.index, "aria-label": `Поле для колонки «${column.header}»` },
      FIELDS.map(([value, label]) => h("option", { value }, label)));
    select.value = current || "";
    select.addEventListener("change", invalidate);
    return select;
  }

  function showBatch(data) {
    batch = data;
    previewed = null;
    els.fileInfo.textContent = `${data.filename} · рядків: ${PS.formatNumber(data.total_rows)}`;
    els.columns.replaceChildren(...data.columns.map((column) => h("tr", {},
      h("td", {}, h("strong", {}, column.header)),
      h("td", { class: "muted small" }, column.samples.length ? column.samples.join(" · ") : "порожньо"),
      h("td", {}, mappingSelect(column, data.mapping[String(column.index)])))));
    const options = data.options || {};
    const form = els.options.elements;
    form.duplicates.value = options.duplicates || "skip";
    form.fill_empty.checked = Boolean(options.fill_empty);
    form.default_city.value = options.default_city || "";
    form.default_region.value = options.default_region || "";
    form.category_id.value = options.category_id ? String(options.category_id) : "";
    form.tag_id.value = options.tag_id ? String(options.tag_id) : "";
    form.crm_status.value = options.crm_status || "NEW";
    syncFillEmpty();
    els.stepMap.hidden = false;
    els.stepPreview.hidden = true;
    els.stepMap.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function syncFillEmpty() {
    const form = els.options.elements;
    form.fill_empty.disabled = form.duplicates.value !== "add_contacts";
    if (form.fill_empty.disabled) form.fill_empty.checked = false;
  }

  function invalidate() {
    previewed = null;
    els.apply.disabled = true;
  }

  function request() {
    const mapping = {};
    els.columns.querySelectorAll("select[data-index]").forEach((select) => {
      mapping[select.dataset.index] = select.value || null;
    });
    const form = els.options.elements;
    return {
      mapping,
      options: {
        duplicates: form.duplicates.value,
        fill_empty: form.fill_empty.checked,
        default_city: form.default_city.value || null,
        default_region: form.default_region.value || null,
        category_id: form.category_id.value ? Number(form.category_id.value) : null,
        tag_id: form.tag_id.value ? Number(form.tag_id.value) : null,
        crm_status: form.crm_status.value,
      },
    };
  }

  function summaryNode(summary, applied) {
    const items = applied
      ? [["Рядків", summary.total], ["Створено лідів", summary.created], ["Доповнено наявних", summary.updated],
        ["Нових контактів", summary.contacts_added], ["Пропущено", summary.skipped], ["Помилок", summary.errors],
        ["З попередженнями", summary.warnings]]
      : [["Рядків", summary.total], ["Нових", summary.new], ["Уже є в базі", summary.duplicates],
        ["Повтори у файлі", summary.file_duplicates], ["Помилок", summary.errors], ["З попередженнями", summary.warnings]];
    return items.map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, PS.formatNumber(value || 0))));
  }

  function rowsNodes(rows) {
    return rows.map((row) => {
      const [label, tone] = ACTIONS[row.action] || [row.action, "muted"];
      const explain = [row.message, ...(row.warnings || [])].filter(Boolean);
      const lead = row.business_id || row.duplicate_of;
      return h("tr", {},
        h("td", {}, String(row.row)),
        h("td", {}, lead ? h("a", { href: `/leads/${lead}`, target: "_blank", rel: "noopener" }, row.name || "—") : (row.name || "—")),
        h("td", {}, h("span", { class: `badge badge--${tone}` }, label)),
        h("td", { class: "small" }, explain.length ? explain.map((text) => h("div", {}, text)) : h("span", { class: "muted" }, "—")));
    });
  }

  function showResult(data, applied) {
    els.stepPreview.hidden = false;
    els.resultTitle.textContent = applied ? "3. Результат імпорту" : "3. Попередній перегляд";
    els.summary.replaceChildren(...summaryNode(data.summary, applied));
    els.rows.replaceChildren(...rowsNodes(data.rows));
    els.rowsNote.textContent = !applied && data.summary.total > data.rows.length
      ? `Показано ${data.rows.length} з ${data.summary.total} рядків: спершу помилки, дублікати й попередження.` : "";
    els.applyWrap.hidden = applied;
    els.reportCsv.hidden = !applied;
    if (applied) els.reportCsv.href = `/api/imports/${data.batch.id}/report.csv`;
    els.apply.disabled = applied || !data.summary.total || data.summary.errors === data.summary.total;
    els.stepPreview.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function runPreview(event) {
    event.preventDefault();
    if (!batch) return;
    els.preview.disabled = true;
    try {
      previewed = request();
      const data = await PS.api(`/api/imports/${batch.id}/preview`, { method: "POST", body: JSON.stringify(previewed) });
      showResult(data, false);
    } catch (error) {
      previewed = null;
      PS.toast(error.message, "error");
    } finally {
      els.preview.disabled = false;
    }
  }

  async function runApply() {
    if (!batch || !previewed) return;
    if (!window.confirm("Імпортувати файл з такими налаштуваннями? Наявні ліди не перезаписуються.")) return;
    els.apply.disabled = true;
    try {
      const data = await PS.api(`/api/imports/${batch.id}/apply`, { method: "POST", body: JSON.stringify(previewed) });
      PS.toast(`Імпорт завершено: створено ${data.summary.created}`, "success");
      els.stepMap.hidden = true;
      showResult(data, true);
      batch = null;
      previewed = null;
      els.uploadForm.reset();
      loadHistory();
    } catch (error) {
      PS.toast(error.message, "error");
      els.apply.disabled = false;
    }
  }

  async function openBatch(item) {
    try {
      const data = await PS.api(`/api/imports/${item.id}`);
      if (data.batch.status === "APPLIED") {
        els.stepMap.hidden = true;
        showResult(data, true);
      } else {
        showBatch(data.batch);
      }
    } catch (error) {
      PS.toast(error.message, "error");
    }
  }

  async function discard() {
    if (!batch) return;
    try {
      await PS.api(`/api/imports/${batch.id}`, { method: "DELETE" });
    } catch (error) {
      PS.toast(error.message, "error");
    }
    batch = null;
    els.stepMap.hidden = true;
    els.stepPreview.hidden = true;
    els.uploadForm.reset();
    loadHistory();
  }

  async function loadHistory() {
    try {
      const items = await PS.api("/api/imports");
      els.history.replaceChildren(...(items.length ? items.map((item) => h("li", {},
        h("button", { type: "button", class: "btn btn--ghost btn--sm", onclick: () => openBatch(item) }, item.filename),
        h("span", { class: "muted small" }, ` ${fmt(item.applied_at || item.created_at)} · ${STATUS[item.status] || item.status}`,
          item.status === "APPLIED" ? ` · створено ${item.created_count}, доповнено ${item.updated_count}, дублікатів ${item.duplicate_count}, помилок ${item.error_count}` : ` · рядків ${item.total_rows}`)))
        : [h("li", { class: "muted" }, "Імпортів ще не було")]));
    } catch (error) {
      els.history.replaceChildren(h("li", { class: "muted" }, error.message));
    }
  }

  async function loadChoices() {
    try {
      const cats = await PS.api("/api/categories");
      cats.forEach((c) => els.category.append(h("option", { value: String(c.id) }, c.name_uk)));
    } catch (_) { /* ignore */ }
    if (document.body.dataset.stage11 === "on") {
      try {
        const tags = await PS.api("/api/crm/tags");
        tags.forEach((t) => els.tag.append(h("option", { value: String(t.id) }, t.name)));
      } catch (_) { /* ignore */ }
    }
  }

  els.uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = els.file.files && els.file.files[0];
    if (!file) { PS.toast("Обери файл CSV або XLSX", "error"); return; }
    const maxMb = Number(root.dataset.maxMb || 10);
    if (file.size > maxMb * 1024 * 1024) { PS.toast(`Файл завеликий (ліміт ${maxMb} МБ)`, "error"); return; }
    els.upload.disabled = true;
    try {
      showBatch(await uploadFile(file));
      loadHistory();
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      els.upload.disabled = false;
    }
  });
  els.options.addEventListener("submit", runPreview);
  els.options.addEventListener("change", (event) => {
    if (event.target.name === "duplicates") syncFillEmpty();
    invalidate();
  });
  els.apply.addEventListener("click", runApply);
  els.discard.addEventListener("click", discard);
  els.historyRefresh.addEventListener("click", loadHistory);

  loadChoices();
  loadHistory();
})();
