# Business Q&A: answers from Nexlara stakeholders

These are cleaned-up meeting notes from the stakeholder Q&A round. The raw paste was in `tmp.md`. The answers
below are the **source of truth** for the business rules in this POC. Where the code implements an answer, the
"Implementation" line names the rule id or module.

**Stakeholders** (roles from `participant-brief.md`):

| Person | Role |
|---|---|
| Sasha Lindqvist | Chief Revenue Officer (CRO) |
| Priya Nair | VP Commercial Finance |
| Mia Hoffmann | GCF Manager, DACH |
| James Kaur | Head of CX Transformation |
| Lars Brandt | Senior AE, Enterprise |

> Attribution: the raw notes put the speaker name before each question. Two entries had no name, and their
> speakers are inferred from context and marked *(inferred)*.

---

## 1. Auto-approval, re-approval and accountability

### 1.1 Auto-approval proposal for renewals (Mia Hoffmann, *inferred*)

**Question.** About 70% of renewal quotes are under €500K with standard terms, but only 20% are clean enough
to auto-approve today. The proposal:
- **Auto-approve:** renewals under €500K with standard terms, priced at or above the price floor, within the
  standard discount band, SSP documented, and no open Blocker flags.
- **Always reviewed by a person:** high-risk customers, discounts beyond the standard band, and changes to
  billing or contract length.
- **No re-approval:** administrative fixes after approval (typos, contact details, close date), with the
  system logging who changed what, when and why.

Alternative wording: "no price change beyond the standard uplift and no open compliance flags".

**Answer.**
- The structure is right, and sizing it from the data is good. It is within policy in principle. The Board sets
  the DoA and GCF can't move it, but auto-approval for low-risk deals inside a tier is open for discussion.
- **Threshold.** The number under discussion is closer to **€250K**, not €500K, and the **CFO has not signed off**
  even on €250K. A €500K threshold needs evidence and a quantified downside for when the system is wrong.
- **Wording.** Use the first wording. "SSP documented and no open Blocker flags" can be audited. "No open
  compliance flags" is too vague.
- **Add** an **ASC 606 check at configuration time**.
- **Add to the human list:** **uncapped overage** and **consumption renewals**.
- **Close date is NOT an admin fix.** It can move a deal across a quarter and change revenue recognition. Typos
  and contact details are admin fixes. Anything touching **price, quantity, terms or billing** needs
  re-approval.
- **Audit.** Keep a record of every auto-approval (actor, timestamp, rationale), and have a person check a
  **sample** of them.
- **Open question back to us:** who is accountable when an auto-approval is wrong?

*Coach feedback:* a concrete, data-sized proposal to the right persona, but the €500K threshold was not justified.

### 1.2 Approvals per revision as a KPI; zero-touch deals (Sasha Lindqvist)

**Answer.**
- Nobody has defined this KPI, and Sasha is open to a definition. The industry median is about **1.3** approvals
  per revision and the top quartile is **1.0**.
- Zero human approvals for some deals is being discussed internally, but **the CFO has not signed off on the
  governance, so don't assume it**.
- The conditions under discussion are: **no Blocker flags, a value threshold, standard terms, and an ASC 606 check**.
- If we propose a target, we must say how it is measured and what happens when it is wrong.

### 1.3 DoA and revisions (Mia Hoffmann)

**Answer.**
- The Board sets the DoA tiers and GCF can't change them.
- **Every new revision goes back into the approval chain.**
- Not every approval in the chain is a mandated tier. Some are habit: an approver who wants to see the quote
  again, or one who is unhappy about a flag.
- Suggested analysis: compare the approval events per revision with the DoA tier required for the deal value.
  The difference is the share of approvals that are habit rather than mandate.

### 1.4 Blocker waivers (Priya Nair)

**Answer.**
- Blockers **can be waived, but never casually**. Only the **approver with authority at that tier** can waive
  one, and the system must record **actor, timestamp and rationale**.
- A documented waiver is legitimate.
- An approval where the flag was **never recorded as waived** is a **bypass**.
- Priya can't say which of the 13 approved quotes with Blocker flags were waivers and which were bypasses.

---

## 2. ASC 606 (Priya Nair)

**Question.** What is the minimum SSP and variable-consideration evidence? 20 of 66 SKUs have no published SSP.
Is that a gap, or are those SKUs exempt?

**Answer.**
- It is **a gap, not an exemption**.
- Subscription and consumption quotes need **SSP documented for each performance obligation**.
- Overage needs a **variable consideration estimate, constrained at inception**.
- CPQ enforces neither today. The auditors flagged this, and the CFO wants a proposal **by end of FY2025**.
- Quotes built on SKUs with no published SSP **cannot be shown to be compliant**.
- A team that validates this **at configuration time** earns real credibility.

---

## 3. Data quality and numbers

### 3.1 DATA_ERROR rejections (Mia Hoffmann)
- DATA_ERROR means prices, quantities or entitlement details that don't match the system of record. It is the
  top rejection reason (11 of 49).
- The cause is **both** missing validation and transcription. CPQ doesn't validate against the Pricing App or the
  entitlements, so a stale price from an Excel template goes straight through, and so does a typo. AEs re-key
  everything by hand.
- The fix is **catching it before submit**, not at the approver's desk.

### 3.2 Pipeline ACV vs quote ACV (James Kaur)
- `estimated_acv_eur` in the pipeline is 3–5 times the BOM ACV. **Neither number is audited.**
- The CRM estimate is the rep's number from when the opportunity was created. It is often a total or multi-year
  figure.
- The BOM is what has actually been configured. BOM data syncs to CRM **in batches every 6 hours**, so the two can
  drift.
- **For a configured quote, trust the BOM. For early pipeline, use the estimate.**
- A 3–5× gap is itself a finding. Check the contract years, and whether the estimate is annual or total.

### 3.3 License mix (James Kaur)
- The brief's "80% perpetual" is the share of **software revenue** in the FY24 finance numbers.
- The data extract is a snapshot of **quotes in flight**, weighted to what is being sold now. ACV and recognised
  revenue are different measures.
- Neither number is wrong. Don't use the extract to restate the company's mix. **State which number we use and why.**

### 3.4 First-pass approval rate definition (Mia Hoffmann)
- The 54% comes from GCF Ops reporting for FY24 across the whole book. The extract is a sample, and counting
  every version (including in-flight and withdrawn quotes) gives a lower number: 11 of 33 decided v1 quotes,
  or 33%.
- **Define our own measure**, for example "first submission of the main quote per opportunity, decided quotes
  only". Show it next to the 54%, and be explicit about what is excluded.

### 3.5 ML approval score (Mia Hoffmann)
- Data Science owns the model, and Mia doesn't know what it was trained on. It is **advisory only**, and most
  AEs ignore it.
- Some AEs have learned that a score above ~0.7 usually gets through, but nobody can say why.
- On this data it is right only 45% of the time. Ask "what happens when it's wrong" before building on it. James
  Kaur owns the technical side.

### 3.6 €25M loss and 4.1% renewal churn (Sasha Lindqvist)
- Both are **unaudited management estimates**. They bundle delayed closes, deals lost to a competitor while
  approval was pending, and renewals that shrank.
- Sasha's priority is **speed and win rate**. Renewals are the number Sasha can most clearly bank, so we must
  show the mechanism.

---

## 4. Seller experience (Lars Brandt)

### 4.1 Trust in an AI that predicts approval (*inferred*: Lars Brandt)
- Approvers who know the AE phone before deciding. Approvers who don't often reject without a call.
- To earn trust, the AI must **say why in plain words before submit**, **show when it is unsure**, and **not be
  used to monitor the seller**.
- If the AI is wrong and the deal is lost, who is accountable? "I already ignore three tools."

### 4.2 DHI flags
- Today Lars asks a colleague. The flag text is written by engineers for engineers.
- Wanted: **plain language**, **what to change in the quote to clear the flag**, and **whether it usually gets
  through anyway**. "Don't make me read a policy code."

### 4.3 Rejection reasons
- Mostly data errors and pricing: a stale price from Excel, a line CPQ added that the AE didn't see, a flag the AE
  didn't understand. Most are avoidable.
- AEs mostly **see them after submit**, while the customer is waiting.

### 4.4 Pre-approved catalogue
- **Corporate: yes.** Corporate deals mostly use standard packages anyway.
- **Enterprise** sellers won't give up three things: discount flexibility on large deals, phasing and ramp, and
  non-standard bundles for strategic customers.
- Acceptable if the catalogue covers the easy deals and there is a **fast route outside it**. "If it blocks me,
  I'll go around it."

### 4.5 Incentives (compensation file is restricted)
- Commission is paid **on booking**, with an accelerator above 100% of quota. Timing matters a lot to the seller.
- Some AEs build very clean, minimal quotes **to hit auto-approval**.
- Some attach Analytics to renewals when a SPIFF is on.

### 4.6 Offline approvals and bypasses
- They happen: a quick call to the right person when the clock is running and the approver isn't answering. No
  names given ("let me check what I can share").

---

## 5. Strategy (Sasha Lindqvist)

- **Future of approval (2027):** a customer who waits days for a quote is talking to a competitor. Most simple
  deals should need no human, and people should spend their time on complex deals. *(Coach: open question with
  no grounding; better suited to the coach round.)*
- **Phase 1 funding in 90 days:** three things would convince Sasha: visibly working on real data in the
  **DACH pilot**, a number for **recovered ARR**, and **sellers using it without being told to**. Phase 1 has
  **€2.5M provisional** funding. Sasha won't pick between quote preparation, deal health and renewals: fund
  whichever has the clearest mechanism to revenue. Sasha also asks: €2.5M vs ten more AEs?

---

## 6. Decisions applied in the POC (ruleset v1.2.0)

| # | Business answer | Implementation |
|---|---|---|
| D1 | Auto-approval threshold ~€250K; CFO not signed off, so don't assume zero-touch | `auto_approval.max_acv_eur: 250000`, `mode: shadow`: eligibility is computed, logged and sampled, but the quote still goes to the DoA tier |
| D2 | Conditions: no Blocker, value threshold, standard terms, within discount band, SSP documented, ASC 606 check | `route_approval` checks in `rules/engine.py`. Renewals have their own track (`auto_approval.renewals`) |
| D3 | Human list: high-risk customer, discount beyond band, billing/term change, uncapped overage, consumption renewal | `auto_approval.human_review_triggers`: each trigger is listed in the routing reasons |
| D4 | SSP is required for every subscription/consumption performance obligation; no exemptions | R-606-001 now also covers `Subscription`. Drafts mark SSP as documented only if it is published |
| D5 | Overage needs a constrained variable consideration estimate at inception | New Blocker **R-606-003**: evidence only a human can set (`variable_consideration_estimate`) |
| D6 | Close date is not admin; price/qty/terms/billing need re-approval; typos/contacts don't | `post_approval_changes` in the YAML + `classify_amendment()` + `hitl_amend_after_approval()` |
| D7 | Every auto-approval is audited (actor, timestamp, rationale) and a sample is checked by a person | `AUTO-APPROVAL` decision event with a deterministic `post_audit_sample` flag, `hitl_review_auto_approval()`, and a review queue in the Trace page |
| D8 | Blocker waiver only by an approver at the required tier, with actor + timestamp + rationale; unrecorded = bypass | `Waiver` model, `hitl_waive_blocker()` (authority check), waived blockers listed separately. Replay splits "approved despite blockers" into waived and bypass |
| D9 | DATA_ERROR: catch price mismatches against the system of record before submit | New Blocker **R-DATA-004** (list price/LEP must match the catalogue) |
| D10 | Trust BOM over CRM estimate; a 3–5× gap is a finding | New Info rule **R-DATA-003** (BOM vs CRM estimate; says whether the estimate looks like a total) |
| D11 | Plain language, what to change, does it usually pass anyway, show uncertainty | Prompts lead with plain language. Report shows the historical pass-through rate per flag and marks assumption-based rules |
| D12 | First-pass rate: define our own measure, show it next to the 54% | Evals: "first decided submission per opportunity" measure next to the reported 54%, with exclusions listed |
| D13 | Approvals per revision: mandated (DoA) vs habit | Evals: approvals per revision vs DoA-mandated approvals; benchmark 1.3 median / 1.0 top quartile |
| D14 | ML score is advisory, 45% accurate | Not used by any rule. Evals report its accuracy |

## 7. Open questions still owned by the business

1. **Accountability** for a wrong auto-approval (the system owner, GCF, or the approver of the tier?).
2. **CFO sign-off** on the auto-approval governance and threshold. Until then auto-approval runs in shadow mode.
3. **High-risk customer threshold**: we assume `renewal_risk_score >= 0.7` (to be confirmed).
4. **Post-audit sample rate**: we assume 10% (to be confirmed).
5. **Billing data**: CPQ has no billing-frequency field. "Billing change" is approximated by a license-model
   change or a non-flat ramp.
6. **Perpetual SSP**: the minimum evidence was stated for subscription/consumption. Do perpetual SKUs without a
   published SSP also need one?
7. **Entitlement checks** (DATA_ERROR) need an entitlement source that the extract does not have.
