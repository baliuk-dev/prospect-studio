/* Public demos (stage 11.6): the "Публічна сторінка" group of the demo editor's client tab
   and helpers shared with the page «Публічні сторінки й відгуки».

   The page is published from the SAVED demo by the app into the folder of the separate
   public server; this script only calls the app's API. User data goes into textContent /
   value only (PS.h).
   Stage 12.2: «Надіслати клієнту» opens the lead card's «Зв'язатися» with the template
   «Демо-сайт готовий» and this demo's client link (nothing is sent by the app); it is
   active only when the link is one a client can open (never a localhost address). */
(() => {
  "use strict";

  const PS = window.PS;
  const h = PS.h;
  const crm = PS.crm;
  const D = PS.demo;

  const icon = (name, size = 14) => (D ? D.icon(name, size) : null);
  const fmt = (iso) => crm.fmtDateTime(iso);
  const num = (value) => PS.formatNumber(value || 0);

  async function copy(text, input) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        PS.toast("Посилання скопійовано", "success");
        return;
      }
    } catch (_) { /* fall back to selecting the field */ }
    if (input) { input.focus(); input.select(); }
    let copied = false;
    try { copied = document.execCommand("copy"); } catch (_) { copied = false; }
    PS.toast(copied ? "Посилання скопійовано" : "Не вдалося скопіювати автоматично: посилання виділено, натисни Ctrl+C", copied ? "success" : "info");
  }

  function linkRow(url, label) {
    const input = h("input", { type: "text", readonly: true, class: "pb-url", "aria-label": label });
    input.value = url;
    input.addEventListener("focus", () => input.select());
    const copyBtn = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text" }, icon("copy"), h("span", {}, "Скопіювати"));
    copyBtn.addEventListener("click", () => copy(url, input));
    const open = h("a", { class: "btn btn--ghost btn--sm btn--text", href: url, target: "_blank", rel: "noopener noreferrer" }, icon("external"), h("span", {}, "Відкрити"));
    return h("div", { class: "pb-link" }, input, h("div", { class: "pb-link__actions" }, copyBtn, open));
  }

  function serverLine(server) {
    const on = server.running;
    return h("p", { class: `pb-state small${on ? " is-on" : ""}` }, h("span", { class: "pb-dot", "aria-hidden": "true" }),
      h("span", {}, on ? `Публічний сервер працює: ${server.local_address}`
        : `Публічний сервер не запущено (${server.local_address}). Запусти run_public.bat або команду ${server.command}`));
  }

  function addressNote(server) {
    if (server.source === "env") return h("p", { class: "small faint" }, `Адреса для клієнтів — з PUBLIC_DEMO_BASE_URL: ${server.base_url}`);
    if (server.source === "settings") return h("p", { class: "small faint" }, `Адреса для клієнтів: ${server.base_url}. Змінити її — на сторінці «Публічні сторінки й відгуки».`);
    return h("p", { class: "note pb-note" }, "Поки що посилання відкривається лише на цьому комп'ютері. Щоб його відкрив клієнт, запусти тунель тільки до публічного сервера (не до PROSPECT STUDIO!) і впиши його адресу на сторінці «Публічні сторінки й відгуки» — інструкція в README, розділ «Публічні демо».");
  }

  /* «Надіслати клієнту»: the lead card, the demo template, the real client link. */
  function sendHref(d) {
    const demoId = Number(d.demo_site_id);
    const leadId = Number(d.business_id);
    if (!Number.isInteger(demoId) || !Number.isInteger(leadId) || demoId <= 0 || leadId <= 0) return null;
    return `/leads/${leadId}?intent=demo_ready&demo=${demoId}#cm-connect`;
  }

  function sendBlock(d, republish) {
    const link = d.client_link;
    const href = sendHref(d);
    const ready = Boolean(link && link.state === "ready" && link.url && href);
    const parts = [h("h4", { class: "pb-send__title" }, "Надіслати клієнту")];
    if (ready && link.outdated) {
      /* The page would show the previous version: no sending until the publication is updated. */
      const update = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", id: "pb-send-update" }, h("span", {}, "Оновити публікацію"));
      update.addEventListener("click", () => republish(update));
      const why = "Публікація застаріла: демо змінено після публікації, і клієнт побачить попередню версію. Спершу онови публікацію.";
      parts.push(h("p", { class: "small" }, h("span", { class: "muted" }, `${link.label}: `), h("span", { class: "pb-send__url" }, link.url)),
        h("p", { class: "note note--warning pb-note pb-send__why" }, why),
        h("div", { class: "de-row" }, update,
          h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", id: "pb-send", disabled: true, title: why }, h("span", {}, "Надіслати клієнту"))));
    } else if (ready) {
      parts.push(h("p", { class: "small" }, h("span", { class: "muted" }, `${link.label}: `), h("span", { class: "pb-send__url" }, link.url)));
      parts.push(h("div", { class: "de-row" },
        h("a", { class: "btn btn--primary btn--sm btn--text", id: "pb-send", href, title: "Картка ліда: шаблон «Демо-сайт готовий» із цим посиланням, текст можна переглянути й змінити" },
          icon("external"), h("span", {}, "Надіслати клієнту"))),
      h("p", { class: "small faint" }, "Відкриється картка ліда з шаблоном «Демо-сайт готовий» і цим посиланням. Застосунок нічого не надсилає сам: текст видно перед відкриттям месенджера."));
    } else {
      const why = !href ? "Демо не прив'язане до ліда."
        : (link && link.hint) || (link && link.state === "local_only"
          ? "Посилання відкривається лише на цьому комп'ютері: клієнту його надсилати не можна."
          : "Спершу опублікуй демо: клієнту потрібне посилання, яке він зможе відкрити.");
      parts.push(h("div", { class: "de-row" },
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", id: "pb-send", disabled: true, title: why }, h("span", {}, "Надіслати клієнту"))),
      h("p", { class: "small muted pb-send__why" }, why));
    }
    return h("div", { class: "pb-send", id: "pb-send-box" }, ...parts);
  }

  /* The editor block. opts: { api, dirty(), save() } */
  function block(opts) {
    const box = h("div", { class: "pb-block", "aria-live": "polite" }, h("p", { class: "small muted" }, "Завантаження…"));
    const S = { data: null, error: "" };

    async function load() {
      try {
        S.data = await PS.api(`${opts.api}/publication`);
        S.error = "";
      } catch (error) {
        S.data = null;
        S.error = error.message;
      }
      render();
    }

    async function ensureSaved(question) {
      if (!opts.dirty || !opts.dirty()) return true;
      const ok = await PS.confirm(question, { title: "Публічна сторінка", confirmLabel: "Зберегти й продовжити" });
      return ok && (await opts.save());
    }

    async function act(button, method, body, message) {
      await crm.busy(button, async () => {
        S.data = await PS.api(`${opts.api}/publication`, { method, body: body ? JSON.stringify(body) : undefined });
        render();
        PS.toast(message, "success");
      });
    }

    function render() {
      const d = S.data;
      if (!d) { box.replaceChildren(h("p", { class: "small muted" }, S.error || "Завантаження…")); return; }
      const parts = [];
      const on = d.state === "published";
      const status = on ? `Опубліковано ${fmt(d.published_at)} · оновлено ${fmt(d.updated_at)}`
        : d.state === "unpublished" ? `Знято з публікації ${fmt(d.unpublished_at)}` : "Ще не опубліковано";
      parts.push(h("p", { class: `pb-state small${on ? " is-on" : ""}` }, h("span", { class: "pb-dot", "aria-hidden": "true" }), h("span", {}, status)));
      if (d.blocked_reason) parts.push(h("p", { class: "note note--warning pb-note" }, d.blocked_reason));
      const feedback = h("input", { type: "checkbox", checked: d.state === "none" ? true : d.feedback_enabled });
      const feedbackLabel = h("label", { class: "check small" }, feedback, h("span", {}, "Форма відгуку на сторінці (реакція й короткий коментар)"));
      if (on) {
        parts.push(linkRow(d.url, "Посилання на публічну сторінку"));
        if (d.outdated) parts.push(h("p", { class: "note note--warning pb-note" }, "Демо змінено після публікації: клієнт бачить попередню версію. Натисни «Оновити публікацію»."));
        if (!d.files_present) parts.push(h("p", { class: "note note--warning pb-note" }, "Файлів сторінки немає в папці публічного сервера (наприклад, після відновлення копії). Натисни «Оновити публікацію»."));
        const stats = [`Переглядів: ${num(d.views_count)}`];
        if (d.last_viewed_at) stats.push(`останній — ${fmt(d.last_viewed_at)}`);
        stats.push(`відгуків: ${num(d.feedback_total)}${d.feedback_new ? ` (нових: ${num(d.feedback_new)})` : ""}`);
        parts.push(h("p", { class: "small" }, stats.join(" · "), " ", h("a", { href: "/demo-studio/public" }, "Відгуки")));
        feedback.addEventListener("change", () => act(feedback, "PATCH", { feedback_enabled: feedback.checked },
          feedback.checked ? "Форму відгуку увімкнено" : "Форму відгуку вимкнено"));
      }
      parts.push(feedbackLabel);
      const actions = h("div", { class: "de-row pb-actions" });
      const publish = h("button", { type: "button", class: "btn btn--primary btn--sm btn--text", disabled: d.blocked_reason ? true : null },
        icon(on ? "refresh" : "link"), h("span", {}, on ? "Оновити публікацію" : "Опублікувати"));
      publish.addEventListener("click", async () => {
        if (!(await ensureSaved("Публікується збережена версія демо. Зберегти поточні зміни й продовжити?"))) return;
        act(publish, "POST", { feedback_enabled: feedback.checked }, on ? "Публічну сторінку оновлено" : "Демо опубліковано");
      });
      actions.append(publish);
      if (on) {
        const remove = h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text btn--danger" }, h("span", {}, "Зняти з публікації"));
        remove.addEventListener("click", async () => {
          const ok = await PS.confirm("Сторінку буде видалено з публічного сервера одразу. Якщо опублікувати знову, з'явиться нове посилання (старе не повернеться).",
            { title: "Зняти з публікації", confirmLabel: "Зняти", danger: true });
          if (ok) act(remove, "DELETE", null, "Демо знято з публікації");
        });
        actions.append(remove);
      }
      parts.push(actions);
      parts.push(sendBlock(d, async (button) => {
        if (!(await ensureSaved("Публікується збережена версія демо. Зберегти поточні зміни й продовжити?"))) return;
        act(button, "POST", { feedback_enabled: feedback.checked }, "Публічну сторінку оновлено");
      }));
      parts.push(serverLine(d.server), addressNote(d.server));
      parts.push(h("p", { class: "small faint" }, "Окремий публічний сервер показує лише статичну копію збереженого демо: без CRM, API застосунку й внутрішніх даних. Сторінку не індексують пошукові системи."));
      if (opts.dirty && opts.dirty()) parts.push(h("p", { class: "note note--warning pb-note" }, "Є незбережені зміни: на публічній сторінці їх не буде, доки не збережеш демо й не оновиш публікацію."));
      box.replaceChildren(...parts);
    }

    load();
    return { element: box, reload: load, render };
  }

  PS.publish = { block, copy, linkRow, serverLine, addressNote, fmt, num };
})();
