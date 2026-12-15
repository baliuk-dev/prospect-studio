/* Notifications bell (stage 11.4): due sequence steps and reminders found by the server scan.
   Polls /api/notifications while the tab is visible; new ones get a toast and, if the person
   allowed it, a desktop notification. Nothing is sent outside this computer. */
(() => {
  "use strict";

  const PS = window.PS;
  const bell = document.getElementById("nt-bell");
  const panel = document.getElementById("nt-panel");
  if (!PS || !bell || !panel) return;

  const badge = document.getElementById("nt-badge");
  const list = document.getElementById("nt-list");
  const readAll = document.getElementById("nt-read-all");
  const desktop = document.getElementById("nt-desktop");
  const POLL = Math.max(10, Number(bell.dataset.poll) || 60) * 1000;
  const SEEN_KEY = "ps.notify.seen";
  const DESKTOP_KEY = "ps.notify.desktop";
  const MAX_TOASTS = 3;
  let items = [];
  let timer = null;
  let busy = false;
  let stopped = false;

  const store = {
    get(key) { try { return window.localStorage.getItem(key); } catch (_) { return null; } },
    set(key, value) { try { window.localStorage.setItem(key, value); } catch (_) { /* private mode */ } },
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  /* Only the app's own pages are opened from a notification. */
  const safeUrl = (url) => (typeof url === "string" && url.startsWith("/") && !url.startsWith("//") ? url : null);

  function ago(iso) {
    const diff = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (diff < 1) return "щойно";
    if (diff < 60) return `${diff} хв тому`;
    const hours = Math.round(diff / 60);
    if (hours < 24) return `${hours} год тому`;
    return new Date(iso).toLocaleString("uk-UA", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  function setBadge(unread) {
    badge.hidden = !unread;
    badge.textContent = unread > 99 ? "99+" : String(unread);
    bell.setAttribute("aria-label", unread ? `Сповіщення: непрочитаних ${unread}` : "Сповіщення");
  }

  function render() {
    list.replaceChildren();
    if (!items.length) {
      list.append(el("li", "nt-empty", "Нових сповіщень немає. Кроки послідовностей і нагадування з'являтимуться тут у свій час."));
      return;
    }
    items.forEach((item) => {
      const li = el("li");
      const button = el("button", `nt-item${item.read_at ? "" : " is-unread"}`);
      button.type = "button";
      button.append(el("span", "nt-item__title", item.title));
      if (item.body) button.append(el("span", "nt-item__body", item.body));
      button.append(el("span", "nt-item__when", `${item.kind_label} · ${ago(item.created_at)}`));
      button.addEventListener("click", () => open(item));
      li.append(button);
      list.append(li);
    });
  }

  async function markRead(body) {
    try {
      await PS.api("/api/notifications/read", { method: "POST", body: JSON.stringify(body) });
    } catch (_) { /* the next poll shows the real state */ }
  }

  async function open(item) {
    if (!item.read_at) await markRead({ ids: [item.id] });
    const url = safeUrl(item.url);
    if (url) window.location.assign(url);
    else poll();
  }

  function desktopOn() {
    return "Notification" in window && window.Notification.permission === "granted" && store.get(DESKTOP_KEY) === "1";
  }

  function showDesktop(item) {
    try {
      const note = new window.Notification(item.title, { body: item.body || "", tag: `ps-${item.id}` });
      note.onclick = () => { window.focus(); open(item); note.close(); };
    } catch (_) { /* some browsers allow notifications only from a service worker */ }
  }

  function announce(fresh) {
    if (!fresh.length) return;
    fresh.slice(0, MAX_TOASTS).forEach((item) => PS.toast(`${item.title}${item.body ? ` — ${item.body}` : ""}`, "info"));
    if (fresh.length > MAX_TOASTS) PS.toast(`І ще ${fresh.length - MAX_TOASTS} — дивись у дзвіночку`, "info");
    if (desktopOn()) fresh.slice(0, MAX_TOASTS).forEach(showDesktop);
    document.dispatchEvent(new CustomEvent("ps:notifications", { detail: { items: fresh } }));
  }

  async function poll() {
    if (busy || stopped) return;
    busy = true;
    try {
      const feed = await PS.api("/api/notifications?limit=20");
      items = feed.items || [];
      setBadge(feed.unread || 0);
      if (!panel.hidden) render();
      const seenRaw = store.get(SEEN_KEY);
      const seen = seenRaw === null ? null : Number(seenRaw) || 0;
      if (seen === null) {
        store.set(SEEN_KEY, String(feed.latest_id || 0)); /* the first visit: no flood of old ones */
      } else if ((feed.latest_id || 0) > seen) {
        store.set(SEEN_KEY, String(feed.latest_id));
        announce(items.filter((item) => item.id > seen && !item.read_at).reverse());
      }
    } catch (error) {
      if (error.status === 503 || error.status === 404) { stopped = true; bell.hidden = true; }
    } finally {
      busy = false;
    }
  }

  function schedule() {
    window.clearInterval(timer);
    timer = window.setInterval(() => { if (!document.hidden) poll(); }, POLL);
  }

  function toggle(force) {
    const show = force === undefined ? panel.hidden : force;
    panel.hidden = !show;
    bell.setAttribute("aria-expanded", String(show));
    if (show) { render(); poll(); }
  }

  function refreshDesktopButton() {
    if (!desktop) return;
    if (!("Notification" in window) || !window.isSecureContext) { desktop.hidden = true; return; }
    const label = desktop.querySelector("span");
    if (window.Notification.permission === "denied") {
      label.textContent = "Сповіщення заборонені в браузері";
      desktop.disabled = true;
      return;
    }
    label.textContent = desktopOn() ? "Вимкнути сповіщення на робочому столі" : "Сповіщення на робочому столі";
  }

  if (desktop) {
    desktop.addEventListener("click", async () => {
      if (desktopOn()) {
        store.set(DESKTOP_KEY, "0");
      } else {
        const permission = await window.Notification.requestPermission();
        store.set(DESKTOP_KEY, permission === "granted" ? "1" : "0");
        if (permission === "granted") PS.toast("Нові сповіщення з'являтимуться й на робочому столі", "success");
      }
      refreshDesktopButton();
    });
  }

  readAll.addEventListener("click", async () => {
    await markRead({ all: true });
    items = items.map((item) => ({ ...item, read_at: item.read_at || new Date().toISOString() }));
    setBadge(0);
    render();
  });
  bell.addEventListener("click", (event) => { event.stopPropagation(); toggle(); });
  panel.addEventListener("click", (event) => event.stopPropagation());
  document.addEventListener("click", () => { if (!panel.hidden) toggle(false); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) { toggle(false); bell.focus(); }
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });

  refreshDesktopButton();
  schedule();
  poll();
})();
