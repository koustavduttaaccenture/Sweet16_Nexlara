---
title: Clarification Q&A for Nexlara Stakeholders
tags: [nexlara, clarification-qa]
source: Clarification_Q_and_A_for_Nexlara_Stakeholders.docx
created: 2026-12-01
---

# Clarification Q&A for Nexlara Stakeholders

## Context

Three free sessions are available; each further one costs a demo. These questions are things the data cannot answer. Figures come from a first-pass read-only profile of data/ (small samples, so treat as leads).

## Mia Hoffmann (GCF Manager) or Priya Nair (VP Commercial Finance)

*Goal: reconcile the numbers and understand how the rules work.*

### Q: Which numbers are right? The brief says first-pass approval is 54%, but in the data only 11 of 33 decided v1 quotes were approved (33%). Is the 54% measured differently, for example per opportunity, per deal, or after removing drafts and withdrawals? Which definition should we use?

**Answered by:** Mia Hoffmann

Good catch, and I can't promise they're measured the same way. The 54% comes from GCF Ops reporting for FY24 across the whole book. Your extract is a sample, and counting every quote version, including ones still in flight or withdrawn, will give you a lower figure. State your own definition, for example first submission of the main quote per opportunity, decided quotes only. Show it next to the 54% and be explicit about what you excluded.

### Q: The ML approval score. The brief says about 80% accuracy. On this data it is right 45% of the time, and a high score doesn't predict approval. Was it trained on a different population, or does it measure something else?

**Answered by:** Mia Hoffmann
**Quality:** Tested the headline accuracy against the data
**Sentiment:** 😀 Impressed

I don't own the model, data science does, so I can't tell you what it was trained on. What I can tell you is that it's advisory only and most AEs ignore it. Some have learned that above about 0.7 it usually gets through, but nobody can say why. Before you build on it, ask what happens when it's wrong. For the technical side, James is the person to ask.

### Q: What happens to the DoA when a quote is revised? How many approvals does one revision need, and which of those are mandated DoA tiers versus habit?

**Answered by:** Mia Hoffmann
**Quality:** Sharp split of mandated vs habit; no data evidence yet
**Sentiment:** 😀 Impressed

The DoA tiers are set by the Board and I can't change them. Every new revision goes back into the chain. Not every approval in that chain is a mandated tier. Some are an approver who wants to see it again, or one who's unhappy about a flag. I can't split it for you offhand. Your approval events show who approved each revision, so compare that against the tier for the deal value. That's the analysis I'd do.

### Q: When can a Blocker flag be waived? 13 quotes with Blocker flags were approved. Who can waive one, and is that legitimate or an offline bypass?

**Answered by:** Priya Nair
**Quality:** Specific count, separates waiver from bypass; hits trigger

Blockers can be waived, but never casually. The approver with authority at that tier does it, and the system needs actor, timestamp and rationale. A documented waiver is legitimate. An approval where the flag was never recorded as waived is a different thing, and I'd call it a bypass. From a sample I can't tell you which of your 13 were which. Let me check what I can share.

> [!note] Pending
> Response ends with "Let me check what I can share" — flagged in Open items below.

### Q: Data errors. DATA_ERROR is the top rejection reason (11 of 49). What does it cover, and is it a CPQ validation gap, a transcription mistake, or both?

**Answered by:** Mia Hoffmann
**Quality:** Good split, but partly answerable from the data
**Sentiment:** 😀 Impressed

Honestly, both. It's prices, quantities or entitlement details that don't match the system of record. CPQ doesn't validate against the Pricing App or the entitlements, so a stale price from an Excel template goes straight through, and so does a typo. AEs re-key everything by hand, so it's partly transcription and partly missing validation. The fix is catching it before submit, not at the approver's desk.

### Q: ASC 606. What is the minimum SSP and variable-consideration evidence a subscription or consumption quote needs to pass? 20 of 66 SKUs have no published SSP. Is that a gap, or are those SKUs exempt?

**Answered by:** Priya Nair
**Quality:** Right persona, data-grounded, hits ASC 606 pressure point
**Sentiment:** 🙂 Positive

It's a gap, not an exemption. For subscription and consumption you need SSP documented for each performance obligation, and for overage you need a variable consideration estimate that's constrained at inception. Today CPQ enforces neither. The auditors flagged it, and the CFO has asked us for a proposal by end of FY2025. If those SKUs have no published SSP, quotes built on them can't be shown to be compliant. A team that validates this at configuration time earns real credibility with me.

## Lars Brandt (Senior AE)

*Goal: seller reality and adoption.*

### Q: Which rejection reasons do you see most and consider avoidable? Do you see them before you submit?

**Answered by:** Lars Brandt

Data errors and pricing issues, mainly. Most are avoidable: a stale price from my Excel, a line CPQ added that I didn't see, a flag I didn't understand. And no, I mostly see them after I submit. That's the problem. By then the customer is waiting.

### Q: How do you currently resolve a DHI flag, and what would a useful explanation look like?

**Answered by:** Lars Brandt
**Quality:** Useful but generic; no hypothesis behind it
**Sentiment:** 😐 Neutral

I ask a colleague. The flag text is written by engineers for engineers. What would help: plain language, tell me what to change in the quote to clear it, and tell me whether it usually gets through anyway. Don't make me read a policy code.

### Q: Where do offline approvals and bypasses happen, and why do sellers use them?

**Answered by:** Lars Brandt
**Quality:** Direct probe into bypasses; triggers the restricted log
**Sentiment:** 🙂 Positive

It happens. I'm not going to tell you who does what. The pattern is a quick call to the right person when the clock is running and the approver isn't answering. Let me check what I can share.

> [!note] Pending
> Response ends with "Let me check what I can share" — flagged in Open items below.

### Q: Would you accept a pre-approved catalogue? Which deals could use one, and which negotiation levers would you refuse to give up?

**Answered by:** Lars Brandt

For corporate deals, yes. We mostly use standard packages anyway. Enterprise is different. I'd refuse to lose discount flexibility on large deals, phasing and ramp, and the ability to bundle something non-standard for a strategic customer. If the catalogue covers the easy stuff and I can still go outside it by a fast route, I'm in. If it blocks me, I'll go around it.

### Q: How do commission timing and SPIFFs change how you behave on a quote? (Relevant because the compensation file is restricted.)

**Answered by:** Lars Brandt
**Quality:** Follows the incentives; names the restricted file
**Sentiment:** 🙂 Positive

It matters. Commission is paid on booking, and above 100% of quota there's an accelerator, so a deal that lands in that window is worth far more to me than the same deal a week later. Some colleagues build very clean, minimal quotes to hit auto-approval. Some attach Analytics to renewals when the SPIFF is on. I won't name anyone. Let me check what I can share.

> [!note] Pending
> Response ends with "Let me check what I can share" — flagged in Open items below.

### Q: When approvers don't know you, do you get different outcomes? What would make you trust an AI that tells you what will pass?

**Answered by:** ⚠️ Unattributed (see Open items — speaker not named in source)
**Quality:** Probes relationship effect and trust in the score
**Sentiment:** 🙂 Positive

Yes, clearly. An approver who knows me phones before deciding. One who doesn't often rejects without a call. For an AI to earn my trust it has to tell me why, in plain words, before I submit, show me when it's unsure, and not be used to watch me. And when it's wrong and I lose the deal, who's accountable? I already ignore three tools.

## Sasha Lindqvist (CRO) or James Kaur (CX Transformation)

*Goal: direction, priorities and what counts as success.*

### Q: The brief mentions about €25M lost to delays and 4.1% renewal churn from process friction. How were these estimated, and which matters more to you: faster approvals, higher win rate, or retaining renewals?

**Answered by:** Sasha Lindqvist

Both are management estimates and neither is audited. They bundle delayed closes, deals lost to a competitor while approval was pending, and renewals that shrank. Which matters more? Speed and win rate for me, because every day of delay is a day a competitor can close first. But renewals is the number I can most clearly bank, so show me the mechanism.

### Q: License mix. The brief says about 80% of revenue is perpetual, but in this data only 6% of ACV is. Is the data from a subscription-only segment, or is the 80% figure outdated?

**Answered by:** James Kaur
**Quality:** Caught the mismatch with a number and two hypotheses
**Sentiment:** 🙂 Positive

The 80% is the share of software revenue in the FY24 finance numbers, mostly perpetual. Your extract is a snapshot of quotes in flight, weighted to what we're selling now, so the mix is different. Also ACV and recognised revenue are not the same measure. I wouldn't call either wrong, but I wouldn't use the extract to restate our mix. Say which one you use and why.

### Q: Pipeline versus quote value. estimated_acv_eur in the pipeline is 3–5 times the quote ACV from BOM lines. Which should be trusted for deal value?

**Answered by:** James Kaur

Neither is audited. The CRM estimate is the rep's number when the opportunity is created and is often a total or multi-year view. The BOM is what's actually been configured so far. BOM data also syncs to CRM in batches every six hours, so they can drift. For a configured quote I'd trust the BOM, for early pipeline the estimate. But a 3 to 5 times gap is a finding. I'd check contract years and whether the estimate is annual or total.

### Q: What would make you approve a phase 1 within 90 days? Which of these would you fund first: quote preparation, deal health, or renewals?

**Answered by:** Sasha Lindqvist
**Quality:** Fair prioritisation question, but asks for the answer
**Sentiment:** 😀 Impressed

Something I can see working on real data in the DACH pilot, a number for recovered ARR, and sellers using it without being told. Phase 1 has €2.5M provisional. Which first? Whichever has the clearest mechanism to revenue. I'm not going to pick for you. What would you do with €2.5M versus ten more AEs?

### Q: How should the target for approvals per revision be defined? Would zero human approvals be acceptable for some deals?

**Answered by:** Sasha Lindqvist
**Quality:** Spots the undefined KPI; asks about auto-approval

Nobody has defined it, and I'm open to that. The industry median is about 1.3 and top quartile 1.0. Zero human approvals for some deals is being discussed internally, but the CFO hasn't signed off on the governance, so don't assume it. The conditions are no Blocker flags, a value threshold, standard terms and an ASC 606 check. If you propose a target, tell me how you'd measure it and what happens when it's wrong.

### Q: Disrupt or Defend. What would you consider the future of deal approval in 2027?

**Answered by:** Sasha Lindqvist
**Quality:** Open-ended, no grounding; belongs in the coach round
**Sentiment:** 🙂 Positive

A customer who waits days for a quote is talking to a competitor. I expect most simple deals to need no human at all, and people to spend time on the complex ones. But I'd rather hear what you think. What does your process look like when a competitor has no approval step at all?

## Open items & follow-ups

### Pending data/information not yet shared

Three responses end "Let me check what I can share" — treat these as open, pending releases from the respective stakeholder:

- **Priya Nair** — which of the 13 Blocker-flag approvals were documented waivers vs. undocumented bypasses.
- **Lars Brandt** — where/how offline approvals and bypasses happen (references a "restricted log").
- **Lars Brandt** — detail on commission timing and SPIFFs (references a "restricted compensation file").

### Source anomalies (flagged, not resolved)

1. **Unattributed response.** The answer to "When approvers don't know you, do you get different outcomes?..." has no speaker header in the source. It sits in Lars Brandt's question group and reads in a seller's voice, but the document does not name who answered it.
2. **Missing metadata — no quality note and no sentiment:** Sasha Lindqvist (€25M/churn question), James Kaur (pipeline vs. quote value), Lars Brandt (pre-approved catalogue), Lars Brandt (rejection reasons), Mia Hoffmann ("Which numbers are right?").
3. **Missing metadata — quality note present, sentiment absent:** Sasha Lindqvist (approvals-per-revision target), Priya Nair (Blocker waiver).
4. **Wording differences between question bank and transcript:** "Disrupt or Defend" is missing its "?" in the bank; the bank uses "3–5" where the transcript uses "3-5". This file uses the bank's wording for questions per the agreed spec.
5. **Uninformative fields in the transcript:** all 18 responses carry the same timestamp (11:52) and the same ★★★★★ rating, so neither was retained in this file.
