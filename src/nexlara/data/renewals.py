"""Renewals view of the mock D365 source: only renewal opportunities are returned from here.

The filter lives in the data layer (not the UI). A renewal is an opportunity with ``deal_motion == "Renewal"``,
plus any opportunity whose account has an expiring contract row in ``renewal_risk_signals.csv``.
The risk file is joined by account NAME (no id exists), so every row carries a ``match_quality`` flag.
Days to expiry are always recomputed from ``as_of`` (the stored ``days_to_expiry`` column is a stale snapshot).
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from nexlara.data.repo import D365Repository, _date, _none

RENEWAL_MOTION = "Renewal"
# Bands set from the data by the business (renewal_risk_signals.csv methodology):
RISK_HIGH, RISK_MEDIUM = 0.70, 0.40          # risk level on the file's own renewal_risk_score
ADOPTION_LOW, ADOPTION_WATCH = 0.40, 0.55    # <0.40 Low (bottom 20%), 0.40-0.54 Watch, >=0.55 Healthy
NPS_LOW = 13                                 # NPS <13 is the bottom 40% of accounts


class RenewalOpp(BaseModel):
    opp_id: str
    account_name: str
    segment: str | None = None
    geography: str | None = None
    owner_ae: str | None = None
    stage: str | None = None
    product_line: str | None = None
    products: list[str] = Field(default_factory=list)
    contract_expiry: date | None = None
    days_to_expiry: int | None = None
    current_arr: float | None = None
    risk_score: float | None = None
    risk_level: str | None = None
    opp_risk_score: float | None = None          # the (different) score on the opportunity record
    adoption_score: float | None = None
    adoption_level: str | None = None            # Low | Watch | Healthy
    engagement_level: str | None = None          # Disengaged | Cooling | Engaged
    nps: float | None = None
    cre_engagement_started: bool | None = None
    competitive_threat: bool | None = None
    previous_renewal_outcome: str | None = None
    prior_quote_id: str | None = None            # last APPROVED quote on the opportunity, if any
    latest_quote_id: str | None = None
    latest_quote_status: str | None = None
    primary_approver: str | None = None          # first_approver_id on the latest quote (seed; see config/approvers.csv)
    other_contracts: int = 0                     # extra risk-file rows for the same account
    match_quality: str = "none"                  # exact | normalised | none
    link_source: str = ""                        # why the opportunity is in the list


def normalise_name(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (name or "").casefold()).strip()


def risk_level(score: float | None) -> str | None:
    if score is None:
        return None
    return "High" if score >= RISK_HIGH else "Medium" if score >= RISK_MEDIUM else "Low"


def adoption_level(score: float | None) -> str | None:
    if score is None:
        return None
    return "Low" if score < ADOPTION_LOW else "Watch" if score < ADOPTION_WATCH else "Healthy"


def engagement_level(cre_started: bool | None, nps: float | None) -> str | None:
    """Engaged = CRE engaged and NPS >= 13; Disengaged = neither; Cooling = exactly one of the two."""
    if cre_started is None or nps is None:
        return None
    good = int(bool(cre_started)) + int(nps >= NPS_LOW)
    return "Engaged" if good == 2 else "Disengaged" if good == 0 else "Cooling"


def pick_contract(rows: list[dict[str, Any]], as_of: date) -> tuple[dict[str, Any] | None, int]:
    """One risk row per account: earliest contract end on/after as_of, else the most recent past one."""
    dated = [(r, _date(r.get("contract_end_date"))) for r in rows]
    dated = [(r, d) for r, d in dated if d]
    if not dated:
        return None, 0
    future = sorted((x for x in dated if x[1] >= as_of), key=lambda x: x[1])
    chosen = future[0][0] if future else sorted(dated, key=lambda x: x[1])[-1][0]
    return chosen, len(dated) - 1


class RenewalsResult(BaseModel):
    opps: list[RenewalOpp]
    filter_used: dict[str, Any]


def load_renewals(repo: D365Repository, as_of: date) -> RenewalsResult:
    by_exact: dict[str, list[dict]] = {}
    by_norm: dict[str, list[dict]] = {}
    for r in repo.t["renewals"].to_dict("records"):
        r = {k: _none(v) for k, v in r.items()}
        by_exact.setdefault(r["account_name"], []).append(r)
        by_norm.setdefault(normalise_name(r["account_name"]), []).append(r)

    out: list[RenewalOpp] = []
    for o in repo.opportunities.to_dict("records"):
        o = {k: _none(v) for k, v in o.items()}
        name = o["account_name"]
        rows, quality = by_exact.get(name, []), "exact"
        if not rows:
            rows, quality = by_norm.get(normalise_name(name), []), "normalised"
        is_motion = o["deal_motion"] == RENEWAL_MOTION
        if not (is_motion or rows):
            continue
        contract, others = pick_contract(rows, as_of)
        if contract is None:
            quality = "none"
        expiry = _date(contract["contract_end_date"]) if contract else None
        quotes = repo.quotes_for_opp(o["opp_id"])
        latest = repo.latest_quote_for_opp(o["opp_id"]) if len(quotes) else None
        prior = quotes[quotes.quote_status == "Approved"]
        latest_row = repo.quote_row(latest) if latest else None
        products: list[str] = sorted({l.product_family for l in repo.bom_lines(latest)}) if latest else []
        score = float(contract["renewal_risk_score"]) if contract and contract.get("renewal_risk_score") is not None else None
        out.append(RenewalOpp(
            opp_id=o["opp_id"], account_name=name, segment=o.get("account_segment"), geography=o.get("geography"),
            owner_ae=o.get("sales_rep_id"), stage=o.get("opp_stage"), product_line=o.get("product_line"),
            products=products or ([o["product_line"]] if o.get("product_line") else []),
            contract_expiry=expiry, days_to_expiry=(expiry - as_of).days if expiry else None,
            current_arr=float(contract["current_arr_eur"]) if contract else None,
            risk_score=score, risk_level=risk_level(score),
            opp_risk_score=float(o["renewal_risk_score"]) if o.get("renewal_risk_score") is not None else None,
            adoption_score=contract.get("product_adoption_score") if contract else None,
            adoption_level=adoption_level(contract.get("product_adoption_score")) if contract else None,
            engagement_level=(engagement_level(bool(contract["cre_engagement_started"]), contract.get("nps_last_survey"))
                              if contract else None),
            nps=contract.get("nps_last_survey") if contract else None,
            cre_engagement_started=bool(contract["cre_engagement_started"]) if contract else None,
            competitive_threat=bool(contract["competitive_threat_flag"]) if contract else None,
            previous_renewal_outcome=contract.get("previous_renewal_outcome") if contract else None,
            prior_quote_id=prior.sort_values("quote_version").iloc[-1]["quote_id"] if len(prior) else None,
            latest_quote_id=latest, latest_quote_status=latest_row["quote_status"] if latest_row else None,
            primary_approver=latest_row.get("first_approver_id") if latest_row else None, other_contracts=others, match_quality=quality,
            link_source="deal_motion=Renewal" if is_motion else "expiring contract in renewal_risk_signals"))
    flt = {"source": "opportunity_pipeline.csv", "deal_motion": RENEWAL_MOTION,
           "plus": "opportunities whose account has a row in renewal_risk_signals.csv",
           "as_of": as_of.isoformat(), "rows_total": int(len(repo.opportunities)), "rows_returned": len(out)}
    return RenewalsResult(opps=out, filter_used=flt)
