# Rule catalogue (Step 0)

**Source.** The brief (`docs-oryginal/participant-brief.md`) has no rules file. It describes rules in prose (sections 3, 4, 5, 10) and lists DHI flag codes. The only machine-readable rule set is the project's existing `rules/rules_v1.3.0.yaml` (21 rules, derived from the brief plus the business answers). Everything below is taken from those two sources. The renewal rules REN-001..005 from the prompt have **no source in the brief or the business answers**, so all of them are ASSUMED.

Legend: pack = COMMON / RENEWAL / NEW_DEAL (the prompt's packs). "Today" = the existing rule id in `rules_v1.3.0.yaml`. **ASSUMED** = threshold or rule not stated by the brief or stakeholders.

## A. Rules already in the brief / v1.3.0

| Today | Prompt id | Name | Pack | Formula (inputs) | Severity | Source app | Status |
|---|---|---|---|---|---|---|---|
| R-DATA-001 | DAT-001 (part) | Mandatory header data complete | COMMON | required fields present; `contract_end_date > contract_start_date`; qty and price > 0 (`quote_header.*`, `bom.quantity`) | Blocker | D365 CPQ | from brief s3.2 |
| R-DATA-002 | DAT-001 (part) | Header ACV matches BOM ACV | COMMON | `abs(header.total_acv_eur − Σ bom.total_acv_eur)/BOM ≤ 5%` | Warning | Excel→CPQ transcription | tolerance 5% ASSUMED |
| R-DATA-003 | – | BOM ACV vs CRM estimate | COMMON | ratio of `opportunity.estimated_acv_eur` to BOM ACV within 1/2..2 | Info | D365 Sales vs CPQ | 2.0 ASSUMED |
| R-DATA-004 | PRC (part) | List price and LEP match catalogue | COMMON | `bom.list_price_per_unit_eur`, `lep_per_unit_eur` vs `sku_catalogue.list_price_eur`, `lep_eur` (±0.01) | Blocker | Pricing App | guardrail: no invented prices |
| R-LEP-001 (DHI-C-005) | PRC-001 | Net ≥ LEP | COMMON | `bom.net_price_per_unit_eur ≥ lep_per_unit_eur − 0.01` | Blocker | Pricing App | brief s3.2 |
| R-DISC-001 | PRC-002 | Discount ≤ SKU ceiling (or justified) | COMMON | `bom.discount_pct ≤ sku_catalogue.standard_discount_ceiling_pct` | Warning | Pricing App | brief + catalogue |
| R-PHS-001 (DHI-C-002) | DAT-001 (phasing) | Year-1 ACV ≥ 50% | COMMON | `year1_acv_eur / (annualised ACV) ≥ 0.5` (basis annualised vs total_contract) | Blocker | Deal Modelling Tool (DMT) | 50% in brief; *basis* **ASSUMED** |
| R-DUR-001 (DHI-C-001) | TRM-001 | Term is 1, 2 or 3 years | COMMON | `(end − start)` in years ∈ {1,2,3} ±0.05 | Blocker | D365 CPQ | brief s5 |
| R-SKU-001 (DHI-C-006) | CFG-001 | No Deprecated / Sunset SKU | COMMON | `bom.product_lifecycle_status`; successor from `sku_catalogue.successor_sku_id`; Deprecated=Blocker, Sunset Notice=Warning | Warning/Blocker | Pricing App | severity split **ASSUMED** |
| R-AAI-001 (DHI-C-003) | CFG-002 | Auto-attached AI has rationale | COMMON | `bom.is_auto_attached` ⇒ rationale present | Warning | D365 CPQ / ServiceNow | brief s5 |
| R-606-001 (DHI-C-007) | ASC-001 | SSP documented (Subscription, Consumption, Subscription+Overage; overage rate for S+O) | COMMON | `bom.ssp_documented`, `sku_catalogue.ssp_published_eur`, `overage_rate_per_unit_eur` | Blocker | Revenue Accounting | brief s4/s10 |
| R-606-002 (DHI-C-008) | ASC-002 | Allocation schedule for mixed perpetual + subscription | COMMON | any Perpetual line and any recurring line ⇒ schedule attached | Warning | Revenue Accounting | prompt says "approval"; today's rule is a schedule |
| R-606-003 | – | Variable consideration estimate | COMMON | S+O / Consumption lines ⇒ estimate attached | Blocker | Revenue Accounting | applying it to Consumption is **ASSUMED** |
| R-MCCA-001 | TRM-002 (part) | MCCA signed unless Corporate + Standard T&C | COMMON | `quote_header.mcca_status`, `t_and_c_type`, `account_segment` | Blocker | D365 CPQ / Legal | brief s3.2 |
| R-TC-001 | TRM-002 (part) | Non-standard T&C needs Legal sign-off | COMMON | `t_and_c_type == Custom` ⇒ legal sign-off | Blocker | Legal | brief s3.2 |
| doa (not a rule) | DOA-001 | Approver tier by ACV | COMMON | ACV ≥ 2.5M Board; ≥ 1M MU CFO; else First Approver | routing | Approval workflow | **all thresholds ASSUMED** (`doa.assumption: true`) |
| R-OP-001 (DHI-OP-001) | – | Maintenance ≥ 18% | COMMON | maintenance % of licence | Warning | D365 CPQ | 18% **ASSUMED** |
| R-OP-002 (DHI-OP-002) | ASC-002 (related) | Perpetual + cloud bundle has approved path | COMMON | bundle ⇒ commercialisation approval | Blocker | D365 CPQ | brief s10 |
| R-SV-001 (DHI-SV-001) | – | Fixed-fee services need signed SoW | COMMON | services line fixed-fee ⇒ SoW | Blocker | Services | brief s5 |
| R-SV-002 (DHI-SV-002) | – | Subcontractor rate ≤ geography ceiling | COMMON | rate vs ceiling | Warning | Services | ceiling **ASSUMED** |
| R-AB-001 (DHI-AB-001) | – | Bypass reference documented | COMMON | keyword scan of comments (bypass, offline, verbal, ...) | Blocker | Approval workflow | brief s5 |
| R-LIC-001 | – | New business favours recurring models | NEW_DEAL | perpetual on new business ⇒ offer subscription successor | Warning | Strategy (80% recurring) | brief s10.5 |

## B. Rules only in the prompt (not in brief, not in v1.3.0)

| Id | Name | Pack | Formula (inputs) | Severity | Source app | Status |
|---|---|---|---|---|---|---|
| REN-001 | Renewal ARR ≥ prior ARR, or justification | RENEWAL | `Σ renewal ACV ≥ prior.total_acv_eur` (prior = last Approved quote, else `renewal_risk_signals.current_arr_eur`) else justification text | Warning | D365 CPQ | **ASSUMED** (no source) |
| REN-002 | Uplift within allowed band | RENEWAL | `0 ≤ (renewal − prior)/prior ≤ 7%` (prompt: "e.g. 0–7%") | Warning | Pricing App | **ASSUMED**; data hint: `renewal_risk_signals.price_increase_applied_pct` ranges up to ~10% |
| REN-003 | Start date co-terms with prior end | RENEWAL | `renewal.contract_start = prior.contract_end + 1 day` | Blocker (proposed) | D365 CPQ | **ASSUMED** (brief only says "contract extension") |
| REN-004 | Perpetual/maintenance lines show subscription option | RENEWAL | each `license_model == Perpetual` line has a Subscription successor suggestion (`successor_sku_id`) | Warning | Pricing App | from brief s10.5 (strategic); mechanics **ASSUMED**. Only 15 perpetual BOM lines exist |
| REN-005 | High churn-risk requires retention note | RENEWAL | `renewal_risk_score ≥ threshold` ⇒ note present | Warning | CRE engagement | threshold (e.g. 0.7) **ASSUMED** |

## Observations

- Business decisions D1–D15 (`docs/business-decisions.md`) already say renewals follow the same Corporate catalogue-only auto-approval track as new business (no special renewal track since v1.3.0). REN-* rules would be the first renewal-specific rules.
- Packs today: the existing YAML is one flat file per version with `category`/`source_system`; there is no `pack` field. The prompt's "one YAML per rule in `rules/<version>/<pack>/`" is a structural change (see differences list).
- The DoA tiers and auto-approval ACV (€250k) are ASSUMED in the current project too; nothing in the brief fixes them.
