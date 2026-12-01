# Architecture — Nexlara Quote Draft Assistant (POC → Phase 1)

## 1. Design principle

**The LLM proposes, the rules decide, the human owns the decision.**

- **Agents** (Microsoft Agent Framework, models on Azure AI Foundry) understand the seller's intent, complete the draft, explain issues and propose fixes.
- **Rules Service** (deterministic and versioned, with no LLM involved) is the only authority on validity and approval routing.
- **AE / CRE** accepts or rejects each change, provides evidence, and makes the final submit decision.
- **Audit store**: every step is recorded with a ULID, its parent ID, actor, rationale and a hash chain.

## 2. Component view

```mermaid
flowchart LR
  subgraph UI["Streamlit UI (POC) → D365 Custom Page / standalone (Phase 2)"]
    QD[Quote Draft<br/>form + free text]
    TR[Trace & Audit]
    EV[Evals]
    RU[Rules]
  end

  subgraph AF["Microsoft Agent Framework"]
    OR[Orchestrator<br/>deterministic routing by deal_motion]
    NA[New Deal Agent<br/>Net New · Upsell · Cross-sell]
    RA[Renewal Agent<br/>Renewal · Restructure]
    EX[Eval Explainer]
    MW[[Audit middleware<br/>agent · chat · function]]
  end

  subgraph TOOLS["Function tools (guard-railed)"]
    T1[build_quote_draft<br/>from UI input]
    T2[search_catalogue / add_line /<br/>update_line / remove_line / set_ramp]
    T3[get_renewal_risk / get_quote_history /<br/>swap_successor]
    T4[validate_quote / get_fix_suggestions]
  end

  RS[(Rules Service<br/>rules_vX.Y.Z.yaml<br/>deterministic + DoA routing)]
  FX[Fixer<br/>deterministic remediation]
  D365[(D365 Sales / CPQ / ONE360<br/>mock: CSV repository)]
  LLM[[Azure AI Foundry<br/>claude-sonnet-5 default<br/>claude-opus-5-5 · gpt-5.2-1]]
  AU[(Audit store SQLite<br/>append-only · hash chain)]

  QD --> OR --> NA & RA
  NA & RA --> T1 & T2 & T4
  RA --> T3
  T1 & T2 & T3 --> D365
  T4 --> RS --> FX
  NA & RA & EX --> LLM
  MW -.-> AU
  RS -.-> AU
  QD -- HITL accept/reject/evidence/final decision --> AU
  QD -- submit (mock export) --> D365
  EV --> RS
  EV --> EX
  TR --> AU
  RU --> RS
```

## 3. The Draft Assistant creates a quote from what the user enters in the UI

1. The AE/CRE enters whatever they know. That can be an opportunity, deal motion, term, T&C, MCCA status, SKUs with quantities and discounts, and a ramp. They can also simply describe the deal in plain language ("3-year HCM for 2,000 users, payroll, 15% off").
2. `build_quote_draft` (deterministic) fills the gaps:
   - From the D365 opportunity: account, segment, geography, motion and term.
   - From the catalogue: list price, LEP, pre-approved discount band, SSP, lifecycle status and successor.
   - Each field is tagged with its source: `user`, `d365` or `agent_inferred`.
   - For **renewals**, the last approved BOM is preloaded from CPQ.
   - CPQ behaviour is emulated: AI capacity units are auto-attached to larger new deals.
3. The **specialist agent** completes the draft from the free text (catalogue search, adding lines, ramp, term) and always calls `validate_quote`. It explains every issue in plain language with numbers and lists the evidence only the human can provide.
4. A **final authoritative validation** produces the verdict, the approval route (Auto / First Approver / MU CFO / Board) and the deterministic fix proposals.
5. **HITL:** the seller confirms the inferred values, applies or rejects each fix, provides evidence, then submits, submits with an override, saves or discards. Each action is recorded.

## 4. New deal vs. renewal

| | New Deal Agent | Renewal Agent |
|---|---|---|
| Deal motions | Net New, Upsell, Cross-sell | Renewal, Restructure |
| User | Account Executive | Contract Renewal Executive |
| Starting point | Empty BOM, built from UI input or free text | Last approved BOM preloaded from CPQ |
| Extra tools | — | `get_renewal_risk`, `get_quote_history`, `swap_successor` |
| Focus | Pre-approved catalogue and bands (auto-approval), recurring license models, auto-attached AI units | Deprecated/sunset SKUs → successors, risk-aware pricing (adoption, NPS, price uplift, competitive threat), learning from past rejections |
| Value lever | First-pass approval and cycle time | Churn reduction (~€25M at risk) |

Routing is deterministic. It uses the motion entered in the UI first, then the D365 opportunity, and finally keywords in the free text. The routing decision and its rationale are written to the audit trail.

## 5. Rules Service

- One YAML file per version (`rules/rules_v1.0.0.yaml`, `rules_v1.1.0.yaml`). Published files are immutable.
- It consolidates 19 rules taken from CPQ, the Pricing App, the DMT, DHI, Legal, Revenue Accounting (ASC 606) and governance. Approval routing (DoA tiers) and auto-approval conditions sit in the same file.
- Each evaluation records the rule-set version, the rule-set SHA-256, the input SHA-256 (quote plus the catalogue rows it references) and the report SHA-256. The same input always produces the same hash, which tests check.
- Thresholds not given in the brief (DoA ACV bands, the auto-approval cap, the phasing basis) are marked `assumption: true` and shown in the UI.

## 6. Traceability and audit

| Event type | Produced by |
|---|---|
| `agent_step` | MAF agent middleware and the orchestrator |
| `llm_call` | MAF chat middleware: model, prompt tail, response, tool calls requested, token usage |
| `tool_call` | MAF function middleware: arguments and result |
| `rule_eval` | Rules Service, plus one `rule_evaluations` row per rule |
| `decision` | Routing and the verdict/approval-tier decision, each with rationale |
| `hitl` | Every human confirm, accept, reject, evidence and final decision |
| `error` | LLM or tool failures, with the fallback used |

- Every event has a ULID (`TOOL-…`, `LLM-…`, `HITL-…`), a `parent_id` (which makes the tree), `run_id`, actor, timestamps, duration, `prev_hash` and `hash`.
- Storage is SQLite (WAL mode). Triggers block UPDATE and DELETE, and `verify_chain()` runs in the UI. For production, replace SQLite with Azure SQL or Dataverse plus immutable blob storage, and export OpenTelemetry spans to Application Insights or Foundry tracing.

## 7. Failure modes

| Failure | Handling |
|---|---|
| Foundry unavailable or no key | Draft, rules and fixes still run deterministically; the narrative falls back to a rule-based template; an `error` event is logged |
| LLM hallucinates validity | The agent cannot decide validity; the final verdict always comes from the Rules Service |
| LLM tries to set evidence (e.g. MCCA signed) | The tool refuses, which is logged; only the human can set evidence |
| LLM proposes a below-LEP price | Re-validation flags it as a Blocker; the fixer only proposes LEP-compliant prices |
| Tool or schema error | Logged on the `tool_call` event; MAF limits retries |
| Bad or missing source data | `R-DATA-001/002` flag it; the BOM-calculated ACV replaces manual re-typing |
| Audit tampering | Hash chain verification fails in the UI |

## 8. Why AI-native rather than AI-assisted

The seller doesn't fill CPQ and then ask a chatbot. The agent builds the quote from intent, with the policy engine in the loop at every step, so compliance is a property of the draft rather than a later gate. The same run produces the audit record, the approver-facing explanation and the eval data that improves the rules.

## 9. Integration path (Phase 1, 90 days)

| POC | Phase 1 |
|---|---|
| CSV `D365Repository` | Dataverse Web API (Opportunity, Quote, QuoteDetail, Product, Price List) |
| Mock export JSON on submit | Write-back to D365 CPQ quote and start the approval workflow |
| SQLite audit | Azure SQL / Dataverse audit table + App Insights (OTel) |
| Streamlit | D365 Custom Page (or a standalone app), Entra ID SSO, role-based permissions |
| YAML rules in the repo | Rules repository owned by GCF with a PR-based approval workflow |
