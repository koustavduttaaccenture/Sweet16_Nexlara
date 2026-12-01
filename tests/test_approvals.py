"""Submit -> routed approver inbox -> approve / reject, and the worklist status that follows."""
from datetime import date

import pytest

from nexlara.audit.store import AuditStore
from nexlara.config import get_settings
from nexlara.data.renewals import load_renewals
from nexlara.data.repo import get_repo
from nexlara.renewals.approvals import APPROVED, REJECTED, WAITING, all_submissions, decide, latest_by_opp, submit
from nexlara.renewals.approvers import OooWindow, load_approvers, resolve_active
from nexlara.renewals.next_action import derive_next_action
from nexlara.renewals.prefill import find_renewal, prefill_renewal
from nexlara.rules.service import RulesService

AS_OF = date(2025, 5, 1)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    store = AuditStore(tmp_path / "a.db")
    monkeypatch.setattr("nexlara.audit.store.get_store", lambda: store)
    repo, s = get_repo(), get_settings()
    ap = load_approvers(s.path(s.approvers_path))
    ids = {o.opp_id for o in load_renewals(repo, AS_OF).opps}
    return store, repo, ap, ids


def _submit(store, repo, ap, ooo=None):
    o = find_renewal(repo, "OPP-2025-00103", AS_OF)
    p = prefill_renewal(repo, o, ap, AS_OF)
    rep = RulesService().validate(p.draft)
    act = resolve_active(o.primary_approver, ap, AS_OF, ooo)
    run_id = store.create_run(kind="draft", title="t", deal_type="Renewal", actor_id="AE-012")
    sid = submit(store, run_id=run_id, actor="AE-012", opp_id=o.opp_id, draft=p.draft, report=rep,
                 current_arr=o.current_arr, active=act, note="please approve")
    return o, sid


def test_historical_submitted_renewal_is_in_an_inbox(env):
    store, repo, ap, ids = env
    subs = all_submissions(store, repo, ids, ap, AS_OF, {})
    hist = [s for s in subs if s.source == "d365"]
    assert hist and all(s.status == WAITING and s.approver_id for s in hist)


def test_submit_routes_to_secondary_when_primary_ooo_then_approve(env):
    store, repo, ap, ids = env
    o = find_renewal(repo, "OPP-2025-00103", AS_OF)
    ooo = {o.primary_approver: OooWindow(True, date(2025, 4, 28), date(2025, 5, 9))}
    o, sid = _submit(store, repo, ap, ooo)
    sub = next(s for s in all_submissions(store, repo, ids, ap, AS_OF, {}) if s.sub_id == sid)
    assert sub.approver_id == ap[o.primary_approver].secondary_approver_id and "primary OOO" in sub.routing_reason
    clean = RulesService().validate(sub.snapshot)
    with pytest.raises(PermissionError):  # prefilled draft still has blockers -> cannot be approved
        decide(store, sub, approver_id=sub.approver_id, approver_role="First Approver", decision=APPROVED,
               rationale="ok", report=clean)
    with pytest.raises(ValueError):
        decide(store, sub, approver_id=sub.approver_id, approver_role="First Approver", decision=REJECTED,
               rationale=" ", report=clean)
    dec = decide(store, sub, approver_id=sub.approver_id, approver_role="First Approver", decision=REJECTED,
                 rationale="attach the SSP schedule", report=clean)
    assert dec.startswith("dec_")
    latest = latest_by_opp(all_submissions(store, repo, ids, ap, AS_OF, {}))[o.opp_id]
    assert latest.status == REJECTED and latest.decision_rationale == "attach the SSP schedule"
    assert derive_next_action(o.stage, "Rejected").action_type == "continue_requote"
    assert store.verify_all()["approval_decisions"][0] and store.verify_all()["submissions"][0]


def test_no_prior_quote_routes_to_nobody_until_the_ae_picks_and_resubmits(env):
    from nexlara.renewals.approvals import superseded
    from nexlara.renewals.approvers import available_approvers, chosen_by_ae

    store, repo, ap, ids = env
    o = find_renewal(repo, "OPP-2025-00002", AS_OF)
    assert o.primary_approver is None
    routed = resolve_active(o.primary_approver, ap, AS_OF)
    assert routed.approver_id is None
    p = prefill_renewal(repo, o, ap, AS_OF)
    rep = RulesService().validate(p.draft)
    run_id = store.create_run(kind="draft", title="t", deal_type="Renewal", actor_id="AE-012")
    kw = dict(run_id=run_id, actor="AE-012", opp_id=o.opp_id, draft=p.draft, report=rep, current_arr=o.current_arr,
              note="")
    orphan = submit(store, active=routed, **kw)  # what the app used to do

    pool = available_approvers(ap, AS_OF, {"APPR-001": OooWindow(True, None, None)})
    assert pool and "APPR-001" not in [a.approver_id for a in pool]
    act = chosen_by_ae(pool[0], routed)
    assert act.approver_id == pool[0].approver_id and act.reason.startswith("chosen by AE: no primary approver")
    sid = submit(store, active=act, **kw)

    subs = all_submissions(store, repo, ids, ap, AS_OF, {})
    assert superseded(subs) == {orphan}
    assert latest_by_opp(subs)[o.opp_id].sub_id == sid
