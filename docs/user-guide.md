# User guide: the business pages

The Quote Draft Assistant replaces the Excel quote template. The seller (an AE for new deals, a CRE for renewals)
enters what they know. The assistant completes the quote from D365, checks it against every rule and explains
each issue in plain language, **before** the quote reaches an approver. The seller always makes the final decision.

**Rules of the game**
- **Rules decide, the AI explains.** Only the deterministic Rules Service decides whether a quote passes and who must
  approve it. The AI agent drafts the quote, changes commercial content when asked, and writes the explanation.
- **Evidence comes from people.** Signed MCCA, SoW, Legal sign-off, SSP schedule and variable consideration
  estimate are only ever confirmed by a person, never by the agent.
- **Every action is recorded.** Every click that changes the quote is logged with who, when and why (see Trace & Audit).

Choose who you are in the sidebar (AE, CRE, approver, GCF). The choice is recorded on every action.

---

## 1 · Quote Draft (the main screen)

The idea behind the screen: **fill in what you know, generate, fix, decide.** You don't have to complete every
field. Gaps are filled from D365 or by the assistant, and the source of each value is shown.

### Step 1: Deal context
- Pick the **D365 opportunity**. Account, segment, geography, deal motion, term and close date come from CRM.
  Without an opportunity you enter them manually.
- **Deal motion** decides which agent works on the quote, using fixed rules rather than AI: the motion you choose
  wins, otherwise the opportunity's motion is used, otherwise the words "renew" or "extend" in your description.
  Net New, Upsell and Cross-sell go to the 🆕 **New Deal agent**. Renewal and Restructure go to the 🔁 **Renewal agent**.
  The button shows which agent will run.
- Set the term, T&C type, MCCA status and an optional ramp (% of annual value billed in each year).

### Step 2: Products
- Add SKUs from the catalogue in the table. **Leave the discount blank** to use the pre-approved band. This keeps a
  Corporate catalogue deal eligible for auto-approval.
- **Or describe the deal in words** (e.g. "3-year HCM for 2,000 users, 15% off"). The agent finds the SKUs and builds the BOM.
- Prices always come from the catalogue. Nobody types a price.
- Under **Evidence already available**, tick only what you really have (Legal sign-off, SoW, variable consideration
  estimate, and so on).

Click **Generate quote draft**. With the LLM switched off you still get a full deterministic draft, the validation
and the fixes. Only the narrative is simpler.

### Step 3: Work through the five tabs
| Tab | What you do there |
|---|---|
| 🤖 **Assistant** | Read the summary: what the agent did, issues in plain words (rule id in brackets), whether that issue usually gets through anyway, and what only you can provide. **Confirm** the values and changes the agent inferred. |
| 🧾 **Quote draft** | The header with the source of every field (user / d365 / agent_inferred), the BOM, ACV, TCV and Year-1 ACV. |
| 📏 **Validation** | Verdict (PASS/FAIL), Blockers, Warnings and Info items, and the **approval route** (DoA tier, whether the quote would auto-approve, why a person must review it). |
| 🛠️ **Fixes & evidence** | One card per issue. 🤖 *assistant can apply* → **Apply**. 🙋 *needs your evidence* → **Confirm**, or **Reject**. Each click re-validates the quote and is logged with your rationale. An **approver** can waive a Blocker here, but only at the right DoA tier and with a rationale. |
| ✅ **Decision** | **Submit** (only when PASS), **Submit & request waiver** (FAIL with a required rationale; the approver decides), **Save as draft** or **Discard**. Submit writes the mock CPQ payload. |

**Auto-approval is in shadow mode.** "Would auto-approve" means the quote meets every condition, but it still goes
to the DoA approver because the CFO has not signed off on zero-touch approval. The assistant never tells the seller
that a quote is approved.

**Change after approval.** After a submit you can change the account name, contact or close date, with a
required reason. Under ruleset v1.3.0 **every change creates a new revision that goes back for approval**.

### Working on a renewal (CRE)
Renewals start from what the customer already has, not from an empty form:

1. Pick the renewal opportunity (demo: `OPP-2025-00118`, a high-risk account) and **leave the products table
   empty**. The BOM of the last **approved** quote on that opportunity is preloaded from D365. The draft tab
   shows which quote it came from. Auto-attached AI units are not carried over.
2. **Health check.** The 🧾 tab shows the account's renewal signals: risk score, adoption, NPS, price increase,
   competitive threat and whether CRE engagement has started.
3. **What the Renewal agent does:**
   - Finds **Deprecated, Sunset Notice and Perpetual** SKUs and proposes their catalogue successors. It only swaps
     them if you asked it to in the description, e.g. "renew for 3 years, move to successor SKUs".
   - Suggests a **pricing and term strategy** based on the risk signals. For example: high risk with low adoption
     means no uplift, plus a multi-year term with adoption services; low risk with high adoption means the standard
     uplift. It warns when a high-risk account has no CRE engagement.
   - Reads the **history of the opportunity** (earlier rejections and approver comments) and explains how this
     draft avoids the same rejection.
4. Validation, fixes and the decision work exactly as for a new deal. Renewals follow the same auto-approval
   conditions as new business (Corporate, catalogue-only, Standard T&C, SSP on every line, no Blocker).
   Enterprise renewals always go to the DoA chain.
5. Typical renewal blockers: a **missing SSP** on subscription or consumption lines (a gap, not an exemption, so
   Revenue Accounting must supply it), and a **variable consideration estimate** for overage or usage lines. Both
   are evidence only a person can confirm.

Use **🔎 Open trace for this run** to see exactly what the agent and the rules did.

---

## 2 · Trace & Audit
- **Post-audit queue**: (shadow) auto-approval decisions selected for a human check. A GCF reviewer agrees or
  disagrees, with a rationale.
- For any run: a **decision tree** (who did what, under which parent step), a **timeline**, **rule evaluations**
  (with ruleset version and hashes) and **human actions**.
- The log is append-only and hash-chained, so any tampering is detectable. This replaces offline approvals that
  leave no record.

## 3 · Evals
- Replays **every historical quote** through the current ruleset: the historical outcome next to the assistant's
  outcome, and whether the assistant would have caught the issue before submit.
- KPIs follow the stakeholders' definitions. First-pass rate (our definition, shown next to the reported 54%),
  approvals per revision compared with the number the DoA requires (the difference is approvals out of habit),
  approvals despite Blockers split into waiver and bypass, and the accuracy of the ML score (advisory only).
- **Quote detail**: the minimal changes needed to pass every rule, a plain-language explanation and the AE's decision.

## 4 · Rules
- The consolidated, versioned ruleset: every rule with its severity, source system, remediation and an
  ⚠️ marker on assumptions. It also shows DoA routing and the auto-approval conditions.
- **Compare versions** shows what changed between rulesets (e.g. v1.2.0 → v1.3.0). Published versions never
  change; a new rule means a new version.
- Decisions and open business points: [business-decisions.md](business-decisions.md).
