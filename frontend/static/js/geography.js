/* Geography page: dictionary stats, KATOTTG import. (UX sandbox: the picker demo was removed from
   the page; the picker is used in Lead Finder and Campaigns.) */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;

  const statsBox = document.getElementById("geo-stats");
  const form = document.getElementById("geo-import-form");
  const fileInput = document.getElementById("geo-file");
  const labelInput = document.getElementById("geo-label");
  const dryInput = document.getElementById("geo-dry");
  const forceInput = document.getElementById("geo-force");
  const submit = document.getElementById("geo-submit");
  const statusText = document.getElementById("geo-status");
  const reportCard = document.getElementById("geo-report");
  const reportBody = document.getElementById("geo-report-body");

  const dash = (value) => (value === null || value === undefined ? "—" : PS.formatNumber(value));

  function renderStats(stats) {
    statsBox.replaceChildren();
    if (!stats.loaded) {
      statsBox.append(
        h(
          "p",
          { class: "note note--warning" },
          "Довідник ще не завантажено. Імпортуй файл КАТОТТГ у формі поруч."
        )
      );
      return;
    }

    statsBox.append(
      h("div", { class: "kpi__value" }, PS.formatNumber(stats.total_active)),
      h("p", { class: "muted small" }, "активних об'єктів у довіднику")
    );

    const list = h("dl", { class: "facts" });
    stats.by_level.forEach((item) => {
      list.append(
        h("div", { class: "facts__row" }, h("dt", {}, item.label), h("dd", {}, PS.formatNumber(item.count)))
      );
    });
    if (stats.inactive) {
      list.append(
        h("div", { class: "facts__row" }, h("dt", {}, "Вимкнені"), h("dd", {}, PS.formatNumber(stats.inactive)))
      );
    }
    statsBox.append(list);

    if (stats.last_import) {
      const info = stats.last_import;
      const date = info.imported_at ? new Date(info.imported_at).toLocaleString("uk-UA") : "—";
      const label = info.label ? ` · ${info.label}` : "";
      statsBox.append(
        h("p", { class: "muted small" }, `Останній імпорт: ${date} · ${info.filename}${label}`)
      );
    }
  }

  async function loadStats() {
    try {
      renderStats(await PS.api("/api/geo/stats"));
    } catch (error) {
      statsBox.replaceChildren(h("p", { class: "note note--warning" }, error.message));
    }
  }

  function cell(value, label) {
    return h("div", { class: "report-cell" }, h("strong", {}, dash(value)), h("span", {}, label));
  }

  function renderReport(report) {
    const title = report.dry_run ? "Перевірка файла (у базу нічого не записано)" : "Імпорт завершено";
    const parts = [
      h("p", { class: "muted small" }, `${title} · ${report.filename}`),
      h(
        "div",
        { class: "report-grid" },
        cell(report.rows_read, "рядків прочитано"),
        cell(report.places_in_file, "об'єктів у файлі"),
        cell(report.created, "створено"),
        cell(report.updated, "оновлено"),
        cell(report.unchanged, "без змін"),
        cell(report.deactivated, "вимкнено"),
        cell(report.reactivated, "повернуто"),
        cell(report.skipped_rows, "пропущено рядків"),
        cell(report.duplicates, "дублікатів у файлі"),
        cell(report.orphans, "без батьківського рівня")
      ),
    ];

    const levels = h("dl", { class: "facts" });
    report.by_level.forEach((item) => {
      levels.append(
        h("div", { class: "facts__row" }, h("dt", {}, item.label), h("dd", {}, PS.formatNumber(item.count)))
      );
    });
    parts.push(levels);

    if (report.warnings.length) {
      parts.push(
        h("p", { class: "muted small" }, "Попередження:"),
        h("ul", { class: "warnings" }, report.warnings.map((text) => h("li", {}, text)))
      );
    }

    reportBody.replaceChildren(...parts);
    reportCard.hidden = false;
    reportCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const file = fileInput.files[0];
    if (!file) {
      PS.toast("Обери файл .xlsx або .csv", "error");
      return;
    }

    const data = new FormData();
    data.append("file", file);
    if (labelInput.value.trim()) data.append("label", labelInput.value.trim());
    data.append("dry_run", dryInput.checked ? "true" : "false");
    data.append("force", forceInput.checked ? "true" : "false");

    submit.disabled = true;
    submit.classList.add("is-loading");
    statusText.textContent = "Обробка файла. Це може тривати до хвилини…";

    try {
      const report = await PS.api("/api/geo/import", {
        method: "POST",
        body: data,
        headers: { Accept: "application/json" },
      });
      renderReport(report);
      PS.toast(report.dry_run ? "Файл перевірено" : "Довідник оновлено", "success");
      if (!report.dry_run) {
        await loadStats();
      }
    } catch (error) {
      PS.toast(error.message, "error");
    } finally {
      submit.disabled = false;
      submit.classList.remove("is-loading");
      statusText.textContent = "";
    }
  });

  loadStats();
})();

