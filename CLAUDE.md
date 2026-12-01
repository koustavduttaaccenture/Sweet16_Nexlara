# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Nexlara Quote Draft Assistant: a POC that drafts, validates and explains sales quotes before they reach an approver. It is built on Microsoft Agent Framework (`agent_framework`) with LLMs served from Azure AI Foundry, and has a Streamlit UI. All data is synthetic: the CSVs in `data/` stand in for a D365 / CPQ export. The original challenge brief and data guide are in `docs-oryginal/`.

## Commands

Windows dev box, venv in `.venv/`. Run from the repo root:

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"   # setup
cp .env.example .env                                           # then fill AZURE_FOUNDRY_* values

.venv/Scripts/streamlit run app/Home.py                        # UI (multipage: app/pages/*)
.venv/Scripts/python -m pytest                                 # all tests (no LLM credentials needed)
.venv/Scripts/python -m pytest tests/test_rules.py::test_lep_golden   # single test
.venv/Scripts/python scripts/check_llm.py [model ...]          # smoke-test Foundry connectivity per model
```

`tests/conftest.py` points `AUDIT_DB_PATH` at a temporary DB so tests never touch the real `audit.db`. The agent wiring test uses a scripted fake chat client, so it runs offline.

## Architecture

Package `src/nexlara/` is the core. The Streamlit app `app/` adds `src` to `sys.path` itself (in `ui_common.py`).

**Core principle:** the LLM proposes changes and writes the explanation. The deterministic Rules Service has the final say on validity and approval routing.

- **`rules/`: deterministic Rules Service.** `engine.py` loads a versioned YAML ruleset (`rules/rules_v<ver>.yaml`) and runs one Python evaluator per rule id, registered with the `@evaluator("R-XXX-000")` decorator into `EVALUATORS`. Evaluation must stay free of LLM calls, clocks and randomness. The same input must produce a byte-identical report, and each report carries the ruleset SHA-256 plus input and report hashes. `fixer.py` proposes and applies `Fix` patches and computes minimal fix plans. `service.py` (`RulesService`) wraps the engine and logs every evaluation to the audit trail.
  - **Published ruleset YAML files are immutable.** To change a rule, add a new `rules_vX.Y.Z.yaml` with a changelog, and bump `RULESET_VERSION` if it should become the default. Rule params live in the YAML; logic lives in the evaluators.
- **`agents/`: orchestration.** `orchestrator.py` routes requests with deterministic code, not the LLM: an explicit motion wins, then the D365 opportunity's motion, then renewal keywords. It sends the request to `NewDealAgent` or `RenewalAgent`. The pipeline is `build_quote_draft` (deterministic, `drafting.py`) → baseline validation → LLM specialist with tools → final authoritative validation → fix proposals. If the LLM fails or isn't configured, it falls back to a deterministic narrative instead of failing silently. The HITL functions (`hitl_apply_fix`, `hitl_set_evidence`, `hitl_final_decision`) log their actions under the same run. A submit decision writes a mock D365 CPQ payload to `exports/`.
  - **Tool guardrails are enforced in `tools.py`, not in prompts.** Agent tools may change commercial content (SKUs, qty, discount, ramp, term). They must never set evidence or attestations (MCCA, SoW, legal sign-off, SSP, etc.); only humans set those, through `hitl_set_evidence`. Prices always come from the catalogue. Agent changes are tagged `agent_inferred`.
- **`audit/`: append-only, hash-chained SQLite trace** (`store.py`). Every run, agent step, tool call, LLM call, rule evaluation, decision and HITL action is an event with a ULID, a parent id, and a hash chained to the previous event. DB triggers block UPDATE and DELETE, so never add update or delete paths. Use `run_context(run_id, actor_id)`, `span(...)` and `log_event(...)` for tracing. `middleware.py` provides `AUDIT_MIDDLEWARE` (agent/function level) and `CHAT_MIDDLEWARE` (LLM-call level), attached to every agent and chat client.
- **`data/repo.py`:** a read-only mock D365 repository over the CSVs in `DATA_DIR` (cached via `get_repo()`).
- **`evals/replay.py`:** replays the historical quotes through the Rules Service, compares the results with the historical outcomes, and simulates minimal fixes. LLM explanations there are optional and cached.
- **`llm.py`:** `make_chat_client(model)` returns `AnthropicFoundryClient` for `claude-*` models and `OpenAIChatCompletionClient` (Foundry OpenAI v1 endpoint) for anything else.
- **`config.py`:** `get_settings()` (pydantic-settings, reads `.env` at the repo root, cached). Relative paths resolve against the repo root via `settings.path(...)`.
- **`models.py`:** Pydantic domain models (`QuoteDraft`, `BomLine`, `RuleReport`, `Fix`, …).

`.gitattributes` forces LF on `rules/*.yaml` and `*.csv`. This matters because ruleset and report hashes are computed over the file bytes.
