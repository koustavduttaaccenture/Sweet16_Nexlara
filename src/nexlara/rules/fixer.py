"""Deterministic remediation: turn failed rules into concrete, minimal fixes and apply them.

The LLM never invents fixes that bypass this module: it may *explain* and *prioritise*, but every
change applied to a quote is produced here and re-validated by the Rules Service.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta

from nexlara.models import BomLine, Fix, QuoteDraft, RuleReport


def _round(x: float, n: int = 4) -> float:
    return round(float(x), n)


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def reprice(line: BomLine, new_net: float) -> BomLine:
    """Change unit net price, keep quantity and phasing shape."""
    factor = new_net / line.net_price if line.net_price else 0
    disc = (1 - new_net / line.list_price) * 100 if line.list_price else 0
    return line.model_copy(update={
        "net_price": _round(new_net), "discount_pct": round(disc, 2),
        "year1_acv": round(line.year1_acv * factor, 2), "total_acv": round(line.total_acv * factor, 2),
        "source": "fix"})


def swap_to_successor(line: BomLine, cat: Mapping[str, dict]) -> BomLine | None:
    succ = cat.get(line.successor_sku_id or "")
    if not succ:
        return None
    list_price = float(succ["list_price_eur"])
    ceiling = float(succ.get("standard_discount_ceiling_pct") or 0)
    disc = min(line.discount_pct, ceiling)
    net = max(list_price * (1 - disc / 100), float(succ["lep_eur"]))
    annual_full = line.quantity * net
    years_equiv = (line.total_acv / (line.quantity * line.net_price)) if line.net_price and line.quantity else 1
    y1_share = (line.year1_acv / line.total_acv) if line.total_acv else 1
    total = annual_full * years_equiv
    return line.model_copy(update={
        "sku_id": succ["sku_id"], "product_name": succ["product_name"], "product_family": succ["product_family"],
        "unit_metric": succ["unit_metric"], "license_model": succ["license_model"],
        "list_price": list_price, "lep": float(succ["lep_eur"]), "net_price": _round(net),
        "discount_pct": round((1 - net / list_price) * 100, 2), "lifecycle_status": "Active",
        "successor_sku_id": None, "ssp_documented": succ.get("ssp_published_eur") is not None
        or succ["license_model"] == "Perpetual",
        "overage_rate": succ.get("overage_rate_eur"),
        "total_acv": round(total, 2), "year1_acv": round(total * y1_share, 2), "source": "fix"})


# ------------------------------------------------------------------------------------------------
def propose_fixes(q: QuoteDraft, report: RuleReport, cat: Mapping[str, dict]) -> list[Fix]:
    fixes: list[Fix] = []
    lines = {l.line_id: l for l in q.lines}

    def add(rule_id, op, title, detail, kind, **patch):
        key = patch.get("line_id", "")
        fixes.append(Fix(fix_id=f"{rule_id}:{op}" + (f":{key}" if key else ""), rule_id=rule_id, title=title,
                         detail=detail, kind=kind, patch={"op": op, **patch}))

    for r in report.failures:
        rid = r.rule_id
        if rid == "R-LEP-001":
            for lid in r.line_ids:
                l = lines[lid]
                delta = (l.lep - l.net_price) * l.quantity
                add(rid, "raise_to_lep", f"Raise {l.sku_id} to LEP",
                    f"Net €{l.net_price:,.2f} -> €{l.lep:,.2f} per unit ({l.discount_pct:.1f}% -> "
                    f"{(1 - l.lep / l.list_price) * 100:.1f}% discount); +€{delta:,.0f} per year.", "auto", line_id=lid)
        elif rid == "R-DISC-001":
            for lid in r.line_ids:
                l = lines[lid]
                ceiling = float(cat[l.sku_id]["standard_discount_ceiling_pct"])
                add(rid, "cap_discount", f"Cap {l.sku_id} discount at {ceiling:.0f}%",
                    f"Discount {l.discount_pct:.1f}% -> {ceiling:.0f}% (or keep it and add a written justification "
                    f"for the MU CFO).", "auto", line_id=lid)
            add(rid, "justify_discount", "Add discount justification",
                "Provide a customer-specific justification (competitive situation, volume, strategic logo).", "ae_action")
        elif rid == "R-PHS-001":
            req = r.evidence.get("required_year1_acv", 0)
            add(rid, "rephase", "Re-phase Year-1 to the minimum share",
                f"Move €{req - q.year1_acv:,.0f} from later years into Year-1 (Year-1 €{q.year1_acv:,.0f} -> "
                f"€{req:,.0f}); contract value unchanged.", "auto", target_year1=req)
        elif rid == "R-DUR-001":
            yrs = q.contract_years or 1
            target = min(r.evidence.get("allowed_years", [1, 2, 3]), key=lambda a: abs(a - yrs))
            add(rid, "snap_term", f"Align term to {target} year(s)",
                f"Set contract end to {add_years(q.contract_start, target) - timedelta(days=1)}.", "auto", years=target)
        elif rid in ("R-SKU-001", "R-LIC-001"):
            for lid in r.line_ids:
                l = lines[lid]
                if l.successor_sku_id and l.successor_sku_id in cat:
                    s = cat[l.successor_sku_id]
                    add(rid, "swap_successor", f"Replace {l.sku_id} with {s['sku_id']}",
                        f"{l.product_name} ({l.lifecycle_status}, {l.license_model}) -> {s['product_name']} "
                        f"({s['license_model']}). Verify quantity: unit metric {s['unit_metric']}.", "auto", line_id=lid)
                else:
                    add(rid, "remove_line", f"Remove {l.sku_id}", "No successor SKU in catalogue.", "auto", line_id=lid)
        elif rid == "R-AAI-001":
            for lid in r.line_ids:
                l = lines[lid]
                add(rid, "remove_line", f"Remove auto-attached {l.sku_id}",
                    f"Remove {l.quantity:,.0f} x {l.product_name} (€{l.total_acv:,.0f}) - directly in the quote, "
                    f"no ServiceNow ticket.", "auto", line_id=lid)
                add(rid, "aai_rationale", f"Keep {l.sku_id} with rationale",
                    "Record a customer-facing rationale for the AI capacity units.", "ae_action", line_id=lid)
        elif rid == "R-606-001":
            for item in r.evidence.get("lines", []):
                lid, sku = item["line_id"], cat.get(item["sku_id"], {})
                if sku.get("ssp_published_eur") is not None or "SSP missing" not in item["issues"]:
                    add(rid, "link_ssp", f"Link published SSP for {item['sku_id']}",
                        f"Use catalogue SSP €{sku.get('ssp_published_eur') or 0:,.2f} and overage rate "
                        f"{sku.get('overage_rate_eur')} for ASC 606 allocation.", "auto", line_id=lid)
                else:
                    add(rid, "attach_ssp", f"Attach SSP schedule for {item['sku_id']}",
                        "No published SSP in catalogue - Revenue Accounting must provide an SSP schedule.",
                        "ae_action", line_id=lid)
        elif rid == "R-606-003":
            add(rid, "attest", "Attach variable consideration estimate",
                "Revenue Accounting estimates overage/usage revenue and constrains it at contract inception "
                "(ASC 606). Only a human can confirm this.", "ae_action",
                field="variable_consideration_estimate", value=True)
        elif rid == "R-DATA-004":
            for lid in r.line_ids:
                l = lines[lid]
                s = cat.get(l.sku_id, {})
                add(rid, "reprice_catalogue", f"Reprice {l.sku_id} from the catalogue",
                    f"List €{l.list_price:,.2f} -> €{float(s.get('list_price_eur') or 0):,.2f}, LEP "
                    f"€{float(s.get('lep_eur') or 0):,.2f}; keeps the {l.discount_pct:.1f}% discount.", "auto",
                    line_id=lid)
        elif rid == "R-606-002":
            add(rid, "attest", "Attach revenue allocation schedule",
                "Allocate transaction price across perpetual and cloud performance obligations.", "ae_action",
                field="revenue_allocation_schedule", value=True)
        elif rid == "R-OP-001":
            add(rid, "attest", "Set maintenance to 18%", "Maintenance at 18% of net licence value.", "auto",
                field="maintenance_rate_pct", value=18.0)
        elif rid == "R-OP-002":
            add(rid, "attest", "Attach commercialisation approval",
                "Attach the approved perpetual+cloud commercialisation path.", "ae_action",
                field="commercialisation_path_approved", value=True)
        elif rid == "R-SV-001":
            add(rid, "attest", "Attach signed SoW", "Upload the signed Statement of Work.", "ae_action",
                field="sow_signed", value=True)
        elif rid == "R-SV-002":
            add(rid, "attest", "Document subcontractor rate", "Reduce to ceiling or document the exception.",
                "ae_action", field="subcontractor_rate_within_ceiling", value=True)
        elif rid == "R-AB-001":
            add(rid, "attest", "Attach written approval record",
                "Capture the offline approval (approver, date, rationale) as a structured record.", "ae_action",
                field="bypass_documentation_attached", value=True)
        elif rid == "R-MCCA-001":
            add(rid, "set_header", "Obtain signed MCCA",
                "Send the MCCA for signature (DocuSign) before submission.", "ae_action", field="mcca_status", value="Signed")
        elif rid == "R-TC-001":
            add(rid, "attest", "Obtain Legal sign-off on custom T&C",
                "Legal reviews the custom clauses; alternatively revert to Standard/MCCA Fallback.", "ae_action",
                field="legal_signoff_nonstandard_tc", value=True)
        elif rid == "R-DATA-001":
            add(rid, "manual", "Complete missing header data", r.message, "ae_action")
        elif rid == "R-DATA-002":
            add(rid, "use_computed_acv", "Use BOM-calculated ACV",
                f"Replace typed ACV €{q.declared_total_acv or 0:,.0f} with calculated €{q.acv:,.0f}.", "auto")
    return fixes


def apply_fix(q: QuoteDraft, fix: Fix, cat: Mapping[str, dict]) -> QuoteDraft:
    p = dict(fix.patch)
    op = p.pop("op")
    q = q.model_copy(deep=True)
    if op == "raise_to_lep":
        q.lines = [reprice(l, l.lep) if l.line_id == p["line_id"] else l for l in q.lines]
    elif op == "cap_discount":
        new = []
        for l in q.lines:
            if l.line_id == p["line_id"]:
                ceiling = float(cat[l.sku_id]["standard_discount_ceiling_pct"])
                l = reprice(l, max(l.list_price * (1 - ceiling / 100), l.lep))
            new.append(l)
        q.lines = new
    elif op == "justify_discount":
        q.attestations.discount_justification = p.get("value") or "Justification provided by AE."
    elif op == "rephase":
        target, y1, tcv = float(p["target_year1"]), q.year1_acv, q.tcv
        if tcv > 0:
            need = target - y1
            later = tcv - y1
            q.lines = [l.model_copy(update={"year1_acv": round(
                l.year1_acv + (need * ((l.total_acv - l.year1_acv) / later) if later else 0) + 0.01, 2),
                "source": "fix"}) for l in q.lines]
            q.ramp_pct = []
    elif op == "snap_term":
        q.contract_end = add_years(q.contract_start, int(p["years"])) - timedelta(days=1)
    elif op == "reprice_catalogue":
        new = []
        for l in q.lines:
            if l.line_id == p["line_id"]:
                s = cat[l.sku_id]
                list_price = float(s["list_price_eur"])
                l = reprice(l.model_copy(update={"list_price": list_price, "lep": float(s["lep_eur"])}),
                            list_price * (1 - l.discount_pct / 100))
            new.append(l)
        q.lines = new
    elif op == "swap_successor":
        q.lines = [(swap_to_successor(l, cat) or l) if l.line_id == p["line_id"] else l for l in q.lines]
    elif op == "remove_line":
        q.lines = [l for l in q.lines if l.line_id != p["line_id"]]
    elif op == "aai_rationale":
        q.lines = [l.model_copy(update={"auto_attach_rationale": p.get("value") or "Customer confirmed AI capacity need."})
                   if l.line_id == p["line_id"] else l for l in q.lines]
    elif op == "link_ssp":
        new = []
        for l in q.lines:
            if l.line_id == p["line_id"]:
                s = cat.get(l.sku_id, {})
                l = l.model_copy(update={"ssp_documented": True,
                                         "overage_rate": l.overage_rate or s.get("overage_rate_eur") or 0.0})
            new.append(l)
        q.lines = new
    elif op == "attach_ssp":
        q.lines = [l.model_copy(update={"ssp_documented": True, "overage_rate": l.overage_rate or 0.0})
                   if l.line_id == p["line_id"] else l for l in q.lines]
    elif op == "attest":
        setattr(q.attestations, p["field"], p["value"])
    elif op == "set_header":
        setattr(q, p["field"], p["value"])
    elif op == "use_computed_acv":
        q.declared_total_acv = None
    elif op == "manual":
        pass
    q.version += 1
    return q


def minimal_fix_plan(fixes: list[Fix]) -> list[Fix]:
    """One fix per (rule, line): prefer automatic fixes, skip alternatives (e.g. remove vs rationale)."""
    chosen: dict[tuple, Fix] = {}
    for f in fixes:
        key = (f.rule_id, f.patch.get("line_id"))
        if f.patch.get("op") == "justify_discount":
            continue  # alternative to cap_discount
        if key not in chosen or (chosen[key].kind == "ae_action" and f.kind == "auto"):
            chosen[key] = f
    return list(chosen.values())
