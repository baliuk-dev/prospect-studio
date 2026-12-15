"""Pairwise duplicate scoring. Pure functions, no database access."""
import math
from dataclasses import dataclass, field
from typing import Optional

from rapidfuzz import fuzz

from app.services.deduplication.normalize import name_key, normalize_name

AUTO_MERGE_NAME_SIMILARITY = 85.0
CANDIDATE_NAME_SIMILARITY = 80.0
CANDIDATE_MIN_SCORE = 0.45
FAR_AWAY_M = 1000.0


@dataclass
class Snapshot:
    id: int
    name: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    address: Optional[str] = None
    phones: frozenset = field(default_factory=frozenset)


@dataclass
class MatchResult:
    score: float
    reasons: list[dict]
    auto_merge: bool
    is_candidate: bool


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in metres."""
    radius = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def name_similarity(a: str, b: str) -> float:
    key_a, key_b = name_key(a), name_key(b)
    if not key_a or not key_b:
        return 0.0
    return float(fuzz.token_sort_ratio(key_a, key_b))


def compare(a: Snapshot, b: Snapshot, *, max_distance_m: float) -> MatchResult:
    """Score how likely two businesses are the same.

    A matching name alone is never enough: it needs a shared phone or close coordinates.
    Automatic merge requires a shared phone AND a similar name.
    """
    reasons: list[dict] = []
    score = 0.0

    shared = sorted(a.phones & b.phones)
    if shared:
        score += 0.5
        reasons.append({"code": "phone", "text": f"Спільний телефон {shared[0]}"})

    similarity = name_similarity(a.name, b.name)
    score += 0.3 * similarity / 100
    if similarity >= CANDIDATE_NAME_SIMILARITY:
        reasons.append({"code": "name", "text": f"Схожа назва ({similarity:.0f}%)"})

    distance: Optional[float] = None
    if None not in (a.lat, a.lon, b.lat, b.lon):
        distance = distance_m(a.lat, a.lon, b.lat, b.lon)
        if distance <= 30:
            score += 0.2
        elif distance <= 100:
            score += 0.1
        elif distance > FAR_AWAY_M:
            score -= 0.3
        if distance <= max_distance_m:
            reasons.append({"code": "distance", "text": f"Відстань {distance:.0f} м"})

    if a.address and b.address:
        address_similarity = fuzz.token_sort_ratio(normalize_name(a.address), normalize_name(b.address))
        if address_similarity >= 90:
            score += 0.1
            reasons.append({"code": "address", "text": "Збігається адреса"})

    score = max(0.0, min(1.0, score))
    near = distance is not None and distance <= max_distance_m
    not_far = distance is None or distance <= FAR_AWAY_M

    auto_merge = bool(shared) and similarity >= AUTO_MERGE_NAME_SIMILARITY and not_far
    is_candidate = score >= CANDIDATE_MIN_SCORE and (
        bool(shared) or (near and similarity >= CANDIDATE_NAME_SIMILARITY)
    )
    return MatchResult(
        score=round(score, 3), reasons=reasons, auto_merge=auto_merge,
        is_candidate=is_candidate or auto_merge,
    )

