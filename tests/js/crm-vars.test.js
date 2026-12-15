// Stage 12.2: the "Connect" block does not let a text with unresolved {{variables}} be copied
// or opened in a messenger. The check lives in frontend/static/js/crm-common.js.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function loadCrm() {
  const window = { PS: { h: () => null, toast: () => null }, navigator: {} };
  const document = { getElementById: () => null };
  const source = fs.readFileSync(path.join(__dirname, "..", "..", "frontend", "static", "js", "crm-common.js"), "utf8");
  vm.runInNewContext(source, { window, document, navigator: {}, JSON, Object, String, Number, Math, Date, Intl, Array, Set });
  return window.PS.crm;
}

const C = loadCrm();

test("unresolved variables are found once each, in order", () => {
  assert.deepEqual(Array.from(C.unresolvedVars("Добрий день, {{contact_name}}! Демо: {{ demo_link }}. {{contact_name}}")), ["contact_name", "demo_link"]);
});

test("a finished text has none", () => {
  assert.deepEqual(Array.from(C.unresolvedVars("Добрий день! Демо: https://example.trycloudflare.com/d/abc/")), []);
  assert.deepEqual(Array.from(C.unresolvedVars("")), []);
  assert.deepEqual(Array.from(C.unresolvedVars(null)), []);
  assert.deepEqual(Array.from(C.unresolvedVars("{ single } {{}} {{ two words }}")), []);
});

test("names are length-limited (no runaway matches)", () => {
  assert.deepEqual(Array.from(C.unresolvedVars(`{{${"x".repeat(61)}}}`)), []);
  assert.deepEqual(Array.from(C.unresolvedVars(`{{${"x".repeat(60)}}}`)), ["x".repeat(60)]);
});
