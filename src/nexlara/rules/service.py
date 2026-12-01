"""Rules Service facade: deterministic evaluation + audit logging + fix simulation."""
from __future__ import annotations

from nexlara.audit.store import current_run, get_store, span
from nexlara.data.repo import get_repo
from nexlara.models import Fix, QuoteDraft, RuleReport
from nexlara.rules.engine import RuleSet, evaluate, load_ruleset
from nexlara.rules.fixer import apply_fix, minimal_fix_plan, propose_fixes


class RulesService:
    def __init__(self, version: str | None = None):
        self.ruleset: RuleSet = load_ruleset(version)
        self.catalogue = get_repo().catalogue_dict()

    def validate(self, q: QuoteDraft, *, reason: str = "validate") -> RuleReport:
        with span("rule_eval", f"RulesService.validate v{self.ruleset.version}", agent="RulesService",
                  rationale=reason) as sp:
            report = evaluate(q, self.ruleset, self.catalogue)
            sp.set(quote_id=q.quote_id, quote_version=q.version, ruleset_version=report.ruleset_version,
                   ruleset_sha256=report.ruleset_sha256, input_sha256=report.input_sha256,
                   report_sha256=report.report_sha256, verdict=report.verdict,
                   failed_rules=[f"{r.rule_id}({r.severity})" for r in report.failures],
                   routing=report.routing.model_dump(), acv=report.acv, tcv=report.tcv)
            if current_run():
                get_store().append_rule_evaluations(event_id=sp.event_id, run_id=current_run(), report=report)
        return report

    def fixes(self, q: QuoteDraft, report: RuleReport) -> list[Fix]:
        return propose_fixes(q, report, self.catalogue)

    def apply(self, q: QuoteDraft, fix: Fix) -> QuoteDraft:
        return apply_fix(q, fix, self.catalogue)

    def simulate_minimal_fixes(self, q: QuoteDraft, max_rounds: int = 4, log: bool = True
                               ) -> tuple[QuoteDraft, RuleReport, list[Fix]]:
        """Counterfactual: apply the minimal fix plan (auto fixes + AE actions assumed done) until PASS."""
        applied: list[Fix] = []
        evaluate_fn = self.validate if log else (lambda x, reason="": evaluate(x, self.ruleset, self.catalogue))
        report = evaluate_fn(q, reason="simulate: baseline")
        for i in range(max_rounds):
            # "pass ALL validation rules": open blockers and warnings (Info findings and waived blockers excluded)
            blocking = [r for r in report.failures if r.severity != "Info" and r.waiver is None]
            if not blocking:
                break
            plan = [f for f in minimal_fix_plan(self.fixes(q, report))
                    if f.rule_id in {r.rule_id for r in blocking}]
            if not plan:
                break
            for f in plan:
                q = self.apply(q, f)
                applied.append(f)
            report = evaluate_fn(q, reason=f"simulate: after round {i + 1}")
        return q, report, applied
