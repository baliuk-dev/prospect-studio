/* Ctrl+K quick search and the saved views in the sidebar (stage 11.1).
   Works on every page: leads by name / phone / e-mail, saved views, tags, pages and common actions.
   Elements are built with textContent only (no innerHTML). */
(() => {
  "use strict";

  const PS = window.PS;
  if (!PS) return;

  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    Object.entries(props || {}).forEach(([name, value]) => {
      if (value === null || value === undefined || value === false) return;
      if (name === "class") node.className = value;
      else if (name.startsWith("on") && typeof value === "function") node.addEventListener(name.slice(2), value);
      else node.setAttribute(name, value === true ? "" : String(value));
    });
    children.flat().forEach((child) => {
      if (child === null || child === undefined || child === false) return;
      node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  function debounce(fn, delay) {
    let timer = null;
    return (...args) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fn(...args), delay);
    };
  }

  const fold = (text) => String(text || "").toLocaleLowerCase("uk").replace(/\s+/g, " ").trim();
  const TIERS = { HOT: "Гарячий", WARM: "Теплий", COLD: "Холодний", EXCLUDED: "Виключено" };

  /* ----- saved views: shared by the sidebar and the palette ----- */
  let viewsCache = null;
  let viewsPromise = null;

  function loadViews(force = false) {
    if (force) { viewsCache = null; viewsPromise = null; }
    if (viewsCache) return Promise.resolve(viewsCache);
    // The base is older than 1.1.0 (no saved-views table yet): nothing to ask the server for.
    if (document.body.dataset.stage11 === "off") { viewsCache = []; return Promise.resolve(viewsCache); }
    if (!viewsPromise) {
      viewsPromise = PS.api("/api/crm/views")
        .then((views) => { viewsCache = views; return views; })
        .catch(() => { viewsCache = []; return []; });
    }
    return viewsPromise;
  }

  const viewHref = (view) => `/leads${view.query ? `?${view.query}` : ""}`;
  const queryKey = (text) => {
    const params = new URLSearchParams(text || "");
    params.delete("offset");
    if (!params.get("sort")) params.set("sort", "updated:desc");
    return [...params.entries()].map(([key, value]) => `${key}=${value}`).sort().join("&");
  };

  const navViews = document.getElementById("nav-views");

  async function renderNavViews(force = false) {
    if (!navViews) return;
    const views = (await loadViews(force)).filter((view) => view.pinned);
    if (!views.length) { navViews.hidden = true; navViews.replaceChildren(); return; }
    const current = window.location.pathname === "/leads" ? queryKey(window.location.search) : null;
    navViews.replaceChildren(
      el("span", { class: "nav-views__title" }, "Вигляди"),
      ...views.slice(0, 12).map((view) => el("a", {
        class: "nav-views__link", href: viewHref(view), title: view.name,
        "aria-current": current !== null && queryKey(view.query) === current ? "page" : null,
      }, el("span", { class: "nav-views__dot", "aria-hidden": "true" }), el("span", { class: "nav-views__name" }, view.name))));
    navViews.hidden = false;
  }

  window.addEventListener("ps:views-changed", () => renderNavViews(true));

  /* ----- static entries: pages and actions ----- */
  /* Stage 12.2: the sections got Ukrainian names; the old ones still find them. */
  const NAV_WORDS = {
    "/leads": "leads database crm база лідів", "/verification": "website verification сайт перевірка",
    "/proposals": "пропозиції кп угоди sales", "/reports": "excel reports звіт", "/settings": "settings",
    "/today": "today день", "/": "dashboard огляд",
  };

  function pages() {
    const items = [...document.querySelectorAll(".nav .nav__link")].map((link) => ({
      group: "Сторінки", label: link.querySelector(".nav__label") ? link.querySelector(".nav__label").textContent.trim() : link.title,
      href: link.getAttribute("href"), hint: "сторінка", words: NAV_WORDS[link.getAttribute("href")] || "",
    }));
    return [
      ...items,
      { group: "Сторінки", label: "Заплановані дії", href: "/leads/agenda", hint: "Ліди", words: "нагадування agenda" },
      { group: "Сторінки", label: "Послідовності дотиків", href: "/leads/sequences", hint: "план дзвінків і повідомлень", words: "послідовність sequence follow-up кроки дотики каденція" },
      { group: "Сторінки", label: "Угоди", href: "/proposals/deals", hint: "Продажі", words: "угода deal продаж етап воронка сума" },
      { group: "Сторінки", label: "Послуги й пакети", href: "/proposals/services", hint: "каталог і ціни", words: "послуга пакет ціна прайс каталог курс валюта" },
      { group: "Сторінки", label: "Публічні сторінки й відгуки", href: "/demo-studio/public", hint: "Demo Studio", words: "публікація публічний демо відгук тунель cloudflare посилання клієнт" },
      { group: "Сторінки", label: "Аналітика продажів", href: "/reports/analytics", hint: "Звіти", words: "аналітика воронка канал прогноз ціль план конверсія" },
      { group: "Дії", label: "Нова комерційна пропозиція", href: "/proposals#new", hint: "Продажі", words: "кп пропозиція proposal рахунок кошторис" },
      { group: "Сторінки", label: "Налаштування: оцінка лідів", href: "/settings/scoring", hint: "ваги, ніші", words: "бал скоринг scoring" },
      { group: "Сторінки", label: "Налаштування: резервні копії", href: "/settings/backups", hint: "копії бази", words: "backup бекап відновити" },
      /* UX sandbox: five settings sections; the inner pages keep their URLs */
      { group: "Сторінки", label: "Налаштування: контакт із клієнтом", href: "/settings/profile", hint: "мої дані, шаблони, аргументи", words: "контакт клієнт комунікація" },
      { group: "Сторінки", label: "Налаштування: довідники", href: "/settings/categories", hint: "категорії, географія", words: "довідник довідники" },
      { group: "Сторінки", label: "Довідники: географія", href: "/settings/geography", hint: "КАТОТТГ", words: "налаштування географія" },
      { group: "Сторінки", label: "Довідники: категорії", href: "/settings/categories", hint: "категорії бізнесу", words: "налаштування категорії" },
      { group: "Сторінки", label: "Контакт із клієнтом: мої дані", href: "/settings/profile", hint: "підпис у повідомленнях", words: "налаштування профіль ім'я портфоліо контакти" },
      { group: "Сторінки", label: "Контакт із клієнтом: шаблони повідомлень", href: "/settings/templates", hint: "дзвінок, Viber, Telegram, email", words: "шаблон скрипт текст повідомлення template" },
      { group: "Сторінки", label: "Контакт із клієнтом: аргументи продажу", href: "/settings/arguments", hint: "переваги, заперечення", words: "аргумент заперечення objection продаж" },
      { group: "Дії", label: "Швидко додати лід", href: `${window.location.pathname}${window.location.search}#quick-add`, event: "ps:quick-add", hint: "Alt+N", words: "новий лід створити бізнес" },
      { group: "Дії", label: "Додати бізнес вручну", href: "/leads#add", hint: "новий лід", words: "створити лід" },
      { group: "Дії", label: "Імпорт лідів з CSV / Excel", href: "/leads/import", hint: "Ліди", words: "import csv xlsx excel завантажити файл" },
      { group: "Дії", label: "Кампанії пошуку", href: "/lead-finder/campaigns", hint: "Lead Finder", words: "campaign розклад автоматичний пошук" },
      { group: "Сторінки", label: "Покриття ринку", href: "/lead-finder/coverage", hint: "місто × категорія", words: "coverage матриця ринок" },
      { group: "Дії", label: "Знайти нові бізнеси", href: "/lead-finder", hint: "Lead Finder", words: "пошук osm" },
      { group: "Дії", label: "Гарячі ліди", href: "/leads?score_tier=HOT&sort=score:desc", hint: "за балом", words: "hot бал оцінка" },
      { group: "Дії", label: "Прострочені дії", href: "/leads?action=overdue", hint: "Ліди", words: "нагадування overdue" },
      { group: "Дії", label: "Створити резервну копію", href: "/settings/backups", hint: "Налаштування", words: "backup бекап" },
      { group: "Дії", label: "Експорт лідів в Excel", href: "/leads", hint: "кнопка «Експорт в Excel»", words: "xlsx excel вивантажити" },
    ];
  }

  /* ----- the palette ----- */
  let dialog = null;
  let input = null;
  let list = null;
  let results = [];
  let active = 0;
  let seq = 0;

  function build() {
    input = el("input", { type: "search", class: "cmdk__input", placeholder: "Лід, телефон, вигляд, мітка або сторінка…",
      "aria-label": "Швидкий пошук", autocomplete: "off", spellcheck: "false", maxlength: 100,
      role: "combobox", "aria-expanded": "true", "aria-controls": "cmdk-list" });
    list = el("ul", { class: "cmdk__list", id: "cmdk-list", role: "listbox", "aria-label": "Результати" });
    dialog = el("dialog", { class: "cmdk", "aria-label": "Швидкий пошук" },
      el("div", { class: "cmdk__box" },
        el("div", { class: "cmdk__head" }, input, el("kbd", { class: "cmdk__esc" }, "Esc")),
        list,
        el("div", { class: "cmdk__foot" },
          el("span", {}, el("kbd", {}, "↑"), el("kbd", {}, "↓"), " вибір"),
          el("span", {}, el("kbd", {}, "Enter"), " відкрити"),
          el("span", {}, el("kbd", {}, "Ctrl"), "+", el("kbd", {}, "Enter"), " у новій вкладці"))));
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    input.addEventListener("input", debounce(search, 150));
    input.addEventListener("keydown", onKey);
    document.body.append(dialog);
  }

  function itemNode(item, index) {
    const score = item.tier && item.tier !== "EXCLUDED" && item.score !== null && item.score !== undefined
      ? el("span", { class: "sc-badge", "data-tier": item.tier, title: `${TIERS[item.tier] || ""} · ${item.score} зі 100` }, el("strong", {}, String(item.score)))
      : null;
    const label = item.color
      ? el("span", { class: "ps-tag", "data-color": item.color }, el("span", { class: "ps-tag__name" }, item.label))
      : el("span", { class: "cmdk__label" }, item.label);
    const node = el("li", { class: "cmdk__item", role: "option", id: `cmdk-opt-${index}`, "aria-selected": String(index === active), "data-index": index },
      el("a", { href: item.href, tabindex: "-1" }, score, label, item.hint ? el("span", { class: "cmdk__hint" }, item.hint) : null));
    node.addEventListener("mousemove", () => { if (active !== index) setActive(index); });
    node.addEventListener("click", (event) => { event.preventDefault(); open(item, event.ctrlKey || event.metaKey); });
    return node;
  }

  function render(message) {
    let index = -1;
    const groups = [];
    results.forEach((item) => {
      let group = groups.find((g) => g.name === item.group);
      if (!group) { group = { name: item.group, items: [] }; groups.push(group); }
      group.items.push(item);
    });
    results = groups.flatMap((group) => group.items);
    list.replaceChildren(...groups.flatMap((group) => [
      el("li", { class: "cmdk__group", role: "presentation" }, group.name),
      ...group.items.map((item) => { index += 1; return itemNode(item, index); }),
    ]));
    if (!results.length) list.append(el("li", { class: "cmdk__empty", role: "presentation" }, message || "Нічого не знайдено"));
    setActive(Math.min(active, Math.max(0, results.length - 1)));
  }

  function setActive(index) {
    active = index;
    list.querySelectorAll(".cmdk__item").forEach((node) => {
      const on = Number(node.dataset.index) === index;
      node.setAttribute("aria-selected", String(on));
      if (on) node.scrollIntoView({ block: "nearest" });
    });
    input.setAttribute("aria-activedescendant", results.length ? `cmdk-opt-${index}` : "");
  }

  function staticMatches(q) {
    const needle = fold(q);
    return pages().filter((item) => !needle || fold(`${item.label} ${item.hint || ""} ${item.words || ""}`).includes(needle));
  }

  async function search() {
    const q = input.value.trim();
    const mine = ++seq;
    const views = await loadViews();
    if (mine !== seq) return;
    if (!q) {
      active = 0;
      results = [
        ...views.filter((view) => view.pinned).slice(0, 6).map((view) => ({ group: "Вигляди", label: view.name, href: viewHref(view), hint: "збережений вигляд" })),
        ...staticMatches(""),
      ];
      render();
      return;
    }
    let found = { leads: [], views: [], tags: [] };
    try {
      found = await PS.api(`/api/crm/quick-search?q=${encodeURIComponent(q)}`);
    } catch (error) {
      if (mine !== seq) return;
      results = staticMatches(q);
      render(error.message);
      return;
    }
    if (mine !== seq) return;
    active = 0;
    results = [
      ...found.leads.map((lead) => ({ group: "Ліди", label: lead.name, href: `/leads/${lead.id}`,
        hint: [lead.category_name, lead.city_name].filter(Boolean).join(" · "), score: lead.score, tier: lead.score_tier })),
      ...found.views.map((view) => ({ group: "Вигляди", label: view.name, href: viewHref(view), hint: "збережений вигляд" })),
      ...found.tags.map((tag) => ({ group: "Мітки", label: tag.name, href: `/leads?tag=${tag.id}`, hint: "ліди з міткою", color: tag.color })),
      ...staticMatches(q),
    ];
    if (found.leads.length === 8) {
      results.push({ group: "Ліди", label: `Усі ліди за запитом «${q}»`, href: `/leads?q=${encodeURIComponent(q)}`, hint: "Ліди" });
    }
    render();
  }

  function open(item, newTab) {
    if (!item) return;
    if (item.event && !newTab) {
      dialog.close();
      window.dispatchEvent(new CustomEvent(item.event));
      return;
    }
    if (newTab) {
      window.open(item.href, "_blank", "noopener");
      return;
    }
    dialog.close();
    const target = new URL(item.href, window.location.origin);
    if (target.pathname === window.location.pathname && target.search === window.location.search && target.hash) {
      window.location.hash = target.hash;
      window.location.reload();
      return;
    }
    window.location.href = item.href;
  }

  function onKey(event) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!results.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((active + step + results.length) % results.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      open(results[active], event.ctrlKey || event.metaKey);
    }
  }

  function show() {
    if (!dialog) build();
    if (dialog.open) { input.select(); return; }
    input.value = "";
    active = 0;
    dialog.showModal();
    input.focus();
    search();
  }

  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key === "k" || event.key === "K" || event.code === "KeyK")) {
      event.preventDefault();
      if (dialog && dialog.open) dialog.close();
      else show();
    }
  });
  document.querySelectorAll("[data-cmdk-open]").forEach((button) => button.addEventListener("click", show));

  PS.palette = { open: show, refreshViews: () => renderNavViews(true) };
  renderNavViews();
})();
