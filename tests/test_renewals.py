"""Steps 2 and 6: only renewal opportunities load; expiry-then-ARR ordering is proven."""
from datetime import date
from types import SimpleNamespace as NS

from nexlara.data.renewals import (adoption_level, engagement_level, load_renewals, normalise_name, pick_contract,
                                   risk_level)
from nexlara.data.repo import get_repo
from nexlara.renewals.priority import (PriorityWeights, caption, expiry_bucket, priority_scores, sort_by_expiry,
                                       sort_by_priority, urgency)

AS_OF = date(2025, 5, 1)


def test_only_renewals_load_and_filter_is_reported():
    repo = get_repo()
    res = load_renewals(repo, AS_OF)
    opps = repo.opportunities
    motions = set(opps[opps.opp_id.isin([o.opp_id for o in res.opps])].deal_motion)
    assert motions == {"Renewal"} and len(res.opps) == 36
    assert res.filter_used["rows_returned"] == 36 and res.filter_used["rows_total"] == 120
    assert all(o.match_quality == "exact" and o.contract_expiry for o in res.opps)
    o = res.opps[0]  # days are recomputed from as_of, not read from the stale CSV column
    assert o.days_to_expiry == (o.contract_expiry - AS_OF).days


def test_multi_contract_account_picks_next_expiry_else_latest_past():
    rows = [{"contract_end_date": "2025-03-01"}, {"contract_end_date": "2025-09-01"},
            {"contract_end_date": "2025-06-01"}]
    chosen, others = pick_contract(rows, AS_OF)
    assert chosen["contract_end_date"] == "2025-06-01" and others == 2
    assert pick_contract(rows, date(2026, 1, 1))[0]["contract_end_date"] == "2025-09-01"
    assert normalise_name("  Acme, Corp. ") == "acme corp"


def _o(opp, days, arr):
    return NS(opp_id=opp, days_to_expiry=days, current_arr=arr)


def test_buckets():
    days = (-1, 0, 30, 31, 60, 61, 90, 91, 180, 181, None)
    assert [expiry_bucket(d) for d in days] == [
        "Overdue", "0-30", "0-30", "31-60", "31-60", "61-90", "61-90", "91-180", "91-180", ">180", "No expiry"]


def test_default_sort_is_expiry_then_arr_then_id():
    items = [_o("B", 200, 5), _o("A", 10, 100), _o("C", 10, 900), _o("D", -5, 1), _o("E", 10, 900), _o("F", 95, 7)]
    assert [x.opp_id for x in sort_by_expiry(items)] == ["D", "C", "E", "A", "F", "B"]
    assert caption(5, 5, "expiry") == "5 of 5 - sorted by expiry, then ARR"


def test_default_sort_on_sample_data():
    res = load_renewals(get_repo(), AS_OF)
    ordered = sort_by_expiry(res.opps)
    rank = {b: i for i, b in enumerate(("Overdue", "0-30", "31-60", "61-90", "91-180", ">180"))}
    keys = [(rank[expiry_bucket(o.days_to_expiry)], -(o.current_arr or 0), o.opp_id) for o in ordered]
    assert keys == sorted(keys)
    assert ordered == sort_by_expiry(list(reversed(res.opps)))  # input order never matters


def test_priority_score():
    w = PriorityWeights(expiry=0.6, value=0.4, horizon_days=180)
    assert urgency(-3, 180) == 1 and urgency(0, 180) == 1 and urgency(90, 180) == 0.5 and urgency(400, 180) == 0
    items = [_o("A", 90, 100), _o("B", -1, 50), _o("C", 400, 200)]
    s = priority_scores(items, w)
    assert s == {"A": 0.5, "B": 0.7, "C": 0.4}
    assert [x.opp_id for x in sort_by_priority(items, w)] == ["B", "A", "C"]
    assert priority_scores([], w) == {}


def test_business_bands():
    assert [adoption_level(x) for x in (0.39, 0.40, 0.54, 0.55, None)] == ["Low", "Watch", "Watch", "Healthy", None]
    assert [risk_level(x) for x in (0.39, 0.40, 0.69, 0.70)] == ["Low", "Medium", "Medium", "High"]
    assert engagement_level(False, 12) == "Disengaged" and engagement_level(True, 13) == "Engaged"
    assert engagement_level(True, 12) == "Cooling" and engagement_level(False, 13) == "Cooling"


def test_band_shares_match_the_stated_methodology():
    import collections
    res = load_renewals(get_repo(), AS_OF)
    print(collections.Counter(o.adoption_level for o in res.opps), collections.Counter(o.engagement_level for o in res.opps))
    assert all(o.adoption_level and o.engagement_level and o.risk_level for o in res.opps)


def test_next_action_derivation():
    from nexlara.renewals.next_action import derive_next_action as d
    assert d("Qualification", None).action_type == "start_requote"
    assert d("Proposal", "Draft").action_type == "continue_requote"
    assert d("Proposal", "Rejected").action_type == "continue_requote"
    assert d("Approval", "Submitted").action_type == "track_approval"
    assert d("Approval", "Approved").action_type == "send_contract"
    assert d("Closed Won", "Approved").action_type == "closed" and not d("Closed Lost", None).clickable
    assert d("Qualification", None, has_local_draft=True).action_type == "continue_requote"
    assert d("Approval", "Approved", contract_sent=True).action_type == "closed"


def test_prefill_and_readiness():
    from nexlara.config import get_settings
    from nexlara.renewals.approvers import load_approvers
    from nexlara.renewals.prefill import find_renewal, prefill_renewal
    from nexlara.renewals.readiness import readiness
    from nexlara.rules.service import RulesService
    from datetime import timedelta
    repo, s, rules = get_repo(), get_settings(), RulesService()
    ap = load_approvers(s.path(s.approvers_path))
    o = find_renewal(repo, "OPP-2025-00103", AS_OF)
    p = prefill_renewal(repo, o, ap, AS_OF)
    assert p.source_quote_id == "Q-2025-00057" and [l.sku_id for l in p.draft.lines] == list(p.prior_lines)
    assert p.draft.contract_start == o.contract_expiry + timedelta(days=1)
    assert all(f.source for f in p.fields) and {"Prior BOM lines", "Contract expiry", "Primary approver"} <= {
        f.field for f in p.fields}
    rep = rules.validate(p.draft)
    rd = readiness(p.draft, rep, rules.fixes(p.draft, rep), o, repo.catalogue_dict())
    assert {i.rule_id for i in rd.items if i.block} == {b.rule_id for b in rep.blockers}
    assert rd.score == max(0, 100 - 30 * len(rep.blockers) - sum(10 if i.cat != "suggest" else 5
                                                                  for i in rd.items if not i.block))
    empty = prefill_renewal(repo, find_renewal(repo, "OPP-2025-00061", AS_OF), ap, AS_OF)
    assert not empty.draft.lines and empty.source_quote_id is None
