// Stage 1 browser checks of the OLD (v1) Demo Studio (headless Chrome over CDP).
//   A. Visual snapshots: 12 v1 demos (4 designs x rich 0 / rich 1 / generated cafe), desktop
//      1280 and phone 390, reduced motion (static final state), compared pixel by pixel with
//      tests/golden/demo_v1/visual/ (--update writes the baselines, a deliberate act).
//   B. The old editor on a TEMPORARY app instance (_tools/demo_v1_server.py, port 8797, its
//      own temporary database and storage): open, preview, edit, undo / redo, save, reopen,
//      phone width, client mode; one smoke run per design. No console errors allowed.
// Usage: node _tools/demo_v1_browser.mjs [--update]
import { spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const VISUAL = join(TMP, "visual");
const SHOTS = join(TMP, "shots");
const BASELINE = join(SANDBOX, "tests", "golden", "demo_v1", "visual");
const PY = "C:\\Users\\denuk\\парсер 3.0\\.venv\\Scripts\\python.exe";
const CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const APP = "http://127.0.0.1:8797";
const PORT = 9343;
const UPDATE = process.argv.includes("--update");
const DIFF_LIMIT = 0.002;            // share of pixels that may differ (anti-aliasing noise)
const results = { visual: [], editor: [], errors: [] };
const check = (group, name, ok, info = "") => { results[group].push({ name, ok: Boolean(ok), info }); console.log(`${ok ? "PASS" : "FAIL"}  ${group}: ${name}${info ? `  — ${info}` : ""}`); };
rmSync(SHOTS, { recursive: true, force: true });
mkdirSync(SHOTS, { recursive: true });
mkdirSync(BASELINE, { recursive: true });

// ---------- CDP with out-of-process frames (the editor preview is a sandboxed srcdoc iframe) ----------
const profile = join(TMP, ".cdp-profile");
rmSync(profile, { recursive: true, force: true });
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--no-first-run",
  "--disable-extensions", "--hide-scrollbars", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
let target;
for (let i = 0; i < 80; i += 1) { try { target = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json(); break; } catch { await sleep(200); } }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = fail; });
let seq = 0; const pending = new Map(); const frames = new Map(); const consoleLog = [];
// Every call has a deadline: a frame removed by the editor (preview swap) never answers.
const send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
  const id = ++seq;
  const timer = setTimeout(() => { pending.delete(id); fail(new Error(`${method}: timeout`)); }, sessionId ? 3000 : 30000);
  pending.set(id, (m) => { clearTimeout(timer); if (m.error) fail(new Error(`${method}: ${m.error.message}`)); else ok(m.result); });
  ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
});
let reduce = true;
const mediaFeatures = () => ({ features: [{ name: "prefers-reduced-motion", value: reduce ? "reduce" : "no-preference" }] });
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); return; }
  const p = msg.params || {}; const where = msg.sessionId ? "frame" : "page";
  if (msg.method === "Target.attachedToTarget") {
    const sid = p.sessionId;
    frames.set(sid, { sid, at: Date.now(), type: p.targetInfo.type });
    Promise.all([send("Runtime.enable", {}, sid), send("Log.enable", {}, sid), send("Emulation.setEmulatedMedia", mediaFeatures(), sid).catch(() => {})])
      .catch(() => {}).finally(() => send("Runtime.runIfWaitingForDebugger", {}, sid).catch(() => {}));
  } else if (msg.method === "Target.detachedFromTarget") {
    frames.delete(p.sessionId);
  } else if (msg.method === "Runtime.exceptionThrown") {
    consoleLog.push({ kind: "exception", where, text: p.exceptionDetails.exception?.description || p.exceptionDetails.text });
  } else if (msg.method === "Runtime.consoleAPICalled" && p.type === "error") {
    consoleLog.push({ kind: "console.error", where, text: p.args.map((a) => a.value ?? a.description).join(" ") });
  } else if (msg.method === "Log.entryAdded" && p.entry.level === "error") {
    consoleLog.push({ kind: `log/${p.entry.source}`, where, text: p.entry.text, url: p.entry.url || "" });
  }
};
await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
await send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: true, flatten: true });
const js = async (expression, sessionId) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId);
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
const waitFor = async (expr, timeout = 15000) => {
  const end = Date.now() + timeout;
  while (Date.now() < end) { try { if (await js(`Boolean(${expr})`)) return true; } catch { /* navigating */ } await sleep(120); }
  return false;
};
// Evaluate in the newest live frame where `expr` is not null (the current editor preview).
const frameValue = async (expr) => {
  for (const f of [...frames.values()].sort((a, b) => b.at - a.at)) {
    try { const v = await js(expr, f.sid); if (v !== null && v !== undefined) return v; } catch { /* frame gone */ }
  }
  return null;
};
const waitFrame = async (expr, timeout = 15000) => {
  const end = Date.now() + timeout;
  while (Date.now() < end) { const v = await frameValue(`(${expr}) || null`); if (v) return v; await sleep(150); }
  return null;
};
const viewport = (width, height, mobile = false) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
const media = async (on) => { reduce = on; await send("Emulation.setEmulatedMedia", mediaFeatures()); };
const go = async (url) => { await send("Page.navigate", { url }); await sleep(200); };
const click = (selector) => js(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);
// Known and pre-existing, outside the demo sites: the CRM shell (frontend/templates/base.html:101)
// loads GSAP 3.12.5 from cdn.jsdelivr.net; app.js works without it. Counted, not failed.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5/;
const errorsSince = (from) => consoleLog.slice(from).filter((e) => !/favicon\.ico/.test(`${e.text} ${e.url || ""}`) && !KNOWN.test(e.url || ""));
const knownSince = (from) => consoleLog.slice(from).filter((e) => KNOWN.test(e.url || "")).length;

// ---------- A. visual snapshots ----------
const pages = JSON.parse(readFileSync(join(VISUAL, "pages.json"), "utf8"));
await media(true);
// A full-page capture would resize the viewport (100vh heroes and parallax change with it):
// fixed viewport, the first three screens scrolled one by one, stitched into one image.
async function capture(file) {
  await sleep(150);
  await js("document.fonts.ready.then(() => true)");
  const vh = await js("window.innerHeight");
  const max = await js("document.documentElement.scrollHeight - window.innerHeight");
  const parts = [];
  for (let i = 0; i < 3; i += 1) {
    const y = Math.min(i * vh, max);
    if (i && y === Math.min((i - 1) * vh, max)) break;
    await js(`window.scrollTo({ top: ${y}, behavior: "instant" })`);
    await sleep(450);
    parts.push((await send("Page.captureScreenshot", { format: "png" })).data);
  }
  await go("about:blank");
  const data = await js(`(async () => {
    const load = (src) => new Promise((ok, fail) => { const i = new Image(); i.onload = () => ok(i); i.onerror = fail; i.src = src; });
    const imgs = await Promise.all(${JSON.stringify(parts)}.map((p) => load("data:image/png;base64," + p)));
    const c = document.createElement("canvas"); c.width = imgs[0].width; c.height = imgs.reduce((h, i) => h + i.height, 0);
    const g = c.getContext("2d"); let y = 0; for (const i of imgs) { g.drawImage(i, 0, y); y += i.height; }
    return c.toDataURL("image/png").split(",")[1];
  })()`);
  writeFileSync(file, Buffer.from(data, "base64"));
  return data;
}
async function pixelDiff(a, b) {
  await go("about:blank");
  return js(`(async () => {
    const load = (src) => new Promise((ok, fail) => { const i = new Image(); i.onload = () => ok(i); i.onerror = fail; i.src = src; });
    const [x, y] = await Promise.all([load("data:image/png;base64,${a}"), load("data:image/png;base64,${b}")]);
    if (x.width !== y.width || x.height !== y.height) return { size: false, w: [x.width, y.width], h: [x.height, y.height] };
    const c = (img) => { const k = document.createElement("canvas"); k.width = img.width; k.height = img.height; const g = k.getContext("2d"); g.drawImage(img, 0, 0); return g.getImageData(0, 0, img.width, img.height).data; };
    const p = c(x), q = c(y); let diff = 0;
    for (let i = 0; i < p.length; i += 4) { if (Math.abs(p[i] - q[i]) > 16 || Math.abs(p[i + 1] - q[i + 1]) > 16 || Math.abs(p[i + 2] - q[i + 2]) > 16) diff += 1; }
    return { size: true, diff, ratio: diff / (p.length / 4) };
  })()`);
}
for (const [vpName, w, h, mobile] of [["desktop", 1280, 900, false], ["phone", 390, 844, true]]) {
  await viewport(w, h, mobile);
  for (const name of Object.keys(pages)) {
    const from = consoleLog.length;
    await go(pathToFileURL(join(VISUAL, `${name}.html`)).href);
    const shotName = `${name}.${vpName}.png`;
    const data = await capture(join(SHOTS, shotName));
    const errs = errorsSince(from);
    const base = join(BASELINE, shotName);
    if (UPDATE || !existsSync(base)) {
      copyFileSync(join(SHOTS, shotName), base);
      check("visual", `${shotName} baseline written`, errs.length === 0, errs.map((e) => e.text).join(" | "));
    } else {
      const d = await pixelDiff(readFileSync(base).toString("base64"), data);
      const ok = d.size && d.ratio <= DIFF_LIMIT && errs.length === 0;
      check("visual", shotName, ok, d.size ? `differing pixels ${(d.ratio * 100).toFixed(3)}%` : `size changed ${JSON.stringify(d)}`);
    }
  }
}

// ---------- B. the old editor on a temporary app instance ----------
await media(false);
await viewport(1440, 1000);
const run = join(TMP, `run-${Date.now()}`);
const server = spawn(PY, ["-B", join(SANDBOX, "_tools", "demo_v1_server.py"), run], { stdio: ["ignore", "ignore", "pipe"] });
let serverErr = ""; server.stderr.on("data", (d) => { serverErr += d; });
let up = false;
for (let i = 0; i < 150 && !up; i += 1) { try { up = (await fetch(`${APP}/api/health`)).ok; } catch { await sleep(200); } }
check("editor", "temporary app instance started (own database and storage)", up, up ? "" : serverErr.slice(-400));
if (!up) { server.kill(); ws.close(); chrome.kill(); process.exit(1); }
const api = async (path, method = "GET", body) => {
  const r = await fetch(APP + path, { method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`);
  return r.json();
};
const demos = {};
for (const design of ["apple_glass", "premium_dark", "editorial_minimal", "modern_motion"]) {
  const lead = await api("/api/crm/leads", "POST", { name: `Кав'ярня ${design}` });
  await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380671234567" });
  demos[design] = (await api("/api/demo-studio/demos", "POST", { business_id: lead.id, template: "cafe", design }))[0];
}
const ready = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
async function openEditor(id) {
  await go(`${APP}/demo-studio/${id}`);
  return waitFor(ready, 20000);
}
async function openHero() {
  await js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
  return waitFor(`document.querySelector('[data-path="hero:title"]')`);
}
// data-path marks a field's control; the text box may be the element itself or inside it
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
const fieldValue = (path) => js(`(${INPUT(path)} || {}).value`);
async function typeInto(path, text) {
  await js(`(() => { const el = ${INPUT(path)}; el.focus(); el.select(); })()`);
  await send("Input.insertText", { text });
}

for (const [design, demo] of Object.entries(demos)) {
  const from = consoleLog.length;
  const opened = await openEditor(demo.id);
  const spec = (await api(`/api/demo-studio/demos/${demo.id}`)).site_spec;
  const visible = spec.sections.filter((s) => s.visible).length;
  const listed = await js(`document.querySelectorAll(".de-sec__toggle").length`);
  const inPreview = await waitFrame(`document.querySelectorAll("[data-ps-section]").length === ${visible} && document.documentElement.classList.contains("ps-visual") && document.documentElement.dataset.design`);
  check("editor", `${design}: editor opens, ${spec.sections.length} sections listed, ${visible} in the visual preview`,
    opened && listed === spec.sections.length && inPreview === design, `listed=${listed} preview=${inPreview}`);
  await send("Page.captureScreenshot", { format: "png" }).then((s) => writeFileSync(join(SHOTS, `editor-${design}.png`), Buffer.from(s.data, "base64")));
  if (design !== "apple_glass") { check("editor", `${design}: no console / CSP errors`, errorsSince(from).length === 0, JSON.stringify(errorsSince(from)).slice(0, 300)); continue; }

  // full scenario on the first design
  const original = spec.sections.find((s) => s.id === "hero").content.title;
  const edited = "Тестова назва ✓ «Ґ»";
  check("editor", "hero section opens with its title field", await openHero() && await fieldValue("hero:title") === original);
  await typeInto("hero:title", edited);
  check("editor", "typing marks unsaved changes", await waitFor(`/незбережені/.test(document.getElementById("de-status").textContent) && !document.getElementById("de-save").disabled`));
  check("editor", "preview shows the edited title (unsaved state)", await waitFrame(`document.body.innerText.includes(${JSON.stringify(edited)})`));
  await click("#de-undo");
  check("editor", "undo restores the field and the preview", await waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(original)}`)
    && await waitFrame(`document.body.innerText.includes(${JSON.stringify(original)}) && !document.body.innerText.includes(${JSON.stringify(edited)})`));
  await click("#de-redo");
  check("editor", "redo brings the edit back", await waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
  await click("#de-save");
  const saved = await waitFor(ready, 15000);
  const stored = await api(`/api/demo-studio/demos/${demo.id}`);
  check("editor", "save stores the edit (revision 2, version history +1)", saved && stored.revision === 2
    && stored.site_spec.sections.find((s) => s.id === "hero").content.title === edited, `revision=${stored.revision}`);
  await openEditor(demo.id);
  check("editor", "reopened demo shows the saved title", await openHero() && await fieldValue("hero:title") === edited
    && await waitFrame(`document.body.innerText.includes(${JSON.stringify(edited)})`));
  await click('.de-preview__bar .de-device[data-device="mobile"]');
  check("editor", "phone width: the preview is 390 px wide", await waitFrame(`window.innerWidth === 390`));
  await click("#de-client");
  check("editor", "client mode shows the public page", await waitFrame(`document.documentElement.dataset.mode === "public" && document.body.innerText.includes(${JSON.stringify(edited)})`));
  await send("Page.captureScreenshot", { format: "png" }).then((s) => writeFileSync(join(SHOTS, "editor-client-mode.png"), Buffer.from(s.data, "base64")));
  const errs = errorsSince(from);
  check("editor", "apple_glass: no console / CSP errors in the editor and its frames", errs.length === 0, JSON.stringify(errs).slice(0, 400));
  results.known_external = (results.known_external || 0) + knownSince(0);
}
server.kill();
await sleep(500);
rmSync(run, { recursive: true, force: true });      // the temporary database and storage
ws.close(); chrome.kill();
results.summary = { visual: `${results.visual.filter((r) => r.ok).length}/${results.visual.length}`, editor: `${results.editor.filter((r) => r.ok).length}/${results.editor.length}`, update: UPDATE };
writeFileSync(join(TMP, "browser-results.json"), JSON.stringify(results, null, 1));
console.log(JSON.stringify(results.summary));
process.exit(results.visual.concat(results.editor).every((r) => r.ok) ? 0 : 1);
