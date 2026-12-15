// Stage 7 browser checks: a lead becomes a personal demo in one click. A TEMPORARY app instance
// (_tools/demo_v1_server.py: own database, storage, public folder) reading the app's real template
// store (read only). Headless Chrome over CDP, every external host unresolvable.
//   lead card: recommendation + reason; ONE click -> editor with a ready preview of the lead's data;
//   «Дані з ліда» in the editor; a second click asks (cancel / open existing / confirm new — never
//   overwrites); lead changes do not reach the demo; unsupported category -> choice dialog; manual
//   choice in the card; name-only lead -> placeholders; Demo Studio dialog preselects the
//   recommendation and keeps the old design systems; an old demo in the old editor.
// Usage: node _tools/smart_demo_browser.mjs
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const SANDBOX = join(dirname(fileURLToPath(import.meta.url)), "..");
const TMP = join(SANDBOX, "_tools", ".tmp-demo-v1");
const SHOTS = join(TMP, "shots-smart");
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
const run = join(TMP, `run-smart-${Date.now()}`);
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
  const profile = join(TMP, `.cdp-profile-smart-${port}`);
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
const B = await browser(9357, GPU);
await B.viewport(1440, 900);
// Known and expected: the CRM shell's GSAP from a CDN (pre-existing, stage 1 finding) and the favicon.
const KNOWN = /cdn\.jsdelivr\.net\/npm\/gsap@3\.12\.5|favicon\.ico/;
const errorsSince = (b, from) => b.log.slice(from).filter((e) => !KNOWN.test(`${e.text} ${e.url || ""}`));
const external = (b, from, allowed) => b.requests.slice(from).map((r) => r.url)
  .filter((u) => !allowed.some((a) => u.startsWith(a)) && !u.startsWith("data:") && !u.startsWith("about:") && !KNOWN.test(u));



// ---------- data (temporary database of this run) ----------
const cats = Object.fromEntries((await api("/api/categories")).map((c) => [c.slug, c.id]));
const newLead = async (name, fields = {}, contacts = []) => {
  const lead = await api("/api/crm/leads", "POST", { name, ...fields });
  for (const [type, value] of contacts) await api(`/api/crm/leads/${lead.id}/contacts`, "POST", { type, value });
  return lead;
};
const osm = (id, tags) => {          // an OpenStreetMap source with tags, as discovery stores it
  const code = "import sqlite3,sys,json; c=sqlite3.connect(sys.argv[1]); c.execute(\"insert into business_sources(business_id,source,source_id,raw,fetched_at) values(?,?,?,?,datetime('now'))\", (int(sys.argv[2]),'osm','node/'+sys.argv[2],sys.argv[3])); c.commit()";
  const r = spawnSync(PY, ["-B", "-c", code, join(run, "test.db"), String(id), JSON.stringify({ tags })], { env: PYENV, encoding: "utf8" });
  if (r.status !== 0) throw new Error(r.stderr);
};
const cafe = await newLead("Кав'ярня «Ранок»", { category_id: cats.cafe, city_name: "Львів", address: "вул. Городоцька, 1" },
  [["PHONE", "+380671234567"], ["INSTAGRAM", "https://instagram.com/ranok.coffee"]]);
osm(cafe.id, { opening_hours: "Mo-Fr 08:00-20:00; Sa-Su 09:00-18:00", description: "Кава зі спешелті-зерна й домашні сніданки.",
  cuisine: "coffee_shop;breakfast", outdoor_seating: "yes" });
const hotel = await newLead("Готель «Карпати»", { category_id: cats.hotel, city_name: "Яремче" }, [["PHONE", "+380671234568"]]);
const dentist = await newLead("Стоматологія «Сміла»", { category_id: cats.dentist });
const manual = await newLead("Медцентр «Вісь»", { category_id: cats["medical-center"] }, [["PHONE", "+380671234569"]]);
const oldLead = await newLead("Стара кав'ярня", { category_id: cats.cafe });
const oldDemo = (await api("/api/demo-studio/demos", "POST", { business_id: oldLead.id, template: "cafe", design: "premium_dark" }))[0];

const READY = `(() => { const s = document.getElementById("de-status"); const f = document.querySelector(".de-frame");
  return s && /Усі зміни збережено/.test(s.textContent) && f && !f.classList.contains("is-loading"); })()`;
const onEditor = `/^\\/demo-studio\\/\\d+$/.test(location.pathname)`;
const editorId = async () => Number((await B.js("location.pathname")).split("/").pop());
const demosOf = async (id) => (await api(`/api/demo-studio/demos?business_id=${id}`)).total;
const openCard = async (lead) => {
  await B.go(`${APP}/leads/${lead.id}`);
  return B.waitFor(`!document.getElementById("lc-demo-smart").hidden && document.querySelector("#lc-demo-smart select")`, 15000);
};
let from = B.log.length;

// 1. lead card: the recommendation with its reason, before any click
check("lead card: template recommended with the reason (cafe -> Noir Cinema)", await openCard(cafe)
  && await B.waitFor(`/Рекомендовано: Noir Cinema/.test(document.querySelector("#lc-demo-smart select").selectedOptions[0].textContent)
    && /«Кафе».*Noir Cinema/.test(document.querySelector("#lc-demo-smart .sd-reason").textContent)`));
await B.shot("01-lead-card");
await B.js(`document.getElementById("lc-demos-card").scrollIntoView({ block: "center" })`);
await sleep(300);
await B.shot("01b-lead-card-demos");

// 2. ONE click -> editor with a ready preview of the lead's data
const t0 = Date.now();
await B.click("#lc-demo-create");
const onePage = await B.waitFor(onEditor, 15000) && await B.waitFor(READY, 25000);
const firstId = await editorId();
const inFrame = await B.waitFrame(`document.documentElement.dataset.template === "noir-cinema@1.0.2" && document.documentElement.classList.contains("ps-visual")
  && /Кав'ярня «Ранок»/.test(document.querySelector("h1").textContent) && /Кава зі спешелті-зерна/.test(document.body.textContent)
  && /08:00–20:00/.test(document.body.textContent) && document.querySelector('a[href^="tel:+380671234567"]')`, 25000);
measures.oneClickToPreviewMs = Date.now() - t0;
check("one click: «Створити демо-сайт» -> new demo -> editor preview with name, description, hours, phone", onePage && inFrame,
  `${measures.oneClickToPreviewMs} ms`);
await sleep(1500);
await B.shot("02-editor-preview");
await B.click("#de-tab-design");
check("editor: «Дані з ліда» — reason, copy note, what is missing", await B.waitFor(`/Noir Cinema/.test(document.getElementById("de-autofill-reason").textContent)
  && /У ліді немає: email/.test(document.getElementById("de-autofill-missing").textContent)
  && /зміни ліда не змінюють демо/.test(document.getElementById("de-pane-design").textContent)`));
await B.shot("03-editor-autofill");
const firstSpec = (await api(`/api/demo-studio/demos/${firstId}`)).site_spec;
check("pinned id / version / hash and the origin of data saved", firstSpec.library.template === "noir-cinema" && firstSpec.library.version === "1.0.2"
  && firstSpec.library.package_hash.startsWith("255b6d9d25dd") && firstSpec.autofill.fields.some((f) => f.path === "business.hours" && f.source === "osm"));

// 3. a second click never overwrites: cancel -> nothing; confirm -> a NEW demo, the first one unchanged
await openCard(cafe);
await B.waitFor(`document.getElementById("lc-q-demo") && /Відкрити демо/.test(document.getElementById("lc-q-demo").textContent)`);
await B.click("#lc-demo-create");
const asked = await B.waitFor(`document.querySelector("dialog.sd-dialog[open]") && /вже є демо/.test(document.querySelector("dialog.sd-dialog").textContent)`);
await B.shot("04-exists-dialog");
await B.js(`[...document.querySelectorAll("dialog.sd-dialog button")].find((b) => /Скасувати/.test(b.textContent)).click()`);
await sleep(600);
check("second click: «У ліда вже є демо» dialog; cancel creates nothing", asked && await demosOf(cafe.id) === 1);
await B.click("#lc-demo-create");
await B.waitFor(`document.querySelector("dialog.sd-dialog[open]")`);
await B.js(`[...document.querySelectorAll("dialog.sd-dialog button")].find((b) => /Створити нове/.test(b.textContent)).click()`);
const second = await B.waitFor(`${onEditor} && location.pathname !== "/demo-studio/${firstId}"`, 15000) && await B.waitFor(READY, 25000);
const firstAfter = (await api(`/api/demo-studio/demos/${firstId}`)).site_spec;
check("confirmed: a new demo opens; the existing one is byte-identical", second && await demosOf(cafe.id) === 2
  && JSON.stringify(firstAfter) === JSON.stringify(firstSpec));
await openCard(cafe);
await B.click("#lc-demo-create");
await B.waitFor(`document.querySelector("dialog.sd-dialog[open]")`);
await B.js(`[...document.querySelectorAll("dialog.sd-dialog button")].find((b) => /Відкрити наявне/.test(b.textContent)).click()`);
check("«Відкрити наявне» opens the latest demo, nothing created", await B.waitFor(onEditor, 15000) && await demosOf(cafe.id) === 2);

// 4. the lead changes, the demo does not
await api(`/api/crm/leads/${cafe.id}`, "PATCH", { name: "Нова назва кав'ярні" });
await B.go(`${APP}/demo-studio/${firstId}`);
check("lead renamed: the reopened demo keeps its own copy", await B.waitFor(READY, 25000)
  && await B.waitFrame(`/Кав'ярня «Ранок»/.test(document.querySelector("h1").textContent) && !/Нова назва/.test(document.body.textContent)`, 20000));

// 5. unsupported category: no guess, the choice dialog, then the editor
await openCard(hotel);
check("hotel: no recommendation, the reason asks for a manual choice", await B.waitFor(`/вручну/.test(document.querySelector("#lc-demo-smart .sd-reason").textContent)`));
await B.click("#lc-demo-create");
const choose = await B.waitFor(`document.querySelector("dialog.sd-dialog[open]") && document.querySelectorAll("dialog.sd-dialog button").length === 5`);
await B.shot("05-choose-dialog");
await B.js(`[...document.querySelectorAll("dialog.sd-dialog button")].find((b) => /Aurora Glass/.test(b.textContent)).click()`);
check("choice dialog (4 templates, stage 8) -> Aurora Glass 1.1.0 in the editor", choose && await B.waitFor(onEditor, 15000) && await B.waitFor(READY, 25000)
  && await B.waitFrame(`document.documentElement.dataset.template === "aurora-glass@1.1.0"`, 20000));

// 6. manual choice over a recommendation (picker in the card)
await openCard(manual);
await B.js(`(() => { const s = document.querySelector("#lc-demo-smart select"); s.value = "noir-cinema"; s.dispatchEvent(new Event("change")); })()`);
const manualReason = await B.waitFor(`/Обрано вручну: Noir Cinema/.test(document.querySelector("#lc-demo-smart .sd-reason").textContent)`);
await B.click("#lc-demo-smart-create");
const manualOk = await B.waitFor(onEditor, 15000) && await B.waitFor(READY, 25000) && await B.waitFrame(`document.documentElement.dataset.template === "noir-cinema@1.0.2"`, 20000);
const manualSpec = (await api(`/api/demo-studio/demos/${await editorId()}`)).site_spec;
check("manual choice: medical lead made with Noir Cinema, the recommendation recorded", manualReason && manualOk
  && manualSpec.autofill.choice.rule === "manual" && manualSpec.autofill.choice.suggested === "clinic-pure");

// 7. incomplete profile: placeholders, nothing invented
await openCard(dentist);
await B.click("#lc-q-demo");
const sparse = await B.waitFor(onEditor, 15000) && await B.waitFor(READY, 25000)
  && await B.waitFrame(`document.documentElement.dataset.template === "clinic-pure@1.0.0" && /Додайте/.test(document.body.textContent)
    && !document.querySelector('a[href^="tel:"]')`, 20000);
await B.click("#de-tab-design");
check("name-only dentist (quick button): clinic-pure, placeholders, no phone link, missing listed", sparse
  && await B.waitFor(`/телефон.*години роботи/.test(document.getElementById("de-autofill-missing").textContent)`));
await B.shot("06-incomplete");

// 8. Demo Studio dialog: the recommendation preselected with its reason; the old path still there
await B.go(`${APP}/demo-studio?business_id=${cafe.id}`);
const dlg = await B.waitFor(`document.querySelector("dialog.ds-create[open]") && document.querySelector('dialog select[name="library"]').value === "noir-cinema"
  && /Noir Cinema/.test(document.getElementById("ds-library-reason").textContent)`, 20000);
const stepsHidden = await B.js(`[...document.querySelectorAll("dialog .ds-step")].slice(1, 3).every((s) => s.hidden)`);
await B.shot("07-studio-dialog");
await B.js(`(() => { const s = document.querySelector('dialog select[name="library"]'); s.value = ""; s.dispatchEvent(new Event("change")); })()`);
const oldSteps = await B.js(`[...document.querySelectorAll("dialog .ds-step")].slice(1, 3).every((s) => !s.hidden) && document.querySelectorAll("dialog .ds-design").length === 4`);
check("Demo Studio dialog: noir-cinema preselected with the reason; «Не використовувати» brings back design systems", dlg && stepsHidden && oldSteps);
await B.js(`(() => { const s = document.querySelector('dialog select[name="library"]'); s.value = "noir-cinema"; s.dispatchEvent(new Event("change")); })()`);
await B.js(`document.querySelector("dialog.ds-create form").requestSubmit()`);
const viaStudio = await B.waitFor(onEditor, 15000) && await B.waitFor(READY, 25000);
check("Demo Studio dialog creates through the same path (data + origin)", viaStudio
  && Boolean((await api(`/api/demo-studio/demos/${await editorId()}`)).site_spec.autofill));

// 9. old Studio untouched
await B.go(`${APP}/demo-studio/${oldDemo.id}`);
const oldOk = await B.waitFor(READY, 20000) && await B.waitFrame(`document.documentElement.dataset.design === "premium_dark" && !document.documentElement.dataset.template`);
await B.click("#de-tab-design");
check("old demo: old editor, old renderer, 4 design systems, no «Дані з ліда»", oldOk
  && await B.waitFor(`document.querySelectorAll("#de-pane-design .ds-design").length === 4 && !document.getElementById("de-autofill-reason")`));
// Expected and asked for: 409 demo_exists / 422 template_choice_needed are the questions of the flow.
const asks = errorsSince(B, from).filter((e) => /smart-demos$/.test(e.url || "") && /status of (409|422)/.test(e.text));
const errors = errorsSince(B, from).filter((e) => !asks.includes(e));
check("no console / CSP errors in the whole run (besides the flow's 409 / 422 answers)", errors.length === 0 && asks.length === 4,
  `${asks.length} expected answers; ` + JSON.stringify(errors).slice(0, 400));
const offline = external(B, 0, [APP, "blob:", "chrome-error:"]);
check("no external requests", offline.length === 0, offline.slice(0, 3).join(" "));

server.kill();
await sleep(500);
B.ws.close(); B.proc.kill();
await sleep(500);
rmSync(run, { recursive: true, force: true });
const passed = results.filter((r) => r.ok).length;
writeFileSync(join(TMP, "browser-smart-results.json"), JSON.stringify({ chrome: B.version, measures, results, summary: `${passed}/${results.length}` }, null, 1));
console.log(JSON.stringify(measures, null, 1));
console.log(`summary ${passed}/${results.length}`);
process.exit(passed === results.length ? 0 : 1);
