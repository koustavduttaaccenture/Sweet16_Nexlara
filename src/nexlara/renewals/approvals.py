"""Approval flow for renewal quotes: AE submits (HITL gate 2) -> routed approver decides.

Append-only: a submission is a ``submissions`` row (routed to the approver active on the submission date);
each approver decision is an ``approval_decisions`` row whose id is the ``dec_`` decision event id.
Historical D365 quotes with status "Submitted" on renewal opportunities also appear in the inbox.
An approver cannot approve while open Blockers remain (the Rules Service decides validity).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from pydantic import BaseModel

from nexlara.agents.orchestrator import hitl_final_decision
from nexlara.audit.store import AuditStore, log_event, run_context
from nexlara.data.repo import D365Repository
from nexlara.ids import new_id
from nexlara.models import QuoteDraft, RuleReport
from nexlara.renewals.approvers import ActiveApprover, Approver, OooWindow, resolve_active

WAITING, APPROVED, REJECTED = "waiting", "approved", "rejected"
# Approver identities beyond config/approvers.csv (First Approver tier only there). ASSUMED placeholders.
EXTRA_APPROVERS = {"MUCFO-001": ("MU CFO 01", "MU CFO"), "BOARD-001": ("Board approver 01", "Board")}


class Submission(BaseModel):
    sub_id: str
    opp_id: str
    draft_id: str | None
    run_id: str | None
    source: str
    account_name: str | None
    acv: float | None
    current_arr: float | None
    tier: str | None
    primary_approver: str | None
    approver_id: str | None
    routing_reason: str | None
    open_blockers: list[str]
    snapshot: QuoteDraft
    note: str | None
    submitted_by: str | None
    created_at: str
    status: str = WAITING
    decided_by: str | None = None
    decision_rationale: str | None = None
    decided_at: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def submit(store: AuditStore, *, run_id: str, actor: str, opp_id: str, draft: QuoteDraft, report: RuleReport,
           current_arr: float | None, active: ActiveApprover, note: str) -> str:
    """AE submit: audited final decision (+ mock CPQ export) and a routed submissions row."""
    hitl_final_decision(run_id, actor, draft, report, "submit", note)
    sub_id = new_id("submission")
    with run_context(run_id, actor):
        log_event("decision", f"ROUTE {sub_id} to {active.approver_id or 'nobody'}", agent="LaneRouter",
                  payload={"sub_id": sub_id, "tier": report.routing.tier, "primary": active.primary_id,
                           "approver_id": active.approver_id, "switched": active.switched,
                           "blocker": active.blocker, "actor_type": "system"},
                  rationale=active.reason or "primary approver available")
    store.append("submissions", sub_id=sub_id, opp_id=opp_id, draft_id=draft.quote_id, run_id=run_id, source="app",
                 account_name=draft.account_name, acv=draft.acv, current_arr=current_arr, tier=report.routing.tier,
                 primary_approver=active.primary_id, approver_id=active.approver_id, routing_reason=active.reason,
                 open_blockers_json=json.dumps([b.rule_id for b in report.blockers]),
                 snapshot_json=draft.model_dump_json(), note=note, submitted_by=actor, created_at=_now())
    return sub_id


def _historical(repo: D365Repository, renewal_opp_ids: set[str], approvers: dict[str, Approver], on,
                ooo: dict[str, OooWindow]) -> list[Submission]:
    q = repo.quotes
    out = []
    for r in q[(q.quote_status == "Submitted") & q.opp_id.isin(renewal_opp_ids)].to_dict("records"):
        snap = repo.historical_quote(r["quote_id"])
        act = resolve_active(r.get("first_approver_id"), approvers, on, ooo)
        risk = repo.get_renewal_risk(snap.account_name) or {}
        out.append(Submission(sub_id=r["quote_id"], opp_id=r["opp_id"], draft_id=r["quote_id"], run_id=None,
                              source="d365", account_name=snap.account_name, acv=snap.acv,
                              current_arr=risk.get("current_arr_eur"), tier=None,
                              primary_approver=r.get("first_approver_id"), approver_id=act.approver_id,
                              routing_reason=act.reason, open_blockers=[], snapshot=snap,
                              note="Submitted in D365 CPQ (historical record)", submitted_by=None,
                              created_at=str(r.get("submission_date") or "")))
    return out


def all_submissions(store: AuditStore, repo: D365Repository, renewal_opp_ids: set[str],
                    approvers: dict[str, Approver], on, ooo: dict[str, OooWindow]) -> list[Submission]:
    """App submissions + historical submitted renewal quotes, each with its latest decision applied."""
    subs = _historical(repo, renewal_opp_ids, approvers, on, ooo)
    for r in store.table_rows("submissions"):
        subs.append(Submission(sub_id=r["sub_id"], opp_id=r["opp_id"], draft_id=r["draft_id"], run_id=r["run_id"],
                               source=r["source"], account_name=r["account_name"], acv=r["acv"],
                               current_arr=r["current_arr"], tier=r["tier"], primary_approver=r["primary_approver"],
                               approver_id=r["approver_id"], routing_reason=r["routing_reason"],
                               open_blockers=json.loads(r["open_blockers_json"] or "[]"),
                               snapshot=QuoteDraft.model_validate_json(r["snapshot_json"]), note=r["note"],
                               submitted_by=r["submitted_by"], created_at=r["created_at"]))
    by_id = {s.sub_id: s for s in subs}
    for d in store.table_rows("approval_decisions"):  # oldest first: the latest decision wins
        s = by_id.get(d["sub_id"])
        if s:
            s.status, s.decided_by, s.decision_rationale, s.decided_at = (
                d["decision"], d["approver_id"], d["rationale"], d["created_at"])
    return subs


def latest_by_opp(subs: list[Submission]) -> dict[str, Submission]:
    """Most recent submission per opportunity (app submissions are newer than historical ones)."""
    out: dict[str, Submission] = {}
    for s in sorted(subs, key=lambda s: (s.source == "app", s.created_at, s.sub_id)):
        out[s.opp_id] = s
    return out


def superseded(subs: list[Submission]) -> set[str]:
    """App submissions replaced by a newer app submission on the same opportunity (e.g. a resubmit of one that
    was routed to nobody). They stay in the append-only table but no longer wait in any inbox."""
    newest: dict[str, Submission] = {}
    for s in sorted((s for s in subs if s.source == "app"), key=lambda s: (s.created_at, s.sub_id)):
        newest[s.opp_id] = s
    return {s.sub_id for s in subs if s.source == "app" and newest[s.opp_id].sub_id != s.sub_id}


QUOTE_STATUS = {WAITING: "Submitted", APPROVED: "Approved", REJECTED: "Rejected"}


def decide(store: AuditStore, sub: Submission, *, approver_id: str, approver_role: str, decision: str,
           rationale: str, report: RuleReport) -> str:
    """Approver decision. Returns the dec_ id. Approve is refused while open Blockers remain."""
    if decision not in (APPROVED, REJECTED):
        raise ValueError(decision)
    if decision == REJECTED and not rationale.strip():
        raise ValueError("A rejection needs a reason the AE can act on.")
    if decision == APPROVED and report.blockers:
        raise PermissionError("Open Blockers: " + ", ".join(b.rule_id for b in report.blockers))
    run_id = sub.run_id or store.create_run(kind="hitl", title=f"Approval of {sub.sub_id}", quote_id=sub.draft_id,
                                            deal_type="Renewal", actor_id=approver_id)
    with run_context(run_id, approver_id):
        dec_id = log_event("decision", f"APPROVER {decision.upper()} {sub.sub_id}", agent="Approver",
                           payload={"sub_id": sub.sub_id, "opp_id": sub.opp_id, "approver_role": approver_role,
                                    "report_sha256": report.report_sha256, "actor_type": "approver"},
                           rationale=rationale or None)
    store.append("approval_decisions", dec_id=dec_id, sub_id=sub.sub_id, approver_id=approver_id,
                 approver_role=approver_role, decision=decision, rationale=rationale, created_at=_now())
    return dec_id
