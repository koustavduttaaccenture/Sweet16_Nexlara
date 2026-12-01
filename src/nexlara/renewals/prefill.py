"""Page-2 prefill: build the renewal quote draft by code (no LLM) from the worklist row and the prior contract.

Every prefilled field records where it came from (CSV file + column, prior quote id, or a computation),
so the UI can show a "Prefilled from" banner.
"""
from __future__ import annotations

from datetime import date, timedelta

from pydantic import BaseModel

from nexlara.agents.drafting import DraftRequest, build_quote_draft
from nexlara.data.renewals import RenewalOpp, load_renewals
from nexlara.data.repo import D365Repository, _date
from nexlara.ids import new_id
from nexlara.models import QuoteDraft
from nexlara.renewals.approvers import ActiveApprover, Approver, OooWindow, resolve_active

OPP, QH, BOM, RISK, APPR = ("opportunity_pipeline.csv", "quote_header.csv", "bom_line_items.csv",
                            "renewal_risk_signals.csv", "config/approvers.csv")


class PrefillField(BaseModel):
    field: str
    value: str
    source: str


class PriorLine(BaseModel):
    sku_id: str
    quantity: float
    net_price: float


class RenewalPrefill(BaseModel):
    opp: RenewalOpp
    draft: QuoteDraft
    source_quote_id: str | None
    source_quote_status: str | None
    prior_lines: dict[str, PriorLine]
    fields: list[PrefillField]
    primary_approver: str | None
    secondary_approver: str | None
    active_approver: dict


def find_renewal(repo: D365Repository, opp_id: str, as_of: date) -> RenewalOpp | None:
    return next((o for o in load_renewals(repo, as_of).opps if o.opp_id == opp_id), None)


def _term_years(start: date | None, end: date | None) -> int | None:
    if not (start and end):
        return None
    return max(1, min(5, round(((end - start).days + 1) / 365.25)))


def prefill_renewal(repo: D365Repository, opp: RenewalOpp, approvers: dict[str, Approver], on: date,
                    ooo: dict[str, OooWindow] | None = None) -> RenewalPrefill:
    """``on`` = the date the approver must be available (submission / as-of date)."""
    src_id = opp.prior_quote_id or opp.latest_quote_id
    q = repo.quote_row(src_id) if src_id else {}
    f: list[PrefillField] = []

    def add(field: str, value, source: str):
        f.append(PrefillField(field=field, value="-" if value in (None, "") else str(value), source=source))

    add("Account", opp.account_name, f"{OPP} · account_name")
    add("Opportunity ID", opp.opp_id, f"{OPP} · opp_id")
    add("Segment / geography", f"{opp.segment} · {opp.geography}", f"{OPP} · account_segment, geography")
    add("Owner AE", opp.owner_ae, f"{OPP} · sales_rep_id")
    if src_id:
        kind = "prior contract (last approved quote)" if opp.prior_quote_id else f"latest quote ({q.get('quote_status')}; no approved quote yet)"
        add("Prior quote / contract", src_id, f"{QH} · quote_id: {kind}")
    else:
        add("Prior quote / contract", None, "none in the data for this opportunity")
    add("Contract expiry", opp.contract_expiry, f"{RISK} · contract_end_date")

    start = opp.contract_expiry + timedelta(days=1) if opp.contract_expiry else None
    add("Proposed start", start, "computed: contract expiry + 1 day (co-termed)")

    term = _term_years(_date(q.get("contract_start_date")), _date(q.get("contract_end_date"))) if q else None
    if term:
        add("Term (years)", term, f"{QH} · contract_start_date / contract_end_date of {src_id}")
    else:
        o = repo.get_opportunity(opp.opp_id) or {}
        term = int(o.get("contract_years") or 1)
        add("Term (years)", term, f"{OPP} · contract_years")

    def hdr(col: str, default: str, label: str) -> str:
        if q.get(col):
            add(label, q[col], f"{QH} · {col} of {src_id}")
            return q[col]
        add(label, default, "default (no prior quote)")
        return default

    lic = hdr("license_model", "Subscription", "Licence model")
    cur = hdr("currency", "EUR", "Currency")
    mcca = hdr("mcca_status", "Not Signed", "MCCA status")
    tc = hdr("t_and_c_type", "Standard", "T&C type")

    req = DraftRequest(opp_id=opp.opp_id, deal_motion="Renewal", contract_start=start, term_years=term,
                       currency=cur, license_model=lic, mcca_status=mcca, t_and_c_type=tc,
                       preload_existing_bom=True)
    draft = build_quote_draft(req, repo, new_id("draft"))
    if start:
        draft.field_sources["contract_start"] = "computed: expiry + 1 day"

    prior_lines: dict[str, PriorLine] = {}
    if src_id:
        for l in repo.bom_lines(src_id):
            if not l.is_auto_attached:
                prior_lines[l.sku_id] = PriorLine(sku_id=l.sku_id, quantity=l.quantity, net_price=l.net_price)
        add("Prior BOM lines", f"{len(draft.lines)} line(s): SKU, quantity, net price",
            f"{BOM} · sku_id, quantity, net_price_per_unit_eur (quote_id = {src_id})")
    else:
        add("Prior BOM lines", "none", "no prior quote in the data: add products below")

    add("Current ARR", f"EUR {opp.current_arr:,.0f}" if opp.current_arr is not None else None,
        f"{RISK} · current_arr_eur")
    add("Risk signals", f"risk {opp.risk_level} ({opp.risk_score}), adoption {opp.adoption_level}, "
        f"engagement {opp.engagement_level}",
        f"{RISK} · renewal_risk_score, product_adoption_score, nps_last_survey, cre_engagement_started")

    primary = opp.primary_approver
    secondary = approvers[primary].secondary_approver_id if primary in approvers else None
    add("Primary approver", primary and f"{approvers[primary].name if primary in approvers else primary} ({primary})",
        f"{QH} · first_approver_id of {src_id}" if primary else "no quote yet: none in the data")
    add("Secondary approver", secondary and f"{approvers[secondary].name} ({secondary})" if secondary else None,
        f"{APPR} · secondary_approver_id (ASSUMED placeholder)")
    active: ActiveApprover = resolve_active(primary, approvers, on, ooo)
    return RenewalPrefill(opp=opp, draft=draft, source_quote_id=src_id, source_quote_status=q.get("quote_status"),
                          prior_lines=prior_lines, fields=f, primary_approver=primary, secondary_approver=secondary,
                          active_approver=active.__dict__)
