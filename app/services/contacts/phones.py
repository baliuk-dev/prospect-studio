"""Phone number normalisation to E.164 with Ukrainian defaults."""
import re
from typing import Optional

_SPLIT = re.compile(r"\s*[;,]\s*|\s+/\s+|\s+або\s+", re.IGNORECASE)
_EXTENSION = re.compile(r"(?:доб\.?|ext\.?|вн\.?|#)\s*\d+\s*$", re.IGNORECASE)


def split_phones(value: Optional[str]) -> list[str]:
    """One OSM phone value can hold several numbers: "a; b", "a, b", "a / b"."""
    if not value:
        return []
    return [part.strip() for part in _SPLIT.split(str(value)) if part and part.strip()]


def normalize_phone(value: Optional[str]) -> Optional[str]:
    """Return +380XXXXXXXXX (or another valid E.164 number) or None.

    Numbers without a country code are treated as Ukrainian. Anything that
    cannot be read with confidence returns None: nothing is guessed.
    """
    if not value:
        return None
    text = _EXTENSION.sub("", str(value)).strip()
    has_plus = text.startswith("+") or text.startswith("00")
    digits = re.sub(r"\D", "", text)
    if text.startswith("00"):
        digits = digits[2:]

    if not digits:
        return None
    if digits.startswith("380") and len(digits) == 12:
        return "+" + digits
    if not has_plus:
        if digits.startswith("80") and len(digits) == 11:
            return "+3" + digits
        if digits.startswith("0") and len(digits) == 10:
            return "+38" + digits
        if len(digits) == 9 and not digits.startswith("0"):
            return "+380" + digits
        return None
    if digits.startswith("380"):
        return None  # Ukrainian prefix with a wrong length
    if 8 <= len(digits) <= 15 and not digits.startswith("0"):
        return "+" + digits
    return None



# ---------- stricter rules for phones found on web pages (stage 6, part 3) ----------
# Verification only compares page numbers with a known phone, so a loose reader is
# fine there. A collected phone becomes a contact, so page text needs stricter rules.

_RUN = re.compile(r"(?<![\w+])\+?\(?\d[\d \u00a0()\-.]*\d")
_TOKEN = re.compile(r"\+?\d+")


def is_plausible_phone(e164: Optional[str]) -> bool:
    """Reject numbers that cannot be a real Ukrainian / international business phone.

    +380: 9 national digits, the operator / area code starts with 3-9, and the
    subscriber part is not one repeated digit (placeholders like 099 999-99-99).
    """
    if not e164 or not e164.startswith("+") or not e164[1:].isdigit():
        return False
    digits = e164[1:]
    if digits.startswith("380"):
        if len(digits) != 12 or digits[3] not in "3456789":
            return False
        return len(set(digits[5:])) > 1
    return 8 <= len(digits) <= 15 and not digits.startswith("0") and len(set(digits)) > 2


def _national(tokens: list[str], whole_run: bool) -> Optional[str]:
    digits = "".join(token.lstrip("+") for token in tokens)
    has_plus = tokens[0].startswith("+")
    if digits.startswith("380") and len(digits) == 12:
        return "+" + digits
    if not has_plus:
        if digits.startswith("0") and len(digits) == 10:
            return "+38" + digits
        if digits.startswith("80") and len(digits) == 11:
            return "+3" + digits
        return None
    if whole_run and not digits.startswith("38"):
        return normalize_phone("+" + digits)  # explicit international number
    return None


def _spaced(chunk: str, tokens: list, left: int) -> bool:
    """Tokens left and left+1 are separated by whitespace (a number boundary)."""
    if left < 0 or left + 1 >= len(tokens):
        return True
    return any(ch.isspace() for ch in chunk[tokens[left].end():tokens[left + 1].start()])


def find_phones_in_text(text: Optional[str], limit: int = 20) -> list[tuple[str, str]]:
    """(raw, E.164) phones written in page text, in order of appearance.

    Accepted: +380 / 380 / 0XX national numbers (any common grouping) and explicit
    "+<country>" numbers that stand alone. Several numbers in one run of digits
    ("067 123 45 67 050 111 22 33") are split at token boundaries. Numbers without
    a leading 0 or +38 (order numbers, codes, prices) are not phones here.
    """
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for run in _RUN.finditer(text or ""):
        chunk = run.group(0)
        tokens = list(_TOKEN.finditer(chunk))
        i = 0
        while i < len(tokens):
            if not _spaced(chunk, tokens, i - 1):
                i += 1  # "2024-0671234567": a phone cannot start inside a glued code
                continue
            match = None
            digits = 0
            for j in range(i, len(tokens)):
                digits += len(tokens[j].group(0).lstrip("+"))
                if digits > 15:
                    break
                whole = i == 0 and j == len(tokens) - 1
                e164 = _national([t.group(0) for t in tokens[i:j + 1]], whole)
                if e164:
                    match = (j, e164) if _spaced(chunk, tokens, j) else None
                    break
            if match and is_plausible_phone(match[1]):
                j, e164 = match
                start = tokens[i].start()
                if start and chunk[start - 1] == "(":
                    start -= 1
                raw = chunk[start:tokens[j].end()]
                if e164 not in seen:
                    seen.add(e164)
                    found.append((raw.strip(), e164))
                    if len(found) >= limit:
                        return found
                i = j + 1
            else:
                i += 1
    return found
