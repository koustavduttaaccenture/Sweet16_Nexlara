"""Agent tools (Microsoft Agent Framework function tools) bound to a DraftSession.

Guardrails enforced here (not in the prompt):
* Tools can change commercial content (SKUs, quantities, discounts, ramp, term) but can NEVER set evidence
  or attestations (MCCA signed, SoW, Legal sign-off, SSP schedules, bypass documentation). Only a human can.
* Prices are always computed from the catalogue; LEP is never silently overridden.
* Every change is tagged source=agent_inferred and must be confirmed by the AE/CRE in the UI.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Annotated

from agent_framework import tool
from pydantic import Field

from nexlara.agents.drafting import make_line, next_line_id, recompute
from nexlara.data.repo import D365Repository
from nexlara.models import QuoteDraft, RuleReport
from nexlara.rules.fixer import swap_to_successor
from nexlara.rules.service import RulesService

EDITABLE_HEADER_FIELDS = {"term_years", "t_and_c_type", "license_model", "currency"}


@dataclass
class DraftSession:
    draft: QuoteDraft
    repo: D365Repository
    rules: RulesService
    changes: list[dict] = field(default_factory=list)
    last_report: RuleReport | None = None

    def record(self, action: str, **detail):
        self.changes.append({"action": action, **detail, "quote_version": self.draft.version})

    def bump(self, q: QuoteDraft):
        q = recompute(q)
        q.version = self.draft.version + 1
        self.draft = q


def draft_summary(q: QuoteDraft) -> dict:
    return {
        "quote_id": q.quote_id, "version": q.version, "account": q.account_name, "segment": q.segment,
        "geography": q.geography, "deal_motion": q.deal_motion, "deal_type": q.deal_type, "currency": q.currency,
        "contract_start": str(q.contract_start), "contract_end": str(q.contract_end), "term_years": q.contract_years,
        "t_and_c_type": q.t_and_c_type, "mcca_status": q.mcca_status, "ramp_pct": q.ramp_pct,
        "acv_eur": q.acv, "tcv_eur": q.tcv, "year1_acv_eur": q.year1_acv,
        "lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "product": l.product_name, "license_model": l.license_model,
                   "qty": l.quantity, "list": l.list_price, "lep": l.lep, "net": round(l.net_price, 2),
                   "discount_pct": l.discount_pct, "status": l.lifecycle_status, "auto_attached": l.is_auto_attached,
                   "total_acv": l.total_acv} for l in q.lines],
        "attestations": q.attestations.model_dump(exclude_none=True),
    }


def historical_pass_through(dhi_code: str | None) -> str | None:
    """Plain-language answer to 'does this usually get through anyway?' from historical outcomes."""
    from nexlara.data.repo import get_repo

    o = get_repo().flag_outcomes().get(dhi_code or "")
    if not o or not o["decided"]:
        return None
    return (f"Historically {o['approved']} of {o['decided']} decided quotes with this flag were approved "
            f"({o['approval_rate']:.0%}).")


def report_summary(r: RuleReport) -> dict:
    return {
        "verdict": r.verdict, "ruleset_version": r.ruleset_version, "approval_tier": r.routing.tier,
        "auto_approval_eligible": r.routing.auto_approval_eligible,
        "auto_approval_mode": r.routing.auto_approval_mode,
        "always_human_review_because": r.routing.human_review_triggers,
        "routing_reasons": r.routing.reasons,
        "failures": [{"rule_id": f.rule_id, "dhi_code": f.dhi_code, "severity": f.severity, "message": f.message,
                      "remediation": f.remediation, "waived": f.waiver is not None,
                      "rule_is_unconfirmed_assumption": f.assumption,
                      "usually_gets_through": historical_pass_through(f.dhi_code)} for f in r.failures],
    }


def build_tools(sess: DraftSession, deal_type: str) -> list:
    repo = sess.repo

    @tool(description="Get the current quote draft (header, BOM lines, totals) as JSON.")
    def get_current_draft() -> str:
        return json.dumps(draft_summary(sess.draft), default=str)

    @tool(description="Look up a D365 opportunity by id (e.g. OPP-2025-00003).")
    def get_opportunity(opp_id: Annotated[str, Field(description="Opportunity id")]) -> str:
        return json.dumps(repo.get_opportunity(opp_id) or {"error": "not found"}, default=str)

    @tool(description="Search the SKU catalogue (Pricing App replacement). Returns active SKUs with list price, "
                      "LEP floor, discount ceiling, pre-approved band and license model.")
    def search_catalogue(
        query: Annotated[str, Field(description="Free text, e.g. 'payroll', 'HCM bundle', 'support'")] = "",
        product_family: Annotated[str | None, Field(description="HCM | ERP | Analytics | Support | AI Add-on")] = None,
        license_model: Annotated[str | None, Field(description="Subscription | Consumption | Subscription+Overage | Perpetual")] = None,
    ) -> str:
        return json.dumps(repo.search_skus(query, product_family, license_model)[:15], default=str)

    @tool(description="Add a BOM line from the catalogue. Price = list x (1 - discount). If discount is omitted the "
                      "pre-approved catalogue band is used.")
    def add_line(
        sku_id: Annotated[str, Field(description="Catalogue SKU id")],
        quantity: Annotated[float, Field(description="Units (users, tenants, consumption units)", gt=0)],
        discount_pct: Annotated[float | None, Field(description="Discount % off list", ge=0, le=100)] = None,
        reason: Annotated[str, Field(description="Why this line is added (shown to the AE)")] = "",
    ) -> str:
        q = sess.draft.model_copy(deep=True)
        line = make_line(repo, next_line_id(q), sku_id, quantity, discount_pct, source="agent_inferred")
        q.lines.append(line)
        sess.bump(q)
        sess.record("add_line", sku_id=sku_id, quantity=quantity, discount_pct=line.discount_pct, reason=reason)
        return f"Added {line.line_id} {sku_id} x{quantity:g} at €{line.net_price:,.2f} ({line.discount_pct:.1f}% off)."

    @tool(description="Update quantity and/or discount of an existing BOM line.")
    def update_line(
        line_id: Annotated[str, Field(description="BOM line id, e.g. L002")],
        quantity: Annotated[float | None, Field(gt=0)] = None,
        discount_pct: Annotated[float | None, Field(ge=0, le=100)] = None,
        reason: Annotated[str, Field(description="Why")] = "",
    ) -> str:
        q = sess.draft.model_copy(deep=True)
        for i, l in enumerate(q.lines):
            if l.line_id == line_id:
                upd = {"source": "agent_inferred"}
                if quantity is not None:
                    upd["quantity"] = float(quantity)
                if discount_pct is not None:
                    upd["net_price"] = round(l.list_price * (1 - discount_pct / 100), 4)
                    upd["discount_pct"] = round(discount_pct, 2)
                q.lines[i] = l.model_copy(update=upd)
                sess.bump(q)
                sess.record("update_line", line_id=line_id, quantity=quantity, discount_pct=discount_pct, reason=reason)
                return f"Updated {line_id}."
        return f"Line {line_id} not found."

    @tool(description="Remove a BOM line (e.g. an unwanted auto-attached AI unit). No ServiceNow ticket needed.")
    def remove_line(line_id: Annotated[str, Field(description="BOM line id")],
                    reason: Annotated[str, Field(description="Why")] = "") -> str:
        q = sess.draft.model_copy(deep=True)
        before = len(q.lines)
        q.lines = [l for l in q.lines if l.line_id != line_id]
        if len(q.lines) == before:
            return f"Line {line_id} not found."
        sess.bump(q)
        sess.record("remove_line", line_id=line_id, reason=reason)
        return f"Removed {line_id}."

    @tool(description="Set the multi-year ramp: percentage of full annual value billed in each contract year, "
                      "e.g. [60, 80, 100]. Year-1 must satisfy the phasing rule.")
    def set_ramp(ramp_pct: Annotated[list[float], Field(description="One % per contract year")],
                 reason: Annotated[str, Field(description="Why")] = "") -> str:
        q = sess.draft.model_copy(deep=True)
        q.ramp_pct = [float(x) for x in ramp_pct]
        sess.bump(q)
        sess.record("set_ramp", ramp_pct=ramp_pct, reason=reason)
        return f"Ramp set to {sess.draft.ramp_pct}."

    @tool(description="Change a commercial header field. Allowed: term_years (1-5), t_and_c_type "
                      "(Standard | MCCA Fallback | Custom), license_model, currency. Evidence fields (MCCA signed, "
                      "SoW, Legal sign-off) can only be set by the human user.")
    def set_header(field_name: Annotated[str, Field(description="Header field")],
                   value: Annotated[str, Field(description="New value")],
                   reason: Annotated[str, Field(description="Why")] = "") -> str:
        if field_name not in EDITABLE_HEADER_FIELDS:
            return (f"REFUSED: '{field_name}' is evidence or locked and can only be changed by the AE/CRE "
                    f"(guardrail). Ask the user instead.")
        q = sess.draft.model_copy(deep=True)
        if field_name == "term_years":
            from datetime import timedelta
            from nexlara.rules.fixer import add_years
            q.contract_end = add_years(q.contract_start, int(float(value))) - timedelta(days=1)
            q.ramp_pct = []
        else:
            setattr(q, field_name, value)
        sess.bump(q)
        sess.record("set_header", field=field_name, value=value, reason=reason)
        return f"{field_name} set to {value}."

    @tool(description="Validate the current draft with the deterministic Rules Service. ALWAYS call this before "
                      "making any statement about validity - you must never judge validity yourself.")
    def validate_quote() -> str:
        rep = sess.rules.validate(sess.draft, reason="agent tool call")
        sess.last_report = rep
        return json.dumps(report_summary(rep), default=str)

    @tool(description="Get deterministic fix suggestions for the current rule failures (computed by the Rules Service).")
    def get_fix_suggestions() -> str:
        rep = sess.last_report or sess.rules.validate(sess.draft, reason="fix suggestions")
        return json.dumps([f.model_dump() for f in sess.rules.fixes(sess.draft, rep)], default=str)

    tools = [get_current_draft, get_opportunity, search_catalogue, add_line, update_line, remove_line, set_ramp,
             set_header, validate_quote, get_fix_suggestions]

    if deal_type == "Renewal":
        @tool(description="Renewal health for an account: risk score, adoption, NPS, price increase, competitive "
                          "threat, CRE engagement, previous renewal outcome.")
        def get_renewal_risk(account_name: Annotated[str, Field(description="Account name")]) -> str:
            return json.dumps(repo.get_renewal_risk(account_name) or {"info": "no renewal signals on file"}, default=str)

        @tool(description="History of previous quotes on an opportunity: status, rejection reasons and approver "
                          "comments (learn from past rejections).")
        def get_quote_history(opp_id: Annotated[str, Field(description="Opportunity id")]) -> str:
            out = []
            for r in repo.quotes_for_opp(opp_id).to_dict("records"):
                ev = repo.events_for_quote(r["quote_id"])
                comments = [c for c in ev.comment_text.dropna().tolist()][:5]
                out.append({"quote_id": r["quote_id"], "version": r["quote_version"], "status": r["quote_status"],
                            "rejection_reason": r.get("rejection_reason_code"), "approver_comments": comments})
            return json.dumps(out, default=str)

        @tool(description="Replace a deprecated / sunset / perpetual line with its catalogue successor SKU "
                          "(keeps quantity, caps discount at the successor's ceiling, never below LEP).")
        def swap_successor(line_id: Annotated[str, Field(description="BOM line id")],
                           reason: Annotated[str, Field(description="Why")] = "") -> str:
            q = sess.draft.model_copy(deep=True)
            cat = repo.catalogue_dict()
            for i, l in enumerate(q.lines):
                if l.line_id == line_id:
                    new = swap_to_successor(l, cat)
                    if not new:
                        return f"{l.sku_id} has no successor SKU."
                    q.lines[i] = new.model_copy(update={"source": "agent_inferred"})
                    sess.bump(q)
                    sess.record("swap_successor", line_id=line_id, old=l.sku_id, new=new.sku_id, reason=reason)
                    return f"{line_id}: {l.sku_id} -> {new.sku_id}."
            return f"Line {line_id} not found."

        tools += [get_renewal_risk, get_quote_history, swap_successor]
    return tools
