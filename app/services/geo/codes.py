"""KATOTTG code structure: UA | OO | RR | GGG | PPP | MM | UUUUU (UA + 17 digits).

The hierarchy is derived from the code itself: the level is the last non-zero
segment among the first five, and the parent is the same key with that segment
zeroed. The key is the first 12 digits (the trailing 5 are a unique suffix).
"""
import re
from dataclasses import dataclass
from typing import Optional

from app.core.text import clean_text

SEGMENT_SIZES = (2, 2, 3, 3, 2)
CODE_RE = re.compile(r"^UA\d{17}$")


@dataclass(frozen=True)
class ParsedCode:
    code: str
    level: int
    key: str


def split_key(key: str) -> list[str]:
    parts: list[str] = []
    position = 0
    for size in SEGMENT_SIZES:
        parts.append(key[position:position + size])
        position += size
    return parts


def _is_set(segment: str) -> bool:
    return bool(segment.strip("0"))


def parse_code(raw) -> Optional[ParsedCode]:
    code = clean_text(raw).upper()
    if not CODE_RE.match(code):
        return None
    key = code[2:14]
    segments = split_key(key)
    used = [index for index, segment in enumerate(segments) if _is_set(segment)]
    if not used:
        return None
    return ParsedCode(code=code, level=used[-1] + 1, key=key)


def ancestor_keys(key: str) -> list[str]:
    """Candidate keys of the ancestors, nearest first."""
    segments = split_key(key)
    used = [index for index, segment in enumerate(segments) if _is_set(segment)]
    if not used:
        return []
    result: list[str] = []
    for index in range(used[-1] - 1, -1, -1):
        if not _is_set(segments[index]):
            continue
        parts = segments[: index + 1] + ["0" * size for size in SEGMENT_SIZES[index + 1:]]
        result.append("".join(parts))
    return result


def region_key(key: str) -> str:
    return key[:2] + "0" * 10

