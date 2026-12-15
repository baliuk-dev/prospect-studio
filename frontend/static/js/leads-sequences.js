/* Leads list (stage 11.4): add the selected leads to a sequence of touches.
   Leads already in a sequence, with a stop status or "Do not contact" are skipped by the server. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const group = $("ld-bulk-seq-group");
  const select = $("ld-bulk-seq");
  const go = $("ld-bulk-seq-go");
  if (!group || !select || !go || !C || !C.meta.sequences) return;

  let ids = [];
  const refresh = () => { go.disabled = !ids.length || !select.value; };

  function summary(result) {
    const parts = [`Додано: ${PS.formatNumber(result.enrolled)}`];
    if (result.skipped_open) parts.push(`уже в послідовності: ${PS.formatNumber(result.skipped_open)}`);
    if (result.skipped_status) parts.push(`статус зупиняє: ${PS.formatNumber(result.skipped_status)}`);
    if (result.skipped_dnc) parts.push(`«Не контактувати»: ${PS.formatNumber(result.skipped_dnc)}`);
    if (result.skipped_missing) parts.push(`не знайдено: ${PS.formatNumber(result.skipped_missing)}`);
    return parts.join(" · ");
  }

  async function enroll() {
    const option = select.selectedOptions[0];
    if (!ids.length || !option || !select.value) return;
    const ok = await PS.confirm(`Додати ${PS.formatNumber(ids.length)} лід(ів) у «${option.textContent}»? Перший крок з'явиться в «Мій день».`,
      { title: "Додати в послідовність", confirmLabel: "Додати" });
    if (!ok) return;
    await C.busy(go, async () => {
      const result = await PS.api(`/api/sequences/${select.value}/enroll`, { method: "POST", body: JSON.stringify({ business_ids: ids }) });
      PS.toast(summary(result), result.enrolled ? "success" : "info");
    });
    refresh();
  }

  async function load() {
    let items = [];
    try {
      items = (await PS.api(`/api/sequences?tz_offset=${C.tzOffset()}`)).filter((s) => s.is_active);
    } catch (_) {
      return; /* the group stays hidden */
    }
    if (!items.length) return;
    PS.fill(select, h("option", { value: "" }, "Послідовність…"),
      items.map((s) => h("option", { value: s.id }, s.name)));
    group.hidden = false;
    refresh();
  }

  document.addEventListener("ps:leads-selection", (event) => { ids = (event.detail && event.detail.ids) || []; refresh(); });
  select.addEventListener("change", refresh);
  go.addEventListener("click", enroll);
  load();
})();
