// Stage 12.2: the lead queue core (frontend/static/js/lead-queue.js) — no browser.
// Creating a snapshot, its order, previous / next, F5 (load from storage), the end, a missing
// lead, independence from later filter changes, Alt+← / Alt+→ and the "opened from the
// queue" check of the card.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "..", "..", "frontend", "static", "js", "lead-queue.js"), "utf8");

function loadQueue() {
  const window = { PS: {} };  // no document: only the core is defined
  vm.runInNewContext(SOURCE, { window, URLSearchParams, Date, Math, JSON, Number, String, Set, Array, Object });
  return window.PS.queue;
}

function memoryStore() {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
    raw: data,
  };
}

const Q = loadQueue();
const ids = (queue) => Array.from(queue.items, (item) => item.id);  // a plain array of this realm

test("create keeps the list order, drops duplicates and invalid ids", () => {
  const queue = Q.create([5, 3, 5, "7", 0, -1, 2.5, "x", 2147483648, 9, 3], { label: "Гарячі", back: "/leads?crm_status=NEW", id: "abc123", now: "2026-01-01T00:00:00Z" });
  assert.deepEqual(ids(queue), [5, 3, 7, 9]);
  assert.equal(queue.current, 5);
  assert.equal(queue.label, "Гарячі");
  assert.equal(queue.back, "/leads?crm_status=NEW");
  assert.deepEqual([...queue.done], []);
  assert.equal(Q.create([], {}), null);
  assert.equal(Q.create([0, "a"], {}), null);
});

test("at most MAX leads; items keep their own query without a queue param", () => {
  const many = Array.from({ length: Q.MAX + 50 }, (_, i) => i + 1);
  assert.equal(Q.create(many).items.length, Q.MAX);
  const queue = Q.create([{ id: 4, q: "reminder=12&queue=zzz" }, { id: 6, q: "channel=VIBER&template=3" }, { id: 8, q: "<script>" }], { id: "qid001" });
  assert.deepEqual(Array.from(queue.items, (item) => item.q), ["reminder=12", "channel=VIBER&template=3", ""]);
  assert.equal(Q.hrefFor(queue, queue.items[0]), "/leads/4?reminder=12&queue=qid001");
  assert.equal(Q.hrefFor(queue, queue.items[2]), "/leads/8?queue=qid001");
});

test("back link stays inside the app", () => {
  assert.equal(Q.safeBack("/today"), "/today");
  assert.equal(Q.safeBack("//evil.example/x"), "/leads");
  assert.equal(Q.safeBack("https://evil.example"), "/leads");
  assert.equal(Q.safeBack("/leads\"><img"), "/leads");
  assert.equal(Q.safeBack(undefined), "/leads");
});

test("previous / next / position", () => {
  const queue = Q.create([10, 20, 30], { id: "qid002" });
  assert.equal(Q.prev(queue, 10), null);
  assert.equal(Q.next(queue, 10).id, 20);
  assert.equal(Q.next(queue, 20).id, 30);
  assert.equal(Q.prev(queue, 30).id, 20);
  assert.equal(Q.next(queue, 30), null);
  assert.deepEqual({ ...Q.position(queue, 20) }, { index: 1, number: 2, total: 3, done: 0, first: false, last: false });
  assert.equal(Q.position(queue, 30).last, true);
  assert.equal(Q.position(queue, 10).first, true);
  assert.equal(Q.next(queue, 99), null);  // not in the queue
});

test("F5: the saved queue is loaded back unchanged", () => {
  const store = memoryStore();
  const queue = Q.markDone(Q.visit(Q.create([1, 2, 3], { id: "qid003", label: "Мій день", back: "/today" }), 2), 1);
  assert.equal(Q.save(queue, store), true);
  const loaded = Q.load(store);
  assert.deepEqual(JSON.parse(JSON.stringify(loaded)), JSON.parse(JSON.stringify(queue)));
  assert.equal(loaded.current, 2);
  assert.deepEqual([...loaded.done], [1]);
  Q.clear(store);
  assert.equal(Q.load(store), null);
});

test("a broken or foreign stored value is ignored", () => {
  const store = memoryStore();
  for (const raw of ["{", "null", "[]", JSON.stringify({ v: 2, id: "qid004", items: [1] }),
    JSON.stringify({ v: 1, id: "BAD ID", items: [1] }), JSON.stringify({ v: 1, id: "qid004", items: [] })]) {
    store.setItem(Q.KEY, raw);
    assert.equal(Q.load(store), null, raw);
  }
  store.setItem(Q.KEY, JSON.stringify({ v: 1, id: "qid004", items: [3, 3, 4], done: [4, 4, 99], current: 77, back: "//x" }));
  const queue = Q.load(store);
  assert.deepEqual(ids(queue), [3, 4]);
  assert.deepEqual([...queue.done], [4]);
  assert.equal(queue.current, 3);
  assert.equal(queue.back, "/leads");
});

test("recording a result: the next undone lead, never skipping one, then the end", () => {
  let queue = Q.create([1, 2, 3, 4], { id: "qid005" });
  queue = Q.markDone(queue, 1);
  assert.equal(Q.nextUndone(queue, 1).id, 2);
  queue = Q.markDone(queue, 3);  // done out of order (opened directly)
  queue = Q.markDone(queue, 2);
  assert.equal(Q.nextUndone(queue, 2).id, 4);
  assert.equal(Q.finished(queue), false);
  queue = Q.markDone(queue, 4);
  assert.equal(Q.nextUndone(queue, 4), null);
  assert.equal(Q.finished(queue), true);
  assert.equal(Q.markDone(queue, 4).done.length, 4);  // no duplicates
  // after the last one the first undone lead from the start is offered
  let wrap = Q.markDone(Q.create([1, 2, 3], { id: "qid006" }), 3);
  assert.equal(Q.nextUndone(wrap, 3).id, 1);
  wrap = Q.markDone(wrap, 1);
  assert.equal(Q.nextUndone(wrap, 3).id, 2);
});

test("a missing (deleted / merged) lead leaves the queue; its follower takes its place", () => {
  let queue = Q.markDone(Q.create([1, 2, 3], { id: "qid007" }), 2);
  let result = Q.remove(queue, 2);
  assert.deepEqual(ids(result.queue), [1, 3]);
  assert.equal(result.next.id, 3);
  assert.deepEqual([...result.queue.done], []);
  result = Q.remove(result.queue, 3);  // the last one: nothing follows
  assert.deepEqual(ids(result.queue), [1]);
  assert.equal(result.next, null);
  assert.deepEqual({ ...Q.remove(result.queue, 1) }, { queue: null, next: null });
  queue = Q.create([5], { id: "qid008" });
  assert.equal(Q.remove(queue, 6).queue, queue);  // not in the queue: unchanged
});

test("the snapshot does not follow later filter changes", () => {
  const filtered = [8, 6, 4];
  const queue = Q.create(filtered, { id: "qid009" });
  filtered.splice(0, filtered.length, 1, 2);  // the list was filtered differently afterwards
  assert.deepEqual(ids(queue), [8, 6, 4]);
  assert.deepEqual(ids(Q.parse(JSON.stringify(queue))), [8, 6, 4]);
});

test("the card shows the queue only when opened from it", () => {
  const queue = Q.create([11, 12], { id: "qid010" });
  assert.equal(Q.active("?queue=qid010", queue, 11), true);
  assert.equal(Q.active("?reminder=3&queue=qid010", queue, 12), true);
  assert.equal(Q.active("", queue, 11), false);  // opened directly
  assert.equal(Q.active("?queue=other1", queue, 11), false);  // an old link of another queue
  assert.equal(Q.active("?queue=qid010", queue, 99), false);  // a lead outside the queue
  assert.equal(Q.active("?queue=qid010", null, 11), false);
});

test("Alt+← / Alt+→ only, never in text fields or with other modifiers", () => {
  const key = (k, extra = {}) => ({ key: k, altKey: true, ctrlKey: false, metaKey: false, shiftKey: false, target: { tagName: "BODY" }, ...extra });
  assert.equal(Q.shortcut(key("ArrowRight")), "next");
  assert.equal(Q.shortcut(key("ArrowLeft")), "prev");
  assert.equal(Q.shortcut(key("ArrowRight", { altKey: false })), null);
  assert.equal(Q.shortcut(key("ArrowRight", { ctrlKey: true })), null);
  assert.equal(Q.shortcut(key("ArrowLeft", { shiftKey: true })), null);
  assert.equal(Q.shortcut(key("ArrowLeft", { metaKey: true })), null);
  assert.equal(Q.shortcut(key("ArrowUp")), null);
  for (const tagName of ["INPUT", "TEXTAREA", "SELECT", "input"]) {
    assert.equal(Q.shortcut(key("ArrowRight", { target: { tagName } })), null, tagName);
  }
  assert.equal(Q.shortcut(key("ArrowRight", { target: { tagName: "DIV", isContentEditable: true } })), null);
  assert.equal(Q.shortcut(null), null);
});
