/* Stage 12.2: the lead queue. «Почати чергу» in «Ліди» (in the order of the current filters)
   and in «Мій день» saves a snapshot of lead ids; the lead card opened from it shows
   «‹ Попередній · 3 з 27 · Наступний ›» (Alt+← / Alt+→ outside text fields) and, after the
   result is recorded, «Результат збережено» + «Наступний лід →».
   The snapshot lives in localStorage (it survives F5 and does not follow later filter
   changes); a card shows it only when opened from it (?queue=<id> of the stored queue).
   The queue is navigation only: it never changes a lead, a status or a reminder. */
(() => {
  "use strict";

  const root = typeof window !== "undefined" ? window : globalThis;
  const PS = root.PS || (root.PS = {});
  const KEY = "ps.queue";
  const FLASH = "ps.queue.flash";
  const MAX = 5000;
  const ID_RE = /^[a-z0-9]{6,32}$/;
  /* The query of a queue item (?reminder=5, ?channel=VIBER&template=3): query characters only. */
  const Q_RE = /^[A-Za-z0-9_.~%+=&-]{0,400}$/;
  const MAX_ID = 2147483647;

  function storage(kind) {
    try { return root[kind] || null; } catch (_) { return null; }
  }

  function cleanQuery(value) {
    if (typeof value !== "string" || !value || !Q_RE.test(value)) return "";
    const params = new URLSearchParams(value);
    params.delete("queue");
    return params.toString();
  }

  const leadIdOf = (value) => {
    const id = Number(value);
    return Number.isInteger(id) && id > 0 && id <= MAX_ID ? id : null;
  };

  /* Ids (or {id, q}) → unique items in the given order, at most MAX. */
  function normalize(items) {
    const seen = new Set();
    const out = [];
    for (const raw of Array.isArray(items) ? items : []) {
      const isObject = raw !== null && typeof raw === "object";
      const id = leadIdOf(isObject ? raw.id : raw);
      if (id === null || seen.has(id)) continue;
      seen.add(id);
      out.push({ id, q: cleanQuery(isObject ? raw.q : "") });
      if (out.length >= MAX) break;
    }
    return out;
  }

  /* Where «До списку» leads: a path of this app only (never another site). */
  function safeBack(value) {
    return typeof value === "string" && /^\/(?![/\\])[^\s<>"']{0,1000}$/.test(value) ? value : "/leads";
  }

  function newId() {
    return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`.slice(0, 24);
  }

  function create(items, options = {}) {
    const list = normalize(items);
    if (!list.length) return null;
    return {
      v: 1,
      id: typeof options.id === "string" && ID_RE.test(options.id) ? options.id : newId(),
      label: String(options.label || "Черга лідів").slice(0, 120),
      back: safeBack(options.back),
      created: options.now || new Date().toISOString(),
      items: list,
      done: [],
      current: list[0].id,
    };
  }

  function parse(raw) {
    let data = raw;
    if (typeof raw === "string") {
      try { data = JSON.parse(raw); } catch (_) { return null; }
    }
    if (!data || typeof data !== "object" || data.v !== 1 || typeof data.id !== "string" || !ID_RE.test(data.id)) return null;
    const items = normalize(data.items);
    if (!items.length) return null;
    const ids = new Set(items.map((item) => item.id));
    const done = [...new Set((Array.isArray(data.done) ? data.done : []).map(leadIdOf))].filter((id) => ids.has(id));
    const current = ids.has(leadIdOf(data.current)) ? leadIdOf(data.current) : items[0].id;
    return { v: 1, id: data.id, label: String(data.label || "Черга лідів").slice(0, 120), back: safeBack(data.back),
      created: String(data.created || ""), items, done, current };
  }

  function load(store = storage("localStorage")) {
    if (!store) return null;
    try { return parse(store.getItem(KEY)); } catch (_) { return null; }
  }

  function save(queue, store = storage("localStorage")) {
    if (!store || !queue) return false;
    try { store.setItem(KEY, JSON.stringify(queue)); return true; } catch (_) { return false; }
  }

  function clear(store = storage("localStorage")) {
    if (!store) return;
    try { store.removeItem(KEY); } catch (_) { /* storage is unavailable */ }
  }

  const indexOf = (queue, leadId) => (queue ? queue.items.findIndex((item) => item.id === leadIdOf(leadId)) : -1);

  function neighbour(queue, leadId, step) {
    const index = indexOf(queue, leadId);
    return index < 0 ? null : queue.items[index + step] || null;
  }

  const next = (queue, leadId) => neighbour(queue, leadId, 1);
  const prev = (queue, leadId) => neighbour(queue, leadId, -1);

  function position(queue, leadId) {
    const index = indexOf(queue, leadId);
    const total = queue ? queue.items.length : 0;
    return { index, number: index + 1, total, done: queue ? queue.done.length : 0,
      first: index === 0, last: index >= 0 && index === total - 1 };
  }

  const isDone = (queue, leadId) => Boolean(queue) && queue.done.includes(leadIdOf(leadId));

  /* The next lead without a recorded result: after this one, then from the start. */
  function nextUndone(queue, leadId) {
    if (!queue) return null;
    const index = indexOf(queue, leadId);
    const order = [...queue.items.slice(index + 1), ...queue.items.slice(0, Math.max(0, index))];
    return order.find((item) => !queue.done.includes(item.id) && item.id !== leadIdOf(leadId)) || null;
  }

  const finished = (queue) => Boolean(queue) && queue.done.length >= queue.items.length;

  function visit(queue, leadId) {
    return indexOf(queue, leadId) < 0 ? queue : { ...queue, current: leadIdOf(leadId) };
  }

  function markDone(queue, leadId) {
    const id = leadIdOf(leadId);
    if (indexOf(queue, id) < 0 || queue.done.includes(id)) return queue;
    return { ...queue, done: [...queue.done, id] };
  }

  /* A lead that no longer exists (deleted / merged) leaves the queue; `next` takes its place. */
  function remove(queue, leadId) {
    const index = indexOf(queue, leadId);
    if (index < 0) return { queue, next: null };
    const items = queue.items.filter((_, i) => i !== index);
    if (!items.length) return { queue: null, next: null };
    const following = items[index] || null;
    return {
      queue: { ...queue, items, done: queue.done.filter((id) => id !== leadIdOf(leadId)),
        current: following ? following.id : items[items.length - 1].id },
      next: following,
    };
  }

  function hrefFor(queue, item) {
    const query = item.q ? `${item.q}&` : "";
    return `/leads/${item.id}?${query}queue=${encodeURIComponent(queue.id)}`;
  }

  /* The card belongs to the queue only when opened from it: ?queue=<id of the stored queue>. */
  function active(search, queue, leadId) {
    if (!queue) return false;
    return new URLSearchParams(search || "").get("queue") === queue.id && indexOf(queue, leadId) >= 0;
  }

  function isEditable(target) {
    if (!target) return false;
    if (target.isContentEditable) return true;
    const tag = String(target.tagName || "").toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
  }

  /* Alt+← / Alt+→ only, never while typing in a field. */
  function shortcut(event) {
    if (!event || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return null;
    if (isEditable(event.target)) return null;
    if (event.key === "ArrowLeft") return "prev";
    if (event.key === "ArrowRight") return "next";
    return null;
  }

  const core = { KEY, FLASH, MAX, normalize, create, parse, load, save, clear, indexOf, next, prev, position,
    isDone, nextUndone, finished, visit, markDone, remove, hrefFor, active, shortcut, isEditable, safeBack };
  PS.queue = core;

  if (typeof document === "undefined" || !PS.h) return;

  /* ----- browser glue ----- */
  const h = PS.h;
  const toast = (text, kind) => { if (PS.toast) PS.toast(text, kind || "info"); };

  function setFlash(queue, text) {
    const store = storage("sessionStorage");
    try { if (store) store.setItem(FLASH, JSON.stringify({ queue: queue.id, text: String(text).slice(0, 300) })); } catch (_) { /* unavailable */ }
  }

  function takeFlash(queue) {
    const store = storage("sessionStorage");
    if (!store) return "";
    try {
      const data = JSON.parse(store.getItem(FLASH) || "null");
      store.removeItem(FLASH);
      return data && data.queue === queue.id && typeof data.text === "string" ? data.text : "";
    } catch (_) {
      return "";
    }
  }

  /* «Почати чергу»: save the snapshot and open its first lead. */
  function start(items, options = {}) {
    const queue = create(items, options);
    if (!queue) {
      toast("Немає лідів для черги", "info");
      return null;
    }
    if (!save(queue)) toast("Браузер не дозволяє зберегти чергу: після оновлення сторінки її не буде", "info");
    window.location.assign(hrefFor(queue, queue.items[0]));
    return queue;
  }

  function withoutQueueParam() {
    const params = new URLSearchParams(window.location.search);
    params.delete("queue");
    const query = params.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`);
  }

  function navLink(label, item, queue, id, title) {
    if (!item) return h("span", { class: "btn btn--ghost btn--sm btn--text is-disabled", id, "aria-disabled": "true", title }, h("span", {}, label));
    return h("a", { class: "btn btn--ghost btn--sm btn--text", id, href: hrefFor(queue, item), title }, h("span", {}, label));
  }

  function mountCard() {
    const card = document.getElementById("lc-root");
    if (!card) return;
    const leadId = leadIdOf(card.dataset.businessId);
    let queue = load();
    if (!leadId || !active(window.location.search, queue, leadId)) return;
    queue = visit(queue, leadId);
    save(queue);
    const view = { saved: false, notice: takeFlash(queue), ended: false };
    const bar = h("nav", { class: "lq-bar", id: "lq-bar", "aria-label": "Черга лідів" });
    card.before(bar);

    const stop = () => {
      clear();
      withoutQueueParam();
      bar.remove();
      toast("Чергу завершено", "success");
    };

    function finishedBox() {
      return h("div", { class: "lq-notice is-done", role: "status" },
        h("strong", {}, "Усі ліди оброблено"),
        h("span", { class: "muted small" }, `${queue.items.length} з ${queue.items.length} — результат записано для кожного`),
        h("a", { class: "btn btn--primary btn--sm btn--text", href: queue.back, onclick: () => clear() }, h("span", {}, "До списку")),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: stop }, h("span", {}, "Завершити чергу")));
    }

    function render() {
      const pos = position(queue, leadId);
      const following = nextUndone(queue, leadId);
      const parts = [h("div", { class: "lq-bar__nav" },
        navLink("‹ Попередній", prev(queue, leadId), queue, "lq-prev", "Попередній лід черги (Alt+←)"),
        h("span", { class: "lq-bar__pos", id: "lq-pos" }, h("strong", {}, `${pos.number} з ${pos.total}`),
          h("span", { class: "muted small" }, ` · ${queue.label}`),
          queue.done.length ? h("span", { class: "muted small" }, ` · оброблено ${queue.done.length}`) : null),
        navLink("Наступний ›", next(queue, leadId), queue, "lq-next", pos.last ? "Це останній лід черги" : "Наступний лід черги (Alt+→)"),
        h("button", { type: "button", class: "btn btn--text btn--sm lq-bar__stop", id: "lq-stop", onclick: stop }, h("span", {}, "Завершити чергу")))];
      if (view.notice) parts.push(h("p", { class: "lq-notice is-skip small", role: "status" }, view.notice));
      if (view.ended || (view.saved && finished(queue))) {
        parts.push(finishedBox());
      } else if (view.saved) {
        parts.push(h("div", { class: "lq-notice is-saved", role: "status" },
          h("strong", {}, "Результат збережено"),
          following
            ? h("a", { class: "btn btn--primary btn--sm btn--text", id: "lq-go", href: hrefFor(queue, following) }, h("span", {}, "Наступний лід →"))
            : null));
      } else if (pos.last && !isDone(queue, leadId)) {
        parts.push(h("p", { class: "lq-notice small muted" }, "Це останній лід черги: після запису результату черга завершиться."));
      }
      PS.fill(bar, ...parts);
    }

    document.addEventListener("keydown", (event) => {
      const direction = shortcut(event);
      if (!direction || !document.body.contains(bar)) return;
      const item = direction === "next" ? next(queue, leadId) : prev(queue, leadId);
      event.preventDefault();  /* Alt+← is also the browser's "Back" */
      if (item) window.location.assign(hrefFor(queue, item));
      else toast(direction === "next" ? "Це останній лід черги" : "Це перший лід черги", "info");
    });

    /* lead-comms.js / lead-card.js: a result (outreach log or a manual record) was saved. */
    document.addEventListener("ps:outcome-logged", () => {
      if (!document.body.contains(bar)) return;
      queue = markDone(load() || queue, leadId);
      save(queue);
      view.saved = true;
      render();
      const go = document.getElementById("lq-go");
      if (go) go.focus({ preventScroll: true });
    });

    /* lead-card.js: the lead was deleted or merged — skip it and open the next one. */
    document.addEventListener("ps:lead-missing", (event) => {
      if (!document.body.contains(bar)) return;
      const merged = event.detail && leadIdOf(event.detail.merged_into_id);
      const result = remove(load() || queue, leadId);
      const text = `Лід #${leadId} ${merged ? `об'єднано з #${merged}` : "не знайдено (видалено)"} — пропущено в черзі.`;
      if (!result.queue) {
        clear();
        view.notice = text;
        view.ended = true;
        PS.fill(bar, h("p", { class: "lq-notice is-skip small" }, text), h("div", { class: "lq-notice is-done" },
          h("strong", {}, "Усі ліди оброблено"), h("a", { class: "btn btn--ghost btn--sm btn--text", href: queue.back }, h("span", {}, "До списку"))));
        return;
      }
      queue = result.queue;
      save(queue);
      if (result.next) {
        setFlash(queue, text);
        window.location.replace(hrefFor(queue, result.next));
        return;
      }
      view.notice = text;
      view.ended = finished(queue);
      render();
    });

    render();
  }

  /* «Ліди» and «Мій день»: an unfinished queue can be continued. */
  function mountResume() {
    document.querySelectorAll("[data-lq-resume]").forEach((box) => {
      const queue = load();
      if (!queue || finished(queue)) { box.hidden = true; return; }
      const current = queue.items[Math.max(0, indexOf(queue, queue.current))];
      const pos = position(queue, current.id);
      PS.fill(box,
        h("span", {}, h("strong", {}, "Черга: "), `${queue.label} · лід ${pos.number} з ${pos.total}`,
          queue.done.length ? h("span", { class: "muted" }, ` · оброблено ${queue.done.length}`) : null),
        h("a", { class: "btn btn--primary btn--sm btn--text", href: hrefFor(queue, current) }, h("span", {}, "Продовжити чергу")),
        h("button", { type: "button", class: "btn btn--ghost btn--sm btn--text", onclick: () => {
          clear();
          box.hidden = true;
          toast("Чергу завершено", "success");
        } }, h("span", {}, "Завершити")));
      box.hidden = false;
    });
  }

  core.start = start;
  core.mountResume = mountResume;
  const boot = () => { mountCard(); mountResume(); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
