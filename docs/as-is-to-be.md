# Deal Approval Landscape: As-Is → To-Be

Business view of what changes in the Quote-to-Approval landscape: which systems are eliminated, replaced, changed or
added, and why. It also answers the brief's questions on supporting tools (§12 Direction G, §16): *which tools can
be retired immediately, which need a replacement first, what it would take, and what it means for the teams that use
and maintain them.*

**Sources and evidence codes** used in the **Basis** column:

| Code | Source |
|---|---|
| **B** | `docs-oryginal/participant-brief.md` |
| **BA** | `docs-oryginal/business-answers.md` (decisions D1–D14, which take precedence over the brief) |
| **D** | synthetic data extract in `docs-oryginal/*.csv` |
| **A** | our assumption, not yet confirmed by Nexlara |

A to-be resting mainly on **A** is a hypothesis to test, not a decision.

---

## 1. Summary

| System / element | As-is | To-be | Change | Basis | When |
|---|---|---|---|---|---|
| Excel pricing template | First customer offer, then re-keyed into CPQ | First offer generated from the D365 quote | **Eliminated** | B, BA, D | Phase 1 (pilot) |
| Pricing App | SKU rates and LEP lookup, outside CPQ | Phase 1: price reference for validation. Later: decided after investigation. | **Under investigation** | B, BA; target A | Phase 1 → 2 |
| Deal Modelling Tool | Offline phasing simulation for complex deals (FBS), results re-keyed | Phase 1: phasing rule checked live in the quote. DMT stays for complex simulation. Later: decided after investigation. | **Under investigation** | B, D; target A | Phase 1 → 2 |
| AskQ2C | Generic policy chatbot | Policy answers in the context of the quote, from the same rules that decide | **Replaced (hypothesis)** | B; target A | Phase 2 |
| DHI flags | Technical flags in CPQ: no guidance, no ASC 606, no waivers | Commercial Rules Service | **Replaced** | B, BA, D | Parallel in Phase 1, off in Phase 2 |
| E-mail / phone approvals | Where decisions actually happen, unrecorded | Notification only. Decisions recorded in a structured step. | **Eliminated as decision channel** | B, BA | Phase 1 |
| D365 CRM | Opportunities, unaudited ACV estimate | Estimate labelled as such. Renewal drafts prepared proactively. | **Changed** | BA; renewals A | Phase 1–2 |
| D365 CPQ | Quote built after Excel, validated at submit | Deal built here from minute one, validated continuously, submit gated | **Changed (biggest)** | B, BA, D | Phase 1 |
| ServiceNow | IT tickets + AI-unit removal + error escalation | IT incidents only | **Narrowed** | B; target A | Phase 1 |
| Microsoft Teams | Informal approver/AE chat | Structured approval channel | **Changed** | B; surface A | Phase 1 → 2 |
| ONE360 | Contract history, entitlements | Also the source for entitlement checks | **Changed (role grows)** | B, BA | Phase 2 |
| DocuSign | e-signature | Unchanged | **Kept** | B | none |
| Commercial Rules Service | does not exist | One versioned, business-owned rule set | **New** | BA | Phase 1 |
| AI Quote Assistant | does not exist | Drafts, explains and proposes fixes inside D365 | **New** | B, BA | Phase 1 |
| Decision audit ledger | does not exist | Every decision with actor, time and rationale | **New** | B, BA | Phase 1 |

---

## 2. Supporting tools: retirement readiness

This is the brief's question in §16: *"What would it take to eliminate each one? Which could be retired immediately?
Which need a replacement first?"*

| Tool | Readiness | What it would take | Teams affected |
|---|---|---|---|
| **Excel template** | **Replacement first** | A non-binding offer from D365 at least as fast as Excel (24 h). CPQ must allow a quote with incomplete header fields. | AEs/CREs: daily habit change. Template owner unknown (Q). |
| **E-mail / phone as decision channel** | **Replacement first** | Structured approval step with reason codes. Offline approval record. Approver adoption. | Approvers, GCF |
| **ServiceNow (AI-unit removal)** | **Replacement first** | AI-unit removal as an in-quote action with a reason, *and* an answer to why removal is ticketed today (Q). | ServiceNow support team: fewer commercial tickets |
| **DHI** | **Transition period** (parallel run) | Flag-to-rule mapping, a parallel run on live quotes, GCF sign-off on the differences | GCF Ops, CPQ admins, approvers |
| **AskQ2C** | **Transition period** | In-quote policy answers proven on AskQ2C's known edge cases. Scope confirmed (Q). | AskQ2C owners (unknown) |
| **Pricing App** | **Not decided**. Used in Phase 1. | Find the price and LEP master. Decide between eliminating the app and keeping it as the pricing team's authoring tool. | Pricing team, IT |
| **DMT** | **Not decided**. Kept in Phase 1. | Find out what DMT calculates beyond the Year-1 split. Parity on FBS's complex cases. | FBS (main users), DMT maintainers (unknown) |

**Honest summary:** none of the supporting tools can be retired immediately. Each needs a replacement or a parallel
run first. For the Pricing App and the DMT, we don't yet know enough to decide.

---

## 3. Systems in detail

### Excel pricing template: **Eliminated**
- **As-is:** the AE prices the first, non-binding offer in Excel within 24 h of qualification, using Pricing App rates.
  CPQ isn't involved yet. Later the AE re-keys it into CPQ line by line. (B §3.2 steps 2 and 4)
- **To-be:** the first offer comes from the D365 quote in an early "indication" state, with catalogue prices from day
  one.
- **Why:** DATA_ERROR is the top rejection reason: 11 of 49 rejections (D). Stale prices from the template and typos
  go straight through because CPQ doesn't check them (BA 3.1). The template also creates a second commercial promise
  to the customer, which auto-attached AI units then contradict (B §4). It holds no business logic, only speed.
- **What it takes:**
  - An offer from D365 at least as fast as Excel. Otherwise sellers keep their spreadsheets: "If it blocks me, I'll go
    around it" (BA 4.4).
  - CPQ must accept a quote while header fields (dates, channel) are still unknown (B §3.2 step 3).
- **Impact:** AEs/CREs change a daily habit. That is the biggest adoption risk in the list.

### Pricing App: **Under investigation**
- **As-is:** stand-alone lookup of SKU rates and LEP. CPQ doesn't validate against it (BA 3.1). LEP is also held in
  CPQ, so at least two copies of the price floor exist.
- **To-be, Phase 1:** the Pricing App is the price reference. The Rules Service checks every quote line against it,
  which closes the DATA_ERROR gap without touching price ownership. Sellers no longer need it as a separate lookup,
  because prices come into the quote.
- **To-be, later:**
  - If it is **only a viewer** over a master held elsewhere, it is eliminated.
  - If it is **where prices and LEP are maintained**, it stays as the pricing team's authoring tool and feeds CPQ.
- **Why not decide now:** the real problem is **two unreconciled copies of the price floor**. The target is one price
  and LEP master shared with CPQ. Which system that should be, and how much else the app does, is unknown. Deciding
  now would be a guess.
- **Impact:** pricing team (ownership of price master data), IT (integration).

### Deal Modelling Tool (DMT): **Under investigation**
- **As-is:** offline phasing simulation, "used by FBS for complex deals; no integration with D365 CPQ" (B §9). The AE
  configures phasing manually in CPQ (B §3.2 step 5), and DHI flags point to a CPQ `phase_builder` field (D), so CPQ
  has its own phasing. The DMT is a separate what-if tool, and its result is re-keyed.
- **Evidence:**
  - Phasing is mainstream: 52 of 85 quotes have phasing applied (D).
  - 7 of 49 rejections are PHASING_NONCOMPLIANT, and approvers repeatedly comment "Year-1 ACV is X% of total… Adjust
    phasing" (D).
  - Enterprise sellers won't give up phasing and ramp flexibility (BA 4.4).
  - **No source says the DMT is unnecessary.** The data doesn't show which deals went through it.
- **To-be, Phase 1:** the phasing rule is checked live in the quote, and the AE sees the Year-1 share while building
  the ramp. The DMT stays for complex simulation.
- **To-be, later:** retire it, integrate it with the quote, or keep it, depending on what it calculates beyond the
  Year-1 split (scenarios, revenue or ARR schedule, margin, cash flow?).
- **Why:** the certain part is that the rule check and the re-keying must move into the quote. The uncertain part is
  whether the quote can replace a simulation tool that specialists rely on for complex deals. Removing it too early
  would hit exactly the enterprise deals Lars says sellers won't compromise on.
- **Also unclear:** how the 50% rule is calculated. The approvers' comments say "of total contract value". Our POC
  rule assumes an annualised basis. The DMT owner should confirm.
- **Impact:** FBS are the main users. The brief names their fear of being cut out (B §6). They should run the
  investigation and the parity check.

### AskQ2C: **Replaced (hypothesis)**
- **As-is:** internal policy Q&A chatbot, "accuracy degrades on edge cases" (B §9). It is not connected to the rules
  that decide.
- **To-be:** policy questions answered in the context of the quote, from the same rules that validate it.
- **Why:**
  - An answer that can contradict the approval verdict is worse than no answer.
  - Sellers want "what do I change in *this* quote", not a policy code (BA 4.2).
  - "I already ignore three tools" (BA 4.1).
- **Why only a hypothesis:** no stakeholder commented on AskQ2C, and we don't know its scope or usage.
- **What it takes:** a parallel run on AskQ2C's known edge cases. If AskQ2C also covers other Q2C areas (billing,
  provisioning), only the quoting part is replaced.

### DHI (Deal Health Index): **Replaced**
- **As-is:** flags inside CPQ, written "by engineers for engineers" (BA 4.2). There is no resolution guidance, no ASC
  606 check (BA 2) and no waiver record. That is why waivers and bypasses can't be told apart (BA 1.4).
- **To-be:** the Commercial Rules Service runs all checks, including ASC 606 (SSP per performance obligation, overage
  estimate). It explains each issue in plain language, links it to the quote line and records waivers.
- **Why one engine:** two rule sources would give two verdicts on the same quote, the same problem as two price
  floors.
- **What it takes:** a flag-to-rule mapping and a parallel run. DHI is switched off when the results agree, or GCF
  accepts the differences.
- **Q:** which other reports or processes consume DHI flags?
- **Impact:** GCF Ops (reporting), CPQ admins, approvers (new issue descriptions).

### E-mail / phone approvals: **Eliminated as decision channel**
- **As-is:** approvers get an e-mail notification. Decisions and questions happen by e-mail, Teams or phone, and
  offline approvals are not recorded (B §3.2 step 9, B §4, BA 4.6).
- **To-be:** e-mail is a notification only. Every decision, waiver and offline approval is recorded with actor, time
  and rationale. An unrecorded approval counts as a bypass (D8).
- **Why:** it is the audit gap (bypass 3.4%, constraint 3) and the cause of the "black box" and relationship bias
  (BA 4.1).

### D365 CRM: **Changed**
- **As-is:** opportunities and accounts. The ACV estimate is 3–5× the configured quote and is unaudited (BA 3.2).
- **To-be:**
  - For a configured quote, the quote value wins, and a large gap is reported as a finding (D10).
  - Risk signals trigger a prepared renewal draft for the CRE well before expiry (A, based on Direction C).
- **Why:** renewals are the number Sasha can most clearly bank, so we need a mechanism, not a dashboard (BA 3.6).

### D365 CPQ: **Changed (biggest change)**
- **As-is:** used only after Excel. Lines are re-keyed, problems surface at submit, every change restarts all checks,
  and removing an AI unit needs a ServiceNow ticket.
- **To-be:**
  - The deal is built here from the first minute.
  - It is validated as the seller works.
  - Submit is possible only for a validated version.
  - AI-unit removal is a decision in the quote, with a reason.
  - Admin fixes after approval (typos, contacts) are logged without re-approval. Price, quantity, terms, billing and
    **close date** still need re-approval (D6).
- **Why:** it stays the system of record (constraint 2). Fixing quality where the quote is built removes the rework
  loop (1.8 cycles, 9.2 days).
- **A / Q:** in line with the brief, CPQ runs on Dynamics 365 / Dataverse. Microsoft has no product called "D365 CPQ",
  so it is either native D365 Sales quoting or a partner CPQ on D365. The direction is the same, but the integration
  effort differs. CPQ also has no billing-frequency field, so "billing change" can only be approximated (BA open
  point 5).

### ServiceNow: **Narrowed**
- **As-is:** IT tickets, AI-unit removal requests (7 of 45 auto-attached lines, D) and error escalation.
- **To-be:** IT incidents only. Commercial decisions and error explanations move into the quote.
- **Why:** a ticket queue is the wrong place for a commercial decision. It adds days and loses the reason.
- **Q:** why is removal ticketed today? If it is a deliberate control (for example, an AI attach-rate target), the
  in-quote action needs the same control, such as a reason code or an approval.

### Microsoft Teams: **Changed**
- **As-is:** informal chat between approvers and AEs (B §3.2 step 9).
- **To-be:** approvers receive a short, plain summary (what is unusual, which rules fail, why this tier) and decide
  with a reason code. The decision is recorded.
- **A / Q:** we assume Teams is acceptable as the approval surface. Approvers might prefer to decide in D365.

### ONE360: **Changed (role grows)**
- **To-be:** also the source for entitlement checks before submit, which covers the entitlement half of DATA_ERROR
  (BA 3.1, open point 7).
- **Q:** is the data reliable and accessible?

### DocuSign: **Kept**
- Unchanged. Only the process around it changes (see D365 CPQ).

---

## 4. New components

| Component | Why it is needed | Basis |
|---|---|---|
| **Commercial Rules Service** | One rule set for price floor, phasing, terms, ASC 606, DoA routing and auto-approval eligibility. It is versioned, deterministic and approved by the business. It replaces DHI and the rules hidden in tools and approvers' heads, and it is the basis for any auto-approval discussion with the CFO. | BA 1.1, 1.2, 2 |
| **AI Quote Assistant** | Makes retiring Excel (and later possibly the DMT and AskQ2C) acceptable to sellers: it drafts, explains and proposes fixes inside D365. It never sets prices outside the catalogue, attaches evidence, waives or approves. People accept every change, and quoting works without it. | B §12 A, D, G; BA 4.1, 4.2 |
| **Decision audit ledger** | A tamper-evident record of every validation, assistant action, decision, waiver and offline approval. It is the only way to separate waivers from bypasses, and a precondition for auto-approval. | B constraint 3; BA 1.1, 1.4 |

---

## 5. Process changes

The brief requires the future-state design to say what changes, what stays, where humans remain in the loop, which
DoA tiers remain and what triggers auto-approval (B §15).

| Topic | As-is | To-be |
|---|---|---|
| When problems are found | At submit or by the approver | While the quote is being built |
| Rejection | Free-text comment by e-mail, all checks restart | Reason code. Targeted fix, re-validated in seconds. A new revision still re-enters the chain (BA 1.3). |
| Waiver | Not distinguishable from a bypass | Only by an approver at or above the required tier, with a rationale. Anything unrecorded is a bypass (D8). |
| DoA tiers | Set by the Board | **Unchanged.** Every tier remains (BA 1.3). |
| Auto-approval | 12%, criteria unclear | Eligibility (≤ €250K, standard terms, no open blockers, within discount band, SSP documented, ASC 606 check) is computed and logged in **shadow mode**. The deal still goes to its DoA tier until the CFO signs off (D1, D2). |
| Always reviewed by a person | Not defined | High-risk customer, discount beyond band, billing or term change, uncapped overage, consumption renewal (D3) |
| Change after approval | Everything re-approved | Typos and contacts logged only. Price, quantity, terms, billing and close date re-approved (D6). |

**Where humans stay in the loop:**
- **AE/CRE:** accepts or rejects every proposed change, attaches evidence, decides to submit.
- **Approvers:** every DoA decision and every waiver.
- **GCF:** reviews a sample of auto-approval-eligible deals and approves every rule change.

---

## 6. Assumptions and open questions

| # | Topic | Assumption for now | To investigate | Owner |
|---|---|---|---|---|
| 1 | Pricing App | Phase 1 uses it as the price reference | Source of truth for list price and LEP (also held in CPQ). Scope of the app. Is it needed once prices are in the quote? | Pricing / GCF + IT |
| 2 | DMT | Kept in Phase 1. Only the phasing rule moves into the quote. | What it calculates beyond the Year-1 split. How many deals use it. Who maintains it. How the 50% rule is calculated (total vs annualised). | FBS |
| 3 | CPQ product | Runs on Dynamics 365 / Dataverse, as the brief states | Native D365 Sales quoting or a partner CPQ? | IT / D365 platform |
| 4 | Excel offer | CPQ can produce a non-binding offer with incomplete header fields | Is that possible? Who owns the template? | CPQ owner, Sales Ops |
| 5 | AskQ2C | Mainly quoting and approval questions | Scope, usage, owner | CX Transformation |
| 6 | AI-unit removal | The ServiceNow ticket is an accident of tooling, not a control | Why removal is ticketed today | Product / Pricing |
| 7 | DHI consumers | Only the quoting and approval process uses DHI | Other reports or processes that depend on DHI flags | GCF Ops |
| 8 | Approval surface | Teams is acceptable for approvers | Teams or D365? | GCF, approvers |
| 9 | Billing frequency | Approximated (licence-model change, non-flat ramp) | Add a field to CPQ? | CPQ owner |
| 10 | Entitlements | ONE360 is the source | Data quality and access | ONE360 owner |
| 11 | Auto-approval | Shadow mode only | Who is accountable when it is wrong? CFO sign-off on €250K. | CFO / GCF |
| 12 | High-risk customer, sample rate | risk ≥ 0.7, 10% post-audit sample | Confirm the values | GCF |
| 13 | SSP for perpetual SKUs | Not required | Is SSP evidence needed? | VP Commercial Finance |
| 14 | Tool run costs | Unknown | Licence and maintenance cost of each supporting tool (needed for the business case) | IT / Finance |
