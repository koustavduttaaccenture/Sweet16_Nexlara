"""Readiness check for the renewal quote draft (deterministic; the Rules Service decides, this only groups).

Groups, as in the prototype's assistant panel:
    Required             open Blocker failures (must be fixed or waived before submission)
    Approver will check  Warning failures (ASC 606 ones are tagged "ASC 606")
    Suggestions          Info failures + renewal hints computed from the draft and the risk signals
Score (prototype formula): 100 - 30 per required - 10 per open review item - 5 per open suggestion, floor 0.
"""
from __future__ import annotations

from typing import Mapping

from pydantic import BaseModel

from nexlara.data.renewals import RenewalOpp
from nexlara.models import Fix, QuoteDraft, RuleReport

REQUIRED, REVIEW, REVENUE, SUGGEST = "required", "review", "revenue", "suggest"
TAGS = {REQUIRED: "Required", REVIEW: "Approver will check", REVENUE: "ASC 606", SUGGEST: "Suggestion"}


class ReadinessItem(BaseModel):
    item_id: str
    cat: str                      # required | review | revenue | suggest
    title: str
    detail: str
    rule_id: str | None = None
    severity: str | None = None
    assumption: bool = False      # rule threshold not yet confirmed by the business
    fix: Fix | None = None        # deterministic fix the AE can accept (agent never applies it alone)

    @property
    def block(self) -> bool:
        return self.cat == REQUIRED

    @property
    def tag(self) -> str:
        return TAGS[self.cat]


class Readiness(BaseModel):
    items: list[ReadinessItem]
    score: int
    label: str                    # Not ready | Nearly ready | Ready
    color: str                    # bad | warn | good


def _renewal_hints(draft: QuoteDraft, opp: RenewalOpp | None, cat: Mapping[str, dict]) -> list[ReadinessItem]:
    out: list[ReadinessItem] = []
    perpetual = [l for l in draft.lines if l.license_model == "Perpetual"]
    for l in perpetual:  # non-negotiable: renewals of perpetual lines must show the subscription option
        succ = l.successor_sku_id and cat.get(l.successor_sku_id)
        if succ and succ.get("license_model") != "Perpetual":
            detail = (f"{l.product_name} ({l.sku_id}) is a perpetual licence. Subscription option: "
                      f"{succ['product_name']} ({succ['sku_id']}, {succ['license_model']}).")
        else:
            detail = (f"{l.product_name} ({l.sku_id}) is a perpetual licence. No subscription successor is "
                      "listed in the catalogue; ask Product for the recurring equivalent.")
        out.append(ReadinessItem(item_id=f"sub:{l.line_id}", cat=SUGGEST, title="Offer the subscription option",
                                 detail=detail, rule_id="REN-004", assumption=True))
    if opp and opp.adoption_level == "Low":
        out.append(ReadinessItem(item_id="adoption", cat=SUGGEST, title="Adoption is low",
                                 detail=f"Adoption score {opp.adoption_score:.2f} (bottom 20%). Review seat counts with "
                                        "the customer and agree a success plan before renewing at the same volume."))
    if opp and opp.risk_level == "High":
        out.append(ReadinessItem(item_id="retention", cat=SUGGEST, title="High churn risk: add a retention note",
                                 detail=f"Risk score {opp.risk_score:.2f}. Approvers will look for how the account "
                                        "is being retained (proposed rule REN-005, threshold not yet confirmed).",
                                 rule_id="REN-005", assumption=True))
    if not draft.lines:
        out.append(ReadinessItem(item_id="empty", cat=REQUIRED, title="No products",
                                 detail="There is no prior BOM in the data for this renewal. Add at least one product."))
    return out


def readiness(draft: QuoteDraft, report: RuleReport, fixes: list[Fix], opp: RenewalOpp | None,
              cat: Mapping[str, dict], kept: set[str] | frozenset[str] = frozenset()) -> Readiness:
    by_rule: dict[str, list[Fix]] = {}
    for f in fixes:
        by_rule.setdefault(f.rule_id, []).append(f)
    items: list[ReadinessItem] = []
    for r in report.results:
        if r.passed or r.waiver:
            continue
        if r.severity == "Blocker":
            c = REQUIRED
        elif r.severity == "Warning":
            c = REVENUE if r.category == "ASC 606" else REVIEW
        else:
            c = SUGGEST
        fx = by_rule.get(r.rule_id, [])
        auto = next((f for f in fx if f.kind == "auto"), fx[0] if fx else None)
        items.append(ReadinessItem(item_id=r.rule_id, cat=c, title=r.name, detail=r.message, rule_id=r.rule_id,
                                   severity=r.severity, assumption=bool(getattr(r, "assumption", False)), fix=auto))
    items += _renewal_hints(draft, opp, cat)

    score = 100
    for i in items:
        if i.block:
            score -= 30
        elif i.item_id not in kept:
            score -= 5 if i.cat == SUGGEST else 10
    score = max(0, score)
    blocked = any(i.block for i in items)
    label, color = ("Not ready", "bad") if blocked else (("Ready", "good") if score >= 90 else ("Nearly ready", "warn"))
    return Readiness(items=items, score=score, label=label, color=color)
