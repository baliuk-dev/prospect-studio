// Stage 10: undo / redo history of the editor (frontend/static/js/demo-history.js).
// Run by tests/test_demo_frontend_js.py (node --test); no browser, no network.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { History } = require(path.join(__dirname, "..", "..", "frontend", "static", "js", "demo-history.js"));

function clock() {
  const c = { t: 1000, now: () => c.t, tick: (ms) => { c.t += ms; } };
  return c;
}

test("undo and redo walk the steps; a new change clears redo", () => {
  const h = new History({ initial: "A", now: clock().now });
  assert.equal(h.canUndo(), false);
  assert.equal(h.record("B"), true);
  assert.equal(h.record("C"), true);
  assert.equal(h.undo(), "B");
  assert.equal(h.undo(), "A");
  assert.equal(h.undo(), null);
  assert.equal(h.redo(), "B");
  assert.equal(h.canRedo(), true);
  h.record("D");
  assert.equal(h.canRedo(), false);
  assert.equal(h.redo(), null);
  assert.equal(h.undo(), "B");
});

test("the same state is not a step", () => {
  const h = new History({ initial: "A" });
  assert.equal(h.record("A"), false);
  assert.equal(h.canUndo(), false);
  assert.equal(h.record(null), false);
});

test("typing in one field within the window is one step", () => {
  const c = clock();
  const h = new History({ initial: "", now: c.now, windowMs: 1200 });
  ["К", "Ка", "Кав", "Кава"].forEach((s) => { h.record(s, "field-1"); c.tick(300); });
  assert.equal(h.past.length, 1);
  assert.equal(h.undo(), "");
  assert.equal(h.redo(), "Кава");
});

test("a pause longer than the window or another field starts a new step", () => {
  const c = clock();
  const h = new History({ initial: "0", now: c.now, windowMs: 1200 });
  h.record("1", "a");
  c.tick(1500);
  h.record("2", "a");
  h.record("3", "b");
  h.record("4");          // no key: always its own step
  h.record("5");
  assert.deepEqual(h.past, ["0", "1", "2", "3", "4"]);
});

test("the window is extended by every change of the group", () => {
  const c = clock();
  const h = new History({ initial: "", now: c.now, windowMs: 1200 });
  for (let i = 1; i <= 10; i += 1) { h.record("x".repeat(i), "f"); c.tick(1000); }
  assert.equal(h.past.length, 1);
});

test("breakGroup splits a group (focus left the field)", () => {
  const h = new History({ initial: "", now: clock().now });
  h.record("a", "f");
  h.breakGroup();
  h.record("ab", "f");
  assert.deepEqual(h.past, ["", "a"]);
});

test("a group that ends where it started disappears", () => {
  const h = new History({ initial: "A", now: clock().now });
  h.record("AB", "f");
  h.record("A", "f");
  assert.equal(h.canUndo(), false);
  assert.equal(h.present, "A");
});

test("at most `limit` steps are kept", () => {
  const h = new History({ initial: "s0", limit: 50 });
  for (let i = 1; i <= 80; i += 1) h.record(`s${i}`);
  assert.equal(h.past.length, 50);
  assert.equal(h.past[0], "s30");
  let steps = 0;
  while (h.undo() !== null) steps += 1;
  assert.equal(steps, 50);
  assert.equal(h.present, "s30");
});

test("replacePresent (server normalization) adds no step; reset clears everything", () => {
  const h = new History({ initial: "A" });
  h.record("B");
  h.replacePresent("B'");
  assert.equal(h.past.length, 1);
  assert.equal(h.undo(), "A");
  assert.equal(h.redo(), "B'");
  h.reset("Z");
  assert.equal(h.canUndo(), false);
  assert.equal(h.canRedo(), false);
  assert.equal(h.present, "Z");
});
