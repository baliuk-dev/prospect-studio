"""Money of stage 11.5: integer minor units only, Decimal for every division.

Rounding: half up (0.5 kopeck -> 1 kopeck), applied once per step, in this order:
  line      gross = qty × price (quantity in thousandths), line discount = gross × bp,
            line total = gross − line discount;
  one-time  subtotal S = Σ services, discount D = S × % (or a fixed amount ≤ S),
            extras E = Σ additional costs (never discounted), base B = S − D + E;
  tax       ADDED: T = B × rate, total = B + T; INCLUDED: T = B × rate / (1 + rate),
            total = B; NONE: T = 0;
  monthly   M = Σ monthly lines (no proposal discount), the same tax rule.
The browser repeats the same rules for the live preview; the server's numbers are stored.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, Optional

from app.core.errors import ValidationAppError
from app.models.sales import Billing, Currency, DiscountKind, ItemKind, TaxMode

MAX_TOTAL = 10 ** 15  # minor units: ten trillion hryvnias is far beyond any proposal
BP = Decimal(10000)
NBSP = "\u00a0"
SUFFIX = {Currency.UAH: "грн", Currency.USD: "$", Currency.EUR: "€"}


def round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def line_total(quantity_milli: int, unit_price_minor: int, discount_bp: int = 0) -> int:
    gross = round_half_up(Decimal(quantity_milli) * Decimal(unit_price_minor) / Decimal(1000))
    discount = round_half_up(Decimal(gross) * Decimal(discount_bp) / BP)
    return gross - discount


@dataclass
class Line:
    kind: str
    billing: str
    quantity_milli: int
    unit_price_minor: int
    discount_bp: int = 0

    @property
    def total(self) -> int:
        return line_total(self.quantity_milli, self.unit_price_minor, self.discount_bp)


@dataclass
class Totals:
    subtotal: int = 0
    discount: int = 0
    extras: int = 0
    tax: int = 0
    total: int = 0
    monthly: int = 0
    monthly_tax: int = 0
    tax_added: bool = False

    @property
    def monthly_total(self) -> int:
        return self.monthly + (self.monthly_tax if self.tax_added else 0)


def _tax(base: int, mode: str, rate_bp: int) -> int:
    if mode == TaxMode.ADDED:
        return round_half_up(Decimal(base) * Decimal(rate_bp) / BP)
    if mode == TaxMode.INCLUDED:
        return round_half_up(Decimal(base) * Decimal(rate_bp) / (BP + Decimal(rate_bp)))
    return 0


def totals(lines: Iterable[Line], *, discount_kind: str = DiscountKind.NONE,
           discount_value: int = 0, tax_mode: str = TaxMode.NONE,
           tax_rate_bp: int = 0) -> Totals:
    out = Totals(tax_added=tax_mode == TaxMode.ADDED)
    for line in lines:
        amount = line.total
        if line.billing == Billing.MONTHLY:
            out.monthly += amount
        elif line.kind == ItemKind.EXTRA:
            out.extras += amount
        else:
            out.subtotal += amount
    if discount_kind == DiscountKind.PERCENT:
        out.discount = round_half_up(Decimal(out.subtotal) * Decimal(discount_value) / BP)
    elif discount_kind == DiscountKind.AMOUNT:
        out.discount = min(max(discount_value, 0), out.subtotal)
    base = out.subtotal - out.discount + out.extras
    out.tax = _tax(base, tax_mode, tax_rate_bp)
    out.total = base + out.tax if tax_mode == TaxMode.ADDED else base
    out.monthly_tax = _tax(out.monthly, tax_mode, tax_rate_bp)
    if max(out.total, out.monthly_total, out.subtotal + out.extras) > MAX_TOTAL:
        raise ValidationAppError("Сума пропозиції завелика: перевір кількість і ціни")
    return out


# ---------- formatting ----------

def format_amount(minor: int) -> str:
    sign = "−" if minor < 0 else ""
    whole, cents = divmod(abs(int(minor)), 100)
    groups = f"{whole:,}".replace(",", NBSP)
    return f"{sign}{groups},{cents:02d}"


def format_money(minor: int, currency: str) -> str:
    return f"{format_amount(minor)}{NBSP}{SUFFIX.get(currency, currency)}"


def format_quantity(quantity_milli: int) -> str:
    whole, rest = divmod(int(quantity_milli), 1000)
    if not rest:
        return str(whole)
    return f"{whole},{rest:03d}".rstrip("0")


def format_percent(bp: int) -> str:
    whole, rest = divmod(int(bp), 100)
    if not rest:
        return f"{whole}{NBSP}%"
    return f"{whole},{rest:02d}".rstrip("0") + f"{NBSP}%"


# ---------- currency conversion ----------

def convert(minor: int, source: str, target: str, rates: dict) -> int:
    """rates: hryvnias for one unit of a currency ({"USD": "41.25"}); UAH is 1."""
    if source == target:
        return minor

    def rate(code: str) -> Decimal:
        if code == Currency.UAH:
            return Decimal(1)
        value = rates.get(code)
        try:
            number = Decimal(str(value))
        except Exception:  # noqa: BLE001 - any broken value means "no rate"
            number = Decimal(0)
        if not number.is_finite() or number <= 0:
            raise ValidationAppError(
                f"Вкажи курс {code} у «Продажі → Послуги й пакети → Налаштування»")
        return number

    return round_half_up(Decimal(minor) * rate(source) / rate(target))


# ---------- amount in words (Ukrainian) ----------

_ONES = ("", "один", "два", "три", "чотири", "п'ять", "шість", "сім", "вісім", "дев'ять")
_ONES_F = ("", "одна", "дві", "три", "чотири", "п'ять", "шість", "сім", "вісім", "дев'ять")
_TEENS = ("десять", "одинадцять", "дванадцять", "тринадцять", "чотирнадцять", "п'ятнадцять",
          "шістнадцять", "сімнадцять", "вісімнадцять", "дев'ятнадцять")
_TENS = ("", "", "двадцять", "тридцять", "сорок", "п'ятдесят", "шістдесят", "сімдесят",
         "вісімдесят", "дев'яносто")
_HUNDREDS = ("", "сто", "двісті", "триста", "чотириста", "п'ятсот", "шістсот", "сімсот",
             "вісімсот", "дев'ятсот")
# (forms one / few / many, feminine)
_SCALES = ((("тисяча", "тисячі", "тисяч"), True), (("мільйон", "мільйони", "мільйонів"), False),
           (("мільярд", "мільярди", "мільярдів"), False),
           (("трильйон", "трильйони", "трильйонів"), False))
_UNITS = {
    Currency.UAH: ((("гривня", "гривні", "гривень"), True), ("копійка", "копійки", "копійок")),
    Currency.USD: ((("долар", "долари", "доларів"), False), ("цент", "центи", "центів")),
    Currency.EUR: ((("євро", "євро", "євро"), False), ("цент", "центи", "центів")),
}


def plural(number: int, forms: tuple[str, str, str]) -> str:
    n = abs(number) % 100
    if 11 <= n <= 14:
        return forms[2]
    n %= 10
    if n == 1:
        return forms[0]
    if 2 <= n <= 4:
        return forms[1]
    return forms[2]


def _triad(number: int, feminine: bool) -> list[str]:
    words = [_HUNDREDS[number // 100]]
    rest = number % 100
    if 10 <= rest <= 19:
        words.append(_TEENS[rest - 10])
    else:
        words.append(_TENS[rest // 10])
        words.append((_ONES_F if feminine else _ONES)[rest % 10])
    return [w for w in words if w]


def number_in_words(number: int, feminine: bool = False) -> str:
    if number == 0:
        return "нуль"
    parts: list[str] = []
    triads = []
    while number:
        number, triad = divmod(number, 1000)
        triads.append(triad)
    for index in range(len(triads) - 1, -1, -1):
        triad = triads[index]
        if not triad:
            continue
        if index == 0:
            parts.extend(_triad(triad, feminine))
        else:
            forms, fem = _SCALES[min(index - 1, len(_SCALES) - 1)]
            parts.extend(_triad(triad, fem))
            parts.append(plural(triad, forms))
    return " ".join(parts)


def amount_in_words(minor: int, currency: str) -> Optional[str]:
    """«Вісім тисяч гривень 00 копійок» (None for an unknown currency)."""
    if currency not in _UNITS:
        return None
    (major_forms, feminine), minor_forms = _UNITS[currency]
    whole, cents = divmod(abs(int(minor)), 100)
    text = f"{number_in_words(whole, feminine)} {plural(whole, major_forms)} " \
           f"{cents:02d} {plural(cents, minor_forms)}"
    return text[:1].upper() + text[1:]
