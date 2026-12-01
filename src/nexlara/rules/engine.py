"""Deterministic, versioned Rules Service.

* No LLM, no clock, no randomness: same (quote, ruleset, catalogue) -> byte-identical report hash.
* Rule definitions/parameters live in rules/rules_v<version>.yaml; logic lives in one evaluator per rule id.
* Every report carries ruleset version + SHA-256 and an input hash, so audits can replay any decision.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from nexlara.config import get_settings
from nexlara.models import ApprovalRouting, QuoteDraft, RuleReport, RuleResult


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


# --------------------------------------------------------------------------------------------
# Rule sets
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class RuleSet:
    version: str
    sha256: str
    path: Path
    raw_text: str
    spec: dict = field(hash=False, compare=False)

    @property
    def rules(self) -> list[dict]:
        return self.spec.get("rules", [])

    def rule(self, rule_id: str) -> dict:
        for r in self.rules:
            if r["id"] == rule_id:
                return r
        raise KeyError(rule_id)


def rules_dir() -> Path:
    s = get_settings()
    return s.path(s.rules_dir)


def list_versions(directory: Path | None = None) -> list[str]:
    d = directory or rules_dir()
    vs = [p.stem.removeprefix("rules_v") for p in d.glob("rules_v*.yaml")]
    return sorted(vs, key=lambda v: tuple(int(x) for x in v.split(".")))


@lru_cache
def load_ruleset(version: str | None = None, directory: Path | None = None) -> RuleSet:
    version = version or get_settings().ruleset_version
    path = (directory or rules_dir()) / f"rules_v{version}.yaml"
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")  # platform-independent hash
    spec = yaml.safe_load(raw)
    if str(spec.get("version")) != version:
        raise ValueError(f"{path.name}: version field {spec.get('version')} != file version {version}")
    return RuleSet(version=version, sha256=sha256_text(raw), path=path, raw_text=raw, spec=spec)


# --------------------------------------------------------------------------------------------
# Evaluators
# --------------------------------------------------------------------------------------------
Catalogue = Mapping[str, dict]
Evaluator = Callable[[QuoteDraft, dict, Catalogue], tuple[bool, str, dict, list[str], str | None]]
# returns (passed, message, evidence, line_ids, severity_override)
EVALUATORS: dict[str, Evaluator] = {}


def evaluator(rule_id: str):
    def deco(fn: Evaluator) -> Evaluator:
        EVALUATORS[rule_id] = fn
        return fn
    return deco


def _eur(x: float) -> str:
    return f"€{x:,.2f}"


@evaluator("R-DATA-001")
def _data_complete(q: QuoteDraft, rule: dict, cat: Catalogue):
    p = rule.get("params", {})
    missing = [f for f in p.get("required_fields", []) if getattr(q, f, None) in (None, "")]
    problems = [f"missing {m}" for m in missing]
    if q.currency and q.currency not in p.get("allowed_currencies", [q.currency]):
        problems.append(f"currency {q.currency} not allowed")
    if q.contract_start and q.contract_end and q.contract_end <= q.contract_start:
        problems.append("contract end is not after start")
    if not q.lines:
        problems.append("BOM is empty")
    bad = [l.line_id for l in q.lines if l.quantity <= 0 or l.net_price <= 0]
    if bad:
        problems.append(f"{len(bad)} line(s) with zero/negative quantity or price")
    unknown = [l.line_id for l in q.lines if l.sku_id not in cat]
    if unknown:
        problems.append(f"{len(unknown)} SKU(s) not in catalogue")
    if problems:
        return False, "Header/BOM data incomplete: " + "; ".join(problems) + ".", {"problems": problems}, bad + unknown, None
    return True, "All mandatory header fields present and consistent.", {}, [], None


@evaluator("R-DATA-002")
def _declared_acv(q: QuoteDraft, rule: dict, cat: Catalogue):
    if q.declared_total_acv is None or q.acv == 0:
        return True, "No manually declared ACV - ACV is computed from the BOM.", {"computed_acv": q.acv}, [], None
    tol = rule.get("params", {}).get("tolerance_pct", 5)
    dev = abs(q.declared_total_acv - q.acv) / q.acv * 100
    ev = {"declared_acv": q.declared_total_acv, "computed_acv": q.acv, "deviation_pct": round(dev, 1)}
    if dev > tol:
        return (False, f"Header ACV {_eur(q.declared_total_acv)} differs {dev:.0f}% from BOM-calculated ACV "
                f"{_eur(q.acv)} (tolerance {tol}%) - likely transcription error.", ev, [], None)
    return True, f"Declared ACV within {tol}% of BOM-calculated ACV.", ev, [], None


@evaluator("R-LEP-001")
def _lep(q: QuoteDraft, rule: dict, cat: Catalogue):
    tol = rule.get("params", {}).get("tolerance_eur", 0.01)
    bad = [l for l in q.lines if l.net_price + tol < l.lep]
    if bad:
        detail = ", ".join(f"{l.sku_id} net {_eur(l.net_price)} < LEP {_eur(l.lep)}" for l in bad)
        ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "net_price": l.net_price, "lep": l.lep,
                         "gap_per_unit": round(l.lep - l.net_price, 4)} for l in bad]}
        return False, f"{len(bad)} line(s) below LEP floor: {detail}.", ev, [l.line_id for l in bad], None
    return True, "All lines priced at or above LEP.", {}, [], None


@evaluator("R-DISC-001")
def _discount(q: QuoteDraft, rule: dict, cat: Catalogue):
    over = []
    for l in q.lines:
        ceiling = (cat.get(l.sku_id) or {}).get("standard_discount_ceiling_pct")
        if ceiling is not None and l.discount_pct > float(ceiling) + 1e-9:
            over.append((l, float(ceiling)))
    if over and not (q.attestations.discount_justification or "").strip():
        detail = ", ".join(f"{l.sku_id} {l.discount_pct:.1f}% > {c:.0f}%" for l, c in over)
        ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "discount_pct": l.discount_pct, "ceiling": c}
                        for l, c in over]}
        return False, f"Discount above standard ceiling without justification: {detail}.", ev, [l.line_id for l, _ in over], None
    if over:
        return True, "Discount above ceiling but justified (routes to MU CFO).", {"justified": True}, [], None
    return True, "All discounts within standard ceilings.", {}, [], None


@evaluator("R-PHS-001")
def _phasing(q: QuoteDraft, rule: dict, cat: Catalogue):
    p = rule.get("params", {})
    min_ratio, basis = float(p.get("min_ratio", 0.5)), p.get("basis", "annualised")
    years = max(round(q.contract_years or 1), 1)
    tcv, y1 = q.tcv, q.year1_acv
    if tcv <= 0:
        return True, "No contract value to phase.", {}, [], None
    denominator = tcv / years if basis == "annualised" else tcv
    ratio = y1 / denominator
    ev = {"year1_acv": y1, "tcv": tcv, "years": years, "basis": basis, "ratio": round(ratio, 4),
          "min_ratio": min_ratio, "required_year1_acv": round(min_ratio * denominator, 2)}
    label = "average annual contract value" if basis == "annualised" else "total contract value"
    if ratio + 1e-9 < min_ratio:
        return (False, f"Year-1 ACV {_eur(y1)} is {ratio:.0%} of {label} {_eur(denominator)}; "
                f"minimum is {min_ratio:.0%} (needs {_eur(min_ratio * denominator)}).", ev, [], None)
    return True, f"Year-1 ACV is {ratio:.0%} of {label} (min {min_ratio:.0%}).", ev, [], None


@evaluator("R-DUR-001")
def _duration(q: QuoteDraft, rule: dict, cat: Catalogue):
    p = rule.get("params", {})
    yrs = q.contract_years
    if yrs is None:
        return True, "Contract dates missing (see R-DATA-001).", {}, [], None
    allowed, tol = p.get("allowed_years", [1, 2, 3]), p.get("tolerance_years", 0.05)
    ok = any(abs(yrs - a) <= tol for a in allowed)
    ev = {"contract_years": yrs, "allowed_years": allowed}
    if not ok:
        return False, f"Contract duration {yrs:.2f} years is outside the standard {allowed} years.", ev, [], None
    return True, f"Contract duration {yrs:.0f} year(s) is standard.", ev, [], None


@evaluator("R-SKU-001")
def _lifecycle(q: QuoteDraft, rule: dict, cat: Catalogue):
    p = rule.get("params", {})
    block, warn = set(p.get("blocker_statuses", [])), set(p.get("warning_statuses", []))
    hits = [l for l in q.lines if l.lifecycle_status in block | warn]
    if not hits:
        return True, "All SKUs are active.", {}, [], None
    sev = p.get("deprecated_severity", "Blocker") if any(l.lifecycle_status in block for l in hits) else None
    detail = ", ".join(f"{l.sku_id} ({l.lifecycle_status}" + (f" -> {l.successor_sku_id})" if l.successor_sku_id else ")")
                       for l in hits)
    ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "status": l.lifecycle_status,
                     "successor": l.successor_sku_id} for l in hits]}
    return False, f"Non-active SKU(s) on BOM: {detail}.", ev, [l.line_id for l in hits], sev


@evaluator("R-AAI-001")
def _auto_attach(q: QuoteDraft, rule: dict, cat: Catalogue):
    bad = [l for l in q.lines if l.is_auto_attached and not (l.auto_attach_rationale or "").strip()]
    if bad:
        ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "quantity": l.quantity,
                         "value_eur": round(l.total_acv, 2)} for l in bad]}
        return (False, f"{len(bad)} auto-attached AI unit(s) without rationale: "
                + ", ".join(l.sku_id for l in bad) + ".", ev, [l.line_id for l in bad], None)
    return True, "No unexplained auto-attached AI units.", {}, [], None


@evaluator("R-606-001")
def _ssp(q: QuoteDraft, rule: dict, cat: Catalogue):
    p = rule.get("params", {})
    models = set(p.get("license_models", []))
    need_overage = set(p.get("require_overage_rate_for", []))
    bad = []
    for l in q.lines:
        if l.license_model not in models:
            continue
        issues = []
        if not l.ssp_documented:
            issues.append("SSP missing")
        if l.license_model in need_overage and l.overage_rate in (None, 0):
            issues.append("overage rate missing")
        if issues:
            bad.append((l, issues))
    if bad:
        detail = ", ".join(f"{l.sku_id} ({' & '.join(i)})" for l, i in bad)
        ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "license_model": l.license_model, "issues": i}
                        for l, i in bad]}
        return False, f"ASC 606 evidence missing on {len(bad)} variable-consideration line(s): {detail}.", ev, [l.line_id for l, _ in bad], None
    return True, "SSP documented for all Consumption / Subscription+Overage lines.", {}, [], None


def _is_mixed(q: QuoteDraft) -> bool:
    models = {l.license_model for l in q.lines}
    return "Perpetual" in models and bool(models - {"Perpetual"})


@evaluator("R-606-002")
def _allocation(q: QuoteDraft, rule: dict, cat: Catalogue):
    if _is_mixed(q) and not q.attestations.revenue_allocation_schedule:
        return False, "Perpetual and cloud lines on the same BOM without a revenue allocation schedule.", {"mixed": True}, [], None
    return True, "No mixed-model allocation issue.", {"mixed": _is_mixed(q)}, [], None


@evaluator("R-OP-001")
def _maintenance(q: QuoteDraft, rule: dict, cat: Catalogue):
    mn = rule.get("params", {}).get("min_maintenance_pct", 18)
    rate = q.attestations.maintenance_rate_pct
    has_perp = any(l.license_model == "Perpetual" for l in q.lines)
    if has_perp and rate is not None and rate < mn:
        return False, f"Perpetual maintenance rate {rate:.0f}% below standard {mn}%.", {"rate": rate, "min": mn}, [], None
    return True, "Maintenance rate compliant or not applicable.", {}, [], None


@evaluator("R-OP-002")
def _bundle_path(q: QuoteDraft, rule: dict, cat: Catalogue):
    if _is_mixed(q) and q.attestations.commercialisation_path_approved is False:
        return False, "Perpetual + cloud bundle without an approved commercialisation path.", {}, [], None
    return True, "Commercialisation path compliant or not applicable.", {}, [], None


@evaluator("R-LIC-001")
def _license_strategy(q: QuoteDraft, rule: dict, cat: Catalogue):
    applies = rule.get("params", {}).get("applies_to_deal_types", ["New"])
    perp = [l for l in q.lines if l.license_model == "Perpetual"]
    if q.deal_type in applies and perp:
        ev = {"lines": [{"line_id": l.line_id, "sku_id": l.sku_id, "successor": l.successor_sku_id} for l in perp]}
        return False, f"{len(perp)} perpetual line(s) on new business; strategy targets 80% recurring.", ev, [l.line_id for l in perp], None
    return True, "License mix aligned with recurring strategy.", {}, [], None


@evaluator("R-SV-001")
def _sow(q: QuoteDraft, rule: dict, cat: Catalogue):
    a = q.attestations
    if a.has_fixed_fee_services and not a.sow_signed:
        return False, "Fixed-fee services included without a signed Statement of Work.", {}, [], None
    return True, "SoW requirement satisfied or not applicable.", {}, [], None


@evaluator("R-SV-002")
def _subcontractor(q: QuoteDraft, rule: dict, cat: Catalogue):
    if q.attestations.subcontractor_rate_within_ceiling is False:
        return False, "Subcontractor rate exceeds the approved geography ceiling.", {}, [], None
    return True, "Subcontractor rates compliant or not applicable.", {}, [], None


@evaluator("R-AB-001")
def _bypass(q: QuoteDraft, rule: dict, cat: Catalogue):
    kws = [k.lower() for k in rule.get("params", {}).get("keywords", [])]
    text = (q.submission_notes or "").lower()
    hit = [k for k in kws if k in text]
    if hit and not q.attestations.bypass_documentation_attached:
        return False, f"Submission notes reference an approval bypass ({', '.join(hit)}) without documentation.", {"keywords": hit}, [], None
    return True, "No undocumented bypass references.", {}, [], None


@evaluator("R-MCCA-001")
def _mcca(q: QuoteDraft, rule: dict, cat: Catalogue):
    if q.mcca_status == "Signed":
        return True, "MCCA signed.", {}, [], None
    if q.segment == "Corporate" and q.t_and_c_type == "Standard":
        return True, "Corporate customer on Standard T&C - standard MCCA terms apply automatically.", {}, [], None
    return (False, f"MCCA status is '{q.mcca_status}' for a {q.segment or 'unknown-segment'} customer on "
            f"{q.t_and_c_type} T&C - signed MCCA required.", {"mcca_status": q.mcca_status}, [], None)


@evaluator("R-TC-001")
def _tc(q: QuoteDraft, rule: dict, cat: Catalogue):
    nonstd = rule.get("params", {}).get("nonstandard_types", ["Custom"])
    if q.t_and_c_type in nonstd and not q.attestations.legal_signoff_nonstandard_tc:
        return False, f"{q.t_and_c_type} T&C without Legal sign-off.", {"t_and_c_type": q.t_and_c_type}, [], None
    return True, "T&C standard or Legal sign-off attached.", {}, [], None


# --------------------------------------------------------------------------------------------
# DoA routing / auto-approval (deterministic)
# --------------------------------------------------------------------------------------------
TIER_ORDER = ["Auto-approve", "First Approver", "MU CFO", "Board"]


def route_approval(q: QuoteDraft, results: list[RuleResult], rs: RuleSet, cat: Catalogue) -> ApprovalRouting:
    doa, auto = rs.spec.get("doa", {}), rs.spec.get("auto_approval", {})
    acv = q.acv
    reasons: list[str] = []

    blockers = [r for r in results if not r.passed and r.severity == "Blocker"]
    warnings = [r for r in results if not r.passed and r.severity == "Warning"]
    checks = {
        "no blocker": not blockers,
        "no warnings": auto.get("allow_warnings", False) or not warnings,
        f"ACV <= {_eur(auto.get('max_acv_eur', 0))}": acv <= auto.get("max_acv_eur", 0),
        f"segment in {auto.get('segments')}": q.segment in auto.get("segments", []),
        f"T&C in {auto.get('t_and_c_types')}": q.t_and_c_type in auto.get("t_and_c_types", []),
        "MCCA signed": (q.mcca_status == "Signed") or not auto.get("require_mcca_signed", True),
    }
    if auto.get("require_catalogue_only", True):
        checks["all SKUs pre-approved catalogue"] = bool(q.lines) and all(
            bool((cat.get(l.sku_id) or {}).get("pre_approved_config_eligible")) for l in q.lines)
    if auto.get("require_discount_within_band", True):
        def within(l):
            band = (cat.get(l.sku_id) or {}).get("pre_approved_discount_band_pct")
            return band is not None and l.discount_pct <= float(band) + 1e-9
        checks["discounts within pre-approved bands"] = bool(q.lines) and all(within(l) for l in q.lines)
    eligible = all(checks.values())

    if eligible:
        return ApprovalRouting(tier="Auto-approve", auto_approval_eligible=True,
                               reasons=["All auto-approval conditions met: " + "; ".join(checks)])
    reasons.append("Auto-approval not eligible: " + "; ".join(k for k, v in checks.items() if not v))

    tier = "First Approver"
    for t in doa.get("tiers", []):
        if acv >= t.get("min_acv_eur", 0):
            tier = t["tier"]
            break
    reasons.append(f"ACV {_eur(acv)} -> {tier} (DoA)")

    escalators = set(doa.get("escalate_to_mu_cfo_when", []))
    esc = []
    if "custom_tc" in escalators and q.t_and_c_type == "Custom":
        esc.append("custom T&C")
    if "discount_above_ceiling" in escalators and any(
            l.discount_pct > float((cat.get(l.sku_id) or {}).get("standard_discount_ceiling_pct") or 100) for l in q.lines):
        esc.append("discount above ceiling")
    if "perpetual_cloud_bundle" in escalators and _is_mixed(q):
        esc.append("perpetual + cloud bundle")
    if esc and TIER_ORDER.index(tier) < TIER_ORDER.index("MU CFO"):
        tier = "MU CFO"
        reasons.append("Escalated to MU CFO: " + ", ".join(esc))
    return ApprovalRouting(tier=tier, auto_approval_eligible=False, reasons=reasons)


# --------------------------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------------------------
def catalogue_subset(q: QuoteDraft, catalogue: Catalogue) -> dict[str, dict]:
    return {l.sku_id: catalogue[l.sku_id] for l in q.lines if l.sku_id in catalogue}


def evaluate(q: QuoteDraft, rs: RuleSet, catalogue: Catalogue) -> RuleReport:
    cat = catalogue_subset(q, catalogue)
    input_payload = {"quote": q.model_dump(mode="json", exclude={"field_sources"}), "catalogue": cat}
    input_sha = sha256_text(canonical_json(input_payload))

    results: list[RuleResult] = []
    for rule in rs.rules:
        fn = EVALUATORS.get(rule["id"])
        if fn is None or not rule.get("enabled", True):
            continue
        passed, msg, ev, line_ids, sev_override = fn(q, rule, cat)
        results.append(RuleResult(
            rule_id=rule["id"], dhi_code=rule.get("dhi_code"), name=rule["name"], category=rule["category"],
            severity=sev_override or rule["severity"], passed=passed, message=msg,
            remediation="" if passed else rule.get("remediation", ""), evidence=ev, line_ids=line_ids,
        ))
    routing = route_approval(q, results, rs, cat)
    report = RuleReport(quote_id=q.quote_id, ruleset_version=rs.version, ruleset_sha256=rs.sha256,
                        input_sha256=input_sha, results=results, routing=routing,
                        acv=q.acv, tcv=q.tcv, year1_acv=q.year1_acv)
    report.report_sha256 = sha256_text(canonical_json(report.model_dump(mode="json", exclude={"report_sha256"})))
    return report
