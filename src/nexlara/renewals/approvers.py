"""Approver master data and active-approver resolution (primary, or secondary when the primary is OOO).

``config/approvers.csv`` is seeded from ``quote_header.first_approver_id``. Names and secondary approvers are
ASSUMED placeholders until the business confirms them (``assumed`` column).
OOO comes from the CSV dates, overridden by the latest manual entry in the ``approver_ooo`` table.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from pydantic import BaseModel


class Approver(BaseModel):
    approver_id: str
    name: str
    role: str
    tier: str
    secondary_approver_id: str | None = None
    ooo_from: date | None = None
    ooo_to: date | None = None
    assumed: bool = True


@dataclass(frozen=True)
class OooWindow:
    active: bool
    ooo_from: date | None
    ooo_to: date | None

    def covers(self, on: date) -> bool:
        return self.active and (self.ooo_from is None or self.ooo_from <= on) and (self.ooo_to is None or on <= self.ooo_to)


@dataclass(frozen=True)
class ActiveApprover:
    approver_id: str | None
    name: str | None
    primary_id: str | None
    switched: bool              # True when routed to the secondary
    reason: str | None          # e.g. "primary OOO 2025-05-01 to 2025-05-10"
    blocker: str | None         # "No approver available" when nobody can approve


def load_approvers(path: Path) -> dict[str, Approver]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as f:
        out = {}
        for r in csv.DictReader(f):
            out[r["approver_id"]] = Approver(
                approver_id=r["approver_id"], name=r["name"], role=r["role"], tier=r["tier"],
                secondary_approver_id=r.get("secondary_approver_id") or None,
                ooo_from=date.fromisoformat(r["ooo_from"]) if r.get("ooo_from") else None,
                ooo_to=date.fromisoformat(r["ooo_to"]) if r.get("ooo_to") else None,
                assumed=(r.get("assumed", "true").strip().lower() == "true"))
        return out


def latest_ooo(rows: list[dict]) -> dict[str, OooWindow]:
    """Latest ``approver_ooo`` row per approver (rows are append-only; the newest wins)."""
    out: dict[str, OooWindow] = {}
    for r in sorted(rows, key=lambda r: r["seq"]):
        out[r["approver_id"]] = OooWindow(bool(r["active"]),
                                          date.fromisoformat(r["ooo_from"]) if r["ooo_from"] else None,
                                          date.fromisoformat(r["ooo_to"]) if r["ooo_to"] else None)
    return out


def ooo_window(a: Approver, overrides: dict[str, OooWindow]) -> OooWindow:
    if a.approver_id in overrides:
        return overrides[a.approver_id]
    return OooWindow(bool(a.ooo_from or a.ooo_to), a.ooo_from, a.ooo_to)


def _span(w: OooWindow) -> str:
    return f"{w.ooo_from.isoformat() if w.ooo_from else '...'} to {w.ooo_to.isoformat() if w.ooo_to else '...'}"


def resolve_active(primary_id: str | None, approvers: dict[str, Approver], on: date,
                   overrides: dict[str, OooWindow] | None = None) -> ActiveApprover:
    """Primary unless OOO on ``on``; then the secondary; if both are OOO, a blocker."""
    overrides = overrides or {}
    if not primary_id:
        return ActiveApprover(None, None, None, False, None, None)
    primary = approvers.get(primary_id)
    if primary is None:  # not in the master data: use the id as-is
        return ActiveApprover(primary_id, primary_id, primary_id, False, None, None)
    pw = ooo_window(primary, overrides)
    if not pw.covers(on):
        return ActiveApprover(primary.approver_id, primary.name, primary_id, False, None, None)
    reason = f"primary OOO {_span(pw)}"
    secondary = approvers.get(primary.secondary_approver_id or "")
    if secondary is None or ooo_window(secondary, overrides).covers(on):
        return ActiveApprover(None, None, primary_id, False, reason, "No approver available")
    return ActiveApprover(secondary.approver_id, secondary.name, primary_id, True, reason, None)


def available_approvers(approvers: dict[str, Approver], on: date,
                        overrides: dict[str, OooWindow] | None = None, tier: str = "First Approver") -> list[Approver]:
    """Approvers of ``tier`` who are not OOO on ``on``: the AE's choice when routing finds nobody."""
    overrides = overrides or {}
    return [a for a in approvers.values() if a.tier == tier and not ooo_window(a, overrides).covers(on)]


def chosen_by_ae(approver: Approver, routed: ActiveApprover) -> ActiveApprover:
    """The AE picked ``approver`` because routing found nobody; the reason says why, for the audit trail."""
    why = routed.reason or "no primary approver in the data (no prior quote on the opportunity)"
    return ActiveApprover(approver.approver_id, approver.name, routed.primary_id, False, f"chosen by AE: {why}", None)
