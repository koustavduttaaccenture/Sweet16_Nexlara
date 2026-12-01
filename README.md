# Nexlara Quote Draft Assistant (POC)

An agentic replacement for the Excel quote-draft process. It is built with **Microsoft Agent Framework** and **Azure AI Foundry**, with a **deterministic, versioned Rules Service**, a **full audit trail**, a **historical-replay eval**, and a **Streamlit UI**.

- Case brief: `docs-oryginal/participant-brief.md`; sample data: `data/` (copied from `docs-oryginal/`)
- Architecture: [docs/architecture.md](docs/architecture.md) · Pitch storyline: [docs/pitch.md](docs/pitch.md)

## Getting started

You need **Python 3.11+** and Git. Run all commands from the project root, after you `git pull`.

### 1. Create the virtual environment (one-time)

**Windows (PowerShell)**
```powershell
python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

**macOS (Terminal)**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Add the `.env` file

You will receive the `.env` file with the Azure AI Foundry key **through a separate channel**. Save it as `.env` in the project root, next to `.env.example`.

- Never commit `.env`. It is already in `.gitignore`.
- Without `.env`, the app still runs: drafting, rules, fixes, trace and evals all work. Only the LLM narrative and explanations are missing.

### 3. Run

Activate the venv in every new terminal:
- Windows: `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned; .venv\Scripts\Activate.ps1`
- macOS: `source .venv/bin/activate`

Then run:
```bash
python scripts/check_llm.py      # check the LLM connection: each model should print [PASS]
python -m pytest                 # run the tests: all should pass
streamlit run app/Home.py        # start the UI at http://localhost:8501
```

After pulling changes that touch `pyproject.toml`, run `pip install -e ".[dev]"` again.

## LLM configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `LLM_DEFAULT_MODEL` | `claude-sonnet-5` | Draft agents. Reliable tool calling, low latency, affordable for batch use |
| `LLM_REASONING_MODEL` | `claude-opus-5-5` | Deep "what must change" eval explanations |
| `LLM_ALT_MODEL` | `gpt-5.2-1` | Alternative, selectable in the sidebar |
| `AZURE_FOUNDRY_RESOURCE` / `AZURE_FOUNDRY_API_KEY` | | Foundry resource name and key |
| `AZURE_FOUNDRY_ANTHROPIC_BASE_URL` / `AZURE_FOUNDRY_OPENAI_BASE_URL` | derived | Optional explicit endpoints |
| `RULESET_VERSION` | `1.3.0` | Active rule set |

Claude models go through `agent_framework.anthropic.AnthropicFoundryClient`. GPT models go through `agent_framework.openai.OpenAIChatCompletionClient` on the Foundry `/openai/v1/` endpoint.

## Layout

```
rules/rules_v1.0.0.yaml … rules_v1.3.0.yaml   versioned, immutable rule sets (v1.3.0 = revised stakeholder answers)
src/nexlara/
  config.py, models.py, llm.py
  data/repo.py            mock D365 repository (CSV) + historical quote rebuild
  rules/engine.py         deterministic evaluators + DoA routing + hashes
  rules/fixer.py          deterministic remediation (minimal fix plan)
  rules/service.py        Rules Service facade (audit-logged)
  agents/drafting.py      build quote draft from UI input (+ renewal preload, CPQ auto-attach)
  agents/tools.py         MAF function tools with guardrails
  agents/prompts.py       New Deal / Renewal / Eval explainer prompts
  agents/orchestrator.py  routing, specialist agents, HITL actions, final decision
  audit/store.py          append-only hash-chained SQLite + span/run context
  audit/middleware.py     MAF agent / chat / function middleware -> audit events
  evals/replay.py         historical replay, KPIs, LLM explanations (cached)
app/Home.py, app/pages/   Streamlit: Quote Draft · Trace & Audit · Evals · Rules
tests/                    pytest (rules golden tests, audit chain, agent wiring with a fake LLM)
```

## Demo script
1. **Quote Draft:** pick `OPP-2025-00003`. Add `NX-ERP-FI-TNT` x3 at 55% and `NX-HCM-EC-USR` x2000, set MCCA *Signed*, then Generate. The draft fails the below-LEP rule and the auto-attached AI unit rule. Apply the fixes and the quote turns PASS.
2. **Auto-approve (shadow):** pick `OPP-2025-00004` with `NX-HCM-EC-USR` x500 and `NX-SUP-STD` x1, leave the discount blank, set MCCA *Signed*. The quote meets every auto-approval condition, but auto-approval has no CFO sign-off yet, so it runs in shadow mode: "would auto-approve", still routed to the First Approver. On submit, the decision is audited and may be sampled for post-audit review (Trace & Audit page). Under v1.1.0 the same quote routes to ✅ Auto-approve.
3. **Renewal:** pick `OPP-2025-00118` (Bratislava Group, risk 0.94). The BOM is preloaded and the Renewal agent works from the risk signals.
4. **Trace & Audit:** open the run tree and check the hash chain.
5. **Evals:** run the replay, then open a rejected quote to see the minimal fixes, the LLM explanation and the AE decision.

## Business answers
How to use the business pages (Quote Draft, renewals, Trace & Audit, Evals, Rules): [docs/user-guide.md](docs/user-guide.md).

The stakeholder Q&A is in [docs-oryginal/business-answers.md](docs-oryginal/business-answers.md). The decisions derived from it (D1–D15) and the open points are in [docs/business-decisions.md](docs/business-decisions.md), and they are encoded in `rules_v1.3.0.yaml`:
- Auto-approval in **shadow mode** until CFO sign-off. Conditions: no Blocker flags, a value threshold (€250k, our assumption), standard terms, an ASC 606 check, and a Corporate pre-approved catalogue within discount bands.
- Only a waived Blocker forces human review. The v1.2.0 triggers (high-risk customer, term or billing change, uncapped overage, consumption renewal) are no longer business-sourced and are open points.
- ASC 606: SSP is required on every subscription/consumption line, and a variable consideration estimate is required for overage/usage.
- Blocker waivers only by an approver at the DoA tier, with a rationale.
- Post-approval changes: every new revision goes back into the approval chain. No field is administrative.
- Stale catalogue prices are caught before submit.

## Assumptions (visible in the Rules tab)
- **Phasing:** v1.0.0 applies the brief literally (Year-1 ≥ 50% of total contract value). v1.1.0 and later measure against annualised value; the literal rule fails every flat 3-year deal.
- **v1.3.0 open points:** see [docs/business-decisions.md](docs/business-decisions.md): the auto-approval value threshold (€250k), administrative fields after approval, the dropped v1.2.0 human-review triggers, the post-audit sample rate (10%), applying the variable-consideration rule to Consumption, and the mandated approvals per DoA tier (1/2/3).
- **Thresholds:** DoA ACV bands (≥ €1M MU CFO, ≥ €2.5M Board) and the auto-approval cap (€250k, Corporate, Standard T&C, catalogue-only, within bands) are not given in the brief.
- **Policy evidence:** SoW, bypass documentation, maintenance rate, subcontractor rate and allocation schedule have no data columns. For historical quotes they are derived from unresolved DHI flags.
- **Permissions:** none in the POC. The actor is chosen in the sidebar and recorded on every event.
