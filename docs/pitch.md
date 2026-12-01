# Pitch: "From Excel to a first-time-right quote" (10 min + 5 min Q&A)

**Audience:** CIO · CTO · Chief Sales Officer · Chief Financial Officer, after the first 90-day engagement.
**Numbers:** taken from the app's Evals tab (rule set v1.1.0, 85 historical quotes). Re-run before presenting.

| # | Slide | Time | Key message |
|---|---|---|---|
| 1 | Problem and value case | 1:30 | Approval is a revenue problem, not a process problem |
| 2 | Target workflow | 1:00 | The quote is compliant while it is being drafted, not after a rejection |
| 3 | Live demo: new deal | 2:00 | Draft from UI input, LEP + AI unit fix, auto-approve route |
| 4 | Live demo: renewal + trace + evals | 2:00 | Risk-aware renewal, every decision traceable, value measured |
| 5 | Whose life changed | 1:30 | AE, CRE, GCF, CFO |
| 6 | Value and business case | 1:00 | Measured on our own history |
| 7 | Next 90 days | 1:00 | From POC to production in D365 |

---

## 1. Problem and value case (CSO and CFO focus)
- **54%** first-pass approval, **1.8** resubmissions, **9.2 days** quote-to-approval, and **6.4 hours** of AE admin per deal.
- In our data, only **27%** of decided quotes were approved, and only **33%** of version-1 quotes.
- **~€25M ARR** is lost to approval-related delays, plus **4.1%** renewal churn from process friction.
- Root cause: quotes are drafted in Excel, re-typed into CPQ, and checked by 6+ disconnected tools only *after* submission.

## 2. Target workflow
`Seller intent (form or plain language) → Orchestrator → New Deal or Renewal agent → Rules Service (one versioned rule set) → plain-language fixes → seller decides → D365 CPQ`
- One Rules Service replaces the checks spread across the Pricing App, DMT, DHI, Legal and ASC 606.
- Humans stay in the loop at every decision point, and the DoA is unchanged.

## 3. Demo A: New deal (Lars, Enterprise AE)
1. Choose `OPP-2025-00003` (Antwerp Trade NV, Net New). Add ERP Finance x3 at **55% off** and HCM EC x2,000, then type *"add payroll for all employees"*.
2. The **New Deal agent** adds payroll from the catalogue. CPQ auto-attaches AI capacity units. The Rules Service flags **R-LEP-001 (below LEP)** and **R-AAI-001 (AI units without rationale)**, and the agent explains both in plain language.
3. Lars applies "Raise to LEP", removes the AI units with one click (no ServiceNow ticket), and the quote turns **PASS**.
4. Contrast: Corporate deal `OPP-2025-00004` using pre-approved bundles and bands is routed to **✅ Auto-approve**.

## 4. Demo B: Renewal, trace and evals
1. `OPP-2025-00118` (Bratislava Group, **renewal risk 0.94**, CRE not yet engaged). The **Renewal agent** preloads the last BOM, reads risk, adoption and NPS, and recommends no uplift, a multi-year term and adoption services.
2. **Trace and Audit:** open the run and click through the tree from route decision to LLM call, tool call, rule evaluation and the human's accept decision. Every step has an ID, a rationale and an actor, and the hash chain is ✅ intact.
3. **Evals:** **34 of 49 historical rejections (69%)** would have been caught before submission, and all 34 pass every rule after the minimal fix plan. Projected approval rate rises from **27% to 78%**. **317 approval days** were avoidable. **11 approved quotes had blockers**, which is a CFO compliance exposure (offline approvals and bypasses).
   - New deals: 19 of 28 caught (68%). Renewals: 15 of 21 caught (71%).

## 5. Whose life changed (before → after)
- **Lars (AE):** Excel, re-typing, a rejection email and a guess. **Now:** describes the deal, gets a validated draft with fixes in minutes, and knows the approval route before submitting.
- **CRE:** renewal BOM rebuilt by hand, deprecated SKUs found by approvers. **Now:** BOM preloaded, successors proposed, risk signals turned into a pricing strategy.
- **Mia (GCF Manager):** decodes DHI flags and chases offline approvals. **Now:** clean submissions, a traceable record of every decision, and an eval dashboard showing which rules cause rework.
- **CFO:** ASC 606 checked at approval, if at all, and bypasses invisible. **Now:** SSP and allocation enforced at the time of quoting, bypasses need a documented record, and the audit trail is tamper-evident.
- **FBS:** moves from error-chasing to complex-deal structuring (redeployment, not removal).

## 6. Value
- **Displacement:** Excel template, manual CPQ re-entry, DHI decoding, ServiceNow AI-unit tickets, and most Pricing App, DMT and AskQ2C lookups.
- **Augmentation:** higher first-pass approval, shorter cycle time, a compliance record that can be defended, and fewer renewal losses.
- **Risk-adjusted view:** at 60% capture, projected approval is about 57% (vs 27% historical).
- **Honest gap:** 15 rejections had no rule failure and came from approver judgement. They feed the rules backlog. Root-cause match is 45%, which is our next improvement target.

## 7. Next 90 days
1. **Days 0–30:** D365 Custom Page, Dataverse read and write-back, Entra SSO and roles. GCF formally owns the rule set (PR-based changes) and confirms the assumed DoA thresholds and phasing basis.
2. **Days 30–60:** pilot with 20 DACH AEs and 5 CREs. Auto-approval for Corporate catalogue deals under €250k. Approver workspace with the agent's explanation attached.
3. **Days 60–90:** roll out renewal risk triage to all at-risk accounts. Retire the Excel template and AI-unit ServiceNow tickets, and phase out the Pricing App lookups.
- **Measures:** first-pass rate, cycle days, AE admin hours, auto-approval share, bypass rate and renewal churn, tracked weekly from the audit store.
- **Governance:** AI champions per market unit, monthly eval regression run, and guardrails enforced in code (no evidence set by AI, no below-LEP prices, human final decision).

## Q&A preparation
- *"Is the LLM making approval decisions?"* No. The LLM never decides validity; the versioned Rules Service does, and the human submits.
- *"Disrupt or defend?"* Approval checks become a property of the quote, not a queue. A competitor without this process quotes first-time-right, and we get there by moving the policy into the draft.
- *"What if Foundry is down?"* The deterministic draft, rules and fixes still work. Only the narrative degrades.
- *"Compensation impact?"* None on eligibility. Faster approvals pull commission timing forward, which is flagged for the compensation policy owners.
