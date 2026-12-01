"""Deterministic ordering of the renewals worklist (pure functions, no clock, no I/O).

Default sort ("expiry"): expiry bucket ascending, then current ARR descending, then opportunity id ascending.
Optional sort ("priority"): weighted urgency + value score, highest first (ties: ARR desc, opp id asc).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Protocol, TypeVar

BUCKETS = ("Overdue", "0-30", "31-60", "61-90", "91-180", ">180")
UNKNOWN_BUCKET = "No expiry"
_BUCKET_RANK = {b: i for i, b in enumerate((*BUCKETS, UNKNOWN_BUCKET))}


class Rankable(Protocol):
    opp_id: str
    days_to_expiry: int | None
    current_arr: float | None


T = TypeVar("T", bound=Rankable)


def expiry_bucket(days: int | None) -> str:
    if days is None:
        return UNKNOWN_BUCKET
    if days < 0:
        return "Overdue"
    if days <= 30:
        return "0-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    if days <= 180:
        return "91-180"
    return ">180"


def _arr(x: Rankable) -> float:
    return float(x.current_arr or 0.0)


def sort_by_expiry(items: Iterable[T]) -> list[T]:
    """1) bucket ascending  2) current ARR descending  3) opportunity id ascending."""
    return sorted(items, key=lambda x: (_BUCKET_RANK[expiry_bucket(x.days_to_expiry)], -_arr(x), x.opp_id))


@dataclass(frozen=True)
class PriorityWeights:
    expiry: float
    value: float
    horizon_days: int


def urgency(days: int | None, horizon_days: int) -> float:
    """1 for overdue, falling linearly to 0 at the horizon (and beyond). Unknown expiry -> 0."""
    if days is None:
        return 0.0
    if days < 0:
        return 1.0
    return 1.0 - min(days, horizon_days) / horizon_days


def priority_scores(items: list[T], w: PriorityWeights) -> dict[str, float]:
    """score = w.expiry * urgency + w.value * (ARR / max ARR in the list)."""
    max_arr = max((_arr(x) for x in items), default=0.0)
    out: dict[str, float] = {}
    for x in items:
        value = _arr(x) / max_arr if max_arr > 0 else 0.0
        out[x.opp_id] = round(w.expiry * urgency(x.days_to_expiry, w.horizon_days) + w.value * value, 6)
    return out


def sort_by_priority(items: list[T], w: PriorityWeights) -> list[T]:
    scores = priority_scores(items, w)
    return sorted(items, key=lambda x: (-scores[x.opp_id], -_arr(x), x.opp_id))


def caption(shown: int, total: int, sort: str) -> str:
    how = "expiry, then ARR" if sort == "expiry" else "priority score (expiry urgency + value)"
    return f"{shown} of {total} - sorted by {how}"
