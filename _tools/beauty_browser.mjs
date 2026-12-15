// Stage 8 browser checks of beauty-spa 1.0.0 — the fourth template of the library (beauty salon,
// spa, cosmetology) — on a TEMPORARY app instance (_tools/demo_v1_server.py: own database,
// storage, public folder) that reads the given template store (default: the app's real store).
// Headless Chrome over CDP, every external host unresolvable and every request recorded.
//   editor: creation dialog, a new demo (template titles, no 3D), the demo opens, template panel
//     (palettes, intensity; no 3D controls) changes the page, inline edit, undo / redo, save +
//     version, reopen identical, the treatment-menu stage inside the preview, client mode
//   /p/{token}: Noto Serif Display (+ italic) / Montserrat with real Ukrainian glyphs, load metrics,
//     no Three.js, native scroll-driven reveal, ambient motion (pebble, seal, ribbon), scroll frame
//     times, the full-screen menu, every CTA / stage / carousel / FAQ, accessibility basics, the
//     palettes, the forced JS fallback, reduced motion, tablet 820 px, mobile 390 px (emulated)
//   one click for a lead of the category «Салони краси» (stage 7 rules): beauty-spa, nothing invented
//   ZIP from file://, publication on the real public server (its own CSP / MIME rules)
//   noir-cinema and an old demo next to it
// Usage: node _tools/beauty_browser.mjs [--store <dir>] [--quick]
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-beauty");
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
const run = join(TMP, `run-beauty-${Date.now()}`);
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
  const profile = join(TMP, `.cdp-profile-beauty-${port}`);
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
const B = await browser(9356, GPU);
await B.viewport(1440, 900);
const QUICK = process.argv.includes("--quick");          // design iterations: data + /p/ screenshots only
// Known and expected: the CRM shell's GSAP from a CDN (pre-existing, stage 1 finding) and the favicon.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5|favicon\.ico/;
const errorsSince = (b, from) => b.log.slice(from).filter((e) => !KNOWN.test(`${e.text} ${e.url || ""}`));
const external = (b, from, allowed) => b.requests.slice(from).map((r) => r.url)
  .filter((u) => !allowed.some((a) => u.startsWith(a)) && !u.startsWith("data:") && !u.startsWith("about:") && !KNOWN.test(u));
const READY = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
const near = (id) => `Math.abs(document.getElementById(${JSON.stringify(id)}).getBoundingClientRect().top) < 140`;

// ---------- data: a demo of beauty-spa with every field filled ----------
const cats = Object.fromEntries((await api("/api/categories")).map((c) => [c.slug, c.id]));
const lead = await api("/api/crm/leads", "POST", { name: "Студія краси «Мальва» (тест)" });
await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380442345678" });
const oldLead = await api("/api/crm/leads", "POST", { name: "Стара кав'ярня" });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];
const noirDemo = await api("/api/demo-studio/library/demos", "POST", { business_id: oldLead.id, template: "noir-cinema" });
const created = await api("/api/demo-studio/library/demos", "POST", { business_id: lead.id, template: "beauty-spa" });
const ids = {};
for (let i = 1; i <= 14; i += 1) {
  const photo = spawnSync(PY, ["-B", "-c", `import sys; from tests.beauty_data import photo; sys.stdout.buffer.write(photo(${i}))`], { cwd: SANDBOX, env: PYENV });
  const form = new FormData();
  form.append("file", new Blob([photo.stdout], { type: "image/jpeg" }), `photo-${i}.jpg`);
  ids[i] = (await api(`/api/demo-studio/demos/${created.id}/assets`, "POST", null, form)).id;
}
let detail = await api(`/api/demo-studio/demos/${created.id}`);
const ref = detail.site_spec.library;
const generated = detail.site_spec;
check("a new demo from beauty-spa: 8 sections with the template's titles, no 3D scene, palette «Льон»", generated.sections.length === 8
  && generated.sections.map((s) => s.title).join("|") === "Головна|Послуги|Чому ми|Майстри|Галерея|Відгуки|Запис|Контакти"
  && generated.scene.enabled === false && generated.theme.palette === "linen", generated.sections.map((s) => s.title).join("|"));
const specText = spawnSync(PY, ["-B", "-m", "tests.beauty_data", JSON.stringify(ref), JSON.stringify(ids)], { cwd: SANDBOX, encoding: "utf8", env: PYENV }).stdout;
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: detail.revision });
detail = await api(`/api/demo-studio/demos/${created.id}`);
check("full content saved, pinned id / version / hash", ref.template === "beauty-spa" && ref.version === "1.0.0"
  && /^[0-9a-f]{64}$/.test(ref.package_hash) && detail.site_spec.sections.length === 11, JSON.stringify(ref));
const share = await api(`/api/demo-studio/demos/${created.id}/share`, "POST");
const pUrl = share.url.replace(/^https?:\/\/[^/]+/, APP);
let from = B.log.length;
let reqFrom = B.requests.length;

async function sectionShots(prefix, ids) {
  for (const id of ids) {
    await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
    await sleep(900);
    await B.shot(`${prefix}-${id}`);
  }
}

if (!QUICK) {
  // 1. creation dialog
  await B.go(`${APP}/demo-studio`);
  await B.waitFor(`document.getElementById("ds-create-open") && !document.getElementById("ds-create-open").disabled`);
  for (let i = 0; i < 20 && !(await B.js(`Boolean(document.querySelector("dialog.ds-create[open]"))`)); i += 1) { await B.click("#ds-create-open"); await sleep(500); }
  check("creation dialog offers beauty-spa next to noir-cinema, clinic-pure and aurora-glass", await B.waitFor(`(() => { const v = [...document.querySelectorAll('dialog select[name="library"] option')].map((o) => o.value);
    return ["beauty-spa", "noir-cinema", "clinic-pure", "aurora-glass"].every((t) => v.includes(t)); })()`));
  await B.shot("01-create-dialog");

  // 2. editor
  from = B.log.length; reqFrom = B.requests.length;
  await B.go(`${APP}/demo-studio/${created.id}`);
  const opened = await B.waitFor(READY, 25000);
  const inFrame = await B.waitFrame(`document.documentElement.dataset.template === "beauty-spa@1.0.0" && document.querySelectorAll("[data-ps-section]").length === 11 && document.documentElement.classList.contains("ps-visual")`, 20000);
  check("editor opens the beauty-spa demo (library renderer, 11 sections, visual editing)", opened && inFrame);
  await sleep(2000);
  await B.shot("02-editor");
  await B.click("#de-tab-design");
  const panel = await B.waitFor(`/Beauty Spa/.test(document.getElementById("de-pane-design").textContent) && document.querySelectorAll("#de-pane-design .ds-palette").length === 4
    && !/Якість 3D|3D-сцена/.test(document.getElementById("de-pane-design").textContent)`);
  check("template panel: 4 palettes, intensity, no 3D controls (the template has no scene)", panel);
  await B.js(`[...document.querySelectorAll("#de-pane-design .ds-palette")].find((b) => /Какао/.test(b.textContent)).click()`);
  check("palette «Какао» changes the page before saving (dark theme)", await B.waitFrame(`getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() === "#d7a47c" && document.documentElement.classList.contains("theme-dark")`));
  await B.js(`(() => { const sel = [...document.querySelectorAll("#de-pane-design select")].find((s) => [...s.options].some((o) => o.value === "expressive")); sel.value = "expressive"; sel.dispatchEvent(new Event("change", { bubbles: true })); })()`);
  check("motion intensity «Виразно» reaches the page", await B.waitFrame(`document.documentElement.dataset.intensity === "expressive"`));
  await sleep(1800);
  await B.shot("03-editor-cacao");
  await B.click("#de-tab-sections");
  await B.js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
  await B.waitFor(`document.querySelector('[data-path="hero:title"]')`);
  const edited = "Тиша й догляд: ҐЄІЇ ₴";
  await B.js(`(() => { const el = ${INPUT("hero:title")}; el.focus(); el.select(); })()`);
  await B.send("Input.insertText", { text: edited });
  check("edit shows in the preview before saving", await B.waitFrame(`document.querySelector(".bs-hero__title").textContent === ${JSON.stringify(edited)}`));
  await B.click("#de-undo");
  check("undo", await B.waitFor(`(${INPUT("hero:title")}).value !== ${JSON.stringify(edited)}`));
  await B.click("#de-redo");
  check("redo", await B.waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
  await B.click("#de-save");
  await B.waitFor(READY, 15000);
  const stored = await api(`/api/demo-studio/demos/${created.id}`);
  check("save keeps template id, version, hash and the template settings", stored.site_spec.library.package_hash === ref.package_hash
    && stored.site_spec.library.version === "1.0.0" && stored.site_spec.theme.palette === "cacao" && stored.site_spec.motion.intensity === "expressive"
    && stored.site_spec.sections[0].content.title === edited);
  const versions = await api(`/api/demo-studio/demos/${created.id}/versions`).catch(() => null);
  check("a saved version is recorded in the demo history", versions && (versions.items || versions).length >= 1, JSON.stringify(versions).slice(0, 160));
  const previewBefore = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: stored.site_spec });
  await B.go(`${APP}/demo-studio/${created.id}`);
  await B.waitFor(READY, 25000);
  const reopened = await B.waitFrame(`document.querySelector(".bs-hero__title") && document.querySelector(".bs-hero__title").textContent === ${JSON.stringify(edited)} && document.documentElement.dataset.template === "beauty-spa@1.0.0"`);
  const previewAfter = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: (await api(`/api/demo-studio/demos/${created.id}`)).site_spec });
  check("reopened: same state, byte-identical page from the pinned version", reopened && previewBefore.html === previewAfter.html);
  const stageInEditor = await B.waitFrame(`(() => { const row = document.querySelectorAll(".bs-svc__row[data-shot-key]")[1]; if (!row) return null;
    row.dispatchEvent(new PointerEvent("pointerenter")); const on = document.querySelector(".bs-svc__shot.is-on"); return on && on.dataset.shot === row.dataset.shotKey ? "ok" : null; })()`);
  check("treatment menu: the stage follows the row inside the editor preview", stageInEditor === "ok");
  await B.click("#de-client");
  check("client mode shows the public page", await B.waitFrame(`document.documentElement.dataset.mode === "public" && document.documentElement.dataset.template === "beauty-spa@1.0.0"`));
  await sleep(1200);
  await B.shot("04-editor-client-mode");
  check("editor: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
  check("editor: no requests outside the app, no Three.js", external(B, reqFrom, [APP]).length === 0 && !B.requests.slice(reqFrom).some((r) => /ps-scenes/.test(r.url)),
    external(B, reqFrom, [APP]).slice(0, 5).join(" "));
  await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: stored.revision });
}

// 3. the client link /p/{token}, desktop
from = B.log.length; reqFrom = B.requests.length;
await B.send("Network.clearBrowserCache").catch(() => {});
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete" && document.querySelector(".bs-hero__title")`, 15000);
await sleep(2600);
await B.shot("10-p-hero");
const allSections = await B.js(`[...document.querySelectorAll("main > section")].map((s) => s.id)`);
if (QUICK) {
  await sectionShots("12-p", allSections.slice(1));
  await B.js(`window.scrollTo(0, document.body.scrollHeight)`); await sleep(800); await B.shot("12-p-zfooter");
  await B.click(".bs-menu"); await sleep(700); await B.shot("11-p-menu-overlay"); await B.click(".bs-menu"); await sleep(500);
  await B.viewport(390, 844, true, 3);
  await B.go(pUrl); await B.waitFor(`document.readyState === "complete"`); await sleep(2200);
  await B.shot("20-mobile-hero");
  await sectionShots("22-mobile", allSections.slice(1));
  await B.js(`window.scrollTo(0, document.body.scrollHeight)`); await sleep(800); await B.shot("22-mobile-zfooter");
  const mo = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })`);
  console.log("mobile overflow", JSON.stringify(mo), JSON.stringify(errorsSince(B, from)).slice(0, 300));
  server.kill(); B.ws.close(); B.proc.kill(); await sleep(1500); try { rmSync(run, { recursive: true, force: true }); } catch { /* busy */ }
  process.exit(0);
}
const fonts = await B.js(`Promise.all([document.fonts.load('300 40px "Noto Serif Display Variable"', "ҐґЄєІіЇї₴"), document.fonts.load('italic 300 40px "Noto Serif Display Variable"', "ҐґЄєІіЇї₴"),
  document.fonts.load('400 16px "Montserrat Variable"', "ҐґЄєІіЇї₴")]).then(() => document.fonts.ready).then(() => {
  const faces = [...document.fonts].filter((f) => f.status === "loaded");
  return { faces: [...new Set(faces.map((f) => f.family + "/" + f.style))], h1: getComputedStyle(document.querySelector(".bs-hero__title")).fontFamily, body: getComputedStyle(document.body).fontFamily,
    check: document.fonts.check('300 40px "Noto Serif Display Variable"', "ҐґЄєІіЇї₴") && document.fonts.check('italic 300 40px "Noto Serif Display Variable"', "ҐґЄєІіЇї₴")
      && document.fonts.check('400 16px "Montserrat Variable"', "ҐґЄєІіЇї₴") };
})`);
check("fonts: Noto Serif Display (upright + italic) and Montserrat loaded from the library, cyrillic faces for Ґ Є І Ї ₴", fonts.check
  && fonts.faces.includes("Noto Serif Display Variable/italic") && fonts.faces.includes("Montserrat Variable/normal")
  && /Noto Serif Display Variable/.test(fonts.h1) && /Montserrat Variable/.test(fonts.body), JSON.stringify(fonts));
const glyphs = await B.js(`(() => { const c = document.createElement("canvas").getContext("2d"); const out = {};
  for (const ch of "ҐЄІЇ₴") { c.font = '300 80px "Noto Serif Display Variable", monospace'; const a = c.measureText(ch).width; c.font = '300 80px monospace'; out[ch] = [Math.round(a), Math.round(c.measureText(ch).width)]; }
  return out; })()`);
check("Ukrainian glyphs come from Noto Serif Display itself (metrics differ from the fallback font)", Object.values(glyphs).every(([a, b]) => a > 0 && a !== b), JSON.stringify(glyphs));
const perf = await B.js(`new Promise((ok) => { const out = { lcp: 0, cls: 0 };
  new PerformanceObserver((l) => { for (const e of l.getEntries()) { out.lcp = Math.round(e.startTime); out.lcp_element = e.element ? (e.element.className || e.element.tagName) : e.url; out.lcp_load_ms = Math.round(e.loadTime || 0); } }).observe({ type: "largest-contentful-paint", buffered: true });
  new PerformanceObserver((l) => { for (const e of l.getEntries()) if (!e.hadRecentInput) out.cls += e.value; }).observe({ type: "layout-shift", buffered: true });
  setTimeout(() => { const nav = performance.getEntriesByType("navigation")[0]; const res = performance.getEntriesByType("resource");
    ok({ ...out, cls: Math.round(out.cls * 1000) / 1000, fcp: Math.round((performance.getEntriesByName("first-contentful-paint")[0] || {}).startTime || 0),
      dcl: Math.round(nav.domContentLoadedEventEnd), load: Math.round(nav.loadEventEnd), requests: res.length,
      bytes: res.reduce((a, r) => a + (r.transferSize || r.encodedBodySize || 0), 0) }); }, 1500); })`);
measures.load_desktop = { ...perf, note: "localhost, 1440x900, this machine (network time ~0: rendering numbers)" };
check("load: no layout shift, LCP measured (localhost)", perf.cls < 0.1 && perf.lcp > 0, JSON.stringify(perf));
check("/p/: no Three.js bundle requested (no 3D in this template)", !B.requests.slice(reqFrom).some((r) => /ps-scenes/.test(r.url)));
const motion = await B.js(`({ mode: window.PSMotion.mode, native: window.PSMotion.native })`);
check("scroll-driven animations: native CSS mode", motion.mode === "css" && motion.native, JSON.stringify(motion));
const ambient = await B.js(`(() => { const names = document.getAnimations().filter((a) => a.playState === "running").map((a) => a.animationName || "");
  return { names: [...new Set(names)].filter(Boolean) }; })()`);
check("gentle ambient motion runs: the pebble breathes, the seal turns, the ribbon drifts", ["bs-breathe", "bs-turn", "bs-drift"].every((n) => ambient.names.includes(n)), JSON.stringify(ambient));
const tile = `document.querySelector("#contacts .bs-rows__row")`;
const before = await B.js(`getComputedStyle(${tile}).opacity`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(600);
const after = await B.js(`getComputedStyle(${tile}).opacity`);
check("reveal: hidden below the fold, visible when scrolled to (native)", Number(before) < 0.2 && Number(after) > 0.9, `${before} -> ${after}`);
await B.js(`window.scrollTo(0, 0)`);
await sleep(800);
const scrollPerf = await B.js(`new Promise((ok) => { const d = []; let last = 0; let run = true;
  const f = (t) => { if (last) d.push(t - last); last = t; if (run) requestAnimationFrame(f); }; requestAnimationFrame(f);
  const step = () => window.scrollBy(0, 14); const iv = setInterval(step, 16);
  setTimeout(() => { run = false; clearInterval(iv); d.sort((a, b) => a - b);
    ok({ frames: d.length, fps: Math.round(1000 / (d.reduce((a, b) => a + b, 0) / d.length) * 10) / 10, p95_ms: Math.round(d[Math.floor(d.length * 0.95)] * 10) / 10, max_ms: Math.round(d[d.length - 1] * 10) / 10 }); }, 3000); })`);
measures.scroll_desktop = { viewport: "1440x900, DPR 1", ...scrollPerf, chrome: B.version };
check("scrolling: frame times measured on this machine (desktop)", scrollPerf.frames > 0, JSON.stringify(scrollPerf));
await B.js(`window.scrollTo(0, 0)`);
await sleep(600);
const hdr = await B.js(`(() => { const i = document.querySelector(".bs-header__in"); const b = document.querySelector(".bs-brand");
  return { overflow: i.scrollWidth - i.clientWidth, brandCut: b.scrollWidth - b.clientWidth, navHidden: getComputedStyle(document.querySelector(".bs-nav")).visibility }; })()`);
check("header 1440 px: menu · brand · phone + «Записатися», nothing overflows, the menu is closed", hdr.overflow <= 1 && hdr.brandCut <= 1 && hdr.navHidden === "hidden", JSON.stringify(hdr));
await B.click(".bs-menu");
check("«Меню» opens the full-screen menu with every section, contacts and booking", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".bs-nav")).visibility === "visible"
  && document.querySelectorAll(".bs-nav__list a").length === 10 && document.querySelector(".bs-menu").getAttribute("aria-expanded") === "true"`));
await sleep(700);
await B.shot("11-p-menu-overlay");
await B.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
await B.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
check("Escape closes the menu", await B.waitFor(`!document.documentElement.classList.contains("nav-open")`, 3000));
await B.click(".bs-menu");
await B.waitFor(`document.documentElement.classList.contains("nav-open")`);
await B.js(`document.querySelector('.bs-nav a[href="#contacts"]').click()`);
check("an item from the menu closes it and goes to its section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && ${near("contacts")}`));
await B.js(`window.scrollTo(0, 0)`); await sleep(500);
await B.js(`document.querySelector('.bs-hero .bs-btn--solid').click()`);
check("hero CTA «Обрати процедуру» goes to the booking section", await B.waitFor(near("booking")));
await B.js(`window.scrollTo(0, 0)`); await sleep(500);
await B.click(".bs-seal");
check("the round seal «Записатися» goes to the booking section", await B.waitFor(near("booking")));
const tels = await B.js(`[...document.querySelectorAll('a[href^="tel:"]')].length`);
const books = await B.js(`[...document.querySelectorAll('a[href="#booking"]')].length`);
check("call links are real tel: links; booking links go to #booking", tels >= 8 && books >= 8, `tel ${tels}, #booking ${books}`);
await sectionShots("12-p", allSections.slice(1));
await B.js(`window.scrollTo(0, document.body.scrollHeight)`); await sleep(800); await B.shot("12-p-zfooter");
await B.js(`document.getElementById("services").scrollIntoView()`);
await sleep(400);
const stage = await B.js(`(() => { const rows = [...document.querySelectorAll(".bs-svc__row[data-shot-key]")]; const first = document.querySelector(".bs-svc__shot.is-on").dataset.shot;
  rows[1].dispatchEvent(new PointerEvent("pointerenter")); const second = document.querySelector(".bs-svc__shot.is-on").dataset.shot;
  rows[0].querySelector("a").focus(); const third = document.querySelector(".bs-svc__shot.is-on").dataset.shot;
  return { first, second, third, keys: rows.map((r) => r.dataset.shotKey), shown: [...document.querySelectorAll(".bs-svc__shot")].filter((i) => i.classList.contains("is-on")).length }; })()`);
check("treatment menu: the stage shows the photo of the row under the pointer / in focus (one at a time)",
  stage.first === stage.keys[0] && stage.second === stage.keys[1] && stage.third === stage.keys[0] && stage.shown === 1, JSON.stringify(stage));
await sleep(900);
await B.shot("13-p-services-stage");
const ribbon = await B.js(`[...document.querySelectorAll(".bs-ribbon__set")][0].textContent`);
check("the ribbon of the first screen lists the real service names only", /Догляд за обличчям/.test(ribbon) && /Манікюр із покриттям/.test(ribbon), ribbon);
await B.js(`document.getElementById("masters").scrollIntoView()`);
await sleep(400);
const d0 = await B.js(`({ x: document.querySelector(".bs-team").scrollLeft, prev: document.querySelector("#masters [data-prev]").disabled })`);
await B.click("#masters [data-next]");
await sleep(900);
const d1 = await B.js(`({ x: document.querySelector(".bs-team").scrollLeft, prev: document.querySelector("#masters [data-prev]").disabled })`);
check("masters: «next» scrolls the strip, «previous» is disabled only at the start", d0.prev && d1.x > d0.x && !d1.prev, `${JSON.stringify(d0)} -> ${JSON.stringify(d1)}`);
await B.js(`document.getElementById("reviews").scrollIntoView()`);
await B.click("#reviews [data-next]");
check("reviews: «next» shows the next review and the counter follows (2 / 3)", await B.waitFor(`document.querySelector("#reviews [data-count] b").textContent === "2"`, 4000));
await B.js(`document.getElementById("faq").scrollIntoView()`);
await B.js(`document.querySelector(".bs-acc__item summary").click()`);
await sleep(800);
check("FAQ: a question opens its answer", await B.js(`(() => { const d = document.querySelector(".bs-acc__item"); return d.open && d.querySelector(".bs-acc__a").getBoundingClientRect().height > 20; })()`));
const a11y = await B.js(`(() => ({
  imgsNoAlt: [...document.querySelectorAll("img")].filter((i) => !i.hasAttribute("alt")).length,
  unnamed: [...document.querySelectorAll("button, a[href]")].filter((b) => !(b.textContent.trim() || b.getAttribute("aria-label"))).length,
  small: [...document.querySelectorAll(".bs-btn, .bs-round, .bs-menu, .bs-link, .bs-seal, summary, .bs-socials a, .bs-footer__nav a, .bs-rows__list a")].filter((b) => { const r = b.getBoundingClientRect(); return r.width && (r.height < 40); }).map((b) => b.className || b.tagName).slice(0, 5),
  h1: document.querySelectorAll("h1").length, lang: document.documentElement.lang }))()`);
check("accessibility basics: alt on every image, named buttons/links, targets >= 40 px, one h1, lang=uk", a11y.imgsNoAlt === 0 && a11y.unnamed === 0 && a11y.small.length === 0 && a11y.h1 === 1 && a11y.lang === "uk", JSON.stringify(a11y));
await B.js(`document.querySelector(".bs-menu").focus()`);
const focusRing = await B.js(`(() => { const s = getComputedStyle(document.activeElement); return s.outlineStyle !== "none" || document.activeElement.matches(":focus-visible"); })()`);
check("visible keyboard focus (:focus-visible ring)", focusRing);
check("/p/: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
const pExternal = external(B, reqFrom, [APP]);
check("/p/: no requests outside the app (fonts, styles, photos, art all local)", pExternal.length === 0, pExternal.slice(0, 5).join(" "));

// palettes on the client page: every palette renders without errors (screenshots of the first screen)
for (const key of ["sage", "powder", "cacao"]) {
  const pal = JSON.parse(spawnSync(PY, ["-B", "-c", `import json; m = json.load(open("scripts/library/src/templates/beauty-spa/template.json", encoding="utf-8")); print(json.dumps(m["palettes"]["${key}"]["colors"]))`], { cwd: SANDBOX, encoding: "utf8", env: PYENV }).stdout);
  const cur = await api(`/api/demo-studio/demos/${created.id}`);
  await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: { ...cur.site_spec, theme: { palette: key, colors: pal, extra: {} } }, revision: cur.revision });
  await B.go(pUrl); await B.waitFor(`document.readyState === "complete"`); await sleep(2200);
  await B.shot(`14-p-palette-${key}`);
  await B.js(`document.getElementById("principles").scrollIntoView({ block: "start" })`); await sleep(900);
  await B.shot(`14-p-palette-${key}-principles`);
}
check("palettes «Шавлія», «Пудра», «Какао» render on /p/ without errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
{ const cur = await api(`/api/demo-studio/demos/${created.id}`); await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: cur.revision }); }

// forced JS fallback of scroll-driven animations
from = B.log.length;
await B.go(pUrl + "?ps-sda=js");
await B.waitFor(`window.PSMotion && window.PSMotion.mode === "js"`);
const fb0 = await B.js(`getComputedStyle(${tile}).opacity`);
await B.js(`${tile}.scrollIntoView({ block: "center" })`);
await sleep(700);
const fb1 = await B.js(`({ o: getComputedStyle(${tile}).opacity, cls: document.documentElement.classList.contains("ps-sda-js") })`);
check("JS fallback (forced): --p drives the reveal", Number(fb0) < 0.2 && Number(fb1.o) > 0.9 && fb1.cls && errorsSince(B, from).length === 0, `${fb0} -> ${JSON.stringify(fb1)}`);

// reduced motion (emulated media feature, as the OS setting sets it)
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete"`);
await sleep(1000);
const rm = await B.js(`({ mode: window.PSMotion.mode, running: document.getAnimations().filter((a) => a.playState === "running").length,
  title: getComputedStyle(document.querySelector(".bs-hero__title")).opacity, tile: getComputedStyle(${tile}).opacity })`);
check("reduced motion: no running animations (pebble, seal, ribbon still), everything visible", rm.mode === "off" && rm.running === 0 && Number(rm.title) === 1 && Number(rm.tile) === 1, JSON.stringify(rm));
await B.shot("15-p-reduced-motion");
await B.send("Emulation.setEmulatedMedia", { features: [] });

// tablet 820 px
await B.viewport(820, 1180, true, 2);
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete"`);
await sleep(1800);
const tab = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })`);
check("tablet 820 px: no horizontal overflow", tab.sw <= tab.iw, JSON.stringify(tab));
await B.shot("16-tablet-hero");
await sectionShots("16-tablet", ["services", "masters", "gallery"]);

// mobile 390 px (emulated viewport and touch on this desktop)
await B.viewport(390, 844, true, 3);
await B.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
from = B.log.length;
await B.go(pUrl);
await B.waitFor(`document.readyState === "complete"`);
await sleep(2200);
const mob = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, callbar: getComputedStyle(document.querySelector(".bs-callbar")).display,
  callLinks: [...document.querySelectorAll(".bs-callbar a")].map((a) => a.getAttribute("href")), cta: getComputedStyle(document.querySelector(".bs-header__cta")).display,
  thumbs: [...document.querySelectorAll(".bs-svc__thumb")].filter((f) => f.offsetWidth > 0).length, stage: getComputedStyle(document.querySelector(".bs-svc__stage")).display })`);
check("mobile 390 px: no horizontal overflow, call bar «Зателефонувати» + «Записатися», compact header, service photos inline",
  mob.sw <= mob.iw && mob.callbar === "flex" && mob.callLinks.length === 2 && /^tel:/.test(mob.callLinks[0]) && mob.callLinks[1] === "#booking"
  && mob.cta === "none" && mob.thumbs === 2 && mob.stage === "none", JSON.stringify(mob));
await B.shot("20-mobile-hero");
const widest = await B.js(`[...document.querySelectorAll("main *, header *, footer *")].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > window.innerWidth + 1
  && !e.closest("[data-track], .bs-ribbon, .bs-hero__halo, .bs-topo, .bs-invite__leaf, .bs-nav") && getComputedStyle(e).position !== "fixed"; }).slice(0, 5).map((e) => e.className || e.tagName)`);
check("mobile 390 px: no element sticks out of the screen (except scrollable strips and clipped ornaments)", widest.length === 0, JSON.stringify(widest));
await B.click(".bs-menu");
check("mobile menu opens (full-screen, sections + contacts), the call bar hides", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".bs-nav")).visibility === "visible"
  && getComputedStyle(document.querySelector(".bs-callbar")).display === "none"`));
await sleep(600);
await B.shot("21-mobile-menu");
await B.js(`document.querySelector('.bs-nav a[href="#masters"]').click()`);
check("menu link closes the menu and goes to the section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && ${near("masters")}`));
await sectionShots("22-mobile", allSections.slice(1));
await B.js(`window.scrollTo(0, document.body.scrollHeight)`); await sleep(800); await B.shot("22-mobile-zfooter");
const mScroll = await B.js(`new Promise((ok) => { window.scrollTo(0, 0); const d = []; let last = 0; let run = true;
  const f = (t) => { if (last) d.push(t - last); last = t; if (run) requestAnimationFrame(f); }; requestAnimationFrame(f);
  const iv = setInterval(() => window.scrollBy(0, 12), 16);
  setTimeout(() => { run = false; clearInterval(iv); d.sort((a, b) => a - b);
    ok({ frames: d.length, fps: Math.round(1000 / (d.reduce((a, b) => a + b, 0) / d.length) * 10) / 10, p95_ms: Math.round(d[Math.floor(d.length * 0.95)] * 10) / 10 }); }, 3000); })`);
measures.scroll_mobile_emulated = { viewport: "390x844, DPR 3, mobile + touch EMULATED on this desktop GPU (not a phone)", ...mScroll };
check("mobile: no console errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
await B.send("Emulation.setTouchEmulationEnabled", { enabled: false });
await B.viewport(1440, 900);

// 4. ONE click for a lead of the category «Салони краси»: beauty-spa is recommended, nothing invented
const salon = await api("/api/crm/leads", "POST", { name: "Салон «Лаванда» (тест)", category_id: cats["beauty-salon"], city_name: "Одеса" });
await api(`/api/crm/leads/${salon.id}/contacts`, "POST", { type: "PHONE", value: "+380487654321" });
from = B.log.length;
await B.go(`${APP}/leads/${salon.id}`);
const recOk = await B.waitFor(`!document.getElementById("lc-demo-smart").hidden && /Рекомендовано: Beauty Spa/.test(document.querySelector("#lc-demo-smart select").selectedOptions[0].textContent)
  && /«Салони краси».*Beauty Spa/.test(document.querySelector("#lc-demo-smart .sd-reason").textContent)`, 15000);
check("lead card «Салони краси»: Beauty Spa recommended with the reason", recOk);
await B.shot("50-lead-card-salon");
await B.click("#lc-demo-create");
const smartOk = await B.waitFor(`/^\\/demo-studio\\/\\d+$/.test(location.pathname)`, 15000) && await B.waitFor(READY, 25000)
  && await B.waitFrame(`document.documentElement.dataset.template === "beauty-spa@1.0.0" && /Салон «Лаванда»/.test(document.querySelector("h1").textContent)
    && document.querySelector(".bs-plate__art") && document.querySelector('a[href^="tel:+380487654321"]') && /Додайте/.test(document.body.textContent)`, 25000);
check("one click: new beauty-spa demo, the still life instead of a photo, placeholders for what the lead lacks", smartOk);
await sleep(1800);
await B.shot("51-smart-editor");
const smartId = Number((await B.js("location.pathname")).split("/").pop());
const smartSpec = (await api(`/api/demo-studio/demos/${smartId}`)).site_spec;
const empty = smartSpec.sections.filter((s) => ["services", "masters", "gallery", "reviews"].includes(s.slot))
  .every((s) => !(s.content.items || s.content.members || s.content.images || []).length);
check("nothing invented: services, masters, gallery, reviews empty; autofill rule = category", empty && smartSpec.autofill.choice.rule === "category"
  && smartSpec.autofill.choice.template === "beauty-spa" && smartSpec.category === "beauty_salon", JSON.stringify(smartSpec.autofill.choice));
const smartShare = await api(`/api/demo-studio/demos/${smartId}/share`, "POST");
await B.go(smartShare.url.replace(/^https?:\/\/[^/]+/, APP));
await B.waitFor(`document.readyState === "complete"`);
await sleep(2200);
const smartPub = await B.js(`({ ph: /Додайте/.test(document.body.textContent), sections: [...document.querySelectorAll("main > section")].map((s) => s.id), art: Boolean(document.querySelector(".bs-plate__art")) })`);
check("its client page: no placeholders, only sections with real data (hero, booking, contacts), the still life", !smartPub.ph && smartPub.art
  && smartPub.sections.join() === "hero,booking,contacts", JSON.stringify(smartPub));
await B.shot("52-smart-public");
check("one click: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));

// 5. ZIP export from file://
const zipFile = join(run, "export.zip");
writeFileSync(zipFile, Buffer.from(await api(`/api/demo-studio/demos/${created.id}/export`)));
const unzip = spawnSync(PY, ["-I", "-c", "import sys, zipfile; z = zipfile.ZipFile(sys.argv[1]); z.extractall(sys.argv[2]); print('\\n'.join(z.namelist()))", zipFile, join(run, "unzipped")], { encoding: "utf8" });
const names = unzip.stdout.split(/\r?\n/);
check("ZIP export: no Three.js, 9 font files, the still life and the licences inside", unzip.status === 0 && !names.some((n) => /ps-scenes|three/.test(n))
  && names.filter((n) => n.endsWith(".woff2")).length === 9 && names.some((n) => /noto-serif-display-5\.3\.0-OFL\.txt$/.test(n))
  && names.some((n) => /montserrat-5\.3\.0-OFL\.txt$/.test(n)) && names.some((n) => /stones\.webp$/.test(n)), `${names.length} files`);
const stem = readdirSync(join(run, "unzipped"))[0];
from = B.log.length; reqFrom = B.requests.length;
await B.go(pathToFileURL(join(run, "unzipped", stem, "index.html")).href);
await B.waitFor(`document.documentElement.dataset.mode === "export" && document.readyState === "complete"`, 15000);
await sleep(1200);
const zipFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const zipStage = await B.js(`(() => { const r = document.querySelectorAll(".bs-svc__row[data-shot-key]")[1]; r.dispatchEvent(new PointerEvent("pointerenter")); return document.querySelector(".bs-svc__shot.is-on").dataset.shot === r.dataset.shotKey; })()`);
const zipExternal = external(B, reqFrom, ["file://"]);
check("ZIP from file://: fonts, styles, the treatment menu work offline, no errors", zipFonts.length === 2 && zipStage && zipExternal.length === 0 && errorsSince(B, from).length === 0,
  `fonts=${zipFonts} external=${zipExternal.slice(0, 3)} errors=${JSON.stringify(errorsSince(B, from)).slice(0, 200)}`);
await B.shot("30-zip-file");

// 6. publication on the real public server (its own CSP and MIME rules)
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
for (const path of [(html.match(/assets\/js\/tpl[^"]+/) || [])[0], (html.match(/assets\/css\/tpl[^"]+/) || [])[0], (html.match(/assets\/images\/[^"]+\.jpg/) || [])[0],
  (names.find((n) => /stones\.webp$/.test(n)) || "").replace(/^[^/]+\//, "")]) {          // the still life: in the files, not on a page with a photo
  if (path) { const r = await fetch(new URL(path, pubUrl)); types[path.split(".").pop()] = `${r.status} ${r.headers.get("content-type")} ${r.headers.get("x-content-type-options")}`; }
}
check("public server serves the site with its unchanged strict CSP", pubUp && head.ok && csp === "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  `${pubUrl} ${csp} ${pubErr.slice(-200)}`);
check("public server: JS / CSS / photos / the still life with their MIME types and nosniff", Object.values(types).length === 4 && Object.values(types).every((t) => /^200 .+ nosniff$/.test(t)), JSON.stringify(types));
from = B.log.length; reqFrom = B.requests.length;
await B.go(pubUrl);
await B.waitFor(`document.readyState === "complete"`, 15000);
await sleep(1500);
const pubFonts = await B.js(`document.fonts.ready.then(() => [...new Set([...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))])`);
const pubMotion = await B.js(`document.getAnimations().some((a) => a.animationName === "bs-turn" && a.playState === "running")`);
const pubExternal = external(B, reqFrom, [PUB]);
check("published site: fonts and motion work under the public server's CSP (the grain data: image allowed), no errors, no external requests",
  pubFonts.length === 2 && pubMotion && pubExternal.length === 0 && errorsSince(B, from).length === 0, `${JSON.stringify(errorsSince(B, from)).slice(0, 300)} ${pubExternal.slice(0, 3)}`);
await B.shot("40-published");
pubServer.kill();

// 7. the neighbours: noir-cinema (format 2) and an old demo (format 1) keep working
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
writeFileSync(join(TMP, "browser-beauty-results.json"), JSON.stringify({ chrome: B.version, measures, results, summary: `${passed}/${results.length}` }, null, 1));
console.log(JSON.stringify(measures, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
