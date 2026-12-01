"""Orchestrator: routes a draft request to the New Deal or Renewal agent (Microsoft Agent Framework),
with deterministic pre/post steps and full tracing.

Flow (every step is a traced event with a ULID):
  run -> Orchestrator agent_step
           -> decision: route (New / Renewal)
           -> tool_call: build_quote_draft (deterministic, from UI input + D365 defaults)
           -> rule_eval: baseline validation
           -> agent_step: NewDealAgent | RenewalAgent (LLM + tools; each LLM call / tool call traced)
           -> rule_eval: final validation (authoritative)
           -> decision: approval routing + fix proposals (await HITL in UI)
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field

from ulid import ULID

from nexlara.agents import prompts
from nexlara.agents.drafting import DraftRequest, build_quote_draft
from nexlara.agents.tools import DraftSession, build_tools, draft_summary, report_summary
from nexlara.audit.middleware import AUDIT_MIDDLEWARE, CHAT_MIDDLEWARE
from nexlara.audit.store import get_store, log_event, run_context, span
from nexlara.config import get_settings
from nexlara.data.repo import get_repo
from nexlara.llm import LLMNotConfigured, make_chat_client
from nexlara.models import Fix, QuoteDraft, RuleReport, deal_type_for
from nexlara.rules.service import RulesService

RENEWAL_WORDS = re.compile(r"\b(renew|renewal|restructure|extend|extension|expiry|expiring)\b", re.I)


@dataclass
class DraftResult:
    run_id: str
    draft: QuoteDraft
    report: RuleReport
    fixes: list[Fix]
    narrative: str
    deal_type: str
    agent_name: str
    llm_used: bool
    changes: list[dict] = field(default_factory=list)
    error: str | None = None


def route(req: DraftRequest) -> tuple[str, str, str]:
    """Deterministic routing. Returns (deal_motion, deal_type, rationale)."""
    repo = get_repo()
    if req.deal_motion:
        return req.deal_motion, deal_type_for(req.deal_motion), f"deal_motion '{req.deal_motion}' entered in UI"
    if req.opp_id and (opp := repo.get_opportunity(req.opp_id)):
        m = opp["deal_motion"]
        return m, deal_type_for(m), f"deal_motion '{m}' from D365 opportunity {req.opp_id}"
    if RENEWAL_WORDS.search(req.request_text or ""):
        return "Renewal", "Renewal", "renewal keywords in free-text request"
    return "Net New", "New", "default: no motion given, no renewal keywords"


def fallback_narrative(q: QuoteDraft, rep: RuleReport, fixes: list[Fix], reason: str) -> str:
    lines = [f"> LLM narrative unavailable ({reason}). Deterministic summary from the Rules Service:\n",
             "### Draft summary",
             f"{q.account_name or 'Customer'} - {q.deal_motion} ({q.deal_type}), {q.contract_years or '?'} years, "
             f"ACV €{q.acv:,.0f}, TCV €{q.tcv:,.0f}. Route: **{rep.routing.tier}**.",
             "### Issues and how to fix them"]
    if not rep.failures:
        lines.append("- No rule failures.")
    for f in sorted(rep.failures, key=lambda r: r.severity != "Blocker"):
        lines.append(f"- **{f.rule_id}** ({f.severity}): {f.message} -> {f.remediation}")
    if fixes:
        lines.append("### Proposed fixes")
        lines += [f"- [{f.kind}] {f.title}: {f.detail}" for f in fixes]
    return "\n".join(lines)


async def _run_specialist(sess: DraftSession, deal_type: str, req: DraftRequest, model: str) -> str:
    from agent_framework import Agent

    s = get_settings()
    name = "RenewalAgent" if deal_type == "Renewal" else "NewDealAgent"
    instructions = (prompts.RENEWAL if deal_type == "Renewal" else prompts.NEW_DEAL).format(
        max_iter=s.agent_max_iterations)
    client = make_chat_client(model, middleware=CHAT_MIDDLEWARE)
    agent = Agent(client=client, instructions=instructions, name=name, tools=build_tools(sess, deal_type),
                  middleware=AUDIT_MIDDLEWARE)
    baseline = sess.last_report
    message = (
        f"Seller request (free text): {req.request_text or '(none - use the form data)'}\n\n"
        f"Draft built from the UI form and D365 (field sources: {json.dumps(sess.draft.field_sources)}):\n"
        f"{json.dumps(draft_summary(sess.draft), default=str)}\n\n"
        f"Baseline Rules Service result:\n{json.dumps(report_summary(baseline), default=str)}\n\n"
        "Complete the draft according to the seller request, validate it, and report."
    )
    resp = await agent.run(message)
    return resp.text or ""


async def run_draft_assistant_async(req: DraftRequest, *, actor_id: str, model: str | None = None,
                                    use_llm: bool = True) -> DraftResult:
    s = get_settings()
    model = model or s.llm_default_model
    repo, store = get_repo(), get_store()
    rules = RulesService()
    motion, deal_type, why = route(req)
    motion_source = "user" if req.deal_motion else ("d365" if "D365" in why else "agent_inferred")
    req = req.model_copy(update={"deal_motion": motion})
    quote_id = f"QD-{ULID()}"
    run_id = store.create_run(kind="draft", title=f"Draft {quote_id} ({motion})", quote_id=quote_id,
                              deal_type=deal_type, actor_id=actor_id, model=model if use_llm else "none",
                              ruleset_version=rules.ruleset.version)
    agent_name = "RenewalAgent" if deal_type == "Renewal" else "NewDealAgent"
    with run_context(run_id, actor_id):
        with span("agent_step", "Orchestrator", agent="Orchestrator",
                  payload={"request": req.model_dump(mode="json")}) as orch:
            log_event("decision", f"route -> {agent_name}", agent="Orchestrator", rationale=why,
                      payload={"deal_motion": motion, "deal_type": deal_type, "agent": agent_name})
            with span("tool_call", "build_quote_draft", agent="Orchestrator",
                      rationale="Deterministic draft from UI input + D365 opportunity/catalogue defaults") as sp:
                draft = build_quote_draft(req, repo, quote_id)
                draft.field_sources["deal_motion"] = motion_source
                sp.set(quote_id=quote_id, field_sources=draft.field_sources, lines=len(draft.lines),
                       acv=draft.acv, inferred=[k for k, v in draft.field_sources.items() if v == "agent_inferred"])
            sess = DraftSession(draft=draft, repo=repo, rules=rules)
            sess.last_report = rules.validate(draft, reason="baseline after draft build")

            narrative, llm_used, error = "", False, None
            if use_llm:
                try:
                    narrative = await _run_specialist(sess, deal_type, req, model)
                    llm_used = True
                except LLMNotConfigured as e:
                    error = str(e)
                except Exception as e:  # LLM/network failure -> deterministic fallback, never silent
                    error = f"{e.__class__.__name__}: {e}"
                    log_event("error", "specialist agent failed", agent=agent_name, status="error",
                              payload={"error": error}, rationale="Fallback to deterministic summary")
            final = rules.validate(sess.draft, reason="final authoritative validation")
            fixes = rules.fixes(sess.draft, final)
            if not narrative:
                narrative = fallback_narrative(sess.draft, final, fixes, error or "LLM disabled")
            log_event("decision", f"verdict {final.verdict} -> {final.routing.tier}", agent="RulesService",
                      rationale="; ".join(final.routing.reasons),
                      payload={"verdict": final.verdict, "tier": final.routing.tier,
                               "blockers": [b.rule_id for b in final.blockers],
                               "warnings": [w.rule_id for w in final.warnings],
                               "fixes_proposed": [f.fix_id for f in fixes], "report_sha256": final.report_sha256})
            orch.set(agent_changes=sess.changes, final_verdict=final.verdict, llm_used=llm_used)
    return DraftResult(run_id=run_id, draft=sess.draft, report=final, fixes=fixes, narrative=narrative,
                       deal_type=deal_type, agent_name=agent_name, llm_used=llm_used, changes=sess.changes, error=error)


def run_draft_assistant(req: DraftRequest, *, actor_id: str, model: str | None = None,
                        use_llm: bool = True) -> DraftResult:
    return asyncio.run(run_draft_assistant_async(req, actor_id=actor_id, model=model, use_llm=use_llm))


# ------------------------------------------------------------------------------------------------
# HITL actions on an existing draft (each is its own traced step under the same run)
# ------------------------------------------------------------------------------------------------
def hitl_apply_fix(run_id: str, actor_id: str, draft: QuoteDraft, fix: Fix, accepted: bool, rationale: str,
                   value: str | None = None) -> tuple[QuoteDraft, RuleReport]:
    rules = RulesService()
    with run_context(run_id, actor_id):
        with span("hitl", f"{'ACCEPT' if accepted else 'REJECT'} fix {fix.fix_id}", agent="Human",
                  rationale=rationale or None,
                  payload={"fix": fix.model_dump(), "accepted": accepted, "value": value,
                           "quote_version_before": draft.version}) as sp:
            if accepted:
                if value:
                    fix = fix.model_copy(update={"patch": {**fix.patch, "value": value}})
                draft = rules.apply(draft, fix)
            rep = rules.validate(draft, reason=f"re-validate after HITL on {fix.fix_id}")
            sp.set(quote_version_after=draft.version, verdict_after=rep.verdict)
    return draft, rep


def hitl_set_evidence(run_id: str, actor_id: str, draft: QuoteDraft, field_name: str, value, rationale: str
                      ) -> tuple[QuoteDraft, RuleReport]:
    rules = RulesService()
    with run_context(run_id, actor_id):
        with span("hitl", f"EVIDENCE {field_name}={value}", agent="Human", rationale=rationale or None,
                  payload={"field": field_name, "value": value, "quote_version_before": draft.version}) as sp:
            draft = draft.model_copy(deep=True)
            if field_name in ("mcca_status",):
                setattr(draft, field_name, value)
            elif field_name.startswith("line:"):  # line:<line_id>:auto_attach_rationale
                _, lid, attr = field_name.split(":")
                draft.lines = [l.model_copy(update={attr: value}) if l.line_id == lid else l for l in draft.lines]
            else:
                setattr(draft.attestations, field_name, value)
            draft.version += 1
            rep = rules.validate(draft, reason=f"re-validate after evidence {field_name}")
            sp.set(quote_version_after=draft.version, verdict_after=rep.verdict)
    return draft, rep


def hitl_final_decision(run_id: str, actor_id: str, draft: QuoteDraft, report: RuleReport, decision: str,
                        rationale: str) -> dict:
    """AE/CRE final decision: 'submit' | 'submit_with_override' | 'save_draft' | 'discard'.
    Writes a mock D365 CPQ payload for submit decisions."""
    with run_context(run_id, actor_id):
        payload = {"decision": decision, "verdict": report.verdict, "tier": report.routing.tier,
                   "open_blockers": [b.rule_id for b in report.blockers], "quote_version": draft.version,
                   "report_sha256": report.report_sha256, "ruleset_version": report.ruleset_version}
        export = None
        if decision.startswith("submit"):
            export = {"target": "D365 CPQ (mock)", "quote": draft.model_dump(mode="json"),
                      "validation": {"ruleset_version": report.ruleset_version, "report_sha256": report.report_sha256,
                                     "approval_tier": report.routing.tier}, "run_id": run_id}
            from pathlib import Path
            out = get_settings().path("exports")
            Path(out).mkdir(exist_ok=True)
            (Path(out) / f"{draft.quote_id}_v{draft.version}.json").write_text(json.dumps(export, indent=2, default=str))
            payload["export_file"] = f"exports/{draft.quote_id}_v{draft.version}.json"
        log_event("hitl", f"FINAL DECISION: {decision}", agent="Human", rationale=rationale, payload=payload)
    return payload
