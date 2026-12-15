/* Settings → «Резервні копії» (stage 11.1): create, list, download, check, upload, restore, delete. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("bk-root");
  if (!root) return;
  const WORD = root.dataset.confirmWord;
  const els = {
    create: $("bk-create"), createGo: $("bk-create-go"), info: $("bk-info"), upload: $("bk-upload"),
    uploadGo: $("bk-upload-go"), rows: $("bk-rows"), count: $("bk-count"), total: $("bk-total"),
    dialog: $("bk-restore-dialog"), form: $("bk-restore-form"), lead: $("bk-restore-lead"), check: $("bk-restore-check"),
    go: $("bk-restore-go"), progress: $("bk-restore-progress"),
  };
  const COUNT_LABELS = [["leads", "лідів"], ["contacts", "контактів"], ["interactions", "взаємодій"],
    ["reminders", "нагадувань"], ["demo_sites", "демо-сайтів"], ["tags", "міток"]];
  const KIND_TONE = { manual: "success", daily: "muted", "pre-migration": "warning", "pre-restore": "warning", uploaded: "muted" };

  let items = [];
  let target = null;
  let restoring = false;
  const url = (name, action) => `/api/backups/${encodeURIComponent(name)}${action ? `/${action}` : ""}`;
  const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString("uk-UA", { dateStyle: "medium", timeStyle: "short" }) : "—");
  const countsText = (counts) => COUNT_LABELS.filter(([key]) => Number.isInteger(counts[key]))
    .map(([key, label]) => `${PS.formatNumber(counts[key])} ${label}`).join(" · ") || "—";

  /* ----- list ----- */
  function fact(label, value) {
    return h("div", { class: "facts__row" }, h("dt", {}, label), h("dd", {}, value));
  }

  function renderInfo(list) {
    const keep = list.keep || {};
    PS.fill(els.info,
      fact("Щоденна копія", list.auto
        ? h("span", { class: "badge badge--success" }, `увімкнено · кожні ${list.interval_hours} год`)
        : h("span", { class: "badge badge--warning" }, "вимкнено (BACKUP_AUTO=false)")),
      fact("Перед оновленням бази", list.before_migration
        ? h("span", { class: "badge badge--success" }, "увімкнено") : h("span", { class: "badge badge--warning" }, "вимкнено")),
      fact("Зберігаються", `${keep.daily ?? "—"} щоденних · ${keep["pre-migration"] ?? "—"} перед оновленням · ${keep["pre-restore"] ?? "—"} перед відновленням`),
      fact("Фото демо-сайтів", list.include_uploads ? "у копії" : "без фото"),
      fact("Версія бази", `${list.current_revision || "—"}${list.head_revision && list.current_revision !== list.head_revision ? ` (поточна версія застосунку: ${list.head_revision})` : ""}`),
      fact("Папка", h("span", { class: "path" }, list.directory)),
      list.last_auto_error ? fact("Помилка автокопії", h("span", { class: "badge badge--danger", title: list.last_auto_error }, list.last_auto_error.slice(0, 80))) : null);
  }

  function row(item) {
    const download = h("a", { class: "btn btn--ghost btn--sm btn--text", href: url(item.name, "download"), download: item.name }, h("span", {}, "Завантажити"));
    const check = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Перевірити"));
    check.addEventListener("click", () => C.busy(check, async () => {
      const result = await PS.api(url(item.name, "check"));
      PS.toast(`Копія в порядку: ${countsText(result.counts)}${result.needs_upgrade ? " · старіша версія, буде оновлена під час відновлення" : ""}`, "success");
    }));
    const restore = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger", onclick: () => openRestore(item) }, h("span", {}, "Відновити"));
    const remove = h("button", { type: "button", class: "ld-icon-btn btn--danger", title: "Видалити копію", "aria-label": `Видалити ${item.name}` }, C.icon("trash"));
    remove.addEventListener("click", () => removeBackup(item, remove));
    return h("tr", {},
      h("td", {}, h("strong", { title: item.name }, fmtDate(item.created_at)),
        h("span", { class: "ld-faint" }, item.created_at ? C.relative(item.created_at) : item.name)),
      h("td", {}, h("span", { class: `badge badge--${KIND_TONE[item.kind] || "muted"}` }, item.kind_label),
        item.note ? h("span", { class: "ld-faint bk-note" }, item.note) : null),
      h("td", {}, h("span", { class: "small" }, countsText(item.counts)),
        h("span", { class: "ld-faint" }, item.uploads_included ? `з фото (${PS.formatNumber(item.uploads_files)} файлів)` : "без фото")),
      h("td", { class: "small" }, PS.formatSize(item.size)),
      h("td", { class: "small" }, item.app_version || "—", h("span", { class: "ld-faint" }, item.alembic_revision ? `база ${item.alembic_revision}` : "")),
      h("td", {}, h("div", { class: "bk-actions" }, download, check, restore, remove)));
  }

  async function load() {
    try {
      const list = await PS.api("/api/backups");
      items = list.items;
      renderInfo(list);
      els.count.textContent = items.length ? String(items.length) : "";
      els.total.textContent = items.length ? `разом ${PS.formatSize(list.total_size)}` : "";
      els.rows.replaceChildren(...(items.length ? items.map(row)
        : [h("tr", {}, h("td", { colspan: 6, class: "muted" }, "Копій ще немає. Створи першу кнопкою «Створити копію» — далі вони з'являтимуться автоматично."))]));
    } catch (error) {
      els.rows.replaceChildren(h("tr", {}, h("td", { colspan: 6, class: "muted" }, error.message)));
    }
  }

  /* ----- create, upload, delete ----- */
  async function create(event) {
    event.preventDefault();
    const form = els.create.elements;
    const label = els.createGo.querySelector("span");
    label.textContent = "Створюється…";
    await C.busy(els.createGo, async () => {
      const item = await PS.api("/api/backups", { method: "POST", body: JSON.stringify({
        note: form.note.value.trim(), include_uploads: form.include_uploads.checked }) });
      form.note.value = "";
      PS.toast(`Копію створено (${PS.formatSize(item.size)}): ${countsText(item.counts)}`, "success");
      await load();
    });
    label.textContent = "Створити копію";
  }

  async function upload(event) {
    event.preventDefault();
    const input = els.upload.elements.file;
    const file = input.files && input.files[0];
    if (!file) { PS.toast("Обери ZIP-файл копії", "error"); return; }
    const body = new FormData();
    body.append("file", file);
    await C.busy(els.uploadGo, async () => {
      const response = await fetch("/api/backups/upload", { method: "POST", body, headers: { Accept: "application/json" } });
      let payload = null;
      try { payload = await response.json(); } catch (_) { /* not JSON */ }
      if (!response.ok) {
        throw new Error((payload && payload.error && payload.error.message) || `Помилка завантаження (${response.status})`);
      }
      input.value = "";
      PS.toast(`Копію перевірено й додано: ${countsText(payload.counts)}`, "success");
      await load();
    });
  }

  async function removeBackup(item, button) {
    if (!(await PS.confirm(`Копію від ${fmtDate(item.created_at)} (${item.kind_label.toLowerCase()}) буде видалено з диска. Робоча база не зміниться.`,
      { title: "Видалити копію?", confirmLabel: "Видалити", danger: true }))) return;
    await C.busy(button, async () => {
      await PS.api(url(item.name), { method: "DELETE" });
      PS.toast("Копію видалено", "success");
      await load();
    });
  }

  /* ----- restore ----- */
  async function openRestore(item) {
    target = item;
    els.form.reset();
    els.go.disabled = true;
    els.progress.textContent = "";
    els.lead.textContent = `Копія від ${fmtDate(item.created_at)} · ${item.kind_label}${item.note ? ` · ${item.note}` : ""}`;
    els.check.replaceChildren(h("p", { class: "muted small" }, "Перевірка копії…"));
    els.dialog.showModal();
    els.form.elements.confirm.focus();
    try {
      const result = await PS.api(url(item.name, "check"));
      if (target !== item) return;
      target.checked = true;
      PS.fill(els.check,
        h("p", { class: "note" }, `У копії: ${countsText(result.counts)}${result.uploads_included ? " · з фото" : " · без фото (поточні фото залишаться)"}`),
        result.needs_upgrade ? h("p", { class: "note note--warning" },
          `Копія зі старішої версії (база ${result.alembic_revision}): після відновлення її буде автоматично оновлено до поточної версії.`) : null);
    } catch (error) {
      target.checked = false;
      els.check.replaceChildren(h("p", { class: "note note--warning" }, `Цю копію не можна відновити: ${error.message}`));
    }
    syncGo();
  }

  function syncGo() {
    const typed = els.form.elements.confirm.value.trim().toLocaleUpperCase("uk");
    els.go.disabled = restoring || !target || !target.checked || typed !== WORD;
  }

  async function restore(event) {
    event.preventDefault();
    syncGo();
    if (els.go.disabled || !target) return;
    restoring = true;
    syncGo();
    els.progress.textContent = "Відновлення… Не закривай сторінку: це займе від кількох секунд до хвилини.";
    try {
      const result = await PS.api(url(target.name, "restore"), { method: "POST",
        body: JSON.stringify({ confirm: els.form.elements.confirm.value.trim() }) });
      els.progress.textContent = `Готово. Попередній стан збережено копією «${result.pre_restore.kind_label}»${result.upgraded ? "; базу оновлено до поточної версії" : ""}. Сторінка перезавантажиться.`;
      PS.toast("Копію відновлено", "success");
      window.setTimeout(() => window.location.reload(), 1800);
    } catch (error) {
      restoring = false;
      els.progress.textContent = error.message;
      PS.toast(error.message, "error");
      syncGo();
      load();
    }
  }

  els.create.addEventListener("submit", create);
  els.upload.addEventListener("submit", upload);
  els.form.addEventListener("submit", restore);
  els.form.elements.confirm.addEventListener("input", syncGo);
  els.dialog.querySelector("[data-close]").addEventListener("click", () => { if (!restoring) els.dialog.close(); });
  els.dialog.addEventListener("cancel", (event) => { if (restoring) event.preventDefault(); });
  load();
})();
