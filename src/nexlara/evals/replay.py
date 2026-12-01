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
from nexlara.rules.engine import load_ruleset
from nexlara.rules.service import RulesService

CATEGORIES = {
    "caught": "Rejected - assistant would have caught it pre-submission",
    "gap": "Rejected - outside current rules (approver judgement)",
    "consistent_pass": "Approved - assistant agrees",
    "risk": "Approved despite rule blockers (compliance risk)",
    "pending_fail": "Open - assistant predicts rejection",
    "pending_pass": "Open - assistant predicts pass",
}


@dataclass
class ReplayResult:
    run_id: str
    ruleset_version: str
    df: pd.DataFrame
    details: dict  # quote_id -> dict(report, fixed_report, fixes, draft, fixed_draft)


def _categorise(status: str, verdict: str) -> str:
    if status == "Rejected":
        return "caught" if verdict == "FAIL" else "gap"
    if status == "Approved":
        return "consistent_pass" if verdict == "PASS" else "risk"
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
                    cat = _categorise(status, rep.verdict)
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
        "approved_with_blockers": int((approved.category == "risk").sum()),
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
