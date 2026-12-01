"""Business answers from the stakeholder Q&A (docs-oryginal/business-answers.md) encoded in ruleset v1.3.0.
Decision ids refer to docs/business-decisions.md. v1.2.0-only behaviour is kept as backward-compatibility tests."""
from datetime import date

import pytest

from nexlara.agents.drafting import DraftRequest, LineRequest, build_quote_draft, recompute
from nexlara.agents.orchestrator import (hitl_amend_after_approval, hitl_final_decision, hitl_review_auto_approval,
                                         hitl_waive_blocker)
from nexlara.audit.store import get_store
from nexlara.data.repo import get_repo
from nexlara.models import PreviousContract, Waiver
from nexlara.rules.engine import classify_amendment, evaluate, load_ruleset
from nexlara.rules.service import RulesService

V = "1.3.0"
V12 = "1.2.0"


@pytest.fixture(scope="module")
def repo():
    return get_repo()


@pytest.fixture(scope="module")
def cat(repo):
    return repo.catalogue_dict()


@pytest.fixture(scope="module")
def rs():
    return load_ruleset(V)


@pytest.fixture(scope="module")
def rs12():
    return load_ruleset(V12)


def failed(report):
    return {r.rule_id for r in report.failures}


def corporate_catalogue_quote(repo, qid="T-BIZ"):
    req = DraftRequest(opp_id="OPP-2025-00004", term_years=1, mcca_status="Signed",
                       lines=[LineRequest(sku_id="NX-HCM-EC-USR", quantity=500),
                              LineRequest(sku_id="NX-SUP-STD", quantity=1)])
    return build_quote_draft(req, repo, qid)


def test_v130_is_default_and_deterministic(repo, cat, rs):
    assert load_ruleset().version == V
    for qid in repo.quotes.quote_id[:20]:
        a, b = evaluate(repo.historical_quote(qid), rs, cat), evaluate(repo.historical_quote(qid), rs, cat)
        assert a.report_sha256 == b.report_sha256


def test_auto_approval_is_shadow_until_cfo_signoff(repo, cat, rs):
    """D1: eligible quotes are NOT auto-approved; they still go to the DoA tier (CFO has not signed off)."""
    rep = evaluate(corporate_catalogue_quote(repo), rs, cat)
    assert rep.verdict == "PASS"
    assert rep.routing.auto_approval_eligible and rep.routing.auto_approval_mode == "shadow"
    assert rep.routing.tier == "First Approver"
    assert any("SHADOW" in r for r in rep.routing.reasons)


def test_auto_approval_value_threshold(repo, cat, rs):
    """D2: a value threshold applies (EUR 250k is a team assumption, no stakeholder number)."""
    q = corporate_catalogue_quote(repo)
    q.lines[0].quantity = 5000  # ~EUR 350k ACV
    q = recompute(q)
    assert q.acv > 250_000
    assert not evaluate(q, rs, cat).routing.auto_approval_eligible


def test_v130_drops_unsourced_human_review_triggers(repo, cat, rs):
    """D3: only a waived Blocker forces a person; risk / term / overage triggers are no longer business-sourced."""
    q = corporate_catalogue_quote(repo)
    q.renewal_risk_score = 0.9
    ren = q.model_copy(update={"deal_type": "Renewal", "deal_motion": "Renewal",
                               "previous_contract": PreviousContract(quote_id="X", term_years=3,
                                                                     license_models=["Subscription"])})
    for quote in (q, ren, ren.model_copy(update={"previous_contract": None})):
        rep = evaluate(quote, rs, cat)
        assert rep.routing.human_review_triggers == []
        assert rep.routing.auto_approval_eligible and rep.routing.auto_approval_mode == "shadow"


def test_v130_renewals_share_the_corporate_catalogue_track(repo, cat, rs):
    """D4: no separate renewal track; Enterprise renewals go through the DoA chain."""
    q = corporate_catalogue_quote(repo)
    ent = q.model_copy(update={"deal_type": "Renewal", "deal_motion": "Renewal", "segment": "Enterprise"})
    rep = evaluate(ent, rs, cat)
    assert not rep.routing.auto_approval_eligible
    assert any("segment" in r for r in rep.routing.reasons)


def test_v120_human_review_triggers_still_supported(repo, cat, rs12):
    """Backward compatibility: v1.2.0 triggers (high-risk, term/billing change, uncapped overage, consumption)."""
    rs = rs12
    q = corporate_catalogue_quote(repo)
    q.renewal_risk_score = 0.8
    rep = evaluate(q, rs, cat)
    assert not rep.routing.auto_approval_eligible
    assert any("high-risk" in t for t in rep.routing.human_review_triggers)

    ren = q.model_copy(update={"deal_type": "Renewal", "deal_motion": "Renewal", "renewal_risk_score": 0.1,
                               "previous_contract": PreviousContract(quote_id="X", term_years=3,
                                                                     license_models=["Subscription"])})
    trig = evaluate(ren, rs, cat).routing.human_review_triggers
    assert any("contract length" in t for t in trig)

    ren_unknown = ren.model_copy(update={"previous_contract": None})
    assert any("unknown" in t for t in evaluate(ren_unknown, rs, cat).routing.human_review_triggers)

    ovg = ren.model_copy(deep=True)
    ovg.lines.append(ovg.lines[0].model_copy(update={"line_id": "L099", "license_model": "Subscription+Overage"}))
    ovg.lines.append(ovg.lines[0].model_copy(update={"line_id": "L098", "license_model": "Consumption"}))
    trig = evaluate(ovg, rs, cat).routing.human_review_triggers
    assert "uncapped overage" in trig and "consumption renewal" in trig


def test_asc606_variable_consideration_and_ssp(repo, cat, rs):
    """D5/D6: SSP is a gap not an exemption; overage/usage needs a constrained VC estimate (human evidence)."""
    req = DraftRequest(opp_id="OPP-2025-00004", term_years=1, mcca_status="Signed",
                       lines=[LineRequest(sku_id="NX-AI-PRED-USR", quantity=100)])  # Subscription+Overage, SSP published
    q = build_quote_draft(req, repo, "T-606")
    rep = evaluate(q, rs, cat)
    assert "R-606-003" in failed(rep) and "R-606-001" not in failed(rep)
    q.attestations.variable_consideration_estimate = True
    assert "R-606-003" not in failed(evaluate(q, rs, cat))

    no_ssp = build_quote_draft(DraftRequest(opp_id="OPP-2025-00004", term_years=1, mcca_status="Signed",
                                            lines=[LineRequest(sku_id="NX-HCM-WF-USR", quantity=100)]), repo, "T-SSP")
    assert not no_ssp.lines[0].ssp_documented
    assert "R-606-001" in failed(evaluate(no_ssp, rs, cat))


def test_stale_price_is_caught_and_fixed(repo, cat, rs):
    """D10: a price that doesn't match the catalogue (stale Excel) is a DATA_ERROR Blocker caught before submit."""
    q = corporate_catalogue_quote(repo)
    q.lines[0] = q.lines[0].model_copy(update={"list_price": 80.0})
    rep = evaluate(q, rs, cat)
    assert "R-DATA-004" in failed(rep) and rep.verdict == "FAIL"
    svc = RulesService(V)
    fix = next(f for f in svc.fixes(q, rep) if f.rule_id == "R-DATA-004")
    assert "R-DATA-004" not in failed(svc.validate(svc.apply(q, fix)))


def test_pipeline_estimate_gap_is_info_only(repo, cat, rs):
    """D11: BOM is authoritative; a 3-5x CRM gap is reported (Info) but does not block."""
    q = corporate_catalogue_quote(repo)
    q.pipeline_estimated_acv = q.acv * 4
    rep = evaluate(q, rs, cat)
    r = next(x for x in rep.results if x.rule_id == "R-DATA-003")
    assert not r.passed and r.severity == "Info" and rep.verdict == "PASS"


def test_waiver_authority_and_documentation(repo, cat, rs):
    """D9: only an approver at the required tier, with actor + timestamp + rationale, can waive a Blocker."""
    q = corporate_catalogue_quote(repo)
    q.mcca_status, q.segment = "Not Signed", "Enterprise"  # R-MCCA-001 blocker
    assert "R-MCCA-001" in {b.rule_id for b in evaluate(q, rs, cat).blockers}

    ok = q.model_copy(update={"waivers": [Waiver(rule_id="R-MCCA-001", actor_id="APPR-010", actor_role="First Approver",
                                                 timestamp="2026-12-01T10:00:00Z", rationale="MCCA in final signature")]})
    rep = evaluate(ok, rs, cat)
    assert rep.verdict == "PASS" and [b.rule_id for b in rep.waived_blockers] == ["R-MCCA-001"]
    assert not rep.routing.auto_approval_eligible and "blocker waived by an approver" in rep.routing.human_review_triggers

    no_rationale = q.model_copy(update={"waivers": [ok.waivers[0].model_copy(update={"rationale": ""})]})
    assert evaluate(no_rationale, rs, cat).verdict == "FAIL"

    big = q.model_copy(deep=True)
    big.lines[0].quantity = 20000
    big = recompute(big)  # > EUR 1M ACV -> MU CFO tier; a First Approver has no authority
    big.waivers = ok.waivers
    assert evaluate(big, rs, cat).verdict == "FAIL"
    with pytest.raises(PermissionError):
        hitl_waive_blocker("RUN-test", "APPR-010", "First Approver", big, "R-MCCA-001", "please")
    waived, rep = hitl_waive_blocker("RUN-test", "MUCFO-001", "MU CFO", big, "R-MCCA-001", "Strategic logo")
    assert rep.verdict == "PASS" and waived.waivers[0].timestamp


def test_post_approval_changes(repo, rs, rs12):
    """D7: every new revision goes back into the chain - v1.3.0 has no administrative exemptions."""
    q = corporate_catalogue_quote(repo)
    admin = q.model_copy(update={"customer_contact": "jane@example.com", "account_name": q.account_name + " "})
    cls = classify_amendment(q, admin, rs)
    assert cls["requires_reapproval"] and cls["administrative"] == []
    assert not classify_amendment(q, admin, rs12)["requires_reapproval"]  # v1.2.0: typos/contacts were admin
    for change in ({"close_date": date(2030, 1, 1)}, {"t_and_c_type": "Custom"}, {"ramp_pct": [50.0]}):
        assert classify_amendment(q, q.model_copy(update=change), rs)["requires_reapproval"], change
    qty = q.model_copy(deep=True)
    qty.lines[0].quantity += 1
    assert classify_amendment(q, qty, rs)["material"] == ["lines"]

    store = get_store()
    run = store.create_run(kind="draft", title="amend", actor_id="AE-007")
    with pytest.raises(ValueError):
        hitl_amend_after_approval(run, "AE-007", q, {"customer_contact": "x"}, "")
    _, cls, rep = hitl_amend_after_approval(run, "AE-007", q, {"close_date": "2030-01-01"}, "customer moved signing")
    assert cls["requires_reapproval"] and rep is not None
    amend = [e for e in store.events(run) if e["name"].startswith("AMEND")]
    assert amend and amend[0]["actor_id"] == "AE-007" and amend[0]["rationale"] == "customer moved signing"


def test_auto_approval_audit_record_and_review(repo):
    """D8: every (shadow) auto-approval is an audited decision; a person can review it after the fact."""
    svc = RulesService(V)
    q = corporate_catalogue_quote(repo, "T-AUDIT")
    store = get_store()
    run = store.create_run(kind="draft", title="audit", quote_id=q.quote_id, actor_id="AE-007")
    rep = svc.validate(q)
    hitl_final_decision(run, "AE-007", q, rep, "submit", "standard catalogue deal")
    autos = [a for a in store.auto_approvals() if a["run_id"] == run]
    assert len(autos) == 1 and autos[0]["name"].startswith("AUTO-APPROVAL (shadow)") and autos[0]["rationale"]
    hitl_review_auto_approval(run, "GCF-001", autos[0]["event_id"], True, "checked BOM and SSP")
    reviewed = [a for a in store.auto_approvals() if a["run_id"] == run][0]
    assert reviewed["reviews"] and reviewed["reviews"][0]["actor_id"] == "GCF-001"


def test_replay_kpis_follow_business_definitions():
    from nexlara.evals.replay import kpis, replay_all

    k = kpis(replay_all("test", V).df)
    assert k["first_pass_reported_fy24"] == 0.54 and 0 <= k["first_pass_rate_per_opp"] <= 1
    assert k["approvals_per_revision"] >= k["mandated_per_revision"] > 0
    assert 0.4 <= k["ml_score_accuracy"] <= 0.5  # GCF: "right 45% of the time"
    assert k["approved_with_blockers"] == k["approved_with_blockers_bypass"] + k["approved_with_blockers_waived"]
