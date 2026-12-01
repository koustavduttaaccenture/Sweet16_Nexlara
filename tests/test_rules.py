
import pytest


from nexlara.agents.drafting import DraftRequest, LineRequest, build_quote_draft
from nexlara.data.repo import get_repo
from nexlara.rules.engine import evaluate, list_versions, load_ruleset
from nexlara.rules.service import RulesService


@pytest.fixture(scope="module")
def repo():
    return get_repo()


@pytest.fixture(scope="module")
def cat(repo):
    return repo.catalogue_dict()


def failed(report):
    return {r.rule_id for r in report.failures}


def test_versions_available():
    assert {"1.0.0", "1.1.0"} <= set(list_versions())
    assert load_ruleset("1.0.0").sha256 != load_ruleset("1.1.0").sha256


def test_determinism(repo, cat):
    rs = load_ruleset("1.1.0")
    for qid in repo.quotes.quote_id[:20]:
        a = evaluate(repo.historical_quote(qid), rs, cat)
        b = evaluate(repo.historical_quote(qid), rs, cat)
        assert a.report_sha256 == b.report_sha256
        assert a.input_sha256 == b.input_sha256


def test_lep_golden(repo, cat):
    """Every BOM line flagged is_lep_compliant=False in the source data must trip R-LEP-001."""
    rs = load_ruleset("1.1.0")
    bom = repo.t["bom"]
    for qid in bom[~bom.is_lep_compliant].quote_id.unique():
        assert "R-LEP-001" in failed(evaluate(repo.historical_quote(qid), rs, cat)), qid
    for qid in set(bom.quote_id) - set(bom[~bom.is_lep_compliant].quote_id):
        assert "R-LEP-001" not in failed(evaluate(repo.historical_quote(qid), rs, cat)), qid


def test_ssp_golden(repo, cat):
    rs = load_ruleset("1.1.0")
    bom = repo.t["bom"]
    bad = bom[bom.license_model.isin(["Consumption", "Subscription+Overage"]) & ~bom.ssp_documented]
    for qid in bad.quote_id.unique():
        assert "R-606-001" in failed(evaluate(repo.historical_quote(qid), rs, cat)), qid


def test_missing_mcca_golden(repo, cat):
    rs = load_ruleset("1.1.0")
    q = repo.quotes
    for qid in q[(q.rejection_reason_code == "MISSING_MCCA") & (q.mcca_status != "Signed")].quote_id:
        assert "R-MCCA-001" in failed(evaluate(repo.historical_quote(qid), rs, cat)), qid


def test_phasing_versions_differ(repo, cat):
    """v1.0.0 (literal brief) fails flat multi-year deals; v1.1.0 (annualised) does not."""
    req = DraftRequest(opp_id="OPP-2025-00004", term_years=3, mcca_status="Signed",
                       lines=[LineRequest(sku_id="NX-HCM-EC-USR", quantity=500)])
    q = build_quote_draft(req, repo, "T-PHS")
    assert "R-PHS-001" in failed(evaluate(q, load_ruleset("1.0.0"), cat))
    assert "R-PHS-001" not in failed(evaluate(q, load_ruleset("1.1.0"), cat))
    q.ramp_pct = [30, 100, 100]
    from nexlara.agents.drafting import recompute
    assert "R-PHS-001" in failed(evaluate(recompute(q), load_ruleset("1.1.0"), cat))


def test_catalogue_corporate_deal_auto_approves(repo, cat):
    req = DraftRequest(opp_id="OPP-2025-00004", term_years=1, mcca_status="Signed",
                       lines=[LineRequest(sku_id="NX-HCM-EC-USR", quantity=500),
                              LineRequest(sku_id="NX-SUP-STD", quantity=1)])
    q = build_quote_draft(req, repo, "T-AUTO")
    rep = evaluate(q, load_ruleset("1.1.0"), cat)
    assert rep.verdict == "PASS" and rep.routing.tier == "Auto-approve", rep.routing.reasons


def test_auto_attach_and_fix_loop(repo):
    rs = RulesService("1.1.0")
    req = DraftRequest(opp_id="OPP-2025-00003", term_years=3, mcca_status="Signed",
                       lines=[LineRequest(sku_id="NX-ERP-FI-TNT", quantity=3, discount_pct=55),
                              LineRequest(sku_id="NX-HCM-EC-USR", quantity=2000)])
    q = build_quote_draft(req, repo, "T-FIX")
    assert any(l.is_auto_attached for l in q.lines)
    rep = rs.validate(q)
    assert {"R-LEP-001", "R-AAI-001"} <= failed(rep)
    fixed, fixed_rep, applied = rs.simulate_minimal_fixes(q, log=False)
    assert fixed_rep.verdict == "PASS" and not fixed_rep.failures
    assert all(l.net_price >= l.lep - 0.01 for l in fixed.lines)


def test_renewal_preload_and_routing(repo):
    from nexlara.models import deal_type_for
    assert deal_type_for("Renewal") == deal_type_for("Restructure") == "Renewal"
    assert deal_type_for("Upsell") == "New"
    q = build_quote_draft(DraftRequest(opp_id="OPP-2025-00118"), repo, "T-REN")
    assert q.deal_type == "Renewal" and q.lines and q.field_sources.get("lines") == "d365"
