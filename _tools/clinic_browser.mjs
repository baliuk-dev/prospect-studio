// Stage 5 browser checks of clinic-pure 1.0.0 — the second template of the library — on a
// TEMPORARY app instance (_tools/demo_v1_server.py: own database, storage, public folder) that
// reads the given template store (default: the app's real store). Headless Chrome over CDP,
// every external host unresolvable and every request recorded.
//   editor: creation dialog, a new demo (template titles, no 3D), the demo opens, template panel
//     (palettes, intensity; no 3D controls) changes the page, inline edit, undo / redo, save,
//     reopen identical, tabs inside the preview, client mode
//   /p/{token}: Onest / Golos Text with real Ukrainian glyphs, load metrics, no Three.js, native
//     scroll-driven reveal and the steps line, scroll frame times, priority+ header and the
//     overlay menu, every CTA / tab / carousel / FAQ, accessibility basics, the forced JS
//     fallback, reduced motion (emulated media feature), mobile 390 px (emulated viewport)
//   ZIP from file://, publication on the real public server (its own CSP / MIME rules)
//   noir-cinema and an old demo next to it
// Usage: node _tools/clinic_browser.mjs [--store <dir>]
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-clinic");
const PY = "C:\\Users\\denuk\\парсер 3.0\\.venv\\Scripts\\python.exe";
const CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const APP = "http://127.0.0.1:8797";
const PUB = "http://127.0.0.1:59179";
const argStore = process.argv.includes("--store") ? process.argv[process.argv.indexOf("--store") + 1] : null;
const results = [];
const measures = {};
const check = (name, ok, info = "") => { results.push({ name, ok: Boolean(ok), info }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${info ? `  — ${info}` : ""}`); };
rmSync(SHOTS, { recursive: true, force: true });
mkdirSync(SHOTS, { recursive: true });

// ---------- temporary app instance ----------
const run = join(TMP, `run-clinic-${Date.now()}`);
const server = spawn(PY, ["-B", join(SANDBOX, "_tools", "demo_v1_server.py"), run, ...(argStore ? ["--library-dir", argStore] : [])],
  { stdio: ["ignore", "ignore", "pipe"] });
let serverErr = ""; server.stderr.on("data", (d) => { serverErr += d; });
const children = [server];                               // never left running, even after a crash
process.on("exit", () => children.forEach((c) => { try { c.kill(); } catch { /* gone */ } }));
const PYENV = { ...process.env, PYTHONIOENCODING: "utf-8" };
let up = false;
for (let i = 0; i < 150 && !up; i += 1) { try { up = (await fetch(`${APP}/api/health`)).ok; } catch { await sleep(200); } }
check(`temporary app instance (store: ${argStore || "the app's real store"})`, up, up ? "" : serverErr.slice(-500));
if (!up) { server.kill(); process.exit(1); }
const api = async (path, method = "GET", body, raw) => {
  const r = await fetch(APP + path, { method, headers: body && !raw ? { "content-type": "application/json" } : {}, body: raw || (body ? JSON.stringify(body) : undefined) });
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`);
  return r.headers.get("content-type")?.includes("json") ? r.json() : r.arrayBuffer();
};

// ---------- Chrome over CDP ----------
const GPU = ["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"];
async function browser(port, extra) {
  const profile = join(TMP, `.cdp-profile-clinic-${port}`);
  rmSync(profile, { recursive: true, force: true });
  const proc = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--no-first-run",
    "--disable-extensions", "--hide-scrollbars", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", ...extra, "about:blank"], { stdio: "ignore" });
  children.push(proc);
  let target;
  for (let i = 0; i < 80 && !target; i += 1) { try { target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" })).json(); } catch { await sleep(200); } }
  const version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = fail; });
  const b = { proc, ws, version: version.Browser, seq: 0, pending: new Map(), frames: new Map(), log: [], requests: [] };
  b.send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
    const id = ++b.seq;
    const timer = setTimeout(() => { b.pending.delete(id); fail(new Error(`${method}: timeout`)); }, sessionId ? 4000 : 30000);
    b.pending.set(id, (m) => { clearTimeout(timer); if (m.error) fail(new Error(`${method}: ${m.error.message}`)); else ok(m.result); });
    ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
  });
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && b.pending.has(msg.id)) { b.pending.get(msg.id)(msg); b.pending.delete(msg.id); return; }
    const p = msg.params || {}; const where = msg.sessionId ? "frame" : "page";
    if (msg.method === "Target.attachedToTarget") {
      const sid = p.sessionId;
      b.frames.set(sid, { sid, at: Date.now() });
      Promise.all([b.send("Runtime.enable", {}, sid), b.send("Log.enable", {}, sid), b.send("Network.enable", {}, sid)]).catch(() => {})
        .finally(() => b.send("Runtime.runIfWaitingForDebugger", {}, sid).catch(() => {}));
    } else if (msg.method === "Target.detachedFromTarget") {
      b.frames.delete(p.sessionId);
    } else if (msg.method === "Runtime.exceptionThrown") {
      b.log.push({ kind: "exception", where, text: p.exceptionDetails.exception?.description || p.exceptionDetails.text });
    } else if (msg.method === "Runtime.consoleAPICalled" && p.type === "error") {
      b.log.push({ kind: "console.error", where, text: p.args.map((a) => a.value ?? a.description).join(" ") });
    } else if (msg.method === "Log.entryAdded" && p.entry.level === "error") {
      b.log.push({ kind: `log/${p.entry.source}`, where, text: p.entry.text, url: p.entry.url || "" });
    } else if (msg.method === "Network.requestWillBeSent") {
      b.requests.push({ url: p.request.url, where, type: p.type });
    }
  };
  await b.send("Page.enable"); await b.send("Runtime.enable"); await b.send("Log.enable"); await b.send("Network.enable");
  await b.send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true });
  b.js = async (expression, sessionId) => {
    const r = await b.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  b.waitFor = async (expr, timeout = 15000) => {
    const end = Date.now() + timeout;
    while (Date.now() < end) { try { if (await b.js(`Boolean(${expr})`)) return true; } catch { /* navigating */ } await sleep(120); }
    return false;
  };
  b.frameValue = async (expr) => {
    for (const f of [...b.frames.values()].sort((x, y) => y.at - x.at)) {
      try { const v = await b.js(expr, f.sid); if (v !== null && v !== undefined) return v; } catch { /* frame gone */ }
    }
    return null;
  };
  b.waitFrame = async (expr, timeout = 15000) => {
    const end = Date.now() + timeout;
    while (Date.now() < end) { const v = await b.frameValue(`(${expr}) || null`); if (v) return v; await sleep(150); }
    return null;
  };
  b.go = async (url) => { await b.send("Page.navigate", { url }); await sleep(300); };
  b.click = (selector) => b.js(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);
  b.shot = async (name) => { const s = await b.send("Page.captureScreenshot", { format: "png" }); writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(s.data, "base64")); };
  b.viewport = (width, height, mobile = false, dpr = 1) => b.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: dpr, mobile });
  return b;
}
const B = await browser(9355, GPU);
await B.viewport(1440, 900);
// Known and expected: the CRM shell's GSAP from a CDN (pre-existing, stage 1 finding) and the favicon.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5|favicon\.ico/;
const errorsSince = (b, from) => b.log.slice(from).filter((e) => !KNOWN.test(`${e.text} ${e.url || ""}`));
const external = (b, from, allowed) => b.requests.slice(from).map((r) => r.url)
  .filter((u) => !allowed.some((a) => u.startsWith(a)) && !u.startsWith("data:") && !u.startsWith("about:") && !KNOWN.test(u));


// ---------- data: a demo of clinic-pure with every field filled ----------
const lead = await api("/api/crm/leads", "POST", { name: "Клініка «Ясен» (тест)" });
await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380322345678" });
const oldLead = await api("/api/crm/leads", "POST", { name: "Стара кав'ярня" });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];
const noirDemo = await api("/api/demo-studio/library/demos", "POST", { business_id: oldLead.id, template: "noir-cinema" });
const created = await api("/api/demo-studio/library/demos", "POST", { business_id: lead.id, template: "clinic-pure" });
const ids = {};
for (let i = 1; i <= 14; i += 1) {
  const photo = spawnSync(PY, ["-B", "-c", `import sys; from tests.clinic_data import photo; sys.stdout.buffer.write(photo(${i}))`], { cwd: SANDBOX, env: PYENV });
  const form = new FormData();
  form.append("file", new Blob([photo.stdout], { type: "image/jpeg" }), `photo-${i}.jpg`);
  ids[i] = (await api(`/api/demo-studio/demos/${created.id}/assets`, "POST", null, form)).id;
}
let detail = await api(`/api/demo-studio/demos/${created.id}`);
const ref = detail.site_spec.library;
const generated = detail.site_spec;
check("a new demo from clinic-pure: 11 sections with the template's titles, no 3D scene", generated.sections.length === 11
  && generated.sections.map((s) => s.title).join("|") === "Головна|Переваги|Напрями|Лікарі|Технології|Етапи візиту|Консультація|Відгуки|Питання|Запис|Контакти"
  && generated.scene.enabled === false && generated.theme.palette === "pure", generated.sections.map((s) => s.title).join("|"));
const specText = spawnSync(PY, ["-B", "-m", "tests.clinic_data", JSON.stringify(ref), JSON.stringify(ids)], { cwd: SANDBOX, encoding: "utf8", env: PYENV }).stdout;
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: detail.revision });
detail = await api(`/api/demo-studio/demos/${created.id}`);
check("full content saved, pinned id / version / hash", ref.template === "clinic-pure" && ref.version === "1.0.0"
  && /^[0-9a-f]{64}$/.test(ref.package_hash) && detail.site_spec.sections.length === 14, JSON.stringify(ref));

// 1. creation dialog
let from = B.log.length;
await B.go(`${APP}/demo-studio`);
await B.waitFor(`document.getElementById("ds-create-open") && !document.getElementById("ds-create-open").disabled`);
for (let i = 0; i < 20 && !(await B.js(`Boolean(document.querySelector("dialog.ds-create[open]"))`)); i += 1) { await B.click("#ds-create-open"); await sleep(500); }
check("creation dialog offers clinic-pure next to noir-cinema", await B.waitFor(`(() => { const v = [...document.querySelectorAll('dialog select[name="library"] option')].map((o) => o.value); return v.includes("clinic-pure") && v.includes("noir-cinema"); })()`));
await B.shot("01-create-dialog");

// 2. editor
const READY = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
from = B.log.length;
let reqFrom = B.requests.length;
await B.go(`${APP}/demo-studio/${created.id}`);
const opened = await B.waitFor(READY, 25000);
const inFrame = await B.waitFrame(`document.documentElement.dataset.template === "clinic-pure@1.0.0" && document.querySelectorAll("[data-ps-section]").length === 14 && document.documentElement.classList.contains("ps-visual")`, 20000);
check("editor opens the clinic-pure demo (library renderer, 14 sections, visual editing)", opened && inFrame);
await sleep(2000);
await B.shot("02-editor");
await B.click("#de-tab-design");
const panel = await B.waitFor(`/Clinic Pure/.test(document.getElementById("de-pane-design").textContent) && document.querySelectorAll("#de-pane-design .ds-palette").length === 4
  && !/Якість 3D|3D-сцена/.test(document.getElementById("de-pane-design").textContent)`);
check("template panel: 4 palettes, intensity, no 3D controls (the template has no scene)", panel);
await B.js(`[...document.querySelectorAll("#de-pane-design .ds-palette")].find((b) => /Нічний прийом/.test(b.textContent)).click()`);
check("palette «Нічний прийом» changes the page before saving", await B.waitFrame(`getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() === "#79aef5" && document.documentElement.classList.contains("theme-dark")`));
await B.js(`(() => { const sel = [...document.querySelectorAll("#de-pane-design select")].find((s) => [...s.options].some((o) => o.value === "expressive")); sel.value = "expressive"; sel.dispatchEvent(new Event("change", { bubbles: true })); })()`);
check("motion intensity «Виразно» reaches the page", await B.waitFrame(`document.documentElement.dataset.intensity === "expressive"`));
await sleep(1500);
await B.shot("03-editor-nocturne");
await B.click("#de-tab-sections");
await B.js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
await B.waitFor(`document.querySelector('[data-path="hero:title"]')`);
const edited = "Турбота: ҐЄІЇ ₴";
await B.js(`(() => { const el = ${INPUT("hero:title")}; el.focus(); el.select(); })()`);
await B.send("Input.insertText", { text: edited });
check("edit shows in the preview before saving", await B.waitFrame(`document.querySelector(".cp-hero__title").textContent === ${JSON.stringify(edited)}`));
await B.click("#de-undo");
check("undo", await B.waitFor(`(${INPUT("hero:title")}).value !== ${JSON.stringify(edited)}`));
await B.click("#de-redo");
check("redo", await B.waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
await B.click("#de-save");
await B.waitFor(READY, 15000);
const stored = await api(`/api/demo-studio/demos/${created.id}`);
check("save keeps template id, version, hash and the template settings", stored.site_spec.library.package_hash === ref.package_hash
  && stored.site_spec.library.version === "1.0.0" && stored.site_spec.theme.palette === "nocturne" && stored.site_spec.motion.intensity === "expressive"
  && stored.site_spec.sections[0].content.title === edited);
const previewBefore = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: stored.site_spec });
await B.go(`${APP}/demo-studio/${created.id}`);
await B.waitFor(READY, 25000);
const reopened = await B.waitFrame(`document.querySelector(".cp-hero__title") && document.querySelector(".cp-hero__title").textContent === ${JSON.stringify(edited)} && document.documentElement.dataset.template === "clinic-pure@1.0.0"`);
const previewAfter = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: (await api(`/api/demo-studio/demos/${created.id}`)).site_spec });
check("reopened: same state, byte-identical page from the pinned version", reopened && previewBefore.html === previewAfter.html);
const inEditor = await B.waitFrame(`(() => { const tabs = document.querySelectorAll(".cp-dir__tab"); if (tabs.length !== 3) return null; tabs[1].click();
  const shown = [...document.querySelectorAll(".cp-dir__panel")].filter((p) => !p.hidden); return shown.length === 1 && /Кардіологія/.test(shown[0].textContent) ? "ok" : null; })()`);
check("treatment-area tabs work inside the editor preview", inEditor === "ok");
await B.click("#de-client");
check("client mode shows the public page", await B.waitFrame(`document.documentElement.dataset.mode === "public" && document.documentElement.dataset.template === "clinic-pure@1.0.0"`));
await sleep(1200);
await B.shot("04-editor-client-mode");
check("editor: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
check("editor: no requests outside the app, no Three.js", external(B, reqFrom, [APP]).length === 0 && !B.requests.slice(reqFrom).some((r) => /ps-scenes/.test(r.url)),
  external(B, reqFrom, [APP]).slice(0, 5).join(" "));
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: stored.revision });

// 3. the client link /p/{token}, desktop
const share = await api(`/api/demo-studio/demos/${created.id}/share`, "POST");
const pUrl = share.url.replace(/^https?:\/\/[^/]+/, APP);
from = B.log.length; reqFrom = B.requests.length;
await B.send("Network.clearBrowserCache").catch(() => {});
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete" && document.querySelector(".cp-hero__title")`, 15000);
await sleep(2500);
// the browser loads a subset when text needs it (₴ lives in cyrillic-ext): ask for it, as a heading with ₴ would
const fonts = await B.js(`Promise.all([document.fonts.load('500 40px "Onest Variable"', "ҐґЄєІіЇї₴"), document.fonts.load('400 16px "Golos Text Variable"', "ҐґЄєІіЇї₴")]).then(() => document.fonts.ready).then(() => {
  const faces = [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family);
  return { faces: [...new Set(faces)], h1: getComputedStyle(document.querySelector(".cp-hero__title")).fontFamily, body: getComputedStyle(document.body).fontFamily,
    check: document.fonts.check('500 40px "Onest Variable"', "ҐґЄєІіЇї₴") && document.fonts.check('400 16px "Golos Text Variable"', "ҐґЄєІіЇї₴") };
})`);
check("fonts: Onest + Golos Text loaded from the library, cyrillic faces for Ґ Є І Ї ₴", fonts.check && fonts.faces.includes("Onest Variable")
  && fonts.faces.includes("Golos Text Variable") && /Onest Variable/.test(fonts.h1) && /Golos Text Variable/.test(fonts.body), JSON.stringify(fonts));
const glyphs = await B.js(`(() => { const c = document.createElement("canvas").getContext("2d"); const out = {};
  for (const ch of "ҐЄІЇ₴") { c.font = '500 80px "Onest Variable", monospace'; const a = c.measureText(ch).width; c.font = '500 80px monospace'; out[ch] = [Math.round(a), Math.round(c.measureText(ch).width)]; }
  return out; })()`);
check("Ukrainian glyphs come from Onest itself (metrics differ from the fallback font)", Object.values(glyphs).every(([a, b]) => a > 0 && a !== b), JSON.stringify(glyphs));
// load performance of this machine (localhost, so network time is ~0: these are rendering numbers)
const perf = await B.js(`new Promise((ok) => { const out = { lcp: 0, cls: 0 };
  new PerformanceObserver((l) => { for (const e of l.getEntries()) { out.lcp = Math.round(e.startTime); out.lcp_element = e.element ? (e.element.className || e.element.tagName) : e.url; out.lcp_render_ms = Math.round(e.renderTime || 0); out.lcp_load_ms = Math.round(e.loadTime || 0); } }).observe({ type: "largest-contentful-paint", buffered: true });
  new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) out.cls += e.value; }).observe({ type: "layout-shift", buffered: true });
  setTimeout(() => { const nav = performance.getEntriesByType("navigation")[0]; const res = performance.getEntriesByType("resource");
    ok({ ...out, cls: Math.round(out.cls * 1000) / 1000, fcp: Math.round((performance.getEntriesByName("first-contentful-paint")[0] || {}).startTime || 0),
      dcl: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd), requests: res.length }); }, 1500); })`);
measures.load_desktop = { ...perf, note: "localhost, 1440x900, this machine (network time ~0: rendering numbers)" };
check("load: no layout shift, LCP measured (localhost)", perf.cls < 0.1 && perf.lcp > 0, JSON.stringify(perf));
check("/p/: no Three.js bundle requested (no 3D in this template)", !B.requests.slice(reqFrom).some((r) => /ps-scenes/.test(r.url)));
const motion = await B.js(`({ mode: window.PSMotion.mode, native: window.PSMotion.native })`);
check("scroll-driven animations: native CSS mode", motion.mode === "css" && motion.native, JSON.stringify(motion));
const tile = `document.querySelector("#contacts .cp-tile")`;
const before = await B.js(`getComputedStyle(${tile}).opacity`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(600);
const after = await B.js(`getComputedStyle(${tile}).opacity`);
check("reveal: hidden below the fold, visible when scrolled to (native)", Number(before) < 0.2 && Number(after) > 0.9, `${before} -> ${after}`);
const fillScale = `(() => { const m = new DOMMatrix(getComputedStyle(document.querySelector(".cp-steps__fill")).transform); return Math.round(m.a * 100) / 100; })()`;
await B.js(`document.querySelector(".cp-steps").scrollIntoView({ block: "start" }); window.scrollBy(0, -window.innerHeight * 0.95)`);
await sleep(400);
const f0 = await B.js(fillScale);
await B.js(`document.querySelector(".cp-steps").scrollIntoView({ block: "center" })`);
await sleep(500);
const f1 = await B.js(fillScale);
check("visit steps: the line is drawn by the scroll (native timeline)", f0 < 0.5 && f1 > 0.95, `${f0} -> ${f1}`);
await B.js(`window.scrollTo(0, 0)`);
await sleep(800);
// frame times while the page scrolls (rAF deltas during 3 s of wheel scrolling) — this machine
const scrollPerf = await B.js(`new Promise((ok) => { const d = []; let last = 0; let run = true;
  const f = (t) => { if (last) d.push(t - last); last = t; if (run) requestAnimationFrame(f); }; requestAnimationFrame(f);
  const step = () => window.scrollBy(0, 14); const iv = setInterval(step, 16);
  setTimeout(() => { run = false; clearInterval(iv); d.sort((a, b) => a - b);
    ok({ frames: d.length, fps: Math.round(1000 / (d.reduce((a, b) => a + b, 0) / d.length) * 10) / 10, p95_ms: Math.round(d[Math.floor(d.length * 0.95)] * 10) / 10, max_ms: Math.round(d[d.length - 1] * 10) / 10 }); }, 3000); })`);
measures.scroll_desktop = { viewport: "1440x900, DPR 1", ...scrollPerf, chrome: B.version };
check("scrolling: frame times measured on this machine (desktop)", scrollPerf.frames > 0, JSON.stringify(scrollPerf));
await B.js(`window.scrollTo(0, 0)`);
await sleep(600);
await B.shot("10-p-hero");
const hdr = await B.js(`(() => { const h = document.querySelector(".cp-header"); const n = document.querySelector(".cp-brand__name");
  return { partial: h.classList.contains("cp-partial"), compact: h.classList.contains("cp-compact"), hidden: document.querySelectorAll(".cp-nav__list .is-over").length,
    shown: [...document.querySelectorAll(".cp-nav__list > li")].filter((li) => li.offsetWidth > 0).length, overflow: document.querySelector(".cp-header__in").scrollWidth - document.querySelector(".cp-header__in").clientWidth,
    brandCut: n.scrollHeight - n.clientHeight }; })()`);
check("header 1440 px: priority+ — the items that do not fit go behind the burger, nothing overflows", hdr.partial && !hdr.compact && hdr.hidden > 0 && hdr.shown >= 6 && hdr.overflow <= 1 && hdr.brandCut <= 1, JSON.stringify(hdr));
await B.click(".cp-burger");
check("burger opens the full menu as an overlay (hidden items included)", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".cp-nav")).position === "fixed"
  && [...document.querySelectorAll(".cp-nav__list > li")].every((li) => li.offsetWidth > 0)`));
await sleep(500);
await B.shot("11-p-menu-overlay");
await B.js(`document.querySelector('.cp-nav a[href="#contacts"]').click()`);
check("an item from the overlay closes it and goes to its section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && Math.abs(document.getElementById("contacts").getBoundingClientRect().top) < 140`));
await B.js(`window.scrollTo(0, 0)`);
await sleep(500);
await B.js(`document.querySelector('.cp-hero .cp-btn--solid').click()`);
check("hero CTA «Записатися на консультацію» goes to the booking section", await B.waitFor(`Math.abs(document.getElementById("appointment").getBoundingClientRect().top) < 140`));
await B.js(`window.scrollTo(0, 0)`);
await sleep(500);
await B.click(".cp-float");
check("the booking card of the first screen goes to the booking section", await B.waitFor(`Math.abs(document.getElementById("appointment").getBoundingClientRect().top) < 140`));
const tels = await B.js(`[...document.querySelectorAll('a[href^="tel:"]')].length`);
check("call links are real tel: links (header, hero, FAQ, booking, contacts, footer)", tels >= 8, `tel links: ${tels}`);
const sections = await B.js(`[...document.querySelectorAll("main > section")].map((s) => s.id)`);
for (const id of sections.slice(1)) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(800);
  await B.shot(`12-p-${id}`);
}
await B.js(`document.getElementById("services").scrollIntoView()`);
await B.js(`[...document.querySelectorAll(".cp-dir__tab")].find((b) => /Кардіологія/.test(b.textContent)).click()`);
check("treatment areas: a tab shows its own panel", await B.js(`(() => { const p = [...document.querySelectorAll(".cp-dir__panel")].filter((x) => !x.hidden); return p.length === 1 && /Кардіологія/.test(p[0].textContent); })()`));
await B.js(`document.querySelector('.cp-dir__tab[aria-selected="true"]').focus()`);
await B.send("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
await B.send("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
check("treatment areas: ArrowDown moves to the next area (keyboard)", await B.waitFor(`document.activeElement.matches(".cp-dir__tab") && /Стоматологія/.test(document.activeElement.textContent) && document.activeElement.getAttribute("aria-selected") === "true"`, 3000));
await B.js(`document.getElementById("doctors").scrollIntoView()`);
await sleep(400);
const d0 = await B.js(`({ x: document.querySelector(".cp-team").scrollLeft, prev: document.querySelector("#doctors [data-prev]").disabled })`);
await B.click("#doctors [data-next]");
await sleep(900);
const d1 = await B.js(`({ x: document.querySelector(".cp-team").scrollLeft, prev: document.querySelector("#doctors [data-prev]").disabled })`);
check("doctors: «next» scrolls the strip, «previous» is disabled only at the start", d0.prev && d1.x > d0.x && !d1.prev, `${JSON.stringify(d0)} -> ${JSON.stringify(d1)}`);
await B.js(`document.getElementById("reviews").scrollIntoView()`);
await B.click("#reviews [data-next]");
check("reviews: «next» shows the next review and the counter follows (2 / 3)", await B.waitFor(`document.querySelector("#reviews [data-count] b").textContent === "2"`, 4000));
await B.js(`document.getElementById("faq").scrollIntoView()`);
await B.js(`document.querySelector(".cp-acc__item summary").click()`);
await sleep(700);
check("FAQ: a question opens its answer", await B.js(`(() => { const d = document.querySelector(".cp-acc__item"); return d.open && d.querySelector(".cp-acc__a").getBoundingClientRect().height > 20; })()`));
const a11y = await B.js(`(() => ({
  imgsNoAlt: [...document.querySelectorAll("img")].filter((i) => !i.hasAttribute("alt")).length,
  unnamed: [...document.querySelectorAll("button, a[href]")].filter((b) => !(b.textContent.trim() || b.getAttribute("aria-label"))).length,
  small: [...document.querySelectorAll(".cp-btn, .cp-round, .cp-burger, .cp-dir__tab, summary")].filter((b) => { const r = b.getBoundingClientRect(); return r.width && (r.height < 40); }).map((b) => b.className || b.tagName).slice(0, 5),
  h1: document.querySelectorAll("h1").length, lang: document.documentElement.lang }))()`);
check("accessibility basics: alt on every image, named buttons/links, targets >= 40 px, one h1, lang=uk", a11y.imgsNoAlt === 0 && a11y.unnamed === 0 && a11y.small.length === 0 && a11y.h1 === 1 && a11y.lang === "uk", JSON.stringify(a11y));
check("/p/: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
const pExternal = external(B, reqFrom, [APP]);
check("/p/: no requests outside the app (fonts, styles, photos all local)", pExternal.length === 0, pExternal.slice(0, 5).join(" "));

// forced JS fallback of scroll-driven animations
from = B.log.length;
await B.go(pUrl + "?ps-sda=js");
await B.waitFor(`window.PSMotion && window.PSMotion.mode === "js"`);
const fb0 = await B.js(`getComputedStyle(${tile}).opacity`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(700);
const fb1 = await B.js(`({ o: getComputedStyle(${tile}).opacity, cls: document.documentElement.classList.contains("ps-sda-js") })`);
await B.js(`document.querySelector(".cp-steps").scrollIntoView({ block: "center" })`);
await sleep(600);
const fbFill = await B.js(fillScale);
check("JS fallback (forced): --p drives the reveal and the line of the steps", Number(fb0) < 0.2 && Number(fb1.o) > 0.9 && fb1.cls && fbFill > 0.95 && errorsSince(B, from).length === 0,
  `${fb0} -> ${JSON.stringify(fb1)} fill=${fbFill}`);

// reduced motion (emulated media feature, as the OS setting sets it)
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete"`);
await sleep(1000);
const rm = await B.js(`({ mode: window.PSMotion.mode, running: document.getAnimations().filter((a) => a.playState === "running").length,
  title: getComputedStyle(document.querySelector(".cp-hero__title")).opacity, tile: getComputedStyle(${tile}).opacity,
  fill: (() => { const m = new DOMMatrix(getComputedStyle(document.querySelector(".cp-steps__fill")).transform); return m.a; })() })`);
check("reduced motion: no running animations, everything visible, the steps line full", rm.mode === "off" && rm.running === 0 && Number(rm.title) === 1 && Number(rm.tile) === 1 && rm.fill === 1, JSON.stringify(rm));
await B.shot("13-p-reduced-motion");
await B.send("Emulation.setEmulatedMedia", { features: [] });

// mobile 390 px (emulated viewport and touch on this desktop)
await B.viewport(390, 844, true, 3);
await B.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
from = B.log.length;
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete"`);
await sleep(2000);
const mob = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, callbar: getComputedStyle(document.querySelector(".cp-callbar")).display,
  callLinks: [...document.querySelectorAll(".cp-callbar a")].map((a) => a.getAttribute("href")), compact: document.querySelector(".cp-header").classList.contains("cp-compact") })`);
check("mobile 390 px: no horizontal overflow, call bar with «Зателефонувати» + «Записатися», compact header",
  mob.sw <= mob.iw && mob.callbar === "flex" && mob.callLinks.length === 2 && /^tel:/.test(mob.callLinks[0]) && mob.callLinks[1] === "#appointment" && mob.compact, JSON.stringify(mob));
await B.shot("20-mobile-hero");
const widest = await B.js(`[...document.querySelectorAll("main *, header *, footer *")].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > window.innerWidth + 1
  && !e.closest("[data-track], .cp-dir__tabs, .cp-hero__aura, .cp-map, .cp-band__rings, .cp-arch") && getComputedStyle(e).position !== "fixed"; }).slice(0, 5).map((e) => e.className || e.tagName)`);
check("mobile 390 px: no element sticks out of the screen (except scrollable strips and clipped ornaments)", widest.length === 0, JSON.stringify(widest));
await B.click(".cp-burger");
check("mobile menu opens (overlay with the sections)", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".cp-nav")).visibility === "visible"`));
await sleep(500);
await B.shot("21-mobile-menu");
await B.js(`document.querySelector('.cp-nav a[href="#doctors"]').click()`);
check("menu link closes the menu and goes to the section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && Math.abs(document.getElementById("doctors").getBoundingClientRect().top) < 140`));
await B.js(`document.getElementById("services").scrollIntoView()`);
await B.js(`[...document.querySelectorAll(".cp-dir__tab")].find((b) => /Стоматологія/.test(b.textContent)).click()`);
check("mobile: treatment areas as chips switch the panel", await B.js(`[...document.querySelectorAll(".cp-dir__panel")].filter((x) => !x.hidden).length === 1 && getComputedStyle(document.querySelector(".cp-dir__tabs")).flexDirection === "row"`));
for (const id of ["services", "doctors", "technology", "journey", "reviews", "appointment", "contacts"]) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(800);
  await B.shot(`22-mobile-${id}`);
}
const mScroll = await B.js(`new Promise((ok) => { window.scrollTo(0, 0); const d = []; let last = 0; let run = true;
  const f = (t) => { if (last) d.push(t - last); last = t; if (run) requestAnimationFrame(f); }; requestAnimationFrame(f);
  const iv = setInterval(() => window.scrollBy(0, 12), 16);
  setTimeout(() => { run = false; clearInterval(iv); d.sort((a, b) => a - b);
    ok({ frames: d.length, fps: Math.round(1000 / (d.reduce((a, b) => a + b, 0) / d.length) * 10) / 10, p95_ms: Math.round(d[Math.floor(d.length * 0.95)] * 10) / 10 }); }, 3000); })`);
measures.scroll_mobile_emulated = { viewport: "390x844, DPR 3, mobile + touch EMULATED on this desktop GPU (not a phone)", ...mScroll };
check("mobile: no console errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
await B.send("Emulation.setTouchEmulationEnabled", { enabled: false });
await B.viewport(1440, 900);

// 4. ZIP export from file://
const zipFile = join(run, "export.zip");
writeFileSync(zipFile, Buffer.from(await api(`/api/demo-studio/demos/${created.id}/export`)));
const unzip = spawnSync(PY, ["-I", "-c", "import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); z.extractall(sys.argv[2]); print('\\n'.join(z.namelist()))", zipFile, join(run, "unzipped")], { encoding: "utf8" });
const names = unzip.stdout.split(/\r?\n/);
check("ZIP export: no Three.js inside (template without 3D), fonts and licences present", unzip.status === 0 && !names.some((n) => /ps-scenes|three/.test(n))
  && names.filter((n) => n.endsWith(".woff2")).length === 6 && names.some((n) => /licenses\/onest-5\.3\.1-OFL\.txt$/.test(n)), `${names.length} files`);
const stem = readdirSync(join(run, "unzipped"))[0];
from = B.log.length; reqFrom = B.requests.length;
await B.go(pathToFileURL(join(run, "unzipped", stem, "index.html")).href);
await B.waitFor(`document.documentElement.dataset.mode === "export" && document.readyState === "complete"`, 15000);
await sleep(1200);
const zipFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const zipTabs = await B.js(`(() => { const t = document.querySelectorAll(".cp-dir__tab"); t[2].click(); return [...document.querySelectorAll(".cp-dir__panel")].filter((p) => !p.hidden).length === 1; })()`);
const zipExternal = external(B, reqFrom, ["file://"]);
check("ZIP from file://: fonts, styles, tabs work offline, no errors", zipFonts.length === 2 && zipTabs && zipExternal.length === 0 && errorsSince(B, from).length === 0,
  `fonts=${zipFonts} external=${zipExternal.slice(0, 3)} errors=${JSON.stringify(errorsSince(B, from)).slice(0, 200)}`);
await B.shot("30-zip-file");

// 5. publication on the real public server (its own CSP and MIME rules)
const pub = await api(`/api/demo-studio/demos/${created.id}/publication`, "POST");
const pubServer = spawn(PY, ["-B", join(SANDBOX, "_tools", "public_server_run.py"), run], { stdio: ["ignore", "ignore", "pipe"] });
children.push(pubServer);
let pubErr = ""; pubServer.stderr.on("data", (d) => { pubErr += d; });
let pubUp = false;
for (let i = 0; i < 100 && !pubUp; i += 1) { try { pubUp = (await fetch(`${PUB}/healthz`)).ok; } catch { await sleep(200); } }
const pubUrl = (pub.url || pub.public_url || "").replace(/^https?:\/\/[^/]+/, PUB);
const head = pubUp ? await fetch(pubUrl) : null;
const csp = head ? head.headers.get("content-security-policy") : "";
const html = head ? await head.text() : "";
const types = {};
for (const path of [(html.match(/assets\/js\/tpl[^"]+/) || [])[0], (html.match(/assets\/css\/tpl[^"]+/) || [])[0], (html.match(/assets\/images\/[^"]+/) || [])[0]]) {
  if (path) { const r = await fetch(new URL(path, pubUrl)); types[path.split("/")[1]] = `${r.status} ${r.headers.get("content-type")} ${r.headers.get("x-content-type-options")}`; }
}
check("public server serves the site with its unchanged strict CSP", pubUp && head.ok && csp === "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  `${pubUrl} ${csp} ${pubErr.slice(-200)}`);
check("public server: JS / CSS / photos with their MIME types and nosniff", Object.values(types).length === 3 && Object.values(types).every((t) => /^200 .+ nosniff$/.test(t)), JSON.stringify(types));
from = B.log.length; reqFrom = B.requests.length;
await B.go(pubUrl);
await B.waitFor(`document.readyState === "complete"`, 15000);
await sleep(1500);
const pubFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const pubTabs = await B.js(`(() => { document.querySelectorAll(".cp-dir__tab")[1].click(); return [...document.querySelectorAll(".cp-dir__panel")].filter((p) => !p.hidden).length === 1; })()`);
const pubExternal = external(B, reqFrom, [PUB]);
check("published site: fonts, tabs, motion work under the public server's CSP, no errors, no external requests",
  pubFonts.length === 2 && pubTabs && pubExternal.length === 0 && errorsSince(B, from).length === 0, `${JSON.stringify(errorsSince(B, from)).slice(0, 300)} ${pubExternal.slice(0, 3)}`);
await B.shot("40-published");
pubServer.kill();

// 6. the neighbours: noir-cinema (format 2) and an old demo (format 1) keep working
from = B.log.length;
const noirShare = await api(`/api/demo-studio/demos/${noirDemo.id}/share`, "POST");
await B.go(noirShare.url.replace(/^https?:\/\/[^/]+/, APP));
const noirOk = await B.waitFor(`document.documentElement.dataset.template === "noir-cinema@1.0.2" && ["live", "poster"].includes(document.querySelector("#hero").dataset.sceneState)`, 20000);
check("noir-cinema demo next to it: its own template and scene, no errors", noirOk && errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
from = B.log.length;
await B.go(`${APP}/demo-studio/${oldDemo.id}`);
const oldOk = await B.waitFor(READY, 20000) && await B.waitFrame(`document.documentElement.dataset.design === "premium_dark" && !document.documentElement.dataset.template`);
await B.click("#de-tab-design");
const oldDesign = await B.waitFor(`document.querySelectorAll("#de-pane-design .ds-design").length === 4`);
check("old demo: old editor, old renderer, 4 design systems", oldOk && oldDesign && errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));

server.kill();
await sleep(500);
B.ws.close(); B.proc.kill();
await sleep(500);
rmSync(run, { recursive: true, force: true });
const passed = results.filter((r) => r.ok).length;
writeFileSync(join(TMP, "browser-clinic-results.json"), JSON.stringify({ chrome: B.version, measures, results, summary: `${passed}/${results.length}` }, null, 1));
console.log(JSON.stringify(measures, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
