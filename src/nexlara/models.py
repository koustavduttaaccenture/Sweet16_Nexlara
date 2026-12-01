"""Domain models shared by the data layer, Rules Service, agents, evals and UI."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

DealType = Literal["New", "Renewal"]
Severity = Literal["Blocker", "Warning", "Info"]
FieldSource = Literal["user", "d365", "catalogue", "agent_inferred", "historical", "fix"]

NEW_MOTIONS = ("Net New", "Upsell", "Cross-sell")
RENEWAL_MOTIONS = ("Renewal", "Restructure")


def deal_type_for(motion: str | None) -> DealType:
    """Deterministic routing: which specialist agent owns this deal motion."""
    return "Renewal" if (motion or "") in RENEWAL_MOTIONS else "New"


class BomLine(BaseModel):
    line_id: str
    sku_id: str
    product_name: str = ""
    product_family: str = ""
    unit_metric: str = ""
    license_model: str = "Subscription"
    quantity: float = 1
    list_price: float = 0.0  # per unit per year (EUR)
    lep: float = 0.0  # Lower Eligibility Price floor per unit
    net_price: float = 0.0
    discount_pct: float = 0.0
    lifecycle_status: str = "Active"
    successor_sku_id: str | None = None
    is_auto_attached: bool = False
    auto_attach_rationale: str | None = None
    ssp_documented: bool = True
    overage_rate: float | None = None
    overage_capped: bool = False  # True when the contract caps overage units/value (v1.2.0: uncapped -> human review)
    year1_acv: float = 0.0
    total_acv: float = 0.0  # whole-contract value of the line (all years)
    source: FieldSource = "user"


class Attestations(BaseModel):
    """Evidence the AE/CRE confirms (or that comes from attached documents). None = not applicable/unknown."""

    legal_signoff_nonstandard_tc: bool | None = None
    revenue_allocation_schedule: bool | None = None
    commercialisation_path_approved: bool | None = None
    has_fixed_fee_services: bool = False
    sow_signed: bool | None = None
    subcontractor_rate_within_ceiling: bool | None = None
    bypass_documentation_attached: bool | None = None
    discount_justification: str | None = None
    maintenance_rate_pct: float | None = None  # perpetual maintenance rate (% of net licence)
    # ASC 606: variable consideration (overage / usage) estimated and constrained at inception (Revenue Accounting)
    variable_consideration_estimate: bool | None = None


class Waiver(BaseModel):
    """A documented Blocker waiver. Only an approver with authority at the required DoA tier may grant one;
    actor, timestamp and rationale are mandatory (GCF: an unrecorded waiver is a bypass)."""

    rule_id: str
    actor_id: str
    actor_role: str  # DoA tier of the approver, e.g. "First Approver" | "MU CFO" | "Board"
    timestamp: str  # ISO-8601, set by the HITL action (not by the Rules Service)
    rationale: str


class PreviousContract(BaseModel):
    """Terms of the contract being renewed (from the last approved quote in D365)."""

    quote_id: str
    term_years: float | None = None
    license_models: list[str] = Field(default_factory=list)


class QuoteDraft(BaseModel):
    quote_id: str
    opp_id: str | None = None
    account_name: str = ""
    segment: str = ""  # Corporate | Enterprise
    geography: str = ""
    deal_motion: str = "Net New"
    deal_type: DealType = "New"
    currency: str = "EUR"
    contract_start: date | None = None
    contract_end: date | None = None
    close_date: date | None = None
    license_model: str = "Subscription"
    mcca_status: str = "Not Signed"
    t_and_c_type: str = "Standard"
    ramp_pct: list[float] = Field(default_factory=list)  # % of full annual value billed per contract year
    declared_total_acv: float | None = None  # header value typed by the AE (historical Excel/CPQ transcription)
    pipeline_estimated_acv: float | None = None  # CRM opportunity estimate (unaudited; BOM is authoritative)
    renewal_risk_score: float | None = None  # D365 renewal risk signal (0-1)
    previous_contract: PreviousContract | None = None  # renewals: contract being renewed
    customer_contact: str = ""  # administrative only if the ruleset lists it in post_approval_changes
    submission_notes: str = ""
    lines: list[BomLine] = Field(default_factory=list)
    attestations: Attestations = Field(default_factory=Attestations)
    waivers: list[Waiver] = Field(default_factory=list)
    field_sources: dict[str, str] = Field(default_factory=dict)  # field -> FieldSource (or provenance id)
    version: int = 1

    # ---- derived values (deterministic) ----
    @property
    def contract_years(self) -> float | None:
        if not (self.contract_start and self.contract_end):
            return None
        days = (self.contract_end - self.contract_start).days + 1
        return round(days / 365.25, 2)

    @property
    def tcv(self) -> float:
        return round(sum(l.total_acv for l in self.lines), 2)

    @property
    def year1_acv(self) -> float:
        return round(sum(l.year1_acv for l in self.lines), 2)

    @property
    def acv(self) -> float:
        years = self.contract_years or 1
        return round(self.tcv / max(round(years), 1), 2)


class RuleResult(BaseModel):
    rule_id: str
    dhi_code: str | None = None
    name: str
    category: str
    severity: Severity
    passed: bool
    message: str
    remediation: str = ""
    evidence: dict = Field(default_factory=dict)
    line_ids: list[str] = Field(default_factory=list)
    assumption: bool = False  # rule logic/params not yet confirmed by the business -> show uncertainty
    waiver: Waiver | None = None  # failed Blocker waived by an authorised approver


class ApprovalRouting(BaseModel):
    tier: Literal["Auto-approve", "First Approver", "MU CFO", "Board"]
    auto_approval_eligible: bool
    auto_approval_mode: Literal["live", "shadow", "off"] = "live"
    # shadow: eligibility computed and audited, but the quote still goes to the DoA tier (no CFO sign-off yet)
    human_review_triggers: list[str] = Field(default_factory=list)  # reasons a person must always review
    post_audit_sample: bool = False  # auto-approval selected for after-the-fact human review
    reasons: list[str] = Field(default_factory=list)


class RuleReport(BaseModel):
    quote_id: str
    ruleset_version: str
    ruleset_sha256: str
    input_sha256: str
    report_sha256: str = ""
    results: list[RuleResult]
    routing: ApprovalRouting
    acv: float
    tcv: float
    year1_acv: float

    @property
    def failures(self) -> list[RuleResult]:
        return [r for r in self.results if not r.passed]

    @property
    def blockers(self) -> list[RuleResult]:
        """Open (unwaived) blockers - these make the verdict FAIL."""
        return [r for r in self.failures if r.severity == "Blocker" and r.waiver is None]

    @property
    def waived_blockers(self) -> list[RuleResult]:
        return [r for r in self.failures if r.severity == "Blocker" and r.waiver is not None]

    @property
    def warnings(self) -> list[RuleResult]:
        return [r for r in self.failures if r.severity == "Warning"]

    @property
    def verdict(self) -> Literal["PASS", "FAIL"]:
        return "FAIL" if self.blockers else "PASS"


class Fix(BaseModel):
    fix_id: str
    rule_id: str
    title: str
    detail: str
    kind: Literal["auto", "ae_action"]  # auto = agent can apply deterministically; ae_action = needs human evidence
    patch: dict = Field(default_factory=dict)
