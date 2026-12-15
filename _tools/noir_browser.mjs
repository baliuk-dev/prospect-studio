// Stage 4 browser checks of noir-cinema 1.0.0 — the first real template of the library — on a
// TEMPORARY app instance (_tools/demo_v1_server.py: own database, storage, public folder) that
// reads the given template store (default: the app's real store). Headless Chrome 157 over CDP
// on the real GPU (ANGLE D3D11), every external host unresolvable and every request recorded.
//   editor: creation dialog, the demo opens, Three.js scene + fonts in the sandboxed preview,
//     template panel (palettes, intensity, 3D parameters with labels) changes the page, inline
//     edit, undo / redo, save, reopen identical, client mode
//   /p/{token}: real Three.js scene, Ukrainian glyphs, scroll-driven animations (native and the
//     forced JS fallback), tabs, film strip buttons + drag, pause off screen, measured FPS,
//     reduced motion (emulated media feature, as the OS setting would set it), no external
//     requests, no CSP errors, mobile 390 px (emulated viewport) without horizontal overflow
//   no WebGL: a second Chrome with --disable-3d-apis (a real browser without WebGL)
//   ZIP from file://, publication on the real public server (its own CSP / MIME rules)
//   the old Demo Studio editor next to it
// Usage: node _tools/noir_browser.mjs [--store <dir>]
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-noir");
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
const run = join(TMP, `run-noir-${Date.now()}`);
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
  const profile = join(TMP, `.cdp-profile-noir-${port}`);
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
const B = await browser(9345, GPU);
await B.viewport(1440, 900);
// Known and expected: the CRM shell's GSAP from a CDN (pre-existing, stage 1 finding) and the favicon.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5|favicon\.ico/;
const errorsSince = (b, from) => b.log.slice(from).filter((e) => !KNOWN.test(`${e.text} ${e.url || ""}`));
const external = (b, from, allowed) => b.requests.slice(from).map((r) => r.url)
  .filter((u) => !allowed.some((a) => u.startsWith(a)) && !u.startsWith("data:") && !u.startsWith("about:") && !KNOWN.test(u));

// ---------- data: a demo of noir-cinema with every field filled ----------
const lead = await api("/api/crm/leads", "POST", { name: "Сінематека «Люм'єр» (тест)" });
await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380441234567" });
const oldLead = await api("/api/crm/leads", "POST", { name: "Стара кав'ярня" });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];
const created = await api("/api/demo-studio/library/demos", "POST", { business_id: lead.id, template: "noir-cinema" });
const ids = {};
for (let i = 1; i <= 8; i += 1) {
  const photo = spawnSync(PY, ["-B", "-c", `import sys; from tests.noir_data import photo; sys.stdout.buffer.write(photo(${i}))`], { cwd: SANDBOX, env: PYENV });
  const form = new FormData();
  form.append("file", new Blob([photo.stdout], { type: "image/jpeg" }), `photo-${i}.jpg`);
  ids[i] = (await api(`/api/demo-studio/demos/${created.id}/assets`, "POST", null, form)).id;
}
let detail = await api(`/api/demo-studio/demos/${created.id}`);
const ref = detail.site_spec.library;
const specText = spawnSync(PY, ["-B", "-m", "tests.noir_data", JSON.stringify(ref), JSON.stringify(ids)], { cwd: SANDBOX, encoding: "utf8", env: PYENV }).stdout;
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: detail.revision });
detail = await api(`/api/demo-studio/demos/${created.id}`);
check("a demo from noir-cinema: pinned id / version / hash, full content saved", ref.template === "noir-cinema" && ref.version === "1.0.2"
  && /^[0-9a-f]{64}$/.test(ref.package_hash) && detail.site_spec.sections.length === 9, JSON.stringify(ref));

// 1. creation dialog
let from = B.log.length;
await B.go(`${APP}/demo-studio`);
await B.waitFor(`document.getElementById("ds-create-open") && !document.getElementById("ds-create-open").disabled`);
for (let i = 0; i < 20 && !(await B.js(`Boolean(document.querySelector("dialog.ds-create[open]"))`)); i += 1) { await B.click("#ds-create-open"); await sleep(500); }
check("creation dialog offers noir-cinema from the library", await B.waitFor(`[...document.querySelectorAll('dialog select[name="library"] option')].some((o) => o.value === "noir-cinema")`));
await B.shot("01-create-dialog");

// 2. editor
const READY = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
from = B.log.length;
let reqFrom = B.requests.length;
await B.go(`${APP}/demo-studio/${created.id}`);
const opened = await B.waitFor(READY, 25000);
const inFrame = await B.waitFrame(`document.documentElement.dataset.template === "noir-cinema@1.0.2" && document.querySelectorAll("[data-ps-section]").length === 9 && document.documentElement.classList.contains("ps-visual")`, 20000);
check("editor opens the noir-cinema demo (library renderer, 9 sections, visual editing)", opened && inFrame);
const liveInEditor = await B.waitFrame(`document.querySelector("#hero").dataset.sceneState === "live" && window.__psScene.info() && window.__psScene.info().three`, 25000);
check("Three.js scene is live inside the sandboxed editor preview", liveInEditor, `three r${liveInEditor}`);
await sleep(2500);
await B.shot("02-editor");
await B.click("#de-tab-design");
const panel = await B.waitFor(`/Noir Cinema/.test(document.getElementById("de-pane-design").textContent) && document.querySelectorAll("#de-pane-design .ds-palette").length === 4
  && /Яскравість променя/.test(document.getElementById("de-pane-design").textContent) && /Пил у світлі/.test(document.getElementById("de-pane-design").textContent)`);
check("template panel: 4 palettes, intensity, 3D scene with labelled parameters", panel);
await B.js(`[...document.querySelectorAll("#de-pane-design .ds-palette")].find((b) => /Абсент/.test(b.textContent)).click()`);
check("palette «Абсент» changes the page (accent colour) before saving", await B.waitFrame(`getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() === "#b9d46e"`));
await B.js(`(() => { const sel = [...document.querySelectorAll("#de-pane-design select")].find((s) => [...s.options].some((o) => o.value === "expressive")); sel.value = "expressive"; sel.dispatchEvent(new Event("change", { bubbles: true })); })()`);
check("motion intensity «Виразно» reaches the page", await B.waitFrame(`document.documentElement.dataset.intensity === "expressive"`));
await B.js(`(() => { const r = document.querySelector('#de-pane-design input[type=range][aria-label="Яскравість променя"]'); r.value = "0.6"; r.dispatchEvent(new Event("input", { bubbles: true })); })()`);
check("3D parameter «Яскравість променя» reaches the scene", await B.waitFrame(`JSON.parse(document.querySelector("#hero").dataset.sceneParams).beam === 0.6`));
await sleep(2500);
await B.shot("03-editor-absinthe");
await B.click("#de-tab-sections");
await B.js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
await B.waitFor(`document.querySelector('[data-path="hero:title"]')`);
const edited = "Прем'єра: ҐЄІЇ ₴";
await B.js(`(() => { const el = ${INPUT("hero:title")}; el.focus(); el.select(); })()`);
await B.send("Input.insertText", { text: edited });
check("edit shows in the preview before saving", await B.waitFrame(`document.querySelector(".nc-hero__title").textContent === ${JSON.stringify(edited)}`));
await B.click("#de-undo");
check("undo", await B.waitFor(`(${INPUT("hero:title")}).value !== ${JSON.stringify(edited)}`));
await B.click("#de-redo");
check("redo", await B.waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
await B.click("#de-save");
await B.waitFor(READY, 15000);
const stored = await api(`/api/demo-studio/demos/${created.id}`);
check("save keeps template id, version, hash and the template settings", stored.site_spec.library.package_hash === ref.package_hash
  && stored.site_spec.theme.palette === "absinthe" && stored.site_spec.motion.intensity === "expressive" && stored.site_spec.scene.params.beam === 0.6
  && stored.site_spec.sections[0].content.title === edited);
const previewBefore = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: stored.site_spec });
await B.go(`${APP}/demo-studio/${created.id}`);
await B.waitFor(READY, 25000);
const reopened = await B.waitFrame(`document.querySelector(".nc-hero__title") && document.querySelector(".nc-hero__title").textContent === ${JSON.stringify(edited)} && document.documentElement.dataset.template === "noir-cinema@1.0.2"`);
const previewAfter = await api(`/api/demo-studio/demos/${created.id}/preview`, "POST", { spec: (await api(`/api/demo-studio/demos/${created.id}`)).site_spec });
check("reopened: same state, byte-identical page from the pinned version", reopened && previewBefore.html === previewAfter.html);
await B.click("#de-client");
check("client mode shows the public page", await B.waitFrame(`document.documentElement.dataset.mode === "public" && document.documentElement.dataset.template === "noir-cinema@1.0.2"`));
await sleep(1500);
await B.shot("04-editor-client-mode");
check("editor: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
check("editor: no requests outside the app", external(B, reqFrom, [APP]).length === 0, external(B, reqFrom, [APP]).slice(0, 5).join(" "));
// back to the full test content with the default palette for the client-page checks
await api(`/api/demo-studio/demos/${created.id}/spec`, "PUT", { spec: JSON.parse(specText), revision: stored.revision });

// 3. the client link /p/{token}, desktop, real GPU
const share = await api(`/api/demo-studio/demos/${created.id}/share`, "POST");
const pUrl = share.url.replace(/^https?:\/\/[^/]+/, APP);
from = B.log.length; reqFrom = B.requests.length;
await B.go(pUrl);
const live = await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "live"`, 20000);
const sceneInfo = await B.js(`window.__psScene.info()`);
check("/p/: real Three.js scene renders (first frame on the GPU)", live && sceneInfo && sceneInfo.three === "187", JSON.stringify(sceneInfo));
const fonts = await B.js(`document.fonts.ready.then(() => {
  const faces = [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family + " " + f.style + " " + f.unicodeRange.slice(0, 12));
  const h1 = getComputedStyle(document.querySelector(".nc-hero__title")).fontFamily;
  const body = getComputedStyle(document.body).fontFamily;
  return { faces, h1, body, check: document.fonts.check('300 40px "Cormorant Variable"', "ҐґЄєІіЇї₴") && document.fonts.check('400 16px "Commissioner Variable"', "ҐґЄєІіЇї₴") };
})`);
check("fonts: Cormorant + Commissioner loaded from the library, cyrillic faces used for Ґ Є І Ї ₴",
  fonts.check && fonts.faces.some((f) => /Cormorant/.test(f)) && fonts.faces.some((f) => /Commissioner/.test(f)) && /Cormorant Variable/.test(fonts.h1) && /Commissioner Variable/.test(fonts.body),
  JSON.stringify(fonts).slice(0, 300));
// glyph widths: a missing glyph falls back to another font with different metrics
const glyphs = await B.js(`(() => { const c = document.createElement("canvas").getContext("2d"); const out = {};
  for (const ch of "ҐЄІЇ₴") { c.font = '300 80px "Cormorant Variable", monospace'; const a = c.measureText(ch).width; c.font = '300 80px monospace'; out[ch] = [Math.round(a), Math.round(c.measureText(ch).width)]; }
  return out; })()`);
check("Ukrainian glyphs come from Cormorant itself (metrics differ from the fallback font)", Object.values(glyphs).every(([a, b]) => a > 0 && a !== b), JSON.stringify(glyphs));
const motion = await B.js(`({ mode: window.PSMotion.mode, native: window.PSMotion.native, cls: document.documentElement.className })`);
check("scroll-driven animations: native CSS mode", motion.mode === "css" && motion.native, JSON.stringify(motion));
const before = await B.js(`getComputedStyle(document.querySelector("#credits .nc-roll__row")).opacity`);
await B.js(`document.querySelector("#credits .nc-roll__row").scrollIntoView({ block: "center" })`);
await sleep(600);
const after = await B.js(`getComputedStyle(document.querySelector("#credits .nc-roll__row")).opacity`);
check("reveal: hidden below the fold, visible when scrolled to (native)", Number(before) < 0.2 && Number(after) > 0.9, `${before} -> ${after}`);
await B.js(`window.scrollTo(0, 0)`);
await sleep(700);
// FPS: requestAnimationFrame count over 6 s on this machine + the scene's own 2-second window
await sleep(3000);
const fps = await B.js(`new Promise((ok) => { let n = 0; const t0 = performance.now(); const f = (t) => { n += 1; if (t - t0 < 6000) requestAnimationFrame(f); else ok({ fps: Math.round(n * 10000 / (t - t0)) / 10 }); }; requestAnimationFrame(f); })`);
const info = await B.js(`window.__psScene.info()`);
measures.desktop = { viewport: "1440x900, DPR 1", page_raf_fps: fps.fps, scene_fps: info.fps, quality: info.quality, degraded: info.degraded, gpu: info.gpu, calls: info.calls, points: info.points, triangles: info.triangles, chrome: B.version };
check("FPS measured on this machine's GPU (desktop 1440x900)", fps.fps > 0, JSON.stringify(measures.desktop));
await B.shot("10-p-hero");
const hdr = await B.js(`(() => { const h = document.querySelector(".nc-header"); const n = document.querySelector(".nc-brand__name");
  return { compact: h.classList.contains("nc-compact"), overflow: h.scrollWidth - h.clientWidth, brandCut: n.scrollWidth - n.clientWidth, items: document.querySelectorAll(".nc-nav__list li").length }; })()`);
check("header: 8 menu items do not fit in one line at 1440 px -> overlay menu, brand not cut", hdr.compact && hdr.overflow <= 1 && hdr.brandCut <= 0, JSON.stringify(hdr));
const sections = await B.js(`[...document.querySelectorAll("main > section")].map((s) => s.id)`);
for (const id of sections.slice(1)) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(900);
  await B.shot(`11-p-${id}`);
}
const paused = await B.js(`new Promise((ok) => { const a = window.__psScene.info().frames; setTimeout(() => ok([a, window.__psScene.info().frames]), 1500); })`);
check("scene pauses when the first screen is off screen", paused[0] === paused[1], JSON.stringify(paused));
await B.js(`document.getElementById("programme").scrollIntoView()`);
await B.js(`[...document.querySelectorAll(".nc-prog__tab")].find((b) => /Кульмінація/.test(b.textContent)).click()`);
check("menu tabs switch the programme section", await B.js(`(() => { const p = [...document.querySelectorAll(".nc-prog__panel")]; return p.filter((x) => !x.hidden).length === 1 && /Качина/.test(p.find((x) => !x.hidden).textContent); })()`));
await B.js(`document.getElementById("reel").scrollIntoView()`);
const x0 = await B.js(`document.querySelector(".nc-strip__track").scrollLeft`);
await B.click("#reel [data-next]");
await sleep(900);
const x1 = await B.js(`document.querySelector(".nc-strip__track").scrollLeft`);
check("film strip: «next» button scrolls the frames", x1 > x0, `${x0} -> ${x1}`);
const box = await B.js(`(() => { const r = document.querySelector(".nc-strip__track").getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
await B.send("Input.dispatchMouseEvent", { type: "mousePressed", x: box.x, y: box.y, button: "left", clickCount: 1 });
for (let i = 1; i <= 8; i += 1) await B.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: box.x + i * 30, y: box.y, button: "left" });
await B.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: box.x + 240, y: box.y, button: "left", clickCount: 1 });
await sleep(900);
const x2 = await B.js(`document.querySelector(".nc-strip__track").scrollLeft`);
check("film strip: mouse drag moves the frames", x2 < x1, `${x1} -> ${x2}`);
check("/p/: no console / CSP errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 400));
const pExternal = external(B, reqFrom, [APP]);
check("/p/: no requests outside the app (fonts, Three.js, images all local)", pExternal.length === 0, pExternal.slice(0, 5).join(" "));
const loaded = B.requests.slice(reqFrom).map((r) => r.url.replace(APP, ""));
check("/p/: the Three.js bundle is requested once, from the library route", loaded.filter((u) => /vendor\/three\/0\.187\.0\/files\/ps-scenes\.js$/.test(u)).length === 1);
// slow device, two EMULATIONS (named as such in the report):
// a) CPU slowdown x40 by Chrome DevTools: what this light scene does on a much slower CPU
await B.js(`window.scrollTo(0, 0)`);
await sleep(1500);
await B.send("Emulation.setCPUThrottlingRate", { rate: 40 });
await sleep(12000);
const slow = await B.js(`({ info: window.__psScene.info(), state: document.querySelector("#hero").dataset.sceneState, reason: document.querySelector("#hero").dataset.sceneReason || "" })`);
await B.send("Emulation.setCPUThrottlingRate", { rate: 1 });
measures.cpu_x40_emulated = { state: slow.state, reason: slow.reason, quality: slow.info && slow.info.quality, degraded: slow.info && slow.info.degraded, scene_fps: slow.info && slow.info.fps };
check("CPU x40 (emulated): the scene follows its own rule (<40 fps -> low quality; low <22 fps -> poster)",
  slow.state === "poster" ? slow.reason === "slow" : (slow.info.fps >= 40 || slow.info.degraded), JSON.stringify(measures.cpu_x40_emulated));
// b) a device that draws ~16 frames per second: requestAnimationFrame delayed by an injected script
const inj = await B.send("Page.addScriptToEvaluateOnNewDocument", { source: "(() => { const raf = window.requestAnimationFrame.bind(window); window.requestAnimationFrame = (cb) => setTimeout(() => raf(cb), 45); })()" });
await B.go(pUrl);
await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "live"`, 20000);
await sleep(3500);
const step1 = await B.js(`window.__psScene.info()`);
const gaveUp = await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "poster"`, 12000);
const step2 = await B.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, canvas: !!document.querySelector(".ps-scene-canvas"), events: window.__psScene.events.map((e) => e.name + (e.reason ? ":" + e.reason : "")) })`);
await B.send("Page.removeScriptToEvaluateOnNewDocument", { identifier: inj.identifier });
measures.raf_16fps_emulated = { first_window: { quality: step1.quality, degraded: step1.degraded, fps: step1.fps }, then: step2 };
check("~16 fps device (emulated rAF): high -> low quality, then the poster (reason slow), canvas removed",
  step1.degraded && step1.quality === "low" && gaveUp && step2.reason === "slow" && !step2.canvas, JSON.stringify(measures.raf_16fps_emulated));

// forced JS fallback of scroll-driven animations
from = B.log.length;
await B.go(pUrl + "?ps-sda=js");
await B.waitFor(`window.PSMotion && window.PSMotion.mode === "js"`);
const fb0 = await B.js(`getComputedStyle(document.querySelector("#credits .nc-roll__row")).opacity`);
await B.js(`document.querySelector("#credits .nc-roll__row").scrollIntoView({ block: "center" })`);
await sleep(700);
const fb1 = await B.js(`({ o: getComputedStyle(document.querySelector("#credits .nc-roll__row")).opacity, p: document.querySelector("#credits .nc-roll__row").style.getPropertyValue("--p"), cls: document.documentElement.classList.contains("ps-sda-js") })`);
check("JS fallback (forced): --p drives the same reveal", Number(fb0) < 0.2 && Number(fb1.o) > 0.9 && fb1.cls && Number(fb1.p) > 0.9, `${fb0} -> ${JSON.stringify(fb1)}`);
await B.shot("12-p-fallback-js");

// reduced motion (emulated media feature, as the OS setting sets it): no 3D download, static page
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
reqFrom = B.requests.length;
await B.go(pUrl);
await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "poster"`);
await sleep(1200);
const rm = await B.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, mode: window.PSMotion.mode, poster: document.querySelector(".nc-hero__poster").complete && document.querySelector(".nc-hero__poster").naturalWidth,
  title: getComputedStyle(document.querySelector(".nc-hero__title")).opacity, credits: getComputedStyle(document.querySelector("#credits .nc-roll__row")).opacity })`);
const rmBundle = B.requests.slice(reqFrom).some((r) => /ps-scenes\.js/.test(r.url));
check("reduced motion: poster instead of 3D, bundle not downloaded, everything visible at once", rm.reason === "reduced-motion" && rm.mode === "off" && rm.poster > 0
  && Number(rm.title) === 1 && Number(rm.credits) === 1 && !rmBundle, JSON.stringify(rm) + ` bundle=${rmBundle}`);
await B.shot("13-p-reduced-motion");
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "no-preference" }] });
await B.go(pUrl);
await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "live"`, 20000);
await B.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
check("reduced motion switched on while the page is open: the scene is disposed, poster shown", await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "poster" && !document.querySelector(".ps-scene-canvas") && window.PSMotion.mode === "off"`));
await B.send("Emulation.setEmulatedMedia", { features: [] });

// mobile 390 px (emulated viewport and touch on this desktop)
await B.viewport(390, 844, true, 3);
await B.send("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
from = B.log.length;
await B.go(pUrl);
await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "live" || document.querySelector("#hero").dataset.sceneState === "poster"`, 20000);
await sleep(2500);
const mob = await B.js(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, callbar: getComputedStyle(document.querySelector(".tpl-callbar")).display,
  state: document.querySelector("#hero").dataset.sceneState, info: window.__psScene.info() })`);
measures.mobile = { viewport: "390x844, DPR 3, mobile + touch emulated on the desktop GPU", quality: mob.info && mob.info.quality, dpr: mob.info && mob.info.dpr };
check("mobile 390 px: no horizontal overflow, call bar shown, light 3D quality", mob.sw <= mob.iw && mob.callbar === "flex" && (mob.state !== "live" || mob.info.quality === "low"), JSON.stringify(mob).slice(0, 300));
await B.shot("20-mobile-hero");
const widest = await B.js(`[...document.querySelectorAll("main *")].filter((e) => { const r = e.getBoundingClientRect(); return r.right > window.innerWidth + 1 && !e.closest(".nc-strip__track") && getComputedStyle(e).position !== "fixed"; }).slice(0, 5).map((e) => e.className || e.tagName)`);
check("mobile 390 px: no element sticks out of the screen (except the scrollable film strip)", widest.length === 0, JSON.stringify(widest));
await B.click(".nc-burger");
check("mobile menu opens (overlay with the sections)", await B.waitFor(`document.documentElement.classList.contains("nav-open") && getComputedStyle(document.querySelector(".nc-nav")).visibility === "visible"`));
await sleep(600);
await B.shot("21-mobile-menu");
await B.js(`document.querySelector('.nc-nav a[href="#programme"]').click()`);
check("menu link closes the menu and goes to the section", await B.waitFor(`!document.documentElement.classList.contains("nav-open") && Math.abs(document.getElementById("programme").getBoundingClientRect().top) < 120`));
for (const id of ["programme", "reel", "ticket", "credits"]) {
  await B.js(`document.getElementById(${JSON.stringify(id)}).scrollIntoView({ block: "start" })`);
  await sleep(900);
  await B.shot(`22-mobile-${id}`);
}
check("mobile: no console errors", errorsSince(B, from).length === 0, JSON.stringify(errorsSince(B, from)).slice(0, 300));
await B.send("Emulation.setTouchEmulationEnabled", { enabled: false });
await B.viewport(1440, 900);

// 4. ZIP export from file://
const zipFile = join(run, "export.zip");
writeFileSync(zipFile, Buffer.from(await api(`/api/demo-studio/demos/${created.id}/export`)));
const unzip = spawnSync(PY, ["-I", "-c", "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])", zipFile, join(run, "unzipped")]);
check("ZIP export extracts", unzip.status === 0, String(unzip.stderr).slice(0, 200));
const stem = readdirSync(join(run, "unzipped"))[0];
from = B.log.length; reqFrom = B.requests.length;
await B.go(pathToFileURL(join(run, "unzipped", stem, "index.html")).href);
const zipLive = await B.waitFor(`document.documentElement.dataset.mode === "export" && document.querySelector("#hero").dataset.sceneState === "live"`, 20000);
const zipFonts = await B.js(`document.fonts.ready.then(() => [...document.fonts].filter((f) => f.status === "loaded").length)`);
const zipExternal = external(B, reqFrom, ["file://"]);
check("ZIP from file://: Three.js scene, fonts, styles work offline", zipLive && zipFonts >= 2 && zipExternal.length === 0 && errorsSince(B, from).length === 0,
  `fonts=${zipFonts} external=${zipExternal.slice(0, 3)} errors=${JSON.stringify(errorsSince(B, from)).slice(0, 200)}`);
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
const assetsHtml = head ? await head.text() : "";
const firstFont = (assetsHtml.match(/assets\/fonts\/[^")]+/) || [])[0];
const types = {};
for (const path of [(assetsHtml.match(/assets\/js\/three[^"]+/) || [])[0], (assetsHtml.match(/assets\/css\/[^"]+/) || [])[0], (assetsHtml.match(/assets\/images\/tpl[^"]+/) || [])[0]]) {
  if (path) { const r = await fetch(new URL(path, pubUrl)); types[path.split("/")[1]] = `${r.status} ${r.headers.get("content-type")} ${r.headers.get("x-content-type-options")}`; }
}
check("public server serves the site with its unchanged strict CSP", pubUp && head.ok && csp === "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self' data:; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
  `${pubUrl} ${csp} ${pubErr.slice(-200)}`);
check("public server: JS / CSS / images with their MIME types and nosniff", Object.values(types).length === 3 && Object.values(types).every((t) => /^200 .+ nosniff$/.test(t)), JSON.stringify(types));
from = B.log.length; reqFrom = B.requests.length;
await B.go(pubUrl);
const pubLive = await B.waitFor(`document.querySelector("#hero").dataset.sceneState === "live"`, 20000);
const pubFonts = await B.js(`document.fonts.ready.then(() => [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family))`);
const pubExternal = external(B, reqFrom, [PUB]);
check("published site: 3D scene and fonts work under the public server's CSP, no errors, no external requests",
  pubLive && pubFonts.length >= 2 && pubExternal.length === 0 && errorsSince(B, from).length === 0, `${JSON.stringify(errorsSince(B, from)).slice(0, 300)} ${pubExternal.slice(0, 3)}`);
await sleep(1500);
await B.shot("40-published");
pubServer.kill();

// 6. no WebGL: a second Chrome without 3D APIs
const N = await browser(9346, ["--disable-3d-apis", "--disable-webgl"]);
await N.viewport(1440, 900);
const nFrom = N.requests.length;
await N.go(pUrl);
await N.waitFor(`document.querySelector("#hero").dataset.sceneState === "poster"`, 15000);
await sleep(1500);
const nw = await N.js(`({ reason: document.querySelector("#hero").dataset.sceneReason, poster: document.querySelector(".nc-hero__poster").naturalWidth, title: getComputedStyle(document.querySelector(".nc-hero__title")).opacity, webgl: !!document.createElement("canvas").getContext("webgl2") })`);
check("no WebGL (Chrome --disable-3d-apis): poster, no bundle download, page works", nw.reason === "no-webgl2" && nw.poster > 0 && !nw.webgl
  && !N.requests.slice(nFrom).some((r) => /ps-scenes\.js/.test(r.url)) && N.log.length === 0, JSON.stringify(nw) + JSON.stringify(N.log).slice(0, 200));
await N.shot("50-no-webgl");
N.ws.close(); N.proc.kill();

// 7. the old editor next to it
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
writeFileSync(join(TMP, "browser-noir-results.json"), JSON.stringify({ chrome: B.version, measures, results, summary: `${passed}/${results.length}` }, null, 1));
console.log(JSON.stringify(measures, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
