// Stage 3 browser checks of the NEW format (template library) inside the real Demo Studio,
// on a TEMPORARY app instance (_tools/demo_v1_server.py --library-fixture: own temporary
// database, storage, public folder and a temporary template library with the technical
// fixture). Headless Chrome over CDP, every external host unresolvable.
//   creation dialog shows the library step; a demo from a template version opens in the
//   editor; library CSS / JS / engine load in the sandboxed preview; template panel; edit,
//   undo / redo, save, reopen; client mode; the client link /p/{token}; the ZIP export opened
//   from file://. The old-format editor next to it keeps working (smoke).
// Usage: node _tools/demo_v2_browser.mjs
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-v2");
const PY = "C:\\Users\\denuk\\парсер 3.0\\.venv\\Scripts\\python.exe";
const CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const APP = "http://127.0.0.1:8797";
const PORT = 9344;
const results = [];
const check = (name, ok, info = "") => { results.push({ name, ok: Boolean(ok), info }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${info ? `  — ${info}` : ""}`); };
rmSync(SHOTS, { recursive: true, force: true });
mkdirSync(SHOTS, { recursive: true });

// ---------- temporary app instance with the library fixture ----------
const run = join(TMP, `run-v2-${Date.now()}`);
const server = spawn(PY, ["-B", join(SANDBOX, "_tools", "demo_v1_server.py"), run, "--library-fixture"], { stdio: ["ignore", "ignore", "pipe"] });
let serverErr = ""; server.stderr.on("data", (d) => { serverErr += d; });
let up = false;
for (let i = 0; i < 150 && !up; i += 1) { try { up = (await fetch(`${APP}/api/health`)).ok; } catch { await sleep(200); } }
check("temporary app instance with a temporary template library", up, up ? "" : serverErr.slice(-500));
if (!up) { server.kill(); process.exit(1); }
const api = async (path, method = "GET", body) => {
  const r = await fetch(APP + path, { method, headers: body ? { "content-type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`);
  return r.headers.get("content-type")?.includes("json") ? r.json() : r.arrayBuffer();
};

// ---------- Chrome over CDP (flattened sessions: the preview is an out-of-process frame) ----------
const profile = join(TMP, ".cdp-profile-v2");
rmSync(profile, { recursive: true, force: true });
const chrome = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--no-first-run",
  "--disable-extensions", "--hide-scrollbars", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank"], { stdio: "ignore" });
let target;
for (let i = 0; i < 80; i += 1) { try { target = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json(); break; } catch { await sleep(200); } }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = fail; });
let seq = 0; const pending = new Map(); const frames = new Map(); const consoleLog = [];
const send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
  const id = ++seq;
  const timer = setTimeout(() => { pending.delete(id); fail(new Error(`${method}: timeout`)); }, sessionId ? 3000 : 30000);
  pending.set(id, (m) => { clearTimeout(timer); if (m.error) fail(new Error(`${method}: ${m.error.message}`)); else ok(m.result); });
  ws.send(JSON.stringify(sessionId ? { id, method, params, sessionId } : { id, method, params }));
});
ws.onmessage = (m) => {
  const msg = JSON.parse(m.data);
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); return; }
  const p = msg.params || {}; const where = msg.sessionId ? "frame" : "page";
  if (msg.method === "Target.attachedToTarget") {
    const sid = p.sessionId;
    frames.set(sid, { sid, at: Date.now() });
    Promise.all([send("Runtime.enable", {}, sid), send("Log.enable", {}, sid)]).catch(() => {})
      .finally(() => send("Runtime.runIfWaitingForDebugger", {}, sid).catch(() => {}));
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
await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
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
const go = async (url) => { await send("Page.navigate", { url }); await sleep(250); };
const click = (selector) => js(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (!el) return false; el.click(); return true; })()`);
// Known and expected: the CRM shell's GSAP from a CDN (pre-existing, stage 1 finding); the stand-in
// fonts of the technical fixture are not real fonts, so the browser reports that it cannot decode them.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5|favicon\.ico|OTS parsing error|Failed to decode downloaded font/;
const errorsSince = (from) => consoleLog.slice(from).filter((e) => !KNOWN.test(`${e.text} ${e.url || ""}`));
const shot = async (name) => { const s = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(join(SHOTS, `${name}.png`), Buffer.from(s.data, "base64")); };
const INPUT = (path) => `(() => { const el = document.querySelector('[data-path="${path}"]'); return el && (el.matches("input, textarea") ? el : el.querySelector("input, textarea")); })()`;
const ready = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;

// ---------- data ----------
const lead = await api("/api/crm/leads", "POST", { name: "Кав'ярня «Ранок» (новий формат)" });
await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type: "PHONE", value: "+380671234567" });
const oldLead = await api("/api/crm/leads", "POST", { name: "Стара кав'ярня" });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];

// 1. creation dialog shows the library step
let from = consoleLog.length;
await go(`${APP}/demo-studio`);
await waitFor(`document.getElementById("ds-create-open") && !document.getElementById("ds-create-open").disabled`);
// The page ignores the button until its catalogs are loaded: press until the dialog opens.
for (let i = 0; i < 20 && !(await js(`Boolean(document.querySelector("dialog.ds-create[open]"))`)); i += 1) {
  await click("#ds-create-open");
  await sleep(500);
}
const step = await waitFor(`[...document.querySelectorAll("dialog .ds-step legend")].some((l) => /Шаблон бібліотеки/.test(l.textContent))
  && [...document.querySelectorAll('dialog select[name="library"] option')].some((o) => o.value === "test-template")`);
check("creation dialog: library step with the template version", step);
await shot("create-dialog");

// 2. a demo from a template version, opened in the editor
const demo = await api("/api/demo-studio/library/demos", "POST", { business_id: lead.id, template: "test-template", version: "1.0.0" });
from = consoleLog.length;
await go(`${APP}/demo-studio/${demo.id}`);
const opened = await waitFor(ready, 20000);
const preview = await waitFrame(`document.documentElement.dataset.template === "test-template@1.0.0" && document.querySelectorAll("[data-ps-section]").length === 2 && document.documentElement.classList.contains("ps-visual")`);
check("editor opens a library demo; the preview is rendered by the library renderer", opened && preview);
const libLoaded = await waitFrame(`window.PSTemplate && window.PSTemplate.ready && window.PSMotion && getComputedStyle(document.querySelector("#hero")).minHeight !== "0px" && document.querySelector("#hero").dataset.scene === "smoke"`);
check("library CSS, template JS and engine JS load inside the sandboxed preview (no CDN)", libLoaded);
await click("#de-tab-design");
check("template panel: pinned version, palettes, motion, 3D scene", await waitFor(`/Шаблон бібліотеки/.test(document.getElementById("de-pane-design").textContent)
  && /версія 1\\.0\\.0/.test(document.getElementById("de-pane-design").textContent) && document.querySelectorAll("#de-pane-design .ds-palette").length === 2
  && /3D-сцена/.test(document.getElementById("de-pane-design").textContent)`));
await shot("editor-template-panel");
await click("#de-tab-sections");
await js(`[...document.querySelectorAll(".de-sec__toggle")].find((b) => /Hero/.test(b.textContent)).click()`);
await waitFor(`document.querySelector('[data-path="hero:title"]')`);
check("section form without the old look / motion controls", await js(`!/Оформлення/.test(document.getElementById("de-pane-sections").textContent)`));
const edited = "Нова назва ✓ «Ґ»";
await js(`(() => { const el = ${INPUT("hero:title")}; el.focus(); el.select(); })()`);
await send("Input.insertText", { text: edited });
check("edit shows in the preview before saving", await waitFrame(`document.body.innerText.includes(${JSON.stringify(edited)})`));
await click("#de-undo");
check("undo", await waitFor(`(${INPUT("hero:title")}).value !== ${JSON.stringify(edited)}`));
await click("#de-redo");
check("redo", await waitFor(`(${INPUT("hero:title")}).value === ${JSON.stringify(edited)}`));
await click("#de-save");
await waitFor(ready, 15000);
const stored = await api(`/api/demo-studio/demos/${demo.id}`);
check("save keeps template id, version and hash", stored.revision === 2 && stored.site_spec.library.version === "1.0.0"
  && stored.site_spec.library.package_hash.length === 64 && stored.site_spec.sections[0].content.title === edited);
await go(`${APP}/demo-studio/${demo.id}`);
await waitFor(ready, 20000);
check("reopened demo shows the saved state with the same template version", await waitFrame(`document.body.innerText.includes(${JSON.stringify(edited)}) && document.documentElement.dataset.template === "test-template@1.0.0"`));
await click("#de-client");
check("client mode shows the public page of the library demo", await waitFrame(`document.documentElement.dataset.mode === "public" && document.documentElement.dataset.template === "test-template@1.0.0"`));
await shot("editor-client-mode");
check("no console / CSP errors in the editor and its frames", errorsSince(from).length === 0, JSON.stringify(errorsSince(from)).slice(0, 400));

// 3. the client link /p/{token}
const share = await api(`/api/demo-studio/demos/${demo.id}/share`, "POST");
from = consoleLog.length;
await go(share.url.replace(/^https?:\/\/[^/]+/, APP));
const pOk = await waitFor(`document.documentElement.dataset.mode === "public" && window.PSTemplate && window.PSTemplate.ready && document.body.innerText.includes(${JSON.stringify(edited)})`);
check("client link /p/{token}: library files load under its CSP", pOk && errorsSince(from).length === 0, JSON.stringify(errorsSince(from)).slice(0, 300));
await shot("client-link");

// 4. ZIP export opened from file://
const zip = Buffer.from(await api(`/api/demo-studio/demos/${demo.id}/export`));
const zipFile = join(run, "export.zip");
writeFileSync(zipFile, zip);
const unzip = spawnSync(PY, ["-I", "-c", "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])", zipFile, join(run, "unzipped")]);
check("ZIP export extracts", unzip.status === 0, String(unzip.stderr).slice(0, 200));
const stem = (await import("node:fs")).readdirSync(join(run, "unzipped"))[0];
from = consoleLog.length;
await go(pathToFileURL(join(run, "unzipped", stem, "index.html")).href);
const zipOk = await waitFor(`document.documentElement.dataset.mode === "export" && window.PSTemplate && window.PSTemplate.ready && window.PSMotion
  && getComputedStyle(document.querySelector("#hero")).getPropertyValue("--bg").trim() !== "" && document.body.innerText.includes(${JSON.stringify(edited)})`);
check("ZIP export works offline from file:// (template CSS / JS, engine, theme)", zipOk && errorsSince(from).length === 0, JSON.stringify(errorsSince(from)).slice(0, 300));
await shot("zip-file");

// 5. the old editor next to it
from = consoleLog.length;
await go(`${APP}/demo-studio/${oldDemo.id}`);
const oldOk = await waitFor(ready, 20000) && await waitFrame(`document.documentElement.dataset.design === "premium_dark" && !document.documentElement.dataset.template`);
await click("#de-tab-design");
const oldDesignTab = await waitFor(`document.querySelectorAll("#de-pane-design .ds-design").length === 4`);
check("old demo: old editor, old renderer, 4 design systems in the Design tab", oldOk && oldDesignTab && errorsSince(from).length === 0, JSON.stringify(errorsSince(from)).slice(0, 300));

server.kill();
await sleep(500);
ws.close(); chrome.kill();
rmSync(run, { recursive: true, force: true });
const passed = results.filter((r) => r.ok).length;
writeFileSync(join(TMP, "browser-v2-results.json"), JSON.stringify({ results, summary: `${passed}/${results.length}` }, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
