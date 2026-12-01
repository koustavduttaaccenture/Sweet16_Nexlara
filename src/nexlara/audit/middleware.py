"""Microsoft Agent Framework middleware that writes every agent run, LLM call and tool call to the audit store.

Spans nest via contextvars, so a rule evaluation triggered inside a tool call is recorded as a child of
that tool call, which is a child of the LLM turn's agent step.
"""
from __future__ import annotations

from agent_framework import (
    AgentContext,
    ChatContext,
    FunctionInvocationContext,
    agent_middleware,
    chat_middleware,
    function_middleware,
)

from nexlara.audit.store import span

MAX_TEXT = 4000


def _trim(text: str | None, n: int = MAX_TEXT) -> str | None:
    if text is None:
        return None
    return text if len(text) <= n else text[:n] + f"... [+{len(text) - n} chars]"


def _usage(result) -> dict:
    u = getattr(result, "usage_details", None)
    if not u:
        return {}
    try:
        return {k: v for k, v in dict(u).items() if v is not None}
    except Exception:
        return {"raw": str(u)}


def _msg_text(m) -> str:
    try:
        return m.text or ""
    except Exception:
        return str(m)


@agent_middleware
async def audit_agent_middleware(context: AgentContext, call_next):
    name = getattr(context.agent, "name", None) or "agent"
    with span("agent_step", f"{name}.run", agent=name,
              payload={"input": _trim("\n".join(_msg_text(m) for m in context.messages), 2000)}) as sp:
        await call_next()
        res = context.result
        sp.set(output=_trim(getattr(res, "text", None)), usage=_usage(res))


@chat_middleware
async def audit_chat_middleware(context: ChatContext, call_next):
    model = getattr(context.client, "model", None) or (context.options or {}).get("model") or "unknown"
    last = _msg_text(context.messages[-1]) if context.messages else ""
    with span("llm_call", f"LLM {model}", agent="LLM",
              payload={"model": model, "messages": len(context.messages), "last_message": _trim(last, 1500)}) as sp:
        await call_next()
        res = context.result
        calls = []
        try:
            for m in getattr(res, "messages", []) or []:
                for c in getattr(m, "contents", []) or []:
                    if getattr(c, "type", "") == "function_call":
                        calls.append({"name": getattr(c, "name", None), "arguments": str(getattr(c, "arguments", ""))[:500]})
        except Exception:
            pass
        sp.set(response=_trim(getattr(res, "text", None), 2000), tool_calls_requested=calls,
               finish_reason=str(getattr(res, "finish_reason", "")), usage=_usage(res))


@function_middleware
async def audit_function_middleware(context: FunctionInvocationContext, call_next):
    args = context.arguments
    if hasattr(args, "model_dump"):
        args = args.model_dump()
    with span("tool_call", f"tool:{context.function.name}", agent="Tools", payload={"arguments": dict(args or {})}) as sp:
        await call_next()
        sp.set(result=_trim(_result_text(context.result), 3000))


def _result_text(result) -> str:
    if isinstance(result, (list, tuple)):
        return "\n".join(_result_text(r) for r in result)
    for attr in ("text", "result"):
        v = getattr(result, attr, None)
        if v is not None:
            return v if isinstance(v, str) else str(v)
    return str(result)


AUDIT_MIDDLEWARE = [audit_agent_middleware, audit_function_middleware]
CHAT_MIDDLEWARE = [audit_chat_middleware]
