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
from nexlara.agents.tools import DraftSession, build_tools, draft_summary, historical_pass_through, report_summary
from nexlara.audit.middleware import AUDIT_MIDDLEWARE, CHAT_MIDDLEWARE
from nexlara.audit.store import get_store, log_event, now_iso, run_context, span
from nexlara.config import get_settings
from nexlara.data.repo import get_repo
from nexlara.llm import LLMNotConfigured, make_chat_client
from nexlara.models import Fix, QuoteDraft, RuleReport, Waiver, deal_type_for
from nexlara.rules.engine import catalogue_subset, classify_amendment, doa_tier, waiver_problems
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
             f"ACV €{q.acv:,.0f}, TCV €{q.tcv:,.0f}. Route: **{rep.routing.tier}**."]
    r = rep.routing
    if r.auto_approval_eligible and r.auto_approval_mode == "shadow":
        lines.append("Would qualify for auto-approval, but auto-approval is in shadow mode (no CFO sign-off yet), "
                     f"so it still goes to the {r.tier}.")
    if r.human_review_triggers:
        lines.append("A person must review this quote: " + "; ".join(r.human_review_triggers) + ".")
    lines.append("### Issues and how to fix them")
    if not rep.failures:
        lines.append("- No rule failures.")
    sev_order = {"Blocker": 0, "Warning": 1, "Info": 2}
    for f in sorted(rep.failures, key=lambda x: sev_order.get(x.severity, 3)):
        extra = [x for x in (historical_pass_through(f.dhi_code),
                             "Rule not yet confirmed by Finance." if f.assumption else None) if x]
        status = "waived" if f.waiver else f.severity
        lines.append(f"- {f.message} **Fix:** {f.remediation} {' '.join(extra)} ({f.rule_id}, {status})")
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


def hitl_waive_blocker(run_id: str, actor_id: str, actor_role: str, draft: QuoteDraft, rule_id: str,
                       rationale: str) -> tuple[QuoteDraft, RuleReport]:
    """An approver waives a Blocker. Only an approver whose DoA tier is >= the quote's required tier may do so,
    and actor, timestamp and rationale are mandatory. Invalid waivers are refused and audited."""
    rules = RulesService()
    with run_context(run_id, actor_id):
        with span("hitl", f"WAIVE {rule_id}", agent="Human", rationale=rationale or None,
                  payload={"rule_id": rule_id, "actor_role": actor_role, "quote_version_before": draft.version}) as sp:
            cat = catalogue_subset(draft, rules.catalogue)
            required, _ = doa_tier(draft, rules.ruleset, cat)
            waiver = Waiver(rule_id=rule_id, actor_id=actor_id, actor_role=actor_role, timestamp=now_iso(),
                            rationale=(rationale or "").strip())
            problems = waiver_problems(waiver, required, rules.ruleset)
            sp.set(required_tier=required, waiver=waiver.model_dump(), problems=problems)
            if problems:
                raise PermissionError("Waiver refused: " + "; ".join(problems))
            draft = draft.model_copy(deep=True)
            draft.waivers = [w for w in draft.waivers if w.rule_id != rule_id] + [waiver]
            draft.version += 1
            rep = rules.validate(draft, reason=f"re-validate after waiver of {rule_id}")
            sp.set(quote_version_after=draft.version, verdict_after=rep.verdict)
    return draft, rep


def hitl_amend_after_approval(run_id: str, actor_id: str, approved: QuoteDraft, changes: dict, rationale: str
                              ) -> tuple[QuoteDraft, dict, RuleReport | None]:
    """Change an approved quote. Typos / contact details are administrative (logged: who, what, when, why);
    anything touching price, quantity, terms, billing or dates (incl. close date) requires re-approval."""
    if not (rationale or "").strip():
        raise ValueError("A rationale is required for every change after approval.")
    rules = RulesService()
    unknown = set(changes) - set(QuoteDraft.model_fields)
    if unknown:
        raise ValueError(f"Unknown quote field(s): {', '.join(sorted(unknown))}")
    after = QuoteDraft.model_validate({**approved.model_dump(), **changes})  # coerces types (e.g. ISO dates)
    cls = classify_amendment(approved, after, rules.ruleset)
    with run_context(run_id, actor_id):
        with span("hitl", "AMEND after approval" + (" -> RE-APPROVAL REQUIRED" if cls["requires_reapproval"]
                                                    else " (administrative)"), agent="Human", rationale=rationale,
                  payload={"quote_id": approved.quote_id, "quote_version_before": approved.version,
                           "before": {k: approved.model_dump(mode="json").get(k) for k in cls["changed_fields"]},
                           "after": {k: after.model_dump(mode="json").get(k) for k in cls["changed_fields"]},
                           **cls}) as sp:
            after.version = approved.version + 1
            rep = None
            if cls["requires_reapproval"]:
                rep = rules.validate(after, reason="re-validate amended quote (re-approval required)")
                cls = {**cls, "verdict": rep.verdict, "tier": rep.routing.tier}
            sp.set(quote_version_after=after.version)
    return after, cls, rep


def hitl_review_auto_approval(run_id: str, actor_id: str, event_id: str, agree: bool, rationale: str) -> str:
    """Post-audit of a (shadow) auto-approval by a person: agree / disagree with the system decision."""
    with run_context(run_id, actor_id):
        return log_event("hitl", f"POST-AUDIT {'AGREE' if agree else 'DISAGREE'} with auto-approval", agent="Human",
                         rationale=rationale or None, payload={"reviewed_event_id": event_id, "agree": agree})


def _log_auto_approval(draft: QuoteDraft, report: RuleReport) -> None:
    """Every auto-approval (live or shadow) is a decision event with actor, timestamp and rationale."""
    r = report.routing
    if not r.auto_approval_eligible:
        return
    live = r.tier == "Auto-approve"
    log_event("decision", ("AUTO-APPROVAL" if live else "AUTO-APPROVAL (shadow)")
              + (" [post-audit sample]" if r.post_audit_sample else ""),
              agent=f"RulesService v{report.ruleset_version}", rationale="; ".join(r.reasons),
              payload={"quote_id": draft.quote_id, "quote_version": draft.version, "mode": r.auto_approval_mode,
                       "acv": report.acv, "post_audit_sample": r.post_audit_sample,
                       "report_sha256": report.report_sha256, "ruleset_sha256": report.ruleset_sha256,
                       "routed_to": r.tier})


def hitl_final_decision(run_id: str, actor_id: str, draft: QuoteDraft, report: RuleReport, decision: str,
                        rationale: str) -> dict:
    """AE/CRE final decision: 'submit' | 'submit_requesting_waiver' | 'save_draft' | 'discard'.
    Sellers cannot waive blockers; submitting with open blockers asks the tier approver for a documented waiver.
    Writes a mock D365 CPQ payload for submit decisions."""
    with run_context(run_id, actor_id):
        payload = {"decision": decision, "verdict": report.verdict, "tier": report.routing.tier,
                   "open_blockers": [b.rule_id for b in report.blockers],
                   "waived_blockers": [b.rule_id for b in report.waived_blockers], "quote_version": draft.version,
                   "auto_approval_eligible": report.routing.auto_approval_eligible,
                   "auto_approval_mode": report.routing.auto_approval_mode,
                   "report_sha256": report.report_sha256, "ruleset_version": report.ruleset_version}
        if decision.startswith("submit"):
            _log_auto_approval(draft, report)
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
