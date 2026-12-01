"""Deterministic NEXT ACTION for a renewal row, derived only from state (no LLM, no clock).

    Start re-quote        no renewal draft yet
    Continue re-quote     draft exists, not submitted (or the last submission was rejected)
    Track approval        submitted, waiting on an approver
    Send renewal contract approved
    Closed                contract sent, won or lost
"""
from __future__ import annotations

from dataclasses import dataclass

START, CONTINUE, TRACK, SEND, CLOSED = "start_requote", "continue_requote", "track_approval", "send_contract", "closed"
LABELS = {START: "Start re-quote", CONTINUE: "Continue re-quote", TRACK: "Track approval",
          SEND: "Send renewal contract", CLOSED: "Closed"}
CLOSED_STAGES = {"Closed Won", "Closed Lost"}


@dataclass(frozen=True)
class NextAction:
    action_type: str
    label: str
    style: str          # primary (filled purple) | success (outline green) | neutral (grey) | none
    clickable: bool


def derive_next_action(opp_stage: str | None, latest_quote_status: str | None, has_local_draft: bool = False,
                       contract_sent: bool = False) -> NextAction:
    """``latest_quote_status`` is the status of the opportunity's most relevant quote (None = no quote)."""
    if contract_sent or opp_stage in CLOSED_STAGES:
        return NextAction(CLOSED, LABELS[CLOSED], "none", False)
    if latest_quote_status == "Approved":
        return NextAction(SEND, LABELS[SEND], "success", True)
    if latest_quote_status == "Submitted":
        return NextAction(TRACK, LABELS[TRACK], "neutral", True)
    if latest_quote_status in ("Draft", "Rejected") or has_local_draft:
        return NextAction(CONTINUE, LABELS[CONTINUE], "primary", True)
    return NextAction(START, LABELS[START], "primary", True)
