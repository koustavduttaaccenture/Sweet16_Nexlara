"""Historical replay: what would the assistant have said about each of the 85 historical quotes?

Deterministic part (fast, no LLM): rebuild each quote, run the Rules Service, compare with the historical
outcome, and compute the minimal fix plan + simulated result after fixes.
LLM part (on demand, cached): plain-language explanation of what must change, incl. approver comments.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass

import pandas as pd

from nexlara.agents import prompts
from nexlara.audit.middleware import AUDIT_MIDDLEWARE, CHAT_MIDDLEWARE
from nexlara.audit.store import get_store, log_event, run_context, span
from nexlara.config import get_settings
from nexlara.data.repo import get_repo
from nexlara.llm import make_chat_client
from nexlara.rules.engine import catalogue_subset, doa_tier, load_ruleset
from nexlara.rules.service import RulesService

CATEGORIES = {
    "caught": "Rejected - assistant would have caught it pre-submission",
    "gap": "Rejected - outside current rules (approver judgement)",
    "consistent_pass": "Approved - assistant agrees",
    "risk_waived": "Approved with blockers - documented waiver",
    "risk_waiver_undocumented": "Approved with blockers - flag waived without rationale",
    "risk_bypass": "Approved with blockers - never recorded as waived (bypass)",
    "pending_fail": "Open - assistant predicts rejection",
    "pending_pass": "Open - assistant predicts pass",
}


@dataclass
class ReplayResult:
    run_id: str
    ruleset_version: str
    df: pd.DataFrame
    details: dict  # quote_id -> dict(report, fixed_report, fixes, draft, fixed_draft)


RISK_CATEGORIES = ("risk_waived", "risk_waiver_undocumented", "risk_bypass")


def waiver_status(flags: pd.DataFrame, blockers) -> str:
    """GCF: a documented waiver (actor, timestamp, rationale) is legitimate; a blocker never recorded as waived on
    an approved quote is a bypass. Historical flags carry no actor, so rationale is the documentation test."""
    states = []
    for b in blockers:
        f = flags[(flags.flag_code == b.dhi_code) & (flags.status == "Waived")] if b.dhi_code else flags.iloc[0:0]
        if not len(f):
            return "risk_bypass"
        documented = f.mitigation_comment.notna().any() or f.approver_comment.notna().any()
        states.append(documented)
    return "risk_waived" if all(states) else "risk_waiver_undocumented"


def _categorise(status: str, verdict: str, flags: pd.DataFrame | None = None, blockers=()) -> str:
    if status == "Rejected":
        return "caught" if verdict == "FAIL" else "gap"
    if status == "Approved":
        if verdict == "PASS":
            return "consistent_pass"
        return waiver_status(flags if flags is not None else pd.DataFrame(
            columns=["flag_code", "status", "mitigation_comment", "approver_comment"]), blockers)
    return "pending_fail" if verdict == "FAIL" else "pending_pass"


def replay_all(actor_id: str = "system", ruleset_version: str | None = None) -> ReplayResult:
    repo, store = get_repo(), get_store()
    rules = RulesService(ruleset_version)
    rs = rules.ruleset
    code_map = {r["id"]: set(r.get("rejection_codes", [])) for r in rs.rules}
    run_id = store.create_run(kind="eval", title=f"Historical replay ({len(repo.quotes)} quotes) v{rs.version}",
                              actor_id=actor_id, model="none (deterministic)", ruleset_version=rs.version)
    rows, details = [], {}
    with run_context(run_id, actor_id):
        with span("agent_step", "EvalReplay", agent="EvalAgent",
                  payload={"ruleset_version": rs.version, "ruleset_sha256": rs.sha256}) as root:
            for qrow in repo.quotes.to_dict("records"):
                qid = qrow["quote_id"]
                with span("agent_step", f"replay {qid}", agent="EvalAgent") as sp:
                    q = repo.historical_quote(qid)
                    rep = rules.validate(q, reason="historical replay baseline")
                    fixed_q, fixed_rep, applied = rules.simulate_minimal_fixes(q)
                    status, code = qrow["quote_status"], qrow.get("rejection_reason_code")
                    code = None if pd.isna(code) else code
                    cat = _categorise(status, rep.verdict, repo.flags_for_quote(qid), rep.blockers)
                    tier, _ = doa_tier(q, rs, catalogue_subset(q, rules.catalogue))
                    approvals = qrow.get("approvals_count_this_version")
                    failed_ids = [f.rule_id for f in rep.failures]
                    matched = bool(code) and any(code in code_map.get(fid, set()) for fid in failed_ids)
                    days = qrow.get("days_in_approval")
                    row = {
                        "quote_id": qid, "opp_id": qrow["opp_id"], "version": qrow["quote_version"],
                        "deal_motion": qrow["deal_motion"], "deal_type": q.deal_type, "account": q.account_name,
                        "segment": q.segment, "historical_status": status, "rejection_reason": code,
                        "days_in_approval": None if pd.isna(days) else float(days),
                        "ml_score": None if pd.isna(qrow.get("ml_approval_score")) else qrow.get("ml_approval_score"),
                        "assistant_verdict": rep.verdict, "category": cat,
                        "blockers": ", ".join(b.rule_id for b in rep.blockers),
                        "warnings": ", ".join(w.rule_id for w in rep.warnings),
                        "root_cause_matched": matched if code else None,
                        "fixes_needed": len(applied), "auto_fixes": sum(f.kind == "auto" for f in applied),
                        "ae_actions": sum(f.kind == "ae_action" for f in applied),
                        "verdict_after_fixes": fixed_rep.verdict, "tier_after_fixes": fixed_rep.routing.tier,
                        "auto_approval_after_fixes": fixed_rep.routing.auto_approval_eligible,
                        "acv": rep.acv,
                        "auto_approval_eligible": rep.routing.auto_approval_eligible,
                        "human_review_triggers": "; ".join(rep.routing.human_review_triggers),
                        "doa_tier": tier,
                        "approvals_count": None if pd.isna(approvals) else int(approvals),
                        "doa_required_approvals": int((rs.spec.get("doa", {}).get("required_approvals") or {})
                                                      .get(tier, 1)),
                    }
                    rows.append(row)
                    details[qid] = {"draft": q, "report": rep, "fixed_draft": fixed_q, "fixed_report": fixed_rep,
                                    "fixes": applied}
                    sp.set(**{k: row[k] for k in ("historical_status", "rejection_reason", "assistant_verdict",
                                                  "category", "root_cause_matched", "fixes_needed",
                                                  "verdict_after_fixes")})
            df = pd.DataFrame(rows)
            root.set(summary=kpis(df))
    return ReplayResult(run_id=run_id, ruleset_version=rs.version, df=df, details=details)


def first_pass(df: pd.DataFrame) -> dict:
    """Our first-pass definition (agreed with GCF to state explicitly): per opportunity, the FIRST DECIDED
    submission (lowest version that was Approved or Rejected). Excluded: drafts, quotes still in approval, and
    opportunities without any decided quote. Shown next to the GCF-reported FY24 figure (whole book)."""
    decided = df[df.historical_status.isin(["Approved", "Rejected"])]
    first = decided.sort_values("version").groupby("opp_id", as_index=False).first()
    return {"first_pass_rate_per_opp": round(float((first.historical_status == "Approved").mean()), 3)
            if len(first) else None,
            "first_pass_opportunities": int(len(first)),
            "first_pass_excluded_quotes": int(len(df) - len(decided)),
            "first_pass_reported_fy24": 0.54}


def approvals_per_revision(df: pd.DataFrame) -> dict:
    """Approvals per decided revision vs the DoA-mandated number for its tier; the excess is habit, not mandate.
    Benchmark: industry median 1.3, top quartile 1.0."""
    d = df[df.historical_status.isin(["Approved", "Rejected"]) & df.approvals_count.notna()]
    if not len(d):
        return {"approvals_per_revision": None, "mandated_per_revision": None, "habit_share": None}
    actual, mandated = d.approvals_count.astype(float), d.doa_required_approvals.astype(float)
    excess = (actual - mandated).clip(lower=0).sum()
    return {"approvals_per_revision": round(float(actual.mean()), 2),
            "mandated_per_revision": round(float(mandated.mean()), 2),
            "habit_share": round(float(excess / actual.sum()), 3) if actual.sum() else None,
            "approvals_benchmark_median": 1.3, "approvals_benchmark_top_quartile": 1.0}


def ml_score_accuracy(df: pd.DataFrame, threshold: float = 0.5) -> float | None:
    """Advisory ML score (GCF: not to be built on). Share of decided quotes where score>=threshold matches outcome."""
    d = df[df.historical_status.isin(["Approved", "Rejected"]) & df.ml_score.notna()]
    if not len(d):
        return None
    return round(float(((d.ml_score.astype(float) >= threshold) == (d.historical_status == "Approved")).mean()), 3)


def kpis(df: pd.DataFrame) -> dict:
    decided = df[df.historical_status.isin(["Approved", "Rejected"])]
    rejected = df[df.historical_status == "Rejected"]
    approved = df[df.historical_status == "Approved"]
    caught = rejected[rejected.category == "caught"]
    caught_fixable = caught[caught.verdict_after_fixes == "PASS"]
    v1 = decided[decided.version == 1]
    hist_fp = (v1.historical_status == "Approved").mean() if len(v1) else float("nan")
    hist_approval = (decided.historical_status == "Approved").mean() if len(decided) else float("nan")
    projected = (len(approved) + len(caught_fixable)) / len(decided) if len(decided) else float("nan")
    with_code = rejected[rejected.rejection_reason.notna()]
    return {
        "quotes": int(len(df)),
        "decided": int(len(decided)),
        "historical_approval_rate": round(float(hist_approval), 3),
        "historical_first_pass_rate_v1": round(float(hist_fp), 3),
        "rejections": int(len(rejected)),
        "rejections_caught_pre_submission": int(len(caught)),
        "caught_rate": round(len(caught) / len(rejected), 3) if len(rejected) else None,
        "root_cause_match_rate": round(float(with_code.root_cause_matched.fillna(False).astype(bool).mean()), 3)
        if len(with_code) else None,
        "caught_and_fixable": int(len(caught_fixable)),
        "projected_approval_rate": round(float(projected), 3),
        "approval_cycle_days_avoided": round(float(caught_fixable.days_in_approval.fillna(0).sum()), 1),
        "approved_with_blockers": int(approved.category.isin(RISK_CATEGORIES).sum()),
        "approved_with_blockers_bypass": int((approved.category == "risk_bypass").sum()),
        "approved_with_blockers_waived": int(approved.category.isin(["risk_waived",
                                                                     "risk_waiver_undocumented"]).sum()),
        "auto_approval_eligible_as_is": int(df.auto_approval_eligible.sum()),
        "ml_score_accuracy": ml_score_accuracy(df),
        **first_pass(df),
        **approvals_per_revision(df),
        "auto_approval_eligible_after_fixes": int(df.auto_approval_after_fixes.sum()),
        "auto_approval_rate_after_fixes": round(float(df.auto_approval_after_fixes.mean()), 3),
    }


# ------------------------------------------------------------------------------------------------
# LLM explanation (on demand, cached in SQLite, traced)
# ------------------------------------------------------------------------------------------------
def _cache_key(qid: str, model: str, version: str) -> str:
    return hashlib.sha256(f"{qid}|{model}|{version}".encode()).hexdigest()[:32]


def explanation_input(qid: str, detail: dict) -> dict:
    repo = get_repo()
    row = repo.quote_row(qid)
    ev = repo.events_for_quote(qid)
    flags = repo.flags_for_quote(qid)
    rep, fixed = detail["report"], detail["fixed_report"]
    return {
        "quote_id": qid, "deal_motion": row["deal_motion"], "historical_status": row["quote_status"],
        "rejection_reason_code": row.get("rejection_reason_code"),
        "approver_comments": [c for c in ev.comment_text.dropna().tolist()][:6],
        "dhi_flag_approver_comments": [c for c in flags.approver_comment.dropna().tolist()][:6],
        "assistant_verdict": rep.verdict, "approval_tier": rep.routing.tier,
        "rule_failures": [{"rule_id": f.rule_id, "severity": f.severity, "message": f.message} for f in rep.failures],
        "minimal_fix_plan": [{"title": f.title, "detail": f.detail, "who": "assistant" if f.kind == "auto" else "AE"}
                             for f in detail["fixes"]],
        "after_fixes": {"verdict": fixed.verdict, "tier": fixed.routing.tier,
                        "remaining_warnings": [w.rule_id for w in fixed.warnings]},
    }


async def _explain_async(qid: str, detail: dict, model: str, actor_id: str, ruleset_version: str) -> tuple[str, str]:
    from agent_framework import Agent

    store = get_store()
    key = _cache_key(qid, model, ruleset_version)
    if (hit := store.cached_explanation(key)):
        return hit["explanation"], hit["event_id"]
    run_id = store.create_run(kind="eval", title=f"Explain {qid}", quote_id=qid, actor_id=actor_id, model=model,
                              ruleset_version=ruleset_version)
    with run_context(run_id, actor_id):
        with span("agent_step", f"EvalExplainer {qid}", agent="EvalExplainer") as sp:
            agent = Agent(client=make_chat_client(model, middleware=CHAT_MIDDLEWARE),
                          instructions=prompts.EVAL_EXPLAINER, name="EvalExplainer", middleware=AUDIT_MIDDLEWARE)
            resp = await agent.run(json.dumps(explanation_input(qid, detail), default=str))
            text = resp.text or ""
            sp.set(explanation=text)
        store.cache_explanation(key, qid, model, ruleset_version, text, sp.event_id)
    return text, sp.event_id


def explain_quote(qid: str, detail: dict, model: str | None = None, actor_id: str = "system",
                  ruleset_version: str | None = None) -> tuple[str, str]:
    model = model or get_settings().llm_reasoning_model
    version = ruleset_version or load_ruleset().version
    return asyncio.run(_explain_async(qid, detail, model, actor_id, version))


def cached_explanation(qid: str, model: str, ruleset_version: str) -> str | None:
    hit = get_store().cached_explanation(_cache_key(qid, model, ruleset_version))
    return hit["explanation"] if hit else None


def record_ae_decision(run_id: str, actor_id: str, qid: str, decision: str, rationale: str) -> str | None:
    with run_context(run_id, actor_id):
        return log_event("hitl", f"AE decision on {qid}: {decision}", agent="Human", rationale=rationale,
                         payload={"quote_id": qid, "decision": decision})
