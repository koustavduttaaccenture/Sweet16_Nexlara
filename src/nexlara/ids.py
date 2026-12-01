"""Prefixed, time-sortable identifiers (ULID body, e.g. ``run_01J9...``).

IDs created later always sort after earlier ones, even within the same millisecond (monotonic ULID),
so ``ORDER BY id`` is chronological. The prefix says what the id refers to.
"""
from __future__ import annotations

import os
import threading
import time

from ulid import ULID

PREFIXES: dict[str, str] = {
    "draft": "draft",          # a quote draft (the mutable working document)
    "draft_version": "dv",     # an immutable accepted version of a draft
    "run": "run",              # one agent/workflow run
    "step": "step",            # a traced step inside a run
    "tool": "tool",            # tool call
    "llm": "llm",              # model call
    "eval": "eval",            # one Rules Service evaluation
    "decision": "dec",         # a decision (agent / AE / system)
    "hitl": "hitl",            # human-in-the-loop request
    "action": "act",           # a tracked next action
    "eval_run": "evrun",       # an evals replay run
    "case": "case",            # one case inside an evals run
    "rule_result": "rs",       # one rule result row
    "error": "err",
    "ooo": "ooo",              # an out-of-office entry
    "nae": "nae",              # next_action_events row
    "hitl_response": "hres",
    "ruleset": "rset",         # ruleset registry row
    "submission": "sub",       # a quote submitted for approval
}
_BY_PREFIX = {v: k for k, v in PREFIXES.items()}

_lock = threading.Lock()
_last_ms = -1
_last_rand = 0


def _next_ulid() -> ULID:
    """Monotonic ULID: same millisecond -> previous randomness + 1."""
    global _last_ms, _last_rand
    with _lock:
        ms = time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _last_rand += 1
            if _last_rand >= 1 << 80:  # practically unreachable
                ms += 1
                _last_rand = int.from_bytes(os.urandom(10), "big") >> 1
        else:
            _last_rand = int.from_bytes(os.urandom(10), "big") >> 1  # headroom for increments
        _last_ms = ms
        return ULID.from_bytes(ms.to_bytes(6, "big") + _last_rand.to_bytes(10, "big"))


def new_id(kind: str) -> str:
    """``new_id("run")`` -> ``run_01J...``. ``kind`` is a key of PREFIXES (or a prefix itself)."""
    prefix = PREFIXES.get(kind) or (kind if kind in _BY_PREFIX else None)
    if prefix is None:
        raise ValueError(f"unknown id kind {kind!r}")
    return f"{prefix}_{_next_ulid()}"


def kind_of(identifier: str) -> str | None:
    """Reverse lookup: ``run_01J...`` -> ``run``. None if not one of ours."""
    prefix, sep, body = identifier.partition("_")
    if not sep or len(body) != 26:
        return None
    return _BY_PREFIX.get(prefix)
