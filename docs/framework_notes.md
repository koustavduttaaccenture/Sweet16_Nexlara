# Microsoft Agent Framework notes (checked against the installed packages)

Installed with `pip install --pre -e ".[dev]"` on Python 3.13. **Pin these in `pyproject.toml` when the stack is final** (currently unpinned):

| Package | Version |
|---|---|
| agent-framework-core | 1.26.0 |
| agent-framework-anthropic | 1.0.0b261112 |
| agent-framework-openai | 1.18.2 |

## What exists (verified by import / `inspect`)

| Need | API | Notes |
|---|---|---|
| Foundry client (Claude) | `agent_framework.anthropic.AnthropicFoundryClient` (also `RawAnthropicFoundryClient`) | Already wired in `src/nexlara/llm.py`. |
| Foundry client (GPT) | `agent_framework.openai.OpenAIChatCompletionClient` | Used for non-`claude-*` models. |
| Agent | `agent_framework.Agent` | `ChatAgent` no longer exists. |
| Function tools | `@agent_framework.tool(name=, description=, schema=, approval_mode=, max_invocations=)` | `approval_mode` is the framework's own tool-approval hook; the POC keeps HITL in code (see below). |
| Workflow | `WorkflowBuilder(start_executor=...)` with `.add_edge`, `.add_chain`, `.add_switch_case_edge_group`, `.add_fan_out_edges`, `.build()` | `start_executor` is a required keyword. |
| Executors | `Executor`, `@handler`, `FunctionExecutor`, `AgentExecutor`, `WorkflowContext` | `ctx.send_message`, `ctx.yield_output`, `ctx.set_state/get_state`, `ctx.request_info`. |
| HITL request/response | `WorkflowContext.request_info(...)` + `@response_handler` on an Executor | The workflow pauses, emits a request event, resumes when the response is sent. Pending state can be checkpointed (`WorkflowCheckpoint`, `checkpoint_storage`). |
| Middleware | `@agent_middleware`, `@chat_middleware`, `@function_middleware` (contexts: `AgentContext`, `ChatContext`, `FunctionInvocationContext`) | Already used in `audit/middleware.py` for steps, LLM calls and tool calls. |
| Token usage | `result.usage_details` (`UsageDetails`, `add_usage_details`) | Read in the chat middleware to feed the LLM gateway cost record (Step 5). |

## Decisions for this POC

1. **Workflow Orchestrator** = an Agent Framework `Workflow` made of executors: `DealRouter` (code) -> `RenewalAgent` (agent) -> `RulesService` (code) -> `LaneRouter` (code) -> `HitlGate` (uses `request_info`). The existing `agents/orchestrator.py` is plain Python; it is wrapped, not rewritten, in Step 10.
2. **HITL persistence.** Streamlit reruns on every click, so a pending request is written to the chained `hitl_requests` table (response goes to `hitl_responses`) and is resolved from there. The framework's in-memory pause is not relied on across reruns.
3. **Tool guardrails stay in `tools.py`** (agents can change commercial content but never evidence, attestations or waivers); the framework's `approval_mode` is not a substitute for that.
4. **Async from Streamlit.** One helper runs coroutines on a single background event loop thread (Step 10), because Streamlit reruns the script top to bottom.
5. **Cost.** The chat middleware reads `usage_details`, prices it from `config/model_pricing.yaml` at write time and appends an `llm_calls` row (Step 5).

## Open items to verify when we reach them

- Exact `request_info` / `response_handler` event shapes (Step 10).
- Whether `AnthropicFoundryClient` always returns `usage_details` for tool-calling turns (Step 5, checked against a real call).
