/* "Пропозиції → Послуги й пакети" (stage 11.5): the catalog (services, packages, additional
   costs) and the settings of new proposals (exchange rates, tax, validity, default texts). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const S = PS.sales;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("sv-root");
  if (!root || !S.meta.ready) return;

  const form = $("sv-form");
  const settingsForm = $("sv-settings");
  const st = { items: [], current: null };

  /* ---------- catalog ---------- */

  function renderList() {
    $("sv-count").textContent = st.items.length ? ` · ${st.items.length}` : "";
    PS.fill($("sv-list"), st.items.length ? st.items.map((item) => h("li", {},
      h("button", { type: "button", class: `sq-item${item.is_active ? "" : " is-inactive"}`, "aria-current": String(Boolean(st.current && st.current.id === item.id)),
        onclick: () => edit(item) },
      h("span", { class: "sq-item__name" }, item.name),
      h("span", { class: "sq-item__meta" }, h("span", {}, item.kind_label), h("span", {}, item.price_label),
        item.is_active ? null : h("span", {}, "вимкнена"))))) : h("li", { class: "muted small" }, "Каталог порожній. Додай першу послугу."));
  }

  function syncKind() {
    $("sv-includes-wrap").hidden = form.elements.kind.value !== "PACKAGE";
  }

  function edit(item, focus = true) {
    st.current = item || null;
    const f = form.elements;
    $("sv-editor-title").textContent = item ? item.name : "Нова послуга";
    f.kind.value = item ? item.kind : "SERVICE";
    f.name.value = item ? item.name : "";
    f.description.value = item && item.description ? item.description : "";
    f.includes.value = item ? (item.includes || []).join("\n") : "";
    f.price.value = item ? S.moneyInput(item.price_minor) : "";
    f.currency.value = item ? item.currency : ((S.meta.settings && S.meta.settings.default_currency) || "UAH");
    f.billing.value = item ? item.billing : "ONE_TIME";
    f.unit.value = item ? item.unit : "послуга";
    f.position.value = item ? item.position : st.items.length;
    f.is_active.checked = item ? item.is_active : true;
    $("sv-delete").hidden = !item;
    syncKind();
    renderList();
    if (!item && focus) f.name.focus();
  }

  async function load(selectId) {
    try {
      st.items = await PS.api("/api/services");
    } catch (error) {
      PS.fill($("sv-list"), h("li", { class: "muted small" }, error.message));
      return;
    }
    const found = st.items.find((s) => s.id === selectId);
    if (found) st.current = found;
    renderList();
  }

  async function save(event) {
    event.preventDefault();
    const f = form.elements;
    const price = S.parseMoney(f.price.value);
    if (!f.name.value.trim()) { PS.toast("Вкажи назву послуги", "error"); return; }
    if (price === null) { PS.toast("Ціна: число на кшталт 8000 або 8 000,50", "error"); return; }
    const body = { kind: f.kind.value, name: f.name.value.trim(), description: f.description.value.trim() || null,
      includes: f.kind.value === "PACKAGE" ? f.includes.value.split("\n").map((x) => x.trim()).filter(Boolean).slice(0, 30) : [],
      price_minor: price, currency: f.currency.value, billing: f.billing.value, unit: f.unit.value.trim() || "послуга",
      position: Number(f.position.value) || 0, is_active: f.is_active.checked };
    await C.busy($("sv-save"), async () => {
      const saved = st.current ? await S.api(`/api/services/${st.current.id}`, "PATCH", body) : await S.api("/api/services", "POST", body);
      PS.toast("Послугу збережено", "success");
      await load(saved.id);
      edit(st.items.find((s) => s.id === saved.id) || saved);
    });
  }

  async function destroy() {
    if (!st.current) return;
    const ok = await PS.confirm(`Видалити «${st.current.name}» з каталогу? Наявні пропозиції не зміняться.`, { title: "Видалити послугу", confirmLabel: "Видалити", danger: true });
    if (!ok) return;
    await C.busy($("sv-delete"), async () => {
      await S.api(`/api/services/${st.current.id}`, "DELETE");
      st.current = null;
      await load();
      edit(null);
    });
  }

  /* ---------- settings ---------- */

  function fillSettings(data) {
    const f = settingsForm.elements;
    f.rate_usd.value = (data.rates && data.rates.USD ? data.rates.USD : "").replace(".", ",");
    f.rate_eur.value = (data.rates && data.rates.EUR ? data.rates.EUR : "").replace(".", ",");
    f.default_currency.value = data.default_currency;
    f.tax_mode.value = data.tax_mode;
    f.tax_label.value = data.tax_label;
    f.tax_rate.value = S.percentInput(data.tax_rate_bp);
    f.validity_days.value = data.validity_days;
    f.intro.value = data.intro || "";
    f.terms.value = data.terms || "";
  }

  async function saveSettings(event) {
    event.preventDefault();
    const f = settingsForm.elements;
    const rate = S.parsePercent(f.tax_rate.value || "0");
    if (rate === null || rate > 10000) { PS.toast("Ставка податку: від 0 до 100", "error"); return; }
    const body = { rates: { USD: f.rate_usd.value.trim(), EUR: f.rate_eur.value.trim() }, default_currency: f.default_currency.value,
      tax_mode: f.tax_mode.value, tax_label: f.tax_label.value.trim() || "ПДВ", tax_rate_bp: rate,
      validity_days: Number(f.validity_days.value) || 14, intro: f.intro.value, terms: f.terms.value };
    await C.busy($("sv-settings-save"), async () => {
      const saved = await S.api("/api/sales/settings", "PUT", body);
      S.meta.settings = saved;
      fillSettings(saved);
      PS.toast("Налаштування збережено", "success");
    });
  }

  const options = (items) => items.map((x) => h("option", { value: x.key }, x.label));
  PS.fill($("sv-kind"), options(S.meta.service_kinds || []));
  PS.fill($("sv-currency"), options(S.meta.currencies || []));
  PS.fill($("sv-default-currency"), options(S.meta.currencies || []));
  PS.fill($("sv-billing"), options(S.meta.billing || []));
  PS.fill($("sv-tax-mode"), options(S.meta.tax_modes || []));
  form.elements.kind.addEventListener("change", syncKind);
  form.addEventListener("submit", save);
  settingsForm.addEventListener("submit", saveSettings);
  $("sv-delete").addEventListener("click", destroy);
  const add = $("sv-new");
  if (add) add.addEventListener("click", () => edit(null));
  fillSettings(S.meta.settings || {});
  edit(null, false);
  load();
})();
