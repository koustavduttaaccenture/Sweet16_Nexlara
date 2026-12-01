# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Nexlara Quote Draft Assistant: a POC that drafts, validates and explains sales quotes before they reach an approver. It is built on Microsoft Agent Framework (`agent_framework`) with LLMs served from Azure AI Foundry, and has a Streamlit UI. All data is synthetic: the CSVs in `data/` stand in for a D365 / CPQ export. The original challenge brief and data guide are in `docs-oryginal/`.

**Business answers are the source of truth.** `docs-oryginal/business-answers.md` records the stakeholder Q&A (CRO, VP Commercial Finance, GCF Manager, Head of CX, Enterprise AE). The decisions D1–D15 derived from it, and the open points, are in `docs/business-decisions.md`. When the brief and the answers disagree, the answers win. Business rule changes should cite the decision they implement, and open points belong in the "Open points" section of that file.

## Commands

Windows dev box, venv in `.venv/`. Run from the repo root:

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"   # setup
cp .env.example .env                                           # then fill AZURE_FOUNDRY_* values

.venv/Scripts/streamlit run app/Home.py                        # UI (multipage: app/pages/*)
.venv/Scripts/python -m pytest                                 # all tests (no LLM credentials needed)
.venv/Scripts/python -m pytest tests/test_rules.py::test_lep_golden   # single test
.venv/Scripts/python scripts/check_llm.py [model ...]          # smoke-test Foundry connectivity per model
.venv/Scripts/python scripts/reset_ui_state.py [--dry-run]     # wipe UI state (audit.db + exports/), backup in .backups/; --list / --restore [NAME]
```

`tests/conftest.py` points `AUDIT_DB_PATH` at a temporary DB so tests never touch the real `audit.db`. The agent wiring test uses a scripted fake chat client, so it runs offline.

## Architecture

Package `src/nexlara/` is the core. The Streamlit app `app/` adds `src` to `sys.path` itself (in `ui_common.py`).

**Core principle:** the LLM proposes changes and writes the explanation. The deterministic Rules Service has the final say on validity and approval routing.

- **`rules/`: deterministic Rules Service.** `engine.py` loads a versioned YAML ruleset (`rules/rules_v<ver>.yaml`) and runs one Python evaluator per rule id, registered with the `@evaluator("R-XXX-000")` decorator into `EVALUATORS`. Evaluation must stay free of LLM calls, clocks and randomness. The same input must produce a byte-identical report, and each report carries the ruleset SHA-256 plus input and report hashes. `fixer.py` proposes and applies `Fix` patches and computes minimal fix plans. `service.py` (`RulesService`) wraps the engine and logs every evaluation to the audit trail.
  - **Published ruleset YAML files are immutable.** To change a rule, add a new `rules_vX.Y.Z.yaml` with a changelog, and bump `RULESET_VERSION` (in `config.py` and `.env.example`) if it should become the default. Rule params live in the YAML; logic lives in the evaluators. The default is `1.3.0`. `route_approval` and `classify_amendment` must keep working with older ruleset specs: v1.0/1.1 have no `mode`, tracks, triggers, `waivers` or `post_approval_changes`, and v1.2.0 has the full trigger list and a renewal track.
  - **Severities.** `Blocker` failures make the verdict FAIL unless the quote carries a valid `Waiver`. `Warning` failures block auto-approval only. `Info` failures (e.g. R-DATA-003, BOM vs CRM estimate) are reported but never block. `RuleReport.blockers` returns only open (unwaived) blockers; `waived_blockers` returns the rest.
  - **Auto-approval (v1.3.0).** `auto_approval.mode: shadow` means the quote is eligible but still routed to the DoA tier, because the CFO has not signed off on zero-touch approval. Do not switch to `live` without a new ruleset version. Eligibility needs: every check passes (ACV ≤ €250k, which is an assumption, standard T&C, MCCA, discount within band, SSP on every line, no open blocker or warning, Corporate catalogue-only track for both new business and renewals) **and** no `human_review_triggers` (v1.3.0: only a waived blocker; v1.2.0 also had high-risk customer, discount beyond band, renewal term/billing change, uncapped overage and consumption renewal, which are no longer business-sourced). Post-audit sampling is a deterministic function of `input_sha256`, never random.
  - **Waivers.** Only an approver whose DoA tier is ≥ the quote's required tier (`doa_tier`) can waive a Blocker, and actor, timestamp and rationale are mandatory (`waiver_problems`). Sellers cannot waive. Their "submit with open blockers" decision is `submit_requesting_waiver`.
  - **Post-approval changes.** `classify_amendment` treats only `post_approval_changes.administrative_fields` as admin. In v1.3.0 that list is empty: every new revision goes back into the approval chain, so every change (including typos, contacts and `close_date`) requires re-approval. v1.2.0 exempted account name, customer contact and notes.
- **`agents/`: orchestration.** `orchestrator.py` routes requests with deterministic code, not the LLM: an explicit motion wins, then the D365 opportunity's motion, then renewal keywords. It sends the request to `NewDealAgent` or `RenewalAgent`. The pipeline is `build_quote_draft` (deterministic, `drafting.py`) → baseline validation → LLM specialist with tools → final authoritative validation → fix proposals. If the LLM fails or isn't configured, it falls back to a deterministic narrative instead of failing silently. The HITL functions (`hitl_apply_fix`, `hitl_set_evidence`, `hitl_waive_blocker`, `hitl_amend_after_approval`, `hitl_review_auto_approval`, `hitl_final_decision`) log their actions under the same run. A submit decision writes a mock D365 CPQ payload to `exports/`. If the quote is (shadow) auto-approval eligible, it also logs an `AUTO-APPROVAL…` decision event (the auditable record). `AuditStore.auto_approvals()` feeds the post-audit queue on the Trace page.
  - **Tool guardrails are enforced in `tools.py`, not in prompts.** Agent tools may change commercial content (SKUs, qty, discount, ramp, term). They must never set evidence or attestations (MCCA, SoW, legal sign-off, SSP, variable consideration estimate, etc.) or waivers; only humans set those, through `hitl_set_evidence` / `hitl_waive_blocker`. Prices always come from the catalogue: R-DATA-004 fails any line whose list price or LEP differs from it. Agent changes are tagged `agent_inferred`. Prompts tell the agent to explain issues in plain language first (rule id in brackets), give the historical "usually gets through anyway" rate (`historical_pass_through`), flag assumption-based rules as unconfirmed, and never present shadow auto-approval as approved.
- **`audit/`: append-only, hash-chained SQLite trace** (`store.py`). Every run, agent step, tool call, LLM call, rule evaluation, decision and HITL action is an event with a ULID, a parent id, and a hash chained to the previous event. DB triggers block UPDATE and DELETE, so never add update or delete paths. Use `run_context(run_id, actor_id)`, `span(...)` and `log_event(...)` for tracing. `middleware.py` provides `AUDIT_MIDDLEWARE` (agent/function level) and `CHAT_MIDDLEWARE` (LLM-call level), attached to every agent and chat client.
- **`data/repo.py`:** a read-only mock D365 repository over the CSVs in `DATA_DIR` (cached via `get_repo()`). Drafts and historical quotes also carry the CRM `pipeline_estimated_acv` (unaudited; the BOM is authoritative), `renewal_risk_score`, and, for renewals, `previous_contract` (the last *approved* quote on the opportunity). SSP counts as documented only when the catalogue publishes one; perpetual is the only exception. A missing SSP is a gap, not an exemption.
- **`evals/replay.py`:** replays the historical quotes through the Rules Service, compares the results with the historical outcomes, and simulates minimal fixes. LLM explanations there are optional and cached. KPI definitions follow the business answers:
  - Approved quotes with failing blockers are split into documented waiver, waiver without rationale, and bypass (never recorded as waived).
  - First-pass rate is the first *decided* submission per opportunity, shown next to the GCF-reported 54%.
  - Approvals per revision are compared with the DoA-mandated count (`doa.required_approvals`); the excess is habit.
  - The ML score is advisory only and only its accuracy is reported. Never use it in rules.
- **`llm.py`:** `make_chat_client(model)` returns `AnthropicFoundryClient` for `claude-*` models and `OpenAIChatCompletionClient` (Foundry OpenAI v1 endpoint) for anything else.
- **`config.py`:** `get_settings()` (pydantic-settings, reads `.env` at the repo root, cached). Relative paths resolve against the repo root via `settings.path(...)`.
- **`models.py`:** Pydantic domain models (`QuoteDraft`, `BomLine`, `RuleReport`, `Fix`, …).

`.gitattributes` forces LF on `rules/*.yaml` and `*.csv`. This matters because ruleset and report hashes are computed over the file bytes.

## Renewals POC (in progress, see docs/data_map.md, docs/rule_catalogue.md, docs/framework_notes.md)

The project is being narrowed to **Renewals only** (New Deal / Upsell / Cross-sell stay visible but disabled in the UI). Build steps run 0-16; done so far: 0 (docs), 1 (ids, schema, config), 2 (renewals filter), 6 (priority).
- `ids.py`: prefixed, monotonic ULIDs (`run_`, `step_`, `tool_`, `llm_`, `eval_`, `dec_`, `hitl_`, `act_`, `dv_`, `draft_`, `evrun_`, `case_`, `rs_`). Use `new_id(kind)`; never build ids by hand.
- `audit/schema.py`: typed chained append-only tables (`llm_calls`, `hitl_requests/responses`, `draft_versions`, `next_action_events`, `approver_ooo`, `eval_runs/cases`, `ruleset_registry`) written with `AuditStore.append(table, **row)`; `steps`, `tool_calls`, `decisions` are views over `events`. `drafts` and `next_actions` are mutable current-state tables.
- `data/renewals.py`: the renewals-only filter (`load_renewals(repo, as_of)`), applied in the data layer. Days to expiry are recomputed from `as_of`; the CSV `days_to_expiry` column is stale. Risk file joins by account name (1:N), so `pick_contract` chooses one row.
- `renewals/priority.py`: pure ordering (expiry bucket, then ARR desc, then opp id) and the optional priority score.
- Default ruleset stays 1.3.0; renewal rules REN-001..005 will arrive as a new `rules_v1.4.0.yaml`. Their thresholds are ASSUMED until the business confirms.
