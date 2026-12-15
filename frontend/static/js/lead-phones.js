/* Lead card (stage 12.4): «Цей телефон також є в інших лідах».
   GET /api/crm/leads/{id}/phone-matches lists the other live leads with the same phone (name,
   city, CRM status). Nothing is merged by itself: «Об'єднати…» opens a dialog where the person
   chooses the lead that stays (the existing duplicates mechanism merges it after the
   confirmation); «Це різні бізнеси» marks the pair as different. */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const C = PS.crm;
  const $ = (id) => document.getElementById(id);
  const root = $("lc-root");
  const box = $("lc-phone-matches");
  const alert = $("lc-phone-alert");
  if (!root || !box) return;

  const leadId = Number(root.dataset.businessId);
  let lead = null;
  let requestId = 0;
  let phonesKey = null;

  const place = (item) => [item.city_name, item.address].filter(Boolean).join(", ");

  function mergeDialog(match) {
    return new Promise((resolve) => {
      const other = match.lead;
      const option = (id, title, sub) => h("label", { class: "wf-keep" },
        h("input", { type: "radio", name: "keep", value: String(id), checked: id === leadId ? true : null }),
        h("span", {}, h("strong", {}, title), sub ? h("span", { class: "muted small" }, sub) : null));
      const ok = h("button", { type: "submit", class: "btn btn--primary btn--text" }, h("span", {}, "Об'єднати"));
      const cancel = h("button", { type: "button", class: "btn btn--ghost btn--text" }, h("span", {}, "Скасувати"));
      const form = h("form", { class: "form wf-merge", method: "dialog" },
        h("h2", {}, "Об'єднати лідів зі спільним телефоном?"),
        h("p", { class: "dialog__lead" }, `Спільний телефон: ${match.phones.join(", ")}. Обери, який лід залишиться.`),
        h("fieldset", { class: "wf-keep-list" }, h("legend", { class: "small muted" }, "Залишити"),
          option(leadId, `${lead ? lead.name : `Лід #${leadId}`} (ця картка)`, lead ? [lead.city_name, C.statusLabel(lead.crm_status)].filter(Boolean).join(" · ") : null),
          option(other.id, other.name, [place(other), other.crm_status_label].filter(Boolean).join(" · "))),
        h("p", { class: "small" }, "До ліда, що залишиться, перейдуть контакти, джерела, нотатки й взаємодії, нагадування, мітки, демо, угоди й пропозиції іншого. «Не контактувати» з будь-якого боку збережеться. Інший лід зникне зі списку; скасувати об'єднання кнопкою не можна."),
        h("div", { class: "form__actions" }, ok, cancel));
      const dialog = h("dialog", { class: "dialog", "data-merge": "" }, form);
      let answer = null;
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        const chosen = form.querySelector("input[name='keep']:checked");
        answer = chosen ? Number(chosen.value) : null;
        dialog.close();
      });
      cancel.addEventListener("click", () => dialog.close());
      dialog.addEventListener("close", () => { dialog.remove(); resolve(answer); });
      document.body.append(dialog);
      dialog.showModal();
      ok.focus();
    });
  }

  async function merge(match, button) {
    const keep = await mergeDialog(match);
    if (!keep) return;
    await C.busy(button, async () => {
      const result = await PS.api(`/api/crm/leads/${leadId}/phone-matches/${match.lead.id}/merge`,
        { method: "POST", body: JSON.stringify({ keep_id: keep }) });
      PS.toast("Лідів об'єднано", "success");
      if (result.kept_business_id !== leadId) {
        location.assign(`/leads/${result.kept_business_id}`);
        return;
      }
      phonesKey = null;  // the same phones, other matches: reload them with the card
      document.dispatchEvent(new CustomEvent("ps:lead-changed"));
    });
  }

  async function different(match, button) {
    await C.busy(button, async () => {
      await PS.api(`/api/crm/leads/${leadId}/phone-matches/${match.lead.id}/different`, { method: "POST" });
      PS.toast("Позначено: це різні бізнеси", "success");
      await load(true);
    });
  }

  function matchItem(match) {
    const other = match.lead;
    const rejected = match.candidate_status === "REJECTED";
    const actions = [h("a", { class: "btn btn--ghost btn--sm btn--text", href: `/leads/${other.id}` }, h("span", {}, "Відкрити"))];
    const mergeBtn = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => merge(match, mergeBtn) }, h("span", {}, "Об'єднати…"));
    actions.push(mergeBtn);
    if (!rejected) {
      const diffBtn = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => different(match, diffBtn) }, h("span", {}, "Це різні бізнеси"));
      actions.push(diffBtn);
    }
    return h("li", { class: `wf-match${rejected ? " is-rejected" : ""}`, "data-id": other.id },
      h("div", { class: "wf-match__main" },
        h("a", { class: "wf-match__name", href: `/leads/${other.id}` }, other.name),
        h("span", { class: "small muted" }, [place(other), other.category_name].filter(Boolean).join(" · ") || "Місто не вказано"),
        h("span", { class: "wf-match__meta" }, C.statusBadge(other.crm_status),
          rejected ? h("span", { class: "small muted" }, "Позначено як різні бізнеси") : null,
          match.candidate_status === "PENDING" ? h("span", { class: "small muted" }, "Є в «Можливих дублікатах»") : null)),
      h("div", { class: "wf-match__actions" }, actions));
  }

  /* A short warning next to the phone at the top of the card: the full block is lower, in
     «Контакти»; the warning opens it and scrolls there. Pairs marked «різні бізнеси» do not
     raise it again. */
  function showAlert(pending) {
    if (!alert) return;
    alert.hidden = pending === 0;
    if (!pending) { alert.replaceChildren(); return; }
    alert.replaceChildren(C.icon("phone", 14), h("span", {},
      `Цей телефон також є ще в ${pending} ${pending === 1 ? "іншому ліді" : "інших лідах"} — переглянути`));
  }
  if (alert) {
    alert.addEventListener("click", () => {
      const fold = box.querySelector("details");
      if (fold) fold.open = true;
      box.scrollIntoView({ behavior: PS.animationsOn() ? "smooth" : "auto", block: "start" });
      const summary = box.querySelector("summary");
      if (summary) summary.focus({ preventScroll: true });
    });
  }

  function render(data) {
    if (!data.matches.length) { box.hidden = true; box.replaceChildren(); showAlert(0); return; }
    const pending = data.matches.filter((m) => m.candidate_status !== "REJECTED").length;
    showAlert(pending);
    box.hidden = false;
    PS.fill(box,
      h("details", { class: "wf-phones__fold", open: pending ? true : null },
        h("summary", { class: "wf-phones__title" },
          h("strong", {}, "Цей телефон також є в інших лідах"), " ",
          h("span", { class: "lc-count" }, data.total > data.matches.length ? `${data.matches.length} з ${data.total}` : String(data.total))),
        h("ul", { class: "wf-matches" }, data.matches.map(matchItem)),
        h("p", { class: "muted small" }, "Нічого не об'єднується автоматично: перевір картки й обери дію.")));
  }

  async function load(force = false) {
    const phones = lead ? (lead.contacts || []).filter((c) => c.type === "PHONE").map((c) => c.value_normalized || c.value).join("|") : "";
    if (!force && phones === phonesKey) return;
    phonesKey = phones;
    if (!phones) { box.hidden = true; box.replaceChildren(); showAlert(0); return; }
    const id = ++requestId;
    box.setAttribute("aria-busy", "true");
    try {
      const data = await PS.api(`/api/crm/leads/${leadId}/phone-matches`);
      if (id === requestId) render(data);
    } catch (error) {
      if (id !== requestId) return;
      box.hidden = false;
      PS.fill(box, h("p", { class: "muted small" }, `Не вдалося перевірити телефон в інших лідах: ${error.message}`),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => load(true) }, h("span", {}, "Спробувати ще раз")));
    } finally {
      if (id === requestId) box.removeAttribute("aria-busy");
    }
  }

  document.addEventListener("ps:lead-loaded", (event) => { lead = event.detail; load(); });
})();
