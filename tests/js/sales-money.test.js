// Stage 11.5: the live totals of the proposal editor (frontend/static/js/sales-common.js)
// must give exactly the server's kopecks (app/services/sales/money.py). The cases and the
// server's answers come from tests/test_stage11_5_money.py in PS_FIXTURE. No browser.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function loadSales() {
  const window = { PS: { h: () => null, api: async () => null } };
  const document = { getElementById: () => null };
  const source = fs.readFileSync(path.join(__dirname, "..", "..", "frontend", "static", "js", "sales-common.js"), "utf8");
  vm.runInNewContext(source, { window, document, BigInt, Number, Math, String, Object, JSON });
  return window.PS.sales;
}

const S = loadSales();
const fixture = JSON.parse(fs.readFileSync(process.env.PS_FIXTURE, "utf8"));

test("every case gives the server's totals", () => {
  assert.ok(fixture.cases.length >= 100);
  for (const item of fixture.cases) {
    const got = S.totals(item.lines, item.options);
    for (const key of Object.keys(item.expected)) {
      assert.equal(got[key], item.expected[key], `${key} in ${JSON.stringify(item)}`);
    }
  }
});

test("line totals match", () => {
  for (const [qty, price, disc, expected] of fixture.lines) {
    assert.equal(Number(S.lineTotal(qty, price, disc)), expected, `${qty} × ${price} − ${disc}`);
  }
});

test("typed amounts are parsed without floats", () => {
  assert.equal(S.parseMoney("1 500,50"), 150050);
  assert.equal(S.parseMoney("8\u00a0000"), 800000);
  assert.equal(S.parseMoney("0,1"), 10);
  assert.equal(S.parseMoney("1,005"), null);
  assert.equal(S.parseMoney("-5"), null);
  assert.equal(S.parseMoney("abc"), null);
  assert.equal(S.parseQuantity("2,5"), 2500);
  assert.equal(S.parsePercent("12,5"), 1250);
  assert.equal(S.moneyInput(150050), "1 500,50");
  assert.equal(S.money(845000, "UAH"), "8\u00a0450,00\u00a0грн");
});
