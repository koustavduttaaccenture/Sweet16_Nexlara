# Nexlara Quote Draft Assistant (POC)

An agentic replacement for the Excel quote-draft process. It is built with **Microsoft Agent Framework** and **Azure AI Foundry**, with a **deterministic, versioned Rules Service**, a **full audit trail**, a **historical-replay eval**, and a **Streamlit UI**.

- Case brief: `docs-oryginal/participant-brief.md`; sample data: `data/` (copied from `docs-oryginal/`)
- Architecture: [docs/architecture.md](docs/architecture.md) · Pitch storyline: [docs/pitch.md](docs/pitch.md)

## Quick start (Windows, Git Bash or PowerShell)

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"
cp .env.example .env            # then fill AZURE_FOUNDRY_RESOURCE and AZURE_FOUNDRY_API_KEY
.venv/Scripts/python scripts/check_llm.py      # round-trip each model through Foundry
.venv/Scripts/python -m pytest                 # rules, audit and agent wiring tests
.venv/Scripts/streamlit run app/Home.py
```

Without a Foundry key, everything works except the LLM narrative and explanations: drafting, rules, fixes, trace and evals run deterministically.

## LLM configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `LLM_DEFAULT_MODEL` | `claude-sonnet-5` | Draft agents. Reliable tool calling, low latency, affordable for batch use |
| `LLM_REASONING_MODEL` | `claude-opus-5-5` | Deep "what must change" eval explanations |
| `LLM_ALT_MODEL` | `gpt-5.2-1` | Alternative, selectable in the sidebar |
| `AZURE_FOUNDRY_RESOURCE` / `AZURE_FOUNDRY_API_KEY` | | Foundry resource name and key |
| `AZURE_FOUNDRY_ANTHROPIC_BASE_URL` / `AZURE_FOUNDRY_OPENAI_BASE_URL` | derived | Optional explicit endpoints |
| `RULESET_VERSION` | `1.1.0` | Active rule set |

Claude models go through `agent_framework.anthropic.AnthropicFoundryClient`. GPT models go through `agent_framework.openai.OpenAIChatCompletionClient` on the Foundry `/openai/v1/` endpoint.

## Layout

```
rules/rules_v1.0.0.yaml, rules_v1.1.0.yaml   versioned, immutable rule sets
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
2. **Auto-approve:** pick `OPP-2025-00004` with `NX-HCM-EC-USR` x500 and `NX-SUP-STD` x1, leave the discount blank, set MCCA *Signed*. The route is ✅ Auto-approve.
3. **Renewal:** pick `OPP-2025-00118` (Bratislava Group, risk 0.94). The BOM is preloaded and the Renewal agent works from the risk signals.
4. **Trace & Audit:** open the run tree and check the hash chain.
5. **Evals:** run the replay, then open a rejected quote to see the minimal fixes, the LLM explanation and the AE decision.

## Assumptions (visible in the Rules tab)
- **Phasing:** v1.0.0 applies the brief literally (Year-1 ≥ 50% of total contract value). v1.1.0, which is active, measures against annualised value; the literal rule fails every flat 3-year deal.
- **Thresholds:** DoA ACV bands (≥ €1M MU CFO, ≥ €2.5M Board) and the auto-approval cap (€250k, Corporate, Standard T&C, catalogue-only, within bands) are not given in the brief.
- **Policy evidence:** SoW, bypass documentation, maintenance rate, subcontractor rate and allocation schedule have no data columns. For historical quotes they are derived from unresolved DHI flags.
- **Permissions:** none in the POC. The actor is chosen in the sidebar and recorded on every event.
