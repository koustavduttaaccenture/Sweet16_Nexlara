# Target Commercial Systems Landscape: Direction of Change

**Audience:** Nexlara business leadership (CRO, VP Commercial Finance, GCF, CX Transformation) and sales leadership.
**Level:** business view. It covers which systems Nexlara should keep, change, replace or retire, and why.
Technical detail is in [target-architecture.html](target-architecture.html). The current POC is described in
[architecture.md](architecture.md).

**Sources:** the challenge brief (`docs-oryginal/participant-brief.md`) and the stakeholder answers
(`docs-oryginal/business-answers.md`, decisions D1–D14). Where they disagree, the stakeholder answers win.

This is a direction for the whole Quote-to-Approval landscape, not only for the Quote Draft Assistant. Some changes
below go beyond what our solution delivers. They are marked as such.

---

## 1. Summary

Nexlara does not have a tooling problem. It has a **landscape problem**. The commercial facts of one deal (price,
floor, phasing, terms, evidence, the approval decision itself) live in up to eight places: an Excel file, the Pricing
App, the Deal Modelling Tool, D365 CPQ, DHI, ServiceNow tickets, e-mail threads and people's memory. Every hand-over
between them is a chance for a stale price, a typo or an unrecorded decision. That is exactly what the data shows:
DATA_ERROR is the top rejection reason, 46% of first submissions fail, and 3.4% of deals bypass approval.

The direction is simple to state:

> **One place to build the deal (D365), one place that knows the rules (a Rules Service owned by the business),
> one place where decisions are recorded (an audit ledger), and an AI assistant that does the busywork in between.
> Every tool that exists only to work around a gap in that picture goes away once the gap is closed.**

| Bucket | Systems | In one line |
|---|---|---|
| **Eliminated** | Excel pricing template · Pricing App (as a separate app) · Deal Modelling Tool · AskQ2C · e-mail/phone as an approval channel | They exist to compensate for gaps in the quoting platform. Close the gap and they have no job left. |
| **Potentially replaced** | DHI flag engine · ML approval score · ONE360 | They do a real job, but the way they do it doesn't fit the target. Replacement depends on a parallel run or a business decision. |
| **Changed** | D365 Sales (CRM) · D365 CPQ · ServiceNow · Microsoft Teams / 365 · DocuSign (process around it) · reporting | They stay, but their role changes, in some cases significantly. |
| **New** | Commercial Rules Service · AI Quote Assistant · Decision audit ledger · Commercial insights and learning loop · *(beyond our scope)* subscription and usage data capability | New capabilities that the target process needs and today's landscape doesn't have. |
| **Deliberately unchanged** | DoA tiers · D365 as the system of record · e-signature | Constraints, or things that already work. |

---

## 2. Why the landscape has to change

The tools were added one by one, each to fix one local pain. Together they produce four structural problems that no
single tool can fix.

1. **The truth about a deal is split.** The price the customer sees first (Excel) is not the price in the quote
   (CPQ), and neither is checked against the price list (Pricing App). AEs re-key everything by hand (Mia, 3.1).
   Every split creates a reconciliation job, and reconciliation is what FBS spends €380 per quote on.
2. **Validation happens too late.** LEP, phasing and policy problems surface at submit or at the approver's desk,
   while the customer is waiting (Lars, 4.3). Every rejection then restarts all checks. That is the 1.8 cycles and
   9.2 days.
3. **Decisions happen outside the system.** Approvers decide by e-mail, Teams or phone. Waivers and bypasses look
   the same in the data (Priya, 1.4). Nobody can tell which of the 13 approved quotes with blockers were legitimate.
   For a CFO facing an audit, that is the most expensive problem on the list.
4. **The landscape was built for perpetual licences.** The business is moving from 80% perpetual to 80%
   subscription and consumption. Nothing in today's landscape validates ASC 606 evidence (SSP per performance
   obligation, constrained estimate for overage), and the auditors have already flagged it (Priya, 2). A tool
   landscape that makes subscription deals harder works directly against the five-year strategy.

There is also a strategic reason. Sasha's question for 2027 is whether a competitor without this approval machinery
will win simply by answering faster. The target landscape should make **speed the default for simple deals** and keep
human judgement for complex ones. Adding another tool on top won't do that.

---

## 3. How we decided each system's fate

We applied the same six tests to every system. They are meant to be reusable when new tools are proposed later.

| Test | Question | If the answer is "yes"… |
|---|---|---|
| **T1. Workaround test** | Does the tool exist only because the quoting platform lacks something? | It goes once the platform closes that gap. |
| **T2. Single-truth test** | Does it hold a copy of a commercial fact that lives somewhere else too? | Keep one owner of the fact. The copy goes. |
| **T3. Explainability test** | Can the business read, own and change the rules inside it? | If not, the rules move to a place the business owns. |
| **T4. Record test** | Are decisions made in it but not recorded with actor, time and reason? | It stops being a decision channel. It can stay as a notification channel. |
| **T5. Strategy test** | Does it make subscription and consumption quoting harder or blind to ASC 606? | It must change or go. |
| **T6. Commodity test** | Does it do a standard job well, with no Nexlara-specific logic? | Keep it and integrate it. Don't rebuild it. |

---

## 4. Eliminated systems

### 4.1 Excel pricing template

**Today:** the AE builds the first, non-binding offer in a custom Excel template within 24 hours of qualification,
using rates looked up in the Pricing App. The offer goes to the customer, and later the AE re-keys it into CPQ line by
line.

**Why it goes (T1, T2):**
- It is the **origin of the most common rejection reason**. A stale price or a typo in Excel goes straight through
  to CPQ, because nothing checks one against the other (Mia, 3.1).
- It creates **two versions of the commercial promise**. The customer sees the Excel price first. Then CPQ adds
  auto-attached AI units at a different price, and the customer starts questioning the deal (brief §4).
- It is **the reason for re-keying**, which is a large share of the 6.4 hours of AE admin per deal.
- It holds no logic the business needs. Its only real value is speed: an offer within 24 hours.

**What replaces it:** the first offer is generated **from the D365 quote itself**, in an early "indication" state.
The customer sees prices from the official catalogue from day one, including any auto-attached units, so there are no
surprises later.

**Condition to switch off:** producing an indication in D365 must be **at least as fast as Excel**. If it is slower,
sellers will keep their spreadsheets ("If it blocks me, I'll go around it", Lars 4.4). The AI assistant is what makes
this fast enough.

**Risk if we keep it:** the DATA_ERROR problem cannot be fixed. Validation in CPQ can't catch an error that was
introduced before CPQ.

### 4.2 Pricing App (as a separate application)

**Today:** a stand-alone lookup for SKU rates, LEP thresholds and the product catalogue.

**Why it goes (T1, T2):**
- It holds **the same facts that the quote needs**, but CPQ doesn't check against it. Two places with prices means
  prices drift.
- A lookup tool is only needed when the quoting screen doesn't show the right price. If the catalogue lives where the
  quote is built, nobody needs to look anything up.
- For ASC 606, the catalogue also needs to carry **SSP per SKU**. 20 of 66 SKUs have none today (Priya, 2). It is
  better to fix that once, in the one place that feeds the quote, than in a side tool.

**Important:** the *function* doesn't disappear. The **price list and catalogue become master data inside D365**,
with a clear owner (Pricing / GCF). Only the separate app goes.

**Condition to switch off:** the catalogue is migrated, reconciled and owned, and the Pricing App has run read-only
for one quarter without anyone needing it.

### 4.3 Deal Modelling Tool (DMT)

**Today:** an offline tool used by FBS to simulate multi-year phasing and ramps. It has no integration with CPQ.

**Why it goes (T1, T2, T5):**
- Its result is **re-keyed into CPQ**, and phasing is a frequent source of errors (DHI-C-002, Year-1 below 50% of
  ACV).
- Phasing is **more important, not less, in a subscription world**: ramps, multi-year terms and consumption commits
  are the norm. A critical calculation should not live in an offline side tool used by a few specialists.
- The phasing rule (Year 1 ≥ 50%) is a **business rule**, so it belongs in the Rules Service where it is visible and
  versioned.

**What replaces it:** ramp simulation built into the quoting screen, with the phasing rule checked live.

**Condition to switch off:** FBS confirms that the new simulation handles the complex enterprise cases they use the
DMT for today. FBS should run this parity check, because they know the edge cases.

### 4.4 AskQ2C (policy chatbot)

**Today:** an internal Q&A chatbot on commercial policy. Its accuracy degrades on edge cases.

**Why it goes (T3):**
- It answers from policy documents, but it is **not connected to the rules that actually decide** whether a quote
  passes. It can give an answer that the approval process then contradicts.
- Sellers don't want to ask "what is the policy". They want to know **what to change in this quote** (Lars, 4.2).
  A generic chatbot can't answer that.

**What replaces it:** the AI Quote Assistant answers policy questions *in the context of the quote*, from the same
rules the Rules Service enforces, so the answer and the verdict can't disagree.

**Condition to switch off:** the two run in parallel and are compared on known edge cases.

### 4.5 E-mail, phone and chat as an approval channel

**Today:** approvers get an e-mail notification. Decisions, questions and "quick calls to the right person" happen
over e-mail, Teams and phone. Offline approvals are not recorded in CPQ.

**Why it goes (T4):** this is the **source of the audit gap**. A decision that isn't recorded with actor, timestamp and
rationale can't be told apart from a bypass. It also drives the "black box" perception and the relationship bias that
sellers complain about: approvers who don't know the AE reject without calling (Lars, 4.1).

**What replaces it:** approvers decide in a structured approval card (in Teams, where they already work) that records
the decision, the reason code and, for a waiver, the rationale. If an approval genuinely happens offline, it is logged
as a structured "offline approval" record. Anything not recorded counts as a bypass in reporting.

**Note:** Teams and e-mail stay. Only their use **as the place where decisions are made** goes. See 6.4.

---

## 5. Potentially replaced systems

These do a real job. Whether and when they are replaced depends on evidence from a parallel run or on a business
decision.

### 5.1 DHI (Deal Health Index) flag engine. Replacement: likely

**Today:** policy-compliance flags inside CPQ, with technical descriptions and no resolution guidance. Flags correlate
with rejection only loosely: some clean quotes are rejected and some quotes with blockers are approved.

**Why it is a replacement candidate (T3, T5):**
- The business can't read or change the rules. Flag texts are "written by engineers for engineers" (Lars, 4.2).
- It **doesn't cover ASC 606** (SSP, variable consideration) and doesn't distinguish subscription from perpetual
  needs.
- It has no concept of a **waiver** with authority and rationale, which is why waivers and bypasses can't be told
  apart today.

**Replacement:** the Commercial Rules Service (see 7.1). It covers the same checks plus ASC 606, explains each issue in
plain language, links it to the quote line, and records waivers.

**Why "potentially", not "eliminated":** DHI is embedded in CPQ and other processes may depend on its flags. We
propose a **parallel run**: map every DHI flag to a rule, compare results on live quotes, and switch DHI off only when
they agree, or the differences are understood and accepted by GCF.

### 5.2 ML approval score. Replacement: business decision needed

**Today:** a model by Data Science that predicts first-pass approval. About 80% accuracy reported, 45% on this data
(Mia, 3.5). It is unexplained and ignored by most AEs.

**Why it is in question:**
- An unexplained score **doesn't change behaviour**. AEs either ignore it or game it ("above 0.7 usually gets
  through").
- At 45% accuracy it should **not** influence routing or approvals (D14).
- The Rules Service gives a better signal for the seller: which rules fail, what to change, and how often that
  problem usually gets through anyway.

**Options for the business:**
1. **Retire** it from the seller's screen and replace it with rule-based explanations. This is our recommendation for
   sellers.
2. **Repurpose** it as a portfolio signal for GCF (where is approval risk building up before quarter-end), where an
   imperfect score is still useful in aggregate.

Either way it stays advisory and outside the rules. Data Science (James Kaur) owns the decision.

### 5.3 ONE360 (customer 360 view). Replacement: evaluate later

**Today:** contract history, entitlements and cloud tenants.

**Why we keep it for now:** it is the **only source of entitlement data**. That data is needed to catch the
entitlement half of DATA_ERROR (business answers, open point 7) and to preload renewal quotes.

**Why it is on the "evaluate" list:** in a subscription-first business, contract, entitlement and usage data become
the core of every renewal and upsell. If Nexlara introduces a subscription management capability (see 7.5), ONE360's
role may be absorbed by it. That decision belongs to the subscription roadmap, not to this initiative.

---

## 6. Changed systems: they stay, with a new role

### 6.1 D365 Sales (CRM)

**Stays because** it is the system of record for accounts and opportunities, and the strategic platform (T6).

**What changes:**
- **The pipeline ACV estimate is clearly labelled as an estimate.** It is 3–5× the configured BOM and unaudited
  (James, 3.2). For any configured quote, the quote wins. A large gap is reported as a finding, not silently trusted.
- **Renewals become proactive.** Renewal opportunities already exist in CRM years ahead. In the target, risk signals
  trigger a prepared renewal draft for the CRE well before expiry, instead of the CRE starting from scratch. This is
  the mechanism behind the renewal churn number Sasha wants to bank (3.6).

### 6.2 D365 CPQ

**Stays because** it is the system of record for quotes (brief constraint 2).

**What changes. This is the biggest shift in the landscape:**
- **The deal is built here from the first minute**, including the first non-binding offer. There is no pre-work in
  Excel.
- **It validates as the seller works**, by calling the Rules Service, not at submit.
- **Submit is gated.** A quote can only be submitted if the current version has been validated. This is the
  technical lever against bypasses, not another policy memo.
- **Removing an auto-attached AI unit becomes a decision in the quote** (with a reason), not a ServiceNow ticket.
- **After approval, real admin fixes (typos, contacts) are logged without a new approval.** Changes to price,
  quantity, terms, billing or close date still need re-approval (Priya and Mia, D6).

**Open point for IT:** "D365 CPQ" may be native D365 Sales quoting or a partner CPQ product built on D365. The
business direction is the same either way, but the integration effort differs.

### 6.3 ServiceNow

**Stays because** IT support and incident management are a standard job (T6).

**What changes:** it **stops being part of the commercial process**. Today a commercial decision (removing an AI unit)
and confusing error messages both end up as tickets. In the target, commercial decisions are made in the quote and
errors are explained there. ServiceNow keeps real IT incidents, such as the quoting platform or the assistant being
down.

**Impact:** fewer commercial tickets for the support team. That team's work shifts towards platform reliability.

### 6.4 Microsoft Teams / Microsoft 365

**Stays because** it is where people already work (T6).

**What changes:** Teams becomes the **structured approval channel**. Approvers receive an approval card with a short,
plain summary: what is unusual, which rules are failing, and why this approval tier is needed. They approve or reject
with a reason code, and every decision is recorded. E-mail goes back to notification only.

**Why this matters for adoption:** approvers don't get a new tool. They get a better version of the message they
already receive.

### 6.5 DocuSign and the contract step

**DocuSign stays unchanged** (T6). The **process around it changes**: contracts come from the approved quote, and
small post-signature admin corrections no longer reset the approval. Commercial changes still do.

### 6.6 Reporting

**Today:** GCF Ops reports, such as the 54% first-pass rate, built from CPQ data that can't separate waivers from
bypasses or mandated approvals from habit.

**What changes:** reporting is built on the **decision record** (see 7.3), so it can finally answer the questions the
business asked: true first-pass rate, approvals per revision compared with what the DoA mandates, waivers compared
with bypasses, and the outcomes of auto-approval in shadow mode.

---

## 7. New capabilities

### 7.1 Commercial Rules Service: policy as a business asset

**What it is:** one place that holds every commercial and compliance rule (price floor, phasing, terms, ASC 606
evidence, DoA routing, auto-approval eligibility) in a form the business can read, version and approve.

**Why it is needed (T3, T5):**
- Today the rules are scattered across DHI, CPQ configuration, the Pricing App, the DMT, AskQ2C answers and
  approvers' heads. That is why the same quote can pass with one approver and fail with another.
- A rule change becomes a **governed business decision**: proposed, tested against historical deals, approved by
  GCF, then published as a new version. Every evaluation records which version was used, which is exactly what
  auditors ask for.
- It is **deterministic**: the same quote always gets the same verdict. AI never decides validity.
- It is what makes **auto-approval safe to discuss** with the CFO. The conditions (value threshold, standard terms,
  no open blockers, SSP documented, ASC 606 check) are explicit, auditable rules (D1, D2). It currently runs in shadow
  mode until the CFO signs off.

### 7.2 AI Quote Assistant: inside D365, not next to it

**What it is:** AI agents that draft the quote from the seller's description, explain every issue in plain language,
propose specific fixes, simulate phasing and answer policy questions, all inside the quoting screen.

**Why it is needed:**
- It is what makes eliminating Excel, the DMT and AskQ2C **acceptable to sellers**. Without it, removing those tools
  would only add work, and the brief is clear that more seller work means no adoption.
- It turns DHI-style flags into "what to change, and does this usually get through anyway" (Lars, 4.2).
- It frees FBS from repetitive calculation and error-chasing for the complex deals where they add value.

**Clear limits, enforced in the system rather than by instruction:** the assistant can propose commercial changes. It
can **never** set prices outside the catalogue, attach evidence (MCCA, SoW, SSP, overage estimate), grant waivers or
approve anything. Every change it proposes is accepted or rejected by a person and recorded. If the AI is unavailable,
quoting continues without it.

### 7.3 Decision audit ledger

**What it is:** a tamper-evident, append-only record of every validation, assistant action, human decision, waiver,
offline approval and auto-approval, each with actor, timestamp and rationale.

**Why it is needed (T4):**
- Brief constraint 3 requires it, and today nothing provides it.
- It is the only way to separate **legitimate waivers from bypasses** (Priya, 1.4) and to move the bypass rate from
  3.4% towards below 1%.
- It is what auto-approval needs before the CFO can sign off: every automatic decision traceable, and a sample
  checked by a person (D7).

### 7.4 Commercial insights and learning loop

**What it is:** analytics on top of the decision record. It covers KPIs, a post-audit queue for auto-approvals, and a
regular review of rejection reasons that feeds rule changes.

**Why it is needed:** without a loop, the same rejection reason keeps appearing on the same AE's deals (brief §16).
With it, each recurring rejection becomes either a rule that catches it before submit or a catalogue change. It also
answers the KPI the brief leaves open, approvals per revision, by comparing actual approvals with what the DoA mandates
(D13).

### 7.5 Subscription and usage data capability. Beyond our scope, but needed

**What it is:** a reliable source of subscription contracts, billing terms and actual usage (consumption, overage)
per customer.

**Why we flag it:**
- The strategy depends on subscription and consumption, but the landscape has **no billing-frequency field in CPQ**
  (business answers, open point 5) and **no usage data** for constraining the variable-consideration estimate under
  ASC 606.
- Renewal churn prediction, uncapped-overage risk and consumption renewals (all on the "always human" list, D3) need
  usage data to work well.
- Without it, ASC 606 evidence for consumption deals stays a manual attestation.

This is not part of our solution, but the target landscape is incomplete without it. It should be on the
subscription-transition roadmap, and it may also decide the future of ONE360 (5.3).

---

## 8. What we deliberately do not change

| Item | Why it stays as is |
|---|---|
| **DoA tiers** | Set by the Board, and GCF can't move them (Mia, 1.3). We change how approvals are prepared, presented and recorded, not who must approve. |
| **D365 as the system of record** | Brief constraint and strategic platform. Every new capability writes back to D365 or works inside it. |
| **Auto-approval going live** | Not without CFO sign-off and an answer to "who is accountable when it's wrong" (Mia, 1.1). Until then it runs in shadow mode: eligibility is measured and logged, and the deal still goes to the DoA tier. |
| **e-signature, ERP and finance systems** | Outside the scope of quote-to-approval, and they work. |

---

## 9. Sequencing: what goes first and why

The order follows **value and dependencies**: retire first what causes the most rework, but only once its replacement
is proven.

| Order | Change | Why this order |
|---|---|---|
| 1 | Catalogue and prices trusted in D365, Rules Service live, AI assistant in the DACH pilot | Everything else depends on one trusted price list and one rule set. |
| 2 | Excel template retired for pilot AEs. AI unit removal moved into the quote. | Biggest source of DATA_ERROR and re-keying. Quick, visible win for sellers. |
| 3 | Approvals in structured Teams cards, decision ledger, offline approval capture | Bypass and audit gap. Gives the CFO the evidence base for auto-approval. |
| 4 | DHI in parallel with the Rules Service. ML score decision. | Needs a run of real quotes to compare. |
| 5 | Pricing App, DMT, AskQ2C and DHI retired after parity | Only after their replacements have proven themselves in the pilot. |
| 6 | Auto-approval live (after CFO sign-off). Proactive renewals. Rollout to other regions. | Needs the ledger and the shadow-mode evidence from steps 3–5. |
| 7 | Pre-approved deal catalogue for Corporate, plus the subscription and usage capability | Builds on all of the above. Part of the wider subscription roadmap. |

Steps 1–3 fit the 90-day Phase 1 that Sasha asked for: working on real DACH data, a number for recovered ARR, and
sellers using it without being told to (5).

---

## 10. Impact on people and teams

| Team | Impact | How we handle it |
|---|---|---|
| **AEs / CREs** | Less admin (target 6.4 h → 2.5 h per deal). One screen instead of five tools. | They keep the final decision. A fast route outside the happy path. The assistant is not used to monitor sellers (Lars, 4.1). |
| **FBS** | Repetitive calculation and error-chasing goes away. The work shifts to complex deals. | FBS runs the parity checks for the DMT and DHI and becomes the expert user of the new tools. The brief names their fear of being cut out, and this gives them a defined role. |
| **Approvers** | Cleaner submissions, plain summaries, decisions in Teams | They keep authority. Waivers stay with the right tier. |
| **GCF** | Portfolio visibility, an audit trail, and ownership of the rule set | GCF approves rule changes and reviews the auto-approval sample. |
| **Pricing team** | The Pricing App goes. They become owners of catalogue master data in D365. | Ownership transfer before switch-off. |
| **ServiceNow support** | Fewer commercial tickets | The focus shifts to platform reliability. |
| **AskQ2C / DMT maintainers** | Tools retired | Their knowledge goes into rules and test cases during the parallel run. |
| **Data Science** | ML score repurposed or retired | Decision owner (James Kaur). |

**Compensation note (brief constraint 7):** commission is paid on booking, so anything that speeds up approval helps
sellers. However, auto-approval criteria may reward "minimal" quotes built to pass (Lars, 4.5). That is why
auto-approval runs in shadow mode with sampling first, and why any compensation effect has to be flagged explicitly to
Sales Ops before going live.

---

## 11. Key risks

| Risk | Mitigation |
|---|---|
| Sellers keep Excel because D365 feels slower | Retire it only when the indication from D365 is at least as fast. Track Excel offers that still appear. |
| Catalogue data isn't clean enough to be the single source | Migrate and reconcile before switching off the Pricing App. The Rules Service reports every mismatch. |
| Retiring DHI loses checks nobody documented | Parallel run with a flag-by-flag mapping. GCF signs off on the differences. |
| AI gives a wrong or confident-sounding answer | AI never decides validity or approves. Rules decide, and humans accept every change. Uncertainty is shown. |
| Auto-approval approves a bad deal | Shadow mode until CFO sign-off. Deterministic sampling. Accountability agreed beforehand. |
| Partner CPQ makes integration harder | Clarify the CPQ product early. The design isolates it behind one integration point. |

---

## 12. Decisions needed from the business

1. **Accountability** for a wrong auto-approval (system owner, GCF, or the approver of the tier). This blocks
   auto-approval going live.
2. **CFO sign-off** on the auto-approval threshold (€250K under discussion) and governance.
3. **Owner of the Commercial Rules Service** content. We propose GCF, with Commercial Finance for ASC 606 rules.
4. **ML approval score:** retire from the seller screen, or repurpose for GCF portfolio view (Data Science).
5. **Catalogue master data ownership** after the Pricing App is retired.
6. **Subscription and usage data capability:** confirm that it belongs on the subscription-transition roadmap.
7. **SSP for perpetual SKUs:** is SSP evidence required for them too (Priya, open point 6)?
