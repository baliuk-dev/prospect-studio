// Stage 6 browser checks of aurora-glass 1.1.0 (a technology brand / studio; 1.0.0 stays for its demos) —
// the third template of the library, the first with the
// glass scene (vendor three 0.187.1 = build 2 of the scene bundle) — on a TEMPORARY app instance
// (_tools/demo_v1_server.py: own database, storage, public folder) that reads the given template store
// (default: the app's real store). Headless Chrome over CDP with the real GPU, every external host
// unresolvable and every request recorded.
//   editor: creation dialog, a new demo (template titles, 3D on), the demo opens, the glass scene live in
//     the sandboxed preview, template panel (palettes, intensity, labelled 3D parameters) changes the page,
//     inline edit, undo / redo, save, reopen identical, the capabilities console inside the preview, client mode
//   /p/{token}: the glass scene on the GPU (build 2 only), the photo over the glass, Unbounded / Manrope
//     with real Ukrainian glyphs, load metrics, native scroll-driven reveal, the aura flowing with the
//     scroll, the orbit gallery bending, FPS and scroll frame times, the cursor light and tilt on glass,
//     priority+ pill and its shrinking on scroll, the overlay menu, the light horizons and the depth
//     transition between sections, the statement beam, every CTA / console / carousel / tab / FAQ,
//     the scene pausing off screen, accessibility basics, two slow-device EMULATIONS (CPU x40, ~16 fps),
//     the forced JS fallback, reduced motion (emulated media feature), mobile 390 px (emulated viewport)
//   ZIP from file://, publication on the real public server (its own CSP / MIME rules), no WebGL
//   a demo pinned to aurora-glass 1.0.0, noir-cinema (keeps build 1), clinic-pure and an old demo next to it
// Usage: node _tools/aurora_browser.mjs [--store <dir>]
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-aurora");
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
const run = join(TMP, `run-aurora-${Date.now()}`);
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
  const profile = join(TMP, `.cdp-profile-aurora-${port}`);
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
const BUILD2 = /vendor\/three\/0\.187\.1\/files\/ps-scenes\.js$/;
const BUILD1 = /vendor\/three\/0\.187\.0\/files\/ps-scenes\.js$/;
const SCENE = `document.querySelector("#hero").dataset.sceneState`;

// ---------- data: a demo of aurora-glass with every field filled ----------
const lead = await api("/api/crm/leads", "POST", { name: "Студія «Полярис» (тест)" });
await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380443334455" });
const oldLead = await api("/api/crm/leads", "POST", { name: "Стара кав'ярня" });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];
const noirDemo = await api("/api/demo-studio/library/demos", "POST", { business_id: oldLead.id, template: "noir-cinema" });
const clinicDemo = await api("/api/demo-studio/library/demos", "POST", { business_id: oldLead.id, template: "clinic-pure" });
const auroraOld = await api("/api/demo-studio/library/demos", "POST", { business_id: oldLead.id, template: "aurora-glass", version: "1.0.0" });
const created = await api("/api/demo-studio/library/demos", "POST", { business_id: lead.id, template: "aurora-glass" });
const ids = {};
for (let i = 1; i <= 15; i += 1) {
  const photo = spawnSync(PY, ["-B", "-c", `import sys; from tests.aurora_data import photo; sys.stdout.buffer.write(photo(${i}))`], { cwd: SANDBOX, env: PYENV });
  const form = new FormData();
  form.append("file", new Blob([photo.stdout], { type: "image/jpeg" }), `photo-${i}.jpg`);
  ids[i] = (await api(`/api/demo-studio/demos/${created.id}/assets`, "POST", null, form)).id;
}
let detail = await api(`/api/demo-studio/demos/${created.id}`);
const ref = detail.site_spec.library;
const generated = detail.site_spec;
check("a new demo from aurora-glass gets 1.1.0: 10 sections with the template's titles, 3D scene on, palette «Північне сяйво»", generated.sections.length === 10
  && generated.library.version === "1.1.0"
  && generated.sections.map((s) => s.title).join("|") === "Головна|Продукт і послуги|Переваги|Можливості|Заклик|Галерея|Кейси й відгуки|Питання|Співпраця|Контакти"
  && generated.scene.enabled === true && generated.theme.palette === "borealis" && generated.theme.extra.aura === "#2aa8ff", generated.sections.map((s) => s.title).join("|"));
const specText = spawnSync(PY, ["-B", "-m", "tests.aurora_data", JSON.stringify(ref), JSON.stringify(ids)], { cwd: SANDBOX, encoding: "utf8", env: PYENV }).stdout;
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: detail.revision });
detail = await api(`/api/demo-studio/demos/${created.id}`);
check("full content saved, pinned id / version / hash", ref.template === "aurora-glass" && ref.version === "1.1.0"
  && /^[0-9a-f]{64}$/.test(ref.package_hash) && detail.site_spec.sections.length === 14, JSON.stringify(ref));

// 1. creation dialog
let from = B.log.length;
await B.go(`${APP}/demo-studio`);
await B.waitFor(`document.getElementById("ds-create-open") && !document.getElementById("ds-create-open").disabled`);
for (let i = 0; i < 20 && !(await B.js(`Boolean(document.querySelector("dialog.ds-create[open]"))`)); i += 1) { await B.click("#ds-create-open"); await sleep(500); }
check("creation dialog offers aurora-glass next to noir-cinema and clinic-pure", await B.waitFor(`(() => { const v = [...document.querySelectorAll('dialog select[name="library"] option')].map((o) => o.value); return ["aurora-glass", "noir-cinema", "clinic-pure"].every((x) => v.includes(x)); })()`));
await B.shot("01-create-dialog");

// 2. editor
const READY = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
from = B.log.length;
let reqFrom = B.requests.length;
await B.go(`${APP}/demo-studio/${created.id}`);
const opened = await B.waitFor(READY, 25000);
const inFrame = await B.waitFrame(`document.documentElement.dataset.template === "aurora-glass@1.1.0" && document.querySelectorAll("[data-ps-section]").length === 14 && document.documentElement.classList.contains("ps-visual")`, 20000);
check("editor opens the aurora-glass 1.1.0 demo (library renderer, 14 sections, visual editing)", opened && inFrame);
const liveInEditor = await B.waitFrame(`${SCENE} === "live" && window.__psScene.info() && window.__psScene.info().preset === "glass" && window.__psScene.info().build`, 25000);
check("the glass scene (bundle build 2) is live inside the sandboxed editor preview", liveInEditor === 2, `build ${liveInEditor}`);
await sleep(2500);
await B.shot("02-editor");
await B.click("#de-tab-design");
const panel = await B.waitFor(`(() => { const t = document.getElementById("de-pane-design").textContent; return /Aurora Glass/.test(t) && document.querySelectorAll("#de-pane-design .ds-palette").length === 4
  && /Переломлення скла/.test(t) && /Перламутр/.test(t) && /Світло за курсором/.test(t); })()`);
check("template panel: 4 palettes, intensity, 3D scene with labelled parameters", panel);
await B.js(`[...document.querySelectorAll("#de-pane-design .ds-palette")].find((b) => /Перлина/.test(b.textContent)).click()`);
check("palette «Перлина» changes the page (accent, light theme) before saving", await B.waitFrame(`getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() === "#4434cc" && document.documentElement.classList.contains("theme-light")`));
await B.js(`(() => { const sel = [...document.querySelectorAll("#de-pane-design select")].find((s) => [...s.options].some((o) => o.value === "expressive")); sel.value = "expressive"; sel.dispatchEvent(new Event("change", { bubbles: true })); })()`);
check("motion intensity «Виразно» reaches the page", await B.waitFrame(`document.documentElement.dataset.intensity === "expressive"`));
await B.js(`(() => { const r = document.querySelector('#de-pane-design input[type=range][aria-label="Переломлення скла"]'); r.value = "0.3"; r.dispatchEvent(new Event("input", { bubbles: true })); })()`);
check("3D parameter «Переломлення скла» reaches the scene", await B.waitFrame(`JSON.parse(document.querySelector("#hero").dataset.sceneParams).refraction === 0.3`));
await sleep(2500);
await B.shot("03-editor-pearl");
await B.click("#de-tab-sections");
await B.js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
await B.waitFor(`document.querySelector('[data-path="hero:title"]')`);
const edited = "Сяйво: ҐЄІЇ ₴";
await B.js(`(() => { const el = ${INPUT("hero:title")}; el.focus(); el.select(); })()`);
await B.send("Input.insertText", { text: edited });
check("edit shows in the preview before saving", await B.waitFrame(`document.querySelector(".ag-hero__title").textContent === ${JSON.stringify(edited)}`));
await B.click("#de-undo");
check("undo", await B.waitFor(`(${INPUT("hero:title")}).value !== ${JSON.stringify(edited)}`));
await B.click("#de-redo");
check("redo", await B.waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
await B.click("#de-save");
await B.waitFor(READY, 15000);
const stored = await api(`/api/demo-studio/demos/${created.id}`);
check("save keeps template id, version, hash and the template settings (palette, intensity, 3D parameter)", stored.site_spec.library.package_hash === ref.package_hash
  && stored.site_spec.library.version === "1.1.0" && stored.site_spec.theme.palette === "pearl" && stored.site_spec.motion.intensity === "expressive"
  && stored.site_spec.scene.params.refraction === 0.3 && stored.site_spec.sections[0].content.title === edited);
const previewBefore = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: stored.site_spec });
await B.go(`${APP}/demo-studio/${created.id}`);
await B.waitFor(READY, 25000);
const reopened = await B.waitFrame(`document.querySelector(".ag-hero__title") && document.querySelector(".ag-hero__title").textContent === ${JSON.stringify(edited)} && document.documentElement.dataset.template === "aurora-glass@1.1.0"`);
const previewAfter = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: (await api(`/api/demo-studio/demos/${created.id}`)).site_spec });
check("reopened: same state, byte-identical page from the pinned version", reopened && previewBefore.html === previewAfter.html);
const inEditor = await B.waitFrame(`(() => { const tabs = document.querySelectorAll("#capabilities .ag-console__tab"); if (tabs.length !== 3) return null; tabs[1].click();
  const shown = [...document.querySelectorAll("#capabilities .ag-console__panel")].filter((p) => !p.hidden && getComputedStyle(p).display !== "none"); return shown.length === 1 && /Анімація інтерфейсу/.test(shown[0].textContent) ? "ok" : null; })()`);
check("the capabilities console works inside the editor preview (one panel at a time)", inEditor === "ok");
await B.click("#de-client");
check("client mode shows the public page", await B.waitFrame(`document.documentElement.dataset.mode === "public" && document.documentElement.dataset.template === "aurora-glass@1.1.0"`));
await sleep(1500);
await B.shot("04-editor-client-mode");
check("editor: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
check("editor: no requests outside the app; the scene bundle is build 2 (0.187.1), never build 1", external(B, reqFrom, [APP]).length === 0
  && B.requests.slice(reqFrom).some((r) => BUILD2.test(r.url)) && !B.requests.slice(reqFrom).some((r) => BUILD1.test(r.url)), external(B, reqFrom, [APP]).slice(0, 5).join(" "));
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: stored.revision });

// 3. the client link /p/{token}, desktop, real GPU
const share = await api(`/api/demo-studio/demos/${created.id}/share`, "POST");
const pUrl = share.url.replace(/^https?:\/\/[^/]+/, APP);
from = B.log.length; reqFrom = B.requests.length;
await B.send("Network.clearBrowserCache").catch(() => {});
await B.go(pUrl);
const live = await B.waitFor(`${SCENE} === "live"`, 20000);
const sceneInfo = await B.js(`window.__psScene.info()`);
check("/p/: the glass scene renders on the GPU (Three.js r187, bundle build 2, shaders compiled before the first frame)",
  live && sceneInfo && sceneInfo.three === "187" && sceneInfo.preset === "glass" && sceneInfo.build === 2 && sceneInfo.compile_ms >= 0, JSON.stringify(sceneInfo));
const around = await B.js(`getComputedStyle(document.querySelector(".ps-scene-canvas")).getPropertyValue("--ps-scene-around").trim()`);
check("hero photo floats over the glass: the page asks the scene to keep the middle free", around === "1" && await B.js(`document.querySelector(".ag-hero__photo") && Number(getComputedStyle(document.querySelector(".ag-hero__photo")).zIndex) > Number(getComputedStyle(document.querySelector(".ag-hero__stage")).zIndex)`), around);
await sleep(2000);
const fonts = await B.js(`Promise.all([document.fonts.load('300 40px "Unbounded Variable"', "ҐґЄєІіЇї₴"), document.fonts.load('400 16px "Manrope Variable"', "ҐґЄєІіЇї₴")]).then(() => document.fonts.ready).then(() => {
  const faces = [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family);
  return { faces: [...new Set(faces)], h1: getComputedStyle(document.querySelector(".ag-hero__title")).fontFamily, body: getComputedStyle(document.body).fontFamily,
    check: document.fonts.check('300 40px "Unbounded Variable"', "ҐґЄєІіЇї₴") && document.fonts.check('400 16px "Manrope Variable"', "ҐґЄєІіЇї₴") };
})`);
check("fonts: Unbounded + Manrope loaded from the library, cyrillic faces for Ґ Є І Ї ₴", fonts.check && fonts.faces.includes("Unbounded Variable")
  && fonts.faces.includes("Manrope Variable") && /Unbounded Variable/.test(fonts.h1) && /Manrope Variable/.test(fonts.body), JSON.stringify(fonts));
const glyphs = await B.js(`(() => { const c = document.createElement("canvas").getContext("2d"); const out = {};
  for (const f of ["Unbounded Variable", "Manrope Variable"]) for (const ch of "ҐЄІЇ₴") { c.font = '400 80px "' + f + '", monospace'; const a = c.measureText(ch).width; c.font = '400 80px monospace'; out[f.split(" ")[0] + ch] = [Math.round(a), Math.round(c.measureText(ch).width)]; }
  return out; })()`);
check("Ukrainian glyphs come from Unbounded and Manrope themselves (metrics differ from the fallback font)", Object.values(glyphs).every(([a, b]) => a > 0 && a !== b), JSON.stringify(glyphs));
const perf = await B.js(`new Promise((ok) => { const out = { lcp: 0, cls: 0 };
  new PerformanceObserver((l) => { for (const e of l.getEntries()) { out.lcp = Math.round(e.startTime); out.lcp_element = e.element ? (e.element.className || e.element.tagName) : e.url; out.lcp_load_ms = Math.round(e.loadTime || 0); } }).observe({ type: "largest-contentful-paint", buffered: true });
  new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) out.cls += e.value; }).observe({ type: "layout-shift", buffered: true });
  setTimeout(() => { const nav = performance.getEntriesByType("navigation")[0];
    ok({ ...out, cls: Math.round(out.cls * 1000) / 1000, fcp: Math.round((performance.getEntriesByName("first-contentful-paint")[0] || {}).startTime || 0),
      dcl: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd), requests: performance.getEntriesByType("resource").length,
      first_frame: Math.round((window.__psScene.events.find((e) => e.name === "first-frame") || {}).t || 0),
      bundle_loaded: Math.round((window.__psScene.events.find((e) => e.name === "bundle-loaded") || {}).t || 0) }); }, 1200); })`);
measures.load_desktop = { ...perf, note: "localhost, 1440x900, this machine (network time ~0: rendering numbers)" };
check("load: no layout shift, LCP and the first 3D frame measured (localhost)", perf.cls < 0.1 && perf.lcp > 0 && perf.first_frame > 0, JSON.stringify(perf));
check("/p/: the bundle of build 2 is requested once, from the library route (build 1 never)", B.requests.slice(reqFrom).filter((r) => BUILD2.test(r.url)).length === 1
  && !B.requests.slice(reqFrom).some((r) => BUILD1.test(r.url)));
const motion = await B.js(`({ mode: window.PSMotion.mode, native: window.PSMotion.native })`);
check("scroll-driven animations: native CSS mode", motion.mode === "css" && motion.native, JSON.stringify(motion));
const tile = `document.querySelector("#contacts .ag-tile")`;
const before = await B.js(`getComputedStyle(${tile}).opacity`);
const sky0 = await B.js(`getComputedStyle(document.querySelector(".ag-sky__a")).translate`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(700);
const after = await B.js(`getComputedStyle(${tile}).opacity`);
const sky1 = await B.js(`getComputedStyle(document.querySelector(".ag-sky__a")).translate`);
check("reveal: hidden below the fold, visible when scrolled to (native)", Number(before) < 0.2 && Number(after) > 0.9, `${before} -> ${after}`);
check("the aura flows with the scroll (native scroll timeline of the page)", sky0 !== sky1, `${sky0} -> ${sky1}`);
await B.js(`document.querySelector("#gallery .ag-orbit").scrollIntoView({ block: "center" })`);
await sleep(700);
const bend = await B.js(`(() => { const items = [...document.querySelectorAll("#gallery .ag-orbit__fig")]; const t = document.querySelector("#gallery .ag-orbit").getBoundingClientRect();
  return items.map((f) => { const r = f.parentElement.getBoundingClientRect(); return { off: Math.round((r.left + r.width / 2 - (t.left + t.width / 2)) / (t.width / 2) * 100) / 100, m: getComputedStyle(f).transform }; }); })()`);
const centre = bend.reduce((a, b) => (Math.abs(b.off) < Math.abs(a.off) ? b : a));
const side = bend.find((b) => Math.abs(b.off) > 0.6);
check("gallery orbit: photos bend with their place in the strip (the centre faces you, the sides turn away)", side && side.m !== "none" && side.m !== centre.m
  && (centre.m === "none" || /^matrix\(1, 0, 0, 1/.test(centre.m) || Math.abs(centre.off) < 0.2), JSON.stringify(bend).slice(0, 300));
await B.js(`window.scrollTo(0, 0)`);
await sleep(3500);
const fps = await B.js(`new Promise((ok) => { let n = 0; const t0 = performance.now(); const f = (t) => { n += 1; if (t - t0 < 6000) requestAnimationFrame(f); else ok({ fps: Math.round(n * 10000 / (t - t0)) / 10 }); }; requestAnimationFrame(f); })`);
const info = await B.js(`window.__psScene.info()`);
measures.desktop = { viewport: "1440x900, DPR 1", page_raf_fps: fps.fps, scene_fps: info.fps, quality: info.quality, degraded: info.degraded, gpu: info.gpu,
  calls: info.calls, triangles: info.triangles, compile_ms: info.compile_ms, chrome: B.version };
check("FPS measured on this machine's GPU (desktop 1440x900, high quality kept)", fps.fps > 0 && info.quality === "high" && !info.degraded, JSON.stringify(measures.desktop));
const scrollPerf = await B.js(`new Promise((ok) => { const d = []; let last = 0; let run = true;
  const f = (t) => { if (last) d.push(t - last); last = t; if (run) requestAnimationFrame(f); }; requestAnimationFrame(f);
  const iv = setInterval(() => window.scrollBy(0, 14), 16);
  setTimeout(() => { run = false; clearInterval(iv); d.sort((a, b) => a - b);
    ok({ frames: d.length, fps: Math.round(1000 / (d.reduce((a, b) => a + b, 0) / d.length) * 10) / 10, p95_ms: Math.round(d[Math.floor(d.length * 0.95)] * 10) / 10, max_ms: Math.round(d[d.length - 1] * 10) / 10 }); }, 3000); })`);
measures.scroll_desktop = { viewport: "1440x900, DPR 1, from the 3D hero down", ...scrollPerf };
check("scrolling: frame times measured on this machine (desktop, through the 3D hero)", scrollPerf.frames > 0, JSON.stringify(scrollPerf));
await B.js(`window.scrollTo(0, 0)`);
await sleep(1200);
await B.shot("10-p-hero");
// the cursor light on glass and the tilt of a product card
await B.js(`document.getElementById("showcase").scrollIntoView({ block: "start" })`);
await sleep(900);
const card = await B.js(`(() => { const r = document.querySelector(".ag-card").getBoundingClientRect(); return { x: r.left + r.width * 0.8, y: r.top + r.height * 0.25 }; })()`);
await B.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: card.x - 40, y: card.y - 30 });
await B.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: card.x, y: card.y });
await sleep(800);
const tilt = await B.js(`(() => { const c = document.querySelector(".ag-card"); return { glow: c.style.getPropertyValue("--glow"), rx: c.style.getPropertyValue("--rx"), ry: c.style.getPropertyValue("--ry"), m: getComputedStyle(c).transform }; })()`);
check("cursor over a product card: the light on the glass follows it and the card tilts", tilt.glow === "1" && parseFloat(tilt.ry) > 0 && parseFloat(tilt.rx) > 0 && tilt.m !== "none", JSON.stringify(tilt));
await B.shot("11-p-card-light");
await B.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 5, y: 5 });
await sleep(600);
check("the cursor leaves: light off, the card returns", await B.js(`document.querySelector(".ag-card").style.getPropertyValue("--glow") === "0" && !document.querySelector(".ag-card").style.getPropertyValue("--rx")`));
// cinematic transitions between sections: the horizon opens and the section rises from depth while it arrives
const transition = async () => B.js(`(() => { const sec = document.getElementById("advantages"); const top = Math.round(sec.getBoundingClientRect().top);
  const line = new DOMMatrix(getComputedStyle(sec, "::before").transform); const inner = new DOMMatrix(getComputedStyle(sec.firstElementChild).transform);
  return { top, horizon: Math.round(line.a * 100) / 100, depthY: Math.round(inner.m42), depthZ: Math.round(inner.m43 * 10) / 10, identity: inner.isIdentity }; })()`);
await B.js(`(() => { const sec = document.getElementById("advantages"); window.scrollTo(0, sec.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.92); })()`);
await sleep(500);
const tr0 = await transition();
await B.js(`document.getElementById("advantages").scrollIntoView({ block: "start" })`);
await sleep(600);
const tr1 = await transition();
check("between sections: the light horizon opens and the next section rises from depth as it arrives (native view timeline)",
  tr0.horizon < 0.5 && !tr0.identity && tr1.horizon > 0.99 && tr1.identity, `${JSON.stringify(tr0)} -> ${JSON.stringify(tr1)}`);
await B.js(`(() => { const sec = document.getElementById("statement"); window.scrollTo(0, sec.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.75); })()`);
await sleep(500);
const beam0 = await B.js(`getComputedStyle(document.querySelector("#statement .ag-beam i")).translate`);
await B.js(`(() => { const sec = document.getElementById("statement"); window.scrollTo(0, sec.getBoundingClientRect().top + window.scrollY - window.innerHeight * 0.1); })()`);
await sleep(500);
const beam1 = await B.js(`({ t: getComputedStyle(document.querySelector("#statement .ag-beam i")).translate, title: getComputedStyle(document.querySelector(".ag-statement__title")).clipPath })`);
check("statement band: the beam sweeps with the scroll and the line is uncovered", beam0 !== beam1.t && /^(none|inset\(0(px)?( 0(px)?){0,3}\))$/.test(beam1.title), `${beam0} -> ${JSON.stringify(beam1)}`);
await B.shot("11-p-statement");
await B.js(`window.scrollTo(0, 0)`);
await sleep(600);
const hdr = await B.js(`(() => { const h = document.querySelector(".ag-header"); const p = document.querySelector(".ag-pill");
  return { partial: h.classList.contains("ag-partial"), compact: h.classList.contains("ag-compact"), hidden: document.querySelectorAll(".ag-nav__list .is-over").length,
    shown: [...document.querySelectorAll(".ag-nav__list > li")].filter((li) => li.offsetWidth > 0).length, overflow: p.scrollWidth - p.clientWidth, width: Math.round(p.getBoundingClientRect().width),
    cta: getComputedStyle(document.querySelector(".ag-pill__cta")).display }; })()`);
check("pill at the top, 1440 px: priority+ (items that do not fit go behind the burger), nothing overflows, «Записатися» visible",
  hdr.partial && !hdr.compact && hdr.hidden > 0 && hdr.shown >= 6 && hdr.overflow <= 1 && hdr.cta !== "none", JSON.stringify(hdr));
await B.js(`window.scrollTo(0, 900)`);
await sleep(1200);
const small = await B.js(`(() => { const p = document.querySelector(".ag-pill"); return { scrolled: document.querySelector(".ag-header").classList.contains("is-scrolled"), width: Math.round(p.getBoundingClientRect().width),
  list: getComputedStyle(document.querySelector(".ag-nav__list")).display, burger: getComputedStyle(document.querySelector(".ag-burger")).display }; })()`);
check("the pill shrinks on scroll: narrower, the list goes behind the burger", small.scrolled && small.width < hdr.width - 300 && small.list === "none" && small.burger !== "none", `${hdr.width} -> ${JSON.stringify(small)}`);
await B.shot("12-p-pill-small");
await B.click(".ag-burger");
check("burger of the shrunk pill opens the full menu as a glass overlay (all items visible)", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".ag-nav")).position === "fixed"
  && [...document.querySelectorAll(".ag-nav__list > li")].every((li) => li.offsetWidth > 0)`));
await sleep(500);
await B.shot("13-p-menu-overlay");
await B.js(`document.querySelector('.ag-nav a[href="#contacts"]').click()`);
check("an item from the overlay closes it and goes to its section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && Math.abs(document.getElementById("contacts").getBoundingClientRect().top) < 140`));
await B.js(`window.scrollTo(0, 0)`);
await sleep(500);
await B.js(`document.querySelector('.ag-hero .ag-btn--solid').click()`);
check("hero CTA «Обговорити проєкт» goes to the collaboration section", await B.waitFor(`Math.abs(document.getElementById("contact").getBoundingClientRect().top) < 140`));
await B.js(`window.scrollTo(0, 0)`);
await sleep(500);
await B.js(`document.querySelector('.ag-hero .ag-btn--glass').click()`);
check("hero second CTA «Наші можливості» goes to the capabilities console", await B.waitFor(`Math.abs(document.getElementById("capabilities").getBoundingClientRect().top) < 140`));
const tels = await B.js(`[...document.querySelectorAll('a[href^="tel:"]')].length`);
check("call links are real tel: links (pill, facts, statement, collaboration, contacts, footer, menu)", tels >= 10, `tel links: ${tels}`);
const sections = await B.js(`[...document.querySelectorAll("main > section")].map((s) => s.id)`);
for (const id of sections.slice(1)) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(900);
  await B.shot(`14-p-${id}`);
}
const paused = await B.js(`new Promise((ok) => { const a = window.__psScene.info().frames; setTimeout(() => ok([a, window.__psScene.info().frames]), 1500); })`);
check("the scene pauses when the first screen is off screen", paused[0] === paused[1], JSON.stringify(paused));
await B.js(`document.getElementById("capabilities").scrollIntoView()`);
await sleep(400);
const shownPanels = `[...document.querySelectorAll("#capabilities .ag-console__panel")].filter((p) => !p.hidden && getComputedStyle(p).display !== "none")`;
const c0 = await B.js(`${shownPanels}.map((p) => p.querySelector("h3").textContent)`);
await B.js(`[...document.querySelectorAll("#capabilities .ag-console__tab")].find((b) => /Доступність/.test(b.textContent)).click()`);
await sleep(700);
const c1 = await B.js(`${shownPanels}.map((p) => p.querySelector("h3").textContent)`);
check("capabilities console: one panel at a time, a tab shows its own capability", c0.length === 1 && c1.length === 1 && c1[0] === "Доступність" && c0[0] !== c1[0], `${c0} -> ${c1}`);
await B.js(`document.querySelector('#capabilities .ag-console__tab[aria-selected="true"]').focus()`);
await B.send("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
await B.send("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowDown", code: "ArrowDown", windowsVirtualKeyCode: 40 });
check("capabilities console: ArrowDown moves to the next capability (keyboard, wraps around)", await B.waitFor(`document.activeElement.matches(".ag-console__tab") && /WebGL/.test(document.activeElement.textContent) && document.activeElement.getAttribute("aria-selected") === "true"`, 3000));
await B.js(`document.getElementById("gallery").scrollIntoView()`);
const g0 = await B.js(`document.querySelector(".ag-orbit").scrollLeft`);
await B.click("#gallery [data-next]");
await sleep(900);
check("gallery orbit: «next» moves to the following photos", await B.js(`document.querySelector(".ag-orbit").scrollLeft`) > g0);
await B.js(`document.getElementById("plans").scrollIntoView()`);
await B.js(`[...document.querySelectorAll("#plans .ag-tab")].find((b) => /Розробка/.test(b.textContent)).click()`);
check("plans: a group tab shows its own rows", await B.js(`(() => { const p = [...document.querySelectorAll("#plans .ag-prices__panel")].filter((x) => !x.hidden); return p.length === 1 && /Лендинг з 3D/.test(p[0].textContent); })()`));
await B.js(`document.querySelector('#plans .ag-tab[aria-selected="true"]').focus()`);
await B.send("Input.dispatchKeyEvent", { type: "keyDown", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
await B.send("Input.dispatchKeyEvent", { type: "keyUp", key: "ArrowRight", code: "ArrowRight", windowsVirtualKeyCode: 39 });
check("plans: ArrowRight moves to the next group (keyboard)", await B.waitFor(`document.activeElement.matches(".ag-tab") && /Підтримка/.test(document.activeElement.textContent) && document.activeElement.getAttribute("aria-selected") === "true"`, 3000));
await B.js(`document.getElementById("cases").scrollIntoView()`);
await B.click("#cases [data-next]");
check("cases: «next» shows the next case and the counter follows (2 / 3)", await B.waitFor(`document.querySelector("#cases [data-count] b").textContent === "2"`, 4000));
await B.js(`document.getElementById("faq").scrollIntoView()`);
await B.js(`document.querySelector(".ag-acc__item summary").click()`);
await sleep(800);
check("FAQ: a question opens its answer", await B.js(`(() => { const d = document.querySelector(".ag-acc__item"); return d.open && d.querySelector(".ag-acc__a").getBoundingClientRect().height > 20; })()`));
const a11y = await B.js(`(() => ({
  imgsNoAlt: [...document.querySelectorAll("img")].filter((i) => !i.hasAttribute("alt")).length,
  unnamed: [...document.querySelectorAll("button, a[href]")].filter((b) => !(b.textContent.trim() || b.getAttribute("aria-label"))).length,
  small: [...document.querySelectorAll(".ag-btn, .ag-round, .ag-burger, .ag-tab, .ag-console__tab, .ag-link, summary, .ag-nav__list a")].filter((b) => b.offsetWidth && b.offsetHeight < 40).map((b) => (b.className || b.tagName) + ": " + b.textContent.trim().slice(0, 24) + " " + b.offsetHeight + "px").slice(0, 5),
  h1: document.querySelectorAll("h1").length, lang: document.documentElement.lang, decorAria: [...document.querySelectorAll(".ag-sky, .ag-orbits, .ag-hero__stage, .ag-halo, .ag-locus, .ag-beam, .ag-console__chrome")].every((e) => e.getAttribute("aria-hidden") === "true") }))()`);
check("accessibility basics: alt on every image, named buttons/links, targets >= 40 px, one h1, lang=uk, decoration hidden from screen readers",
  a11y.imgsNoAlt === 0 && a11y.unnamed === 0 && a11y.small.length === 0 && a11y.h1 === 1 && a11y.lang === "uk" && a11y.decorAria, JSON.stringify(a11y));
check("/p/: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
const pExternal = external(B, reqFrom, [APP]);
check("/p/: no requests outside the app (fonts, Three.js, poster, photos all local)", pExternal.length === 0, pExternal.slice(0, 5).join(" "));

// slow device, two EMULATIONS (named as such in the report)
await B.js(`window.scrollTo(0, 0)`);
await sleep(1500);
await B.send("Emulation.setCPUThrottlingRate", { rate: 40 });
await sleep(14000);
const slow = await B.js(`({ info: window.__psScene.info(), state: ${SCENE}, reason: document.querySelector("#hero").dataset.sceneReason || "" })`);
await B.send("Emulation.setCPUThrottlingRate", { rate: 1 });
measures.cpu_x40_emulated = { state: slow.state, reason: slow.reason, quality: slow.info && slow.info.quality, degraded: slow.info && slow.info.degraded, scene_fps: slow.info && slow.info.fps };
check("CPU x40 (emulated): the scene follows its own rule (<40 fps -> low quality; low <22 fps -> poster)",
  slow.state === "poster" ? slow.reason === "slow" : (slow.info.fps >= 40 || slow.info.degraded), JSON.stringify(measures.cpu_x40_emulated));
const inj = await B.send("Page.addScriptToEvaluateOnNewDocument", { source: "(() => { const raf = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = (cb) => setTimeout(() => raf(cb), 45); })()" });
await B.go(pUrl);
await B.waitFor(`${SCENE} === "live"`, 20000);
await sleep(5000);
const step1 = await B.js(`window.__psScene.info()`);
const gaveUp = await B.waitFor(`${SCENE} === "poster"`, 14000);
await sleep(1600);                                                       // the poster fades back in (1.2 s)
const step2 = await B.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, canvas: !!document.querySelector(".ps-scene-canvas"), poster: getComputedStyle(document.querySelector(".ag-hero__poster")).opacity, events: window.__psScene.events.map((e) => e.name + (e.reason ? ":" + e.reason : "")) })`);
await B.send("Page.removeScriptToEvaluateOnNewDocument", { identifier: inj.identifier });
measures.raf_16fps_emulated = { first_window: { quality: step1.quality, degraded: step1.degraded, fps: step1.fps }, then: step2 };
check("~16 fps device (emulated rAF): high -> low quality, then the poster (reason slow), canvas removed, poster visible",
  step1.degraded && step1.quality === "low" && gaveUp && step2.reason === "slow" && !step2.canvas && Number(step2.poster) === 1, JSON.stringify(measures.raf_16fps_emulated));

// forced JS fallback of scroll-driven animations
from = B.log.length;
await B.go(pUrl + "?ps-sda=js");
await B.waitFor(`window.PSMotion && window.PSMotion.mode === "js"`);
const fb0 = await B.js(`getComputedStyle(${tile}).opacity`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(700);
const fb1 = await B.js(`({ o: getComputedStyle(${tile}).opacity, cls: document.documentElement.classList.contains("ps-sda-js"), sp: document.documentElement.style.getPropertyValue("--ag-sp") })`);
await B.js(`document.querySelector("#gallery .ag-orbit").scrollIntoView({ block: "center" })`);
await sleep(500);
const fbBend = await B.js(`[...document.querySelectorAll("#gallery .ag-orbit__fig")].map((f) => f.style.getPropertyValue("--ag-o")).filter(Boolean).length`);
check("JS fallback (forced): --p drives the reveal, --ag-sp the aura, --ag-o the orbit bend", Number(fb0) < 0.2 && Number(fb1.o) > 0.9 && fb1.cls && Number(fb1.sp) > 0.3 && fbBend >= 3
  && errorsSince(B, from).length === 0, `${fb0} -> ${JSON.stringify(fb1)} bend=${fbBend}`);

// reduced motion (emulated media feature, as the OS setting sets it): no 3D download, static page
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
reqFrom = B.requests.length;
await B.go(pUrl);
await B.waitFor(`${SCENE} === "poster"`);
await sleep(1200);
const rm = await B.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, mode: window.PSMotion.mode, poster: document.querySelector(".ag-hero__poster").complete && document.querySelector(".ag-hero__poster").naturalWidth,
  posterOpacity: getComputedStyle(document.querySelector(".ag-hero__poster")).opacity, running: document.getAnimations().filter((a) => a.playState === "running").length,
  title: getComputedStyle(document.querySelector(".ag-hero__title")).opacity, tile: getComputedStyle(${tile}).opacity })`);
const rmBundle = B.requests.slice(reqFrom).some((r) => /ps-scenes\.js/.test(r.url));
check("reduced motion: poster instead of 3D, bundle not downloaded, no running animations, everything visible", rm.reason === "reduced-motion" && rm.mode === "off" && rm.poster > 0
  && Number(rm.posterOpacity) === 1 && rm.running === 0 && Number(rm.title) === 1 && Number(rm.tile) === 1 && !rmBundle, JSON.stringify(rm) + ` bundle=${rmBundle}`);
await B.shot("15-p-reduced-motion");
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "no-preference" }] });
await B.go(pUrl);
await B.waitFor(`${SCENE} === "live"`, 20000);
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
check("reduced motion switched on while the page is open: the scene is disposed, poster shown", await B.waitFor(`${SCENE} === "poster" && !document.querySelector(".ps-scene-canvas") && window.PSMotion.mode === "off"`));
await B.send("Emulation.setEmulatedMedia", { features: [] });

// mobile 390 px (emulated viewport and touch on this desktop)
await B.viewport(390, 844, true, 3);
await B.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
from = B.log.length;
await B.go(pUrl);
await B.waitFor(`${SCENE} === "live" || ${SCENE} === "poster"`, 20000);
await sleep(3000);
const mob = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, callbar: getComputedStyle(document.querySelector(".ag-callbar")).display,
  callLinks: [...document.querySelectorAll(".ag-callbar a")].map((a) => a.getAttribute("href")), compact: document.querySelector(".ag-header").classList.contains("ag-compact"),
  pill: (() => { const r = document.querySelector(".ag-pill").getBoundingClientRect(); return r.right <= window.innerWidth && r.left >= 0; })(),
  state: ${SCENE}, info: window.__psScene.info(), titleTop: Math.round(document.querySelector(".ag-hero__title").getBoundingClientRect().top) })`);
measures.mobile = { viewport: "390x844, DPR 3, mobile + touch EMULATED on the desktop GPU (not a phone)", state: mob.state, quality: mob.info && mob.info.quality, dpr: mob.info && mob.info.dpr, triangles: mob.info && mob.info.triangles };
check("mobile 390 px: no horizontal overflow, the pill fits, call bar «Зателефонувати» + «Зв’язатися», light 3D quality, the title on the first screen",
  mob.sw <= mob.iw && mob.callbar === "flex" && mob.callLinks.length === 2 && /^tel:/.test(mob.callLinks[0]) && mob.callLinks[1] === "#contact" && mob.compact && mob.pill
  && (mob.state !== "live" || mob.info.quality === "low") && mob.titleTop < 844, JSON.stringify(mob).slice(0, 400));
await B.shot("20-mobile-hero");
const widest = await B.js(`[...document.querySelectorAll("main *, header *, footer *")].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > window.innerWidth + 1
  && !e.closest("[data-track], .ag-console__list, .ag-orbits, .ag-capsule__ring, .ag-halo, .ag-hero__stage, .ag-sky, .ag-art, .ag-beam") && getComputedStyle(e).position !== "fixed"; }).slice(0, 5).map((e) => e.className || e.tagName)`);
check("mobile 390 px: no element sticks out of the screen (except scrollable strips and clipped ornaments)", widest.length === 0, JSON.stringify(widest));
await B.click(".ag-burger");
check("mobile menu opens (glass overlay with the sections)", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".ag-nav")).position === "fixed"`));
await sleep(500);
await B.shot("21-mobile-menu");
await B.js(`document.querySelector('.ag-nav a[href="#capabilities"]').click()`);
check("menu link closes the menu and goes to the section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && Math.abs(document.getElementById("capabilities").getBoundingClientRect().top) < 140`));
await B.js(`[...document.querySelectorAll("#capabilities .ag-console__tab")].find((b) => /Доступність/.test(b.textContent)).click()`);
check("mobile: the console list is a row of chips and switches the capability", await B.js(`getComputedStyle(document.querySelector(".ag-console__list")).display === "flex"
  && [...document.querySelectorAll("#capabilities .ag-console__panel")].filter((p) => !p.hidden).length === 1`));
for (const id of ["showcase", "advantages", "capabilities", "statement", "gallery", "cases", "contact", "contacts"]) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(900);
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
check("ZIP export: the bundle of build 2 only, the poster, fonts and licences", unzip.status === 0 && names.some((n) => /assets\/js\/three-0\.187\.1-files-ps-scenes\.js$/.test(n))
  && !names.some((n) => /0\.187\.0/.test(n)) && names.some((n) => /tpl-images-glass-poster\.webp$/.test(n))
  && names.filter((n) => n.endsWith(".woff2")).length === 6 && names.some((n) => /licenses\/manrope-5\.3\.0-OFL\.txt$/.test(n)), `${names.length} files`);
const stem = readdirSync(join(run, "unzipped"))[0];
from = B.log.length; reqFrom = B.requests.length;
await B.go(pathToFileURL(join(run, "unzipped", stem, "index.html")).href);
const zipLive = await B.waitFor(`document.documentElement.dataset.mode === "export" && ${SCENE} === "live"`, 20000);
const zipFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const zipTabs = await B.js(`(() => { const t = document.querySelectorAll("#capabilities .ag-console__tab"); t[2].click(); return [...document.querySelectorAll("#capabilities .ag-console__panel")].filter((p) => !p.hidden).length === 1; })()`);
const zipExternal = external(B, reqFrom, ["file://"]);
check("ZIP from file://: the glass scene, fonts, styles and the console work offline, no errors", zipLive && zipFonts.length === 2 && zipTabs && zipExternal.length === 0 && errorsSince(B, from).length === 0,
  `live=${zipLive} fonts=${zipFonts} external=${zipExternal.slice(0, 3)} errors=${JSON.stringify(errorsSince(B, from)).slice(0, 200)}`);
await sleep(1500);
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
for (const path of [(html.match(/assets\/js\/three[^"]+/) || [])[0], (html.match(/assets\/css\/tpl[^"]+/) || [])[0], (html.match(/assets\/images\/tpl[^"]+/) || [])[0],
  (html.match(/assets\/images\/(?!tpl)[^"]+/) || [])[0]]) {
  if (path) { const r = await fetch(new URL(path, pubUrl)); types[path] = `${r.status} ${r.headers.get("content-type")} ${r.headers.get("x-content-type-options")}`; }
}
check("public server serves the site with its unchanged strict CSP", pubUp && head.ok && csp === "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  `${pubUrl} ${csp} ${pubErr.slice(-200)}`);
check("public server: Three.js bundle, CSS, poster (WebP) and photos with their MIME types and nosniff", Object.values(types).length === 4 && Object.values(types).every((t) => /^200 .+ nosniff$/.test(t))
  && Object.values(types).some((t) => /image\/webp/.test(t)) && Object.values(types).some((t) => /text\/javascript/.test(t)), JSON.stringify(types));
from = B.log.length; reqFrom = B.requests.length;
await B.go(pubUrl);
const pubLive = await B.waitFor(`${SCENE} === "live"`, 20000);
const pubFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const pubExternal = external(B, reqFrom, [PUB]);
check("published site: the glass scene, fonts and motion work under the public server's CSP, no errors, no external requests",
  pubLive && pubFonts.length === 2 && pubExternal.length === 0 && errorsSince(B, from).length === 0, `${JSON.stringify(errorsSince(B, from)).slice(0, 300)} ${pubExternal.slice(0, 3)}`);
await sleep(1500);
await B.shot("40-published");
pubServer.kill();

// 6. no WebGL: a second Chrome without 3D APIs
const N = await browser(9356, ["--disable-3d-apis", "--disable-webgl"]);
await N.viewport(1440, 900);
const nFrom = N.requests.length;
await N.go(pUrl);
await N.waitFor(`${SCENE} === "poster"`, 15000);
await sleep(1500);
const nw = await N.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, poster: document.querySelector(".ag-hero__poster").naturalWidth, title: getComputedStyle(document.querySelector(".ag-hero__title")).opacity, webgl: !!document.createElement("canvas").getContext("webgl2") })`);
check("no WebGL (Chrome --disable-3d-apis): poster, no bundle download, page works", nw.reason === "no-webgl2" && nw.poster > 0 && !nw.webgl
  && !N.requests.slice(nFrom).some((r) => /ps-scenes\.js/.test(r.url)) && N.log.length === 0, JSON.stringify(nw) + JSON.stringify(N.log).slice(0, 200));
await N.shot("50-no-webgl");
N.ws.close(); N.proc.kill();

// 7. the neighbours: a demo pinned to aurora-glass 1.0.0, noir-cinema keeps build 1, clinic-pure and an old demo
from = B.log.length;
const oldAuroraShare = await api(`/api/demo-studio/demos/${auroraOld.id}/share`, "POST");
await B.go(oldAuroraShare.url.replace(/^https?:\/\/[^/]+/, APP));
check("a demo pinned to aurora-glass 1.0.0 keeps its own version and files, scene live, no errors",
  await B.waitFor(`document.documentElement.dataset.template === "aurora-glass@1.0.0" && ${SCENE} === "live"`, 20000)
  && await B.js(`[...document.querySelectorAll('link[rel="stylesheet"]')].some((l) => l.href.includes("/template/aurora-glass/1.0.0/"))`)
  && errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
from = B.log.length; reqFrom = B.requests.length;
const noirShare = await api(`/api/demo-studio/demos/${noirDemo.id}/share`, "POST");
await B.go(noirShare.url.replace(/^https?:\/\/[^/]+/, APP));
const noirOk = await B.waitFor(`document.documentElement.dataset.template === "noir-cinema@1.0.2" && ${SCENE} === "live"`, 20000);
const noirInfo = await B.js(`window.__psScene.info()`);
check("noir-cinema demo next to it: its own projector scene from build 1 (0.187.0), not build 2, no errors", noirOk && noirInfo.preset === "projector" && !noirInfo.build
  && B.requests.slice(reqFrom).some((r) => BUILD1.test(r.url)) && !B.requests.slice(reqFrom).some((r) => BUILD2.test(r.url)) && errorsSince(B, from).length === 0,
  JSON.stringify(noirInfo).slice(0, 200) + JSON.stringify(errorsSince(B, from)).slice(0, 200));
from = B.log.length;
const clinicShare = await api(`/api/demo-studio/demos/${clinicDemo.id}/share`, "POST");
await B.go(clinicShare.url.replace(/^https?:\/\/[^/]+/, APP));
check("clinic-pure demo next to it: its own template, no 3D, no errors", await B.waitFor(`document.documentElement.dataset.template === "clinic-pure@1.0.0" && document.readyState === "complete"`, 15000)
  && !(await B.js(`Boolean(document.querySelector("[data-scene]"))`)) && errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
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
writeFileSync(join(TMP, "browser-aurora-results.json"), JSON.stringify({ chrome: B.version, measures, results, summary: `${passed}/${results.length}` }, null, 1));
console.log(JSON.stringify(measures, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
