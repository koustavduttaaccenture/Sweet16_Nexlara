"""Verifies the Microsoft Agent Framework wiring (tools + audit middleware + trace nesting) with a scripted
fake chat client, so it runs without Azure Foundry credentials."""
import asyncio

from agent_framework import BaseChatClient, ChatMiddlewareLayer, ChatResponse, Content, FunctionInvocationLayer, Message

import nexlara.agents.orchestrator as orch
from nexlara.agents.drafting import DraftRequest, LineRequest
from nexlara.audit.store import get_store


class ScriptedClient(FunctionInvocationLayer, ChatMiddlewareLayer, BaseChatClient):
    """Turn 1: call search_catalogue + add_line; turn 2: validate_quote; turn 3: final text."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.model = "scripted-fake"
        self.turn = 0

    def _inner_get_response(self, *, messages, stream, options, **kwargs):
        async def respond():
            self.turn += 1
            if self.turn == 1:
                contents = [Content.from_function_call("c1", "search_catalogue", arguments={"query": "payroll"}),
                            Content.from_function_call("c2", "add_line", arguments={
                                "sku_id": "NX-HCM-PAY-EMP", "quantity": 400, "reason": "seller asked for payroll"})]
            elif self.turn == 2:
                contents = [Content.from_function_call("c3", "set_header", arguments={
                    "field_name": "mcca_status", "value": "Signed"}),
                            Content.from_function_call("c4", "validate_quote", arguments={})]
            else:
                contents = [Content.from_text("### Draft summary\nDone.")]
            return ChatResponse(messages=[Message(role="assistant", contents=contents)], response_id=f"r{self.turn}")
        return respond()


def test_agent_tools_middleware_and_trace(monkeypatch):
    monkeypatch.setattr(orch, "make_chat_client", lambda model, middleware=None: ScriptedClient(middleware=middleware))
    req = DraftRequest(opp_id="OPP-2025-00004", term_years=1, request_text="add payroll for 400 employees",
                       lines=[LineRequest(sku_id="NX-HCM-EC-USR", quantity=500)])
    res = asyncio.run(orch.run_draft_assistant_async(req, actor_id="AE-007", model="scripted-fake"))
    assert res.llm_used and res.error is None, res.error
    assert any(l.sku_id == "NX-HCM-PAY-EMP" and l.source == "agent_inferred" for l in res.draft.lines)
    assert res.draft.mcca_status != "Signed"  # guardrail: agent cannot set evidence
    events = get_store().events(res.run_id)
    by_id = {e["event_id"]: e for e in events}
    types = {e["type"] for e in events}
    assert {"agent_step", "llm_call", "tool_call", "rule_eval", "decision"} <= types
    tool_events = [e for e in events if e["name"] == "tool:validate_quote"]
    assert tool_events
    # rule evaluation triggered by the tool is a child of the tool call
    assert any(e["type"] == "rule_eval" and e["parent_id"] == tool_events[0]["event_id"] for e in events)
    refused = [e for e in events if e["name"] == "tool:set_header"][0]
    assert "REFUSED" in refused["payload_json"]
    # every event except the run root has a resolvable parent
    roots = [e for e in events if e["parent_id"] is None]
    assert len(roots) == 1 and roots[0]["name"] == "Orchestrator"
    assert all(e["parent_id"] in by_id for e in events if e["parent_id"])
