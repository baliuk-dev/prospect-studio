/* Shared helpers of "Пропозиції" (stage 11.5): money in integer minor units (kopecks / cents),
   parsing of typed amounts without floats, the live totals (the same rules as
   app/services/sales/money.py — the server's numbers are the ones that are stored). */
(() => {
  "use strict";

  const PS = window.PS;
  const node = document.getElementById("sales-meta");
  let meta = {};
  try {
    meta = node ? JSON.parse(node.textContent) : {};
  } catch (_) {
    meta = {};
  }

  const NBSP = "\u00a0";
  const SUFFIX = { UAH: "грн", USD: "$", EUR: "€" };
  const STATUS = Object.fromEntries((meta.statuses || []).map((s) => [s.key, s.label]));
  const STAGE = Object.fromEntries((meta.stages || []).map((s) => [s.key, s]));
  const TONE = { DRAFT: "muted", SENT: "accent", ACCEPTED: "success", REJECTED: "danger", EXPIRED: "warning", CANCELLED: "muted",
    NEW: "muted", PROPOSAL: "accent", NEGOTIATION: "warning", WON: "success", LOST: "danger" };

  function groups(digits) {
    return digits.replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  }

  /* 845000 -> "8 450,00" */
  function amount(minor) {
    const value = BigInt(Math.trunc(Number(minor) || 0));
    const negative = value < 0n;
    const abs = negative ? -value : value;
    const whole = abs / 100n;
    const cents = abs % 100n;
    return `${negative ? "−" : ""}${groups(whole.toString())},${cents.toString().padStart(2, "0")}`;
  }

  const money = (minor, currency) => `${amount(minor)}${NBSP}${SUFFIX[currency] || currency || ""}`;

  /* "8 000,5" -> 800050; null for anything that is not a plain non-negative amount. */
  function parseDecimal(text, decimals) {
    const raw = String(text === undefined || text === null ? "" : text).replace(/[\s\u00a0\u202f']/g, "").replace(",", ".");
    if (!raw) return null;
    const match = /^(\d{1,15})(?:\.(\d*))?$/.exec(raw);
    if (!match) return null;
    const fraction = match[2] || "";
    if (fraction.length > decimals) return null;
    const scale = 10 ** decimals;
    const value = Number(match[1]) * scale + Number((fraction + "0".repeat(decimals)).slice(0, decimals) || 0);
    return Number.isSafeInteger(value) ? value : null;
  }

  const parseMoney = (text) => parseDecimal(text, 2);
  const parseQuantity = (text) => parseDecimal(text, 3);
  const parsePercent = (text) => parseDecimal(text, 2);

  const moneyInput = (minor) => amount(minor).replace(/\u00a0/g, " ");
  function quantityInput(milli) {
    const whole = Math.floor(milli / 1000);
    const rest = milli % 1000;
    return rest ? `${whole},${String(rest).padStart(3, "0").replace(/0+$/, "")}` : String(whole);
  }
  function percentInput(bp) {
    const whole = Math.floor(bp / 100);
    const rest = bp % 100;
    return rest ? `${whole},${String(rest).padStart(2, "0").replace(/0+$/, "")}` : String(whole);
  }
  const percent = (bp) => `${percentInput(bp)}${NBSP}%`;

  /* ---------- totals (BigInt: exact for any quantity × price) ---------- */

  const half = (numerator, denominator) => (numerator * 2n + denominator) / (denominator * 2n); /* non-negative, half up */

  function lineTotal(quantityMilli, priceMinor, discountBp) {
    const gross = half(BigInt(quantityMilli) * BigInt(priceMinor), 1000n);
    return gross - half(gross * BigInt(discountBp || 0), 10000n);
  }

  function tax(base, mode, rateBp) {
    const rate = BigInt(rateBp || 0);
    if (mode === "ADDED") return half(base * rate, 10000n);
    if (mode === "INCLUDED") return half(base * rate, 10000n + rate);
    return 0n;
  }

  function totals(items, options) {
    let subtotal = 0n, extras = 0n, monthly = 0n;
    for (const item of items) {
      const line = lineTotal(item.quantity_milli, item.unit_price_minor, item.discount_bp);
      if (item.billing === "MONTHLY") monthly += line;
      else if (item.kind === "EXTRA") extras += line;
      else subtotal += line;
    }
    let discount = 0n;
    if (options.discount_kind === "PERCENT") discount = half(subtotal * BigInt(options.discount_value || 0), 10000n);
    else if (options.discount_kind === "AMOUNT") {
      discount = BigInt(Math.max(0, options.discount_value || 0));
      if (discount > subtotal) discount = subtotal;
    }
    const base = subtotal - discount + extras;
    const taxValue = tax(base, options.tax_mode, options.tax_rate_bp);
    const monthlyTax = tax(monthly, options.tax_mode, options.tax_rate_bp);
    const added = options.tax_mode === "ADDED";
    const out = { subtotal, discount, extras, base, tax: taxValue, total: added ? base + taxValue : base,
      monthly, monthly_tax: monthlyTax, monthly_total: added ? monthly + monthlyTax : monthly };
    return Object.fromEntries(Object.entries(out).map(([key, value]) => [key, Number(value)]));
  }

  /* ---------- small UI pieces ---------- */

  const statusBadge = (status, label) => PS.h("span", { class: `badge badge--${TONE[status] || "muted"} sl-status` }, label || STATUS[status] || status);
  const stageBadge = (stage, label) => PS.h("span", { class: `badge badge--${TONE[stage] || "muted"} sl-status` }, label || (STAGE[stage] && STAGE[stage].label) || stage);

  function dateLabel(iso) {
    if (!iso) return "—";
    const [y, m, d] = String(iso).slice(0, 10).split("-");
    return `${d}.${m}.${y}`;
  }

  const api = (path, method, body) => PS.api(path, body === undefined ? { method } : { method, body: JSON.stringify(body) });

  PS.sales = { meta, NBSP, SUFFIX, STATUS, STAGE, TONE, amount, money, parseMoney, parseQuantity, parsePercent, moneyInput,
    quantityInput, percentInput, percent, lineTotal, totals, statusBadge, stageBadge, dateLabel, api };
})();
