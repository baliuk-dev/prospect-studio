"""Stage 11.5: money in integer minor units — rounding, discounts, taxes, words."""
from decimal import Decimal

import pytest

from app.core.errors import ValidationAppError
from app.services.sales import money
from app.services.sales.money import Line


def lines(*items):
    return [Line(kind=k, billing=b, quantity_milli=q, unit_price_minor=p, discount_bp=d)
            for k, b, q, p, d in items]


def test_round_half_up_and_line_totals():
    assert money.round_half_up(Decimal("0.5")) == 1
    assert money.round_half_up(Decimal("1.49")) == 1
    assert money.round_half_up(Decimal("2.5")) == 3  # not banker's rounding
    # 1.5 × 333.33 = 499.995 -> 500.00 (half up, once)
    assert money.line_total(1500, 33333) == 50000
    # 3 × 100.00 with 12.5 % off = 262.50
    assert money.line_total(3000, 10000, 1250) == 26250
    # 0.333 × 0.01 = 0.00333 kopecks -> 0
    assert money.line_total(333, 1) == 0


def test_percent_discount_only_on_services_and_extras_are_not_discounted():
    result = money.totals(lines(("SERVICE", "ONE_TIME", 1000, 800000, 0),
                                ("EXTRA", "ONE_TIME", 1000, 45000, 0),
                                ("SERVICE", "MONTHLY", 1000, 80000, 0)),
                          discount_kind="PERCENT", discount_value=1000)
    assert (result.subtotal, result.discount, result.extras) == (800000, 80000, 45000)
    assert result.total == 800000 - 80000 + 45000
    assert result.monthly == 80000 and result.monthly_total == 80000


def test_fixed_discount_is_capped_by_the_services():
    result = money.totals(lines(("SERVICE", "ONE_TIME", 1000, 10000, 0),
                                ("EXTRA", "ONE_TIME", 1000, 5000, 0)),
                          discount_kind="AMOUNT", discount_value=99999)
    assert result.discount == 10000
    assert result.total == 5000


def test_tax_added_and_included():
    added = money.totals(lines(("SERVICE", "ONE_TIME", 1000, 100000, 0),
                               ("SERVICE", "MONTHLY", 1000, 10000, 0)),
                         tax_mode="ADDED", tax_rate_bp=2000)
    assert (added.tax, added.total) == (20000, 120000)
    assert (added.monthly_tax, added.monthly_total) == (2000, 12000)
    included = money.totals(lines(("SERVICE", "ONE_TIME", 1000, 120000, 0)),
                            tax_mode="INCLUDED", tax_rate_bp=2000)
    assert (included.tax, included.total) == (20000, 120000)
    # 100.01 incl. 20 %: 16.668.. -> 16.67
    odd = money.totals(lines(("SERVICE", "ONE_TIME", 1000, 10001, 0)),
                       tax_mode="INCLUDED", tax_rate_bp=2000)
    assert odd.tax == 1667 and odd.total == 10001


def test_too_big_total_is_rejected():
    with pytest.raises(ValidationAppError):
        money.totals(lines(("SERVICE", "ONE_TIME", 10 ** 9, 10 ** 12, 0)))


def test_formatting():
    nbsp = "\u00a0"
    assert money.format_money(845000, "UAH") == f"8{nbsp}450,00{nbsp}грн"
    assert money.format_money(123456789, "USD") == f"1{nbsp}234{nbsp}567,89{nbsp}$"
    assert money.format_money(5, "EUR") == f"0,05{nbsp}€"
    assert money.format_quantity(1500) == "1,5" and money.format_quantity(2000) == "2"
    assert money.format_percent(1250) == f"12,5{nbsp}%"
    assert money.format_percent(2000) == f"20{nbsp}%"


def test_convert_with_rates():
    rates = {"USD": "40", "EUR": "44.5"}
    assert money.convert(800000, "UAH", "USD", rates) == 20000
    assert money.convert(10000, "USD", "UAH", rates) == 400000
    assert money.convert(10000, "USD", "EUR", rates) == 8989  # 100 $ = 89.89 €
    with pytest.raises(ValidationAppError):
        money.convert(100, "UAH", "EUR", {"EUR": ""})


@pytest.mark.parametrize("minor,currency,expected", [
    (800000, "UAH", "Вісім тисяч гривень 00 копійок"),
    (100, "UAH", "Одна гривня 00 копійок"),
    (2201, "UAH", "Двадцять дві гривні 01 копійка"),
    (1112, "UAH", "Одинадцять гривень 12 копійок"),
    (2_145_000_050, "UAH",
     "Двадцять один мільйон чотириста п'ятдесят тисяч гривень 50 копійок"),
    (12_345, "USD", "Сто двадцять три долари 45 центів"),
    (100, "EUR", "Один євро 00 центів"),
    (0, "UAH", "Нуль гривень 00 копійок"),
])
def test_amount_in_words(minor, currency, expected):
    assert money.amount_in_words(minor, currency) == expected


def test_browser_totals_give_the_same_kopecks(tmp_path):
    """sales-common.js (live preview) against money.totals (stored numbers) on random
    and edge cases; skipped without Node.js."""
    import json
    import random

    from tests.test_demo_frontend_js import JS_DIR, NODE, node_test

    if NODE is None:
        pytest.skip("Node.js не встановлено")
    rng = random.Random(115)
    cases, lines = [], []
    for index in range(300):
        items = []
        for _ in range(rng.randint(0, 6)):
            items.append({
                "kind": rng.choice(["SERVICE", "SERVICE", "EXTRA"]),
                "billing": rng.choice(["ONE_TIME", "ONE_TIME", "MONTHLY"]),
                "quantity_milli": rng.choice([1000, 500, 1, 2500, 333, rng.randint(1, 10 ** 6)]),
                "unit_price_minor": rng.choice([5, 99, 150050, rng.randint(0, 10 ** 7)]),
                "discount_bp": rng.choice([0, 0, 1, 50, 1250, 3333, 10000]),
            })
        kind = rng.choice(["NONE", "PERCENT", "AMOUNT"])
        options = {"discount_kind": kind,
                   "discount_value": rng.choice([0, 1, 5, 1000, 1250, 3333, 9999]) if kind ==
                   "PERCENT" else rng.randint(0, 10 ** 6),
                   "tax_mode": rng.choice(["NONE", "ADDED", "INCLUDED"]),
                   "tax_rate_bp": rng.choice([0, 700, 2000, 2050])}
        result = money.totals([money.Line(**item) for item in items], **options)
        cases.append({"lines": items, "options": options, "expected": {
            "subtotal": result.subtotal, "discount": result.discount, "extras": result.extras,
            "tax": result.tax, "total": result.total, "monthly": result.monthly,
            "monthly_tax": result.monthly_tax, "monthly_total": result.monthly_total}})
    for qty, price, disc in [(1, 5, 0), (500, 1, 0), (1500, 3, 0), (333, 1001, 5000),
                             (1000, 15, 3333), (2500, 150050, 1250), (10 ** 6, 10 ** 7, 1)]:
        lines.append([qty, price, disc, money.line_total(qty, price, disc)])
    fixture = tmp_path / "sales-money.json"
    fixture.write_text(json.dumps({"cases": cases, "lines": lines}), encoding="utf-8")
    node_test(JS_DIR / "sales-money.test.js", {"PS_FIXTURE": str(fixture)})
