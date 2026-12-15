/* «Публічні сторінки й відгуки» (stage 11.6): the public server, its address for clients,
   client feedback waiting for review and the list of published pages.
   Everything from the API goes into textContent / value only (PS.h). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const crm = PS.crm;
  const P = PS.publish;
  const $ = (id) => document.getElementById(id);

  const root = $("pb-root");
  if (!root || !P) return;

  const PAGE = 20;
  const REACTION_CLASS = { LIKE: "badge--success", CHANGES: "badge--warning", NO: "badge--danger" };
  const S = { status: "NEW", items: [], total: 0, offset: 0 };

  async function loadServer(refresh = false) {
    try {
      const [server, stored] = await Promise.all([
        PS.api(`/api/publishing/status${refresh ? "?refresh=true" : ""}`),
        PS.api("/api/publishing/settings"),
      ]);
      $("pb-server").replaceChildren(P.serverLine(server), P.addressNote(server),
        h("p", { class: "small faint" }, `Папка сторінок і відгуків: ${server.site_dir}`));
      const input = $("pb-base");
      if (document.activeElement !== input) input.value = stored.base_url || "";
      input.disabled = server.source === "env";
      $("pb-address-note").textContent = server.source === "env"
        ? "Адресу задано в .env (PUBLIC_DEMO_BASE_URL) — вона має пріоритет над цим полем."
        : "Порожньо — посилання відкриваються лише на цьому комп'ютері. Тунель запускай тільки до порту публічного сервера, ніколи — до порту PROSPECT STUDIO (див. README → «Публічні демо»).";
    } catch (error) {
      $("pb-server").replaceChildren(h("p", { class: "note note--warning" }, error.message));
    }
  }

  async function saveAddress(value) {
    await crm.busy(null, async () => {
      const saved = await PS.api("/api/publishing/settings", { method: "PUT", body: JSON.stringify({ base_url: value || null }) });
      $("pb-base").value = saved.base_url || "";
      PS.toast(saved.base_url ? "Адресу збережено: нові й наявні посилання використовують її" : "Адресу очищено", "success");
      await Promise.all([loadServer(true), loadList()]);
    });
  }

  /* ---------- feedback ---------- */

  function statusSelect(item) {
    const select = h("select", { "aria-label": "CRM-статус ліда" });
    select.append(h("option", { value: "" }, `Статус не змінювати (${crm.statusLabel(item.crm_status)})`));
    if (item.suggested_status) select.append(h("option", { value: item.suggested_status }, `Змінити на «${crm.statusLabel(item.suggested_status)}»`));
    return select;
  }

  function card(item) {
    const head = h("div", { class: "pb-fb__head" },
      h("span", { class: `badge ${REACTION_CLASS[item.reaction] || ""}` }, item.reaction_label),
      h("a", { href: `/leads/${item.business_id}`, class: "pb-fb__lead" }, item.business_name),
      item.demo_site_id ? h("a", { href: `/demo-studio/${item.demo_site_id}`, class: "small" }, item.demo_title || "демо") : h("span", { class: "small muted" }, "демо видалено"),
      h("span", { class: "small faint pb-fb__when" }, P.fmt(item.received_at)));
    const body = [head];
    if (item.comment) body.push(h("p", { class: "pb-fb__comment" }, item.comment));
    const who = [item.name, item.contact].filter(Boolean).join(" · ");
    if (who) body.push(h("p", { class: "small" }, `Від: ${who}`));
    const actions = h("div", { class: "pb-fb__actions" });
    if (item.status === "NEW") {
      const select = statusSelect(item);
      const accept = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, h("span", {}, "Прийняти в історію ліда"));
      accept.addEventListener("click", () => act(accept, `/api/feedback/${item.id}/accept`, { crm_status: select.value || null },
        "Відгук записано як вхідну відповідь ліда"));
      const spam = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Спам"));
      spam.addEventListener("click", () => act(spam, `/api/feedback/${item.id}/spam`, null, "Позначено як спам"));
      actions.append(select, accept, spam);
      body.push(h("p", { class: "small faint" }, "Після прийняття відгук стане вхідною відповіддю в історії ліда (канал «Інше») і зупинить його послідовності, як будь-яка відповідь."));
    } else if (item.status === "ACCEPTED") {
      actions.append(h("span", { class: "small" }, `Записано в історію ліда ${P.fmt(item.reviewed_at)}`), h("a", { class: "small", href: `/leads/${item.business_id}` }, "Відкрити лід"));
    } else {
      const restore = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text" }, h("span", {}, "Повернути в нові"));
      restore.addEventListener("click", () => act(restore, `/api/feedback/${item.id}/restore`, null, "Відгук повернуто в нові"));
      actions.append(restore);
    }
    body.push(actions);
    return h("article", { class: "pb-fb" }, ...body);
  }

  async function act(button, path, body, message) {
    await crm.busy(button, async () => {
      await PS.api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      PS.toast(message, "success");
      await loadFeedback();
    });
  }

  function renderFeedback() {
    const box = $("pb-feedback");
    if (!S.items.length) {
      const empty = { NEW: "Нових відгуків немає. Вони з'являються, коли клієнт залишає реакцію на опублікованій сторінці (сервер має бути запущений).",
        ACCEPTED: "Прийнятих відгуків ще немає.", SPAM: "Спаму немає." };
      box.replaceChildren(h("p", { class: "small muted" }, empty[S.status]));
    } else {
      box.replaceChildren(h("div", { class: "pb-fb-list" }, ...S.items.map(card)));
    }
    $("pb-more").hidden = S.items.length >= S.total;
  }

  async function loadFeedback(more = false) {
    try {
      const offset = more ? S.items.length : 0;
      const data = await PS.api(`/api/feedback?status=${S.status}&limit=${PAGE}&offset=${offset}`);
      S.items = more ? S.items.concat(data.items) : data.items;
      S.total = data.total;
      Object.entries(data.counts).forEach(([key, value]) => {
        const el = root.querySelector(`[data-count="${key}"]`);
        if (el) el.textContent = PS.formatNumber(value);
      });
      renderFeedback();
      if (data.imported) loadList();
    } catch (error) {
      $("pb-feedback").replaceChildren(h("p", { class: "note note--warning" }, error.message));
    }
  }

  /* ---------- published pages ---------- */

  async function loadList() {
    const box = $("pb-list");
    try {
      const data = await PS.api("/api/publishing/publications");
      if (!data.items.length) {
        box.replaceChildren(h("p", { class: "small muted" }, "Опублікованих сторінок немає. Опублікувати демо — у редакторі, вкладка «Для клієнта» → «Публічна сторінка»."));
        return;
      }
      box.replaceChildren(h("div", { class: "pb-pages" }, ...data.items.map((row) => h("article", { class: "pb-page" },
        h("div", { class: "pb-page__head" },
          h("a", { href: `/demo-studio/${row.demo_site_id}`, class: "pb-page__title" }, row.demo_title),
          h("a", { href: `/leads/${row.business_id}`, class: "small" }, row.business_name),
          row.outdated ? h("span", { class: "badge badge--warning" }, "є новіша версія") : "",
          row.feedback_enabled ? "" : h("span", { class: "badge" }, "без форми відгуку")),
        P.linkRow(row.url, `Посилання: ${row.demo_title}`),
        h("p", { class: "small muted" }, [`Опубліковано ${P.fmt(row.published_at)}`, `переглядів: ${P.num(row.views_count)}`,
          row.last_viewed_at ? `останній — ${P.fmt(row.last_viewed_at)}` : "",
          row.feedback_new ? `нових відгуків: ${P.num(row.feedback_new)}` : ""].filter(Boolean).join(" · "))))));
    } catch (error) {
      box.replaceChildren(h("p", { class: "note note--warning" }, error.message));
    }
  }

  $("pb-fb-tabs").addEventListener("click", (event) => {
    const button = event.target.closest("[data-status]");
    if (!button) return;
    S.status = button.dataset.status;
    $("pb-fb-tabs").querySelectorAll("[data-status]").forEach((el) => el.setAttribute("aria-pressed", String(el === button)));
    loadFeedback();
  });
  $("pb-more-btn").addEventListener("click", () => loadFeedback(true));
  $("pb-address").addEventListener("submit", (event) => {
    event.preventDefault();
    saveAddress($("pb-base").value.trim());
  });
  $("pb-base-clear").addEventListener("click", () => saveAddress(""));
  $("pb-refresh").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    await crm.busy(button, async () => {
      const result = await PS.api("/api/publishing/import", { method: "POST" });
      PS.toast(result.feedback ? `Нових відгуків: ${result.feedback}` : "Нових відгуків немає", "info");
      await Promise.all([loadServer(true), loadFeedback(), loadList()]);
    });
  });

  loadServer();
  loadFeedback();
  loadList();
})();
