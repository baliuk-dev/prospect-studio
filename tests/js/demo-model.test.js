// Stage 10: paths of the visual editing layer (frontend/static/js/demo-model.js).
// PS_FIXTURE (written by tests/test_demo_frontend_js.py) holds the real catalog, specs
// with all 14 section types and every path the renderer put into the editable previews.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const M = require(path.join(__dirname, "..", "..", "frontend", "static", "js", "demo-model.js"));

const fixture = process.env.PS_FIXTURE ? JSON.parse(fs.readFileSync(process.env.PS_FIXTURE, "utf8")) : null;
const clone = (value) => JSON.parse(JSON.stringify(value));

test("every path of the rendered previews resolves to the right kind", { skip: !fixture }, () => {
  const types = fixture.types;
  let checked = 0;
  for (const item of fixture.designs) {
    const spec = clone(item.spec);
    for (const p of item.paths.edit) {
      const target = M.resolve(spec, types, p);
      assert.ok(target, `edit ${p}`);
      assert.ok(["text", "textarea", "label"].includes(target.kind), p);
      assert.equal(M.setText(spec, types, p, "Новий текст"), M.getText(clone(item.spec), types, p) !== "Новий текст", p);
      assert.equal(M.getText(spec, types, p), "Новий текст".slice(0, target.max));
      checked += 1;
    }
    for (const p of item.paths.img) {
      assert.equal(M.resolve(spec, types, p).kind, "image", p);
      assert.notEqual(M.getImage(spec, types, p), undefined, p);
      checked += 1;
    }
    for (const p of item.paths.list) { assert.equal(M.resolve(spec, types, p).kind, "list", p); checked += 1; }
    for (const p of item.paths.action) { assert.equal(M.resolve(spec, types, p).kind, "action", p); checked += 1; }
    for (const p of item.paths.path) { assert.ok(M.resolve(spec, types, p), p); checked += 1; }
  }
  assert.ok(checked > 100, `only ${checked} paths`);
});

test("text values are plain, single-line where needed and cut to max length", { skip: !fixture }, () => {
  const types = fixture.types;
  const spec = clone(fixture.designs[0].spec);
  assert.ok(M.setText(spec, types, "hero:title", "  Рядок\nдругий  "));
  assert.equal(M.getText(spec, types, "hero:title"), "Рядок другий");
  const max = M.resolve(spec, types, "hero:title").max;
  M.setText(spec, types, "hero:title", "я".repeat(max + 50));
  assert.equal(M.getText(spec, types, "hero:title").length, max);
  const multi = fixture.designs[0].paths.edit.find((p) => M.resolve(spec, types, p).kind === "textarea");
  M.setText(spec, types, multi, "Перший\nДругий");
  assert.equal(M.getText(spec, types, multi), "Перший\nДругий");
  assert.equal(M.setText(spec, types, multi, "Перший\nДругий"), false);   // unchanged
  M.setText(spec, types, "hero:primary.label", "<b>Тиць</b>" + "x".repeat(60));
  assert.equal(M.getText(spec, types, "hero:primary.label").length, 40);
  assert.ok(M.getText(spec, types, "hero:primary.label").startsWith("<b>"));   // text, never HTML
});

test("anything that is not an editable field is refused", { skip: !fixture }, () => {
  const types = fixture.types;
  const spec = clone(fixture.designs[0].spec);
  const before = JSON.stringify(spec);
  for (const p of ["hero:__proto__", "hero:constructor", "hero:title.x", "nope:title", "hero:primary.target",
    "hero:primary.kind", "services:items.99.title", "services:items.-1.title", "../x", "hero:", ":title",
    "hero:title..", "HERO:title", "hero:variant", "hero:image.0", "gallery:images.0.caption.x", 42, null]) {
    assert.equal(M.resolve(spec, types, p), null, String(p));
    assert.equal(M.setText(spec, types, p, "x"), false, String(p));
    assert.equal(M.setImage(spec, types, p, 1), false, String(p));
  }
  assert.equal(M.setImage(spec, types, "hero:image", "1"), false);
  assert.equal(M.setImage(spec, types, "hero:image", -3), false);
  assert.equal(M.setImage(spec, types, "hero:image", 1.5), false);
  assert.equal(M.setText(spec, types, "hero:image", "x"), false);
  assert.equal(JSON.stringify(spec), before);
  assert.equal(Object.prototype.polluted, undefined);
});

test("images are set by id and photos are added to a gallery up to its limit", { skip: !fixture }, () => {
  const types = fixture.types;
  const spec = clone(fixture.designs[0].spec);
  assert.ok(M.setImage(spec, types, "hero:image", 7));
  assert.equal(M.getImage(spec, types, "hero:image"), 7);
  assert.ok(M.setImage(spec, types, "hero:image", null));
  const gallery = spec.sections.find((s) => s.type === "gallery");
  const listPath = `${gallery.id}:images`;
  assert.equal(M.listImageKey(spec, types, listPath), "image");
  gallery.content.images = [];
  const max = M.resolve(spec, types, listPath).desc.max_items;
  for (let i = 0; i < max; i += 1) assert.equal(M.addItem(spec, types, listPath, { image: i + 1, bogus: 1 }), i);
  assert.equal(M.addItem(spec, types, listPath, { image: 99 }), -1);
  assert.equal(gallery.content.images.length, max);
  assert.equal(gallery.content.images[0].image, 1);
  assert.equal("bogus" in gallery.content.images[0], false);
  assert.equal(M.addItem(spec, types, "hero:title", {}), -1);
});

test("parse accepts only section:path", () => {
  assert.deepEqual(M.parse("services:items.2.title"), { id: "services", parts: ["items", "2", "title"] });
  assert.equal(M.parse("services:items..title"), null);
  assert.equal(M.parse("a b:c"), null);
  assert.equal(M.parse(undefined), null);
});
