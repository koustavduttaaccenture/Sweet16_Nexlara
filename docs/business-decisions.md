# Business decisions applied in the POC (ruleset v1.3.0)

Source of truth: [docs-oryginal/business-answers.md](../docs-oryginal/business-answers.md) (revised stakeholder Q&A).
This file maps each answer to the code that implements it and lists what is still open. Rule changes should cite a
decision id from here.

**What changed in the revision.** The GCF answer on the auto-approval proposal is no longer part of the Q&A. That
answer was the only source of: the €250k figure, a separate renewal track, the human-review list (high-risk
customer, discount beyond band, term/billing change, uncapped overage, consumption renewal), "close date is not an
admin fix, typos and contacts are", and the post-audit sample. Ruleset v1.3.0 removes or re-labels those items.
v1.2.0 stays published (immutable) and still evaluates as before.

## Decisions

| # | Business answer (who) | Implementation |
|---|---|---|
| D1 | Zero-touch approval is discussed but the CFO has not signed off: "don't assume it" (Sasha Lindqvist) | `auto_approval.mode: shadow`: eligibility is computed and logged, but the quote still goes to the DoA tier |
| D2 | Conditions: no Blocker flags, a value threshold, standard terms, an ASC 606 check (Sasha Lindqvist). Approved discount bands and pre-approved catalogue (brief, Direction F) | `route_approval` checks: no open Blocker, no Warning, ACV ≤ `max_acv_eur`, Standard T&C + signed MCCA, SSP on every line, discount within band, catalogue-only. **€250k is a team assumption**: no stakeholder gave a number |
| D3 | "No Blocker flags": a waived Blocker is still a flag (Sasha Lindqvist) | `human_review_triggers: {waived_blocker: true}` is the only trigger in v1.3.0 |
| D4 | Pre-approved catalogue: yes for Corporate; Enterprise needs a fast route outside it (Lars Brandt) | Same Corporate, catalogue-only track for new business and renewals. Enterprise quotes go to the DoA chain |
| D5 | SSP for every subscription/consumption performance obligation; a missing SSP is a gap, not an exemption; validate at configuration time (Priya Nair) | R-606-001 (Blocker). Drafts mark SSP as documented only if the catalogue publishes it |
| D6 | Overage needs a variable consideration estimate constrained at inception (Priya Nair) | R-606-003 (Blocker); evidence only a human can set |
| D7 | Every new revision goes back into the approval chain (Mia Hoffmann) | `post_approval_changes.administrative_fields: []`: every change after approval, including close date, typos and contacts, needs re-approval |
| D8 | "If you propose a target, tell me how you'd measure it and what happens when it's wrong" (Sasha Lindqvist) | Team proposal: every (shadow) auto-approval is an `AUTO-APPROVAL` decision event (actor, timestamp, rationale) with a deterministic post-audit sample (10%, assumption) and a review queue on the Trace page |
| D9 | Blocker waiver only by the approver with authority at that tier, with actor, timestamp and rationale; an unrecorded waiver is a bypass (Priya Nair) | `Waiver` model, `waiver_problems`, `hitl_waive_blocker()`; replay splits approved-with-blockers into waived / no rationale / bypass |
| D10 | DATA_ERROR = prices, quantities, entitlements not matching the system of record; catch before submit (Mia Hoffmann, Lars Brandt) | R-DATA-004 (Blocker): list price and LEP must match the catalogue |
| D11 | Trust the BOM for a configured quote; a 3–5× CRM gap is a finding (James Kaur) | R-DATA-003 (Info) |
| D12 | Plain language, what to change, whether it usually gets through, show uncertainty, don't monitor the seller (Lars Brandt) | Prompts; historical pass-through per flag; assumption-based rules marked unconfirmed |
| D13 | First-pass rate: state our own definition next to the reported 54% (Mia Hoffmann) | Evals: first decided submission per opportunity, exclusions listed |
| D14 | Approvals per revision: compare approvals with the DoA tier; median 1.3, top quartile 1.0 (Mia Hoffmann, Sasha Lindqvist) | Evals: approvals per revision vs `doa.required_approvals` |
| D15 | ML score is advisory only, right 45% of the time (Mia Hoffmann) | Not used by any rule; evals report its accuracy |

## Open points (owned by the business)

1. **Accountability** when an auto-approval (or the AI) is wrong (Lars Brandt, Sasha Lindqvist).
2. **CFO sign-off** on auto-approval governance. Until then auto-approval runs in shadow mode.
3. **Value threshold** for auto-approval. €250k is our assumption.
4. **Administrative changes after approval.** Can any field (typos, contact details) skip re-approval? Today none can.
5. **Extra human-review cases** that were in v1.2.0 but have no source now: high-risk customers, term or billing
   changes, uncapped overage, consumption renewals. Confirm or drop.
6. **Post-audit sample rate** (assumed 10%).
7. **Perpetual SSP**: the stated minimum evidence covers subscription/consumption only.
8. **Consumption and R-606-003**: the variable consideration rule is stated for overage; applying it to Consumption is an assumption.
9. **Mandated approvals per DoA tier** (assumed 1/2/3).
10. **Entitlement checks** for DATA_ERROR need a source that the extract does not have.
11. **Pending stakeholder releases** ("let me check what I can share"): which of the 13 blocker approvals were waivers
    vs bypasses (Priya Nair); offline approval log and SPIFF/compensation detail (Lars Brandt).
12. **Renewal with no approver in the data** (no prior quote on the opportunity, or primary and secondary
    both OOO): the POC lets the AE pick any available First Approver and logs it as "chosen by AE". Confirm who
    should own these (e.g. a regional queue or the AE's manager) instead of a free choice.
