"""SQLite schema for the renewals POC tables + generic append-only, hash-chained row writer.

Design (kept from the existing audit store): ``events`` is the unified, chained log of steps, tool calls,
LLM calls, decisions and HITL actions. The tables below add typed, queryable detail. ``steps``, ``tool_calls``
and ``decisions`` are VIEWS over ``events`` so there is one source of truth.

Append-only tables are *chained*: each row stores ``prev_hash`` and ``row_hash`` (SHA-256 over the canonical
JSON of every column plus the previous hash). UPDATE/DELETE are blocked by triggers.
Mutable "current state" tables (``drafts``, ``next_actions``) have a chained history table beside them.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

GENESIS = "0" * 64

# table -> (primary key column, [(column, sql type), ...])   (hash columns are added automatically)
CHAINED: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "ruleset_registry": ("rset_id", [
        ("rset_id", "TEXT"), ("version", "TEXT NOT NULL"), ("sha256", "TEXT NOT NULL"),
        ("registered_at", "TEXT NOT NULL")]),
    "llm_calls": ("llm_id", [
        ("llm_id", "TEXT"), ("run_id", "TEXT"), ("parent_id", "TEXT"), ("agent", "TEXT"),
        ("deployment", "TEXT NOT NULL"), ("prompt", "TEXT"), ("response", "TEXT"),
        ("tokens_in", "INTEGER"), ("tokens_out", "INTEGER"), ("latency_ms", "REAL"),
        ("cost", "REAL"), ("currency", "TEXT"), ("pricing_version", "TEXT"), ("status", "TEXT"),
        ("created_at", "TEXT NOT NULL")]),
    "hitl_requests": ("hitl_id", [
        ("hitl_id", "TEXT"), ("run_id", "TEXT"), ("draft_id", "TEXT"), ("opp_id", "TEXT"), ("kind", "TEXT NOT NULL"),
        ("proposed_patch_json", "TEXT"), ("requested_by", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "hitl_responses": ("hres_id", [
        ("hres_id", "TEXT"), ("hitl_id", "TEXT NOT NULL"), ("response", "TEXT NOT NULL"),  # accept|edit|reject
        ("final_patch_json", "TEXT"), ("responder", "TEXT NOT NULL"), ("rationale", "TEXT"),
        ("created_at", "TEXT NOT NULL")]),
    "draft_versions": ("dv_id", [
        ("dv_id", "TEXT"), ("draft_id", "TEXT NOT NULL"), ("version_no", "INTEGER NOT NULL"),
        ("snapshot_json", "TEXT NOT NULL"), ("source", "TEXT NOT NULL"), ("hitl_id", "TEXT"),
        ("created_by", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "next_action_events": ("nae_id", [
        ("nae_id", "TEXT"), ("action_id", "TEXT NOT NULL"), ("actor", "TEXT NOT NULL"),
        ("from_status", "TEXT"), ("to_status", "TEXT NOT NULL"), ("reason", "TEXT"),
        ("decision_id", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "approver_ooo": ("ooo_id", [
        ("ooo_id", "TEXT"), ("approver_id", "TEXT NOT NULL"), ("ooo_from", "TEXT"), ("ooo_to", "TEXT"),
        ("active", "INTEGER NOT NULL"), ("set_by", "TEXT NOT NULL"), ("reason", "TEXT"),
        ("created_at", "TEXT NOT NULL")]),
    "submissions": ("sub_id", [
        ("sub_id", "TEXT"), ("opp_id", "TEXT NOT NULL"), ("draft_id", "TEXT"), ("run_id", "TEXT"),
        ("source", "TEXT NOT NULL"),                     # app | d365 (historical submitted quote)
        ("account_name", "TEXT"), ("acv", "REAL"), ("current_arr", "REAL"), ("tier", "TEXT"),
        ("primary_approver", "TEXT"), ("approver_id", "TEXT"), ("routing_reason", "TEXT"),
        ("open_blockers_json", "TEXT"), ("snapshot_json", "TEXT NOT NULL"), ("note", "TEXT"),
        ("submitted_by", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "approval_decisions": ("dec_id", [
        ("dec_id", "TEXT"), ("sub_id", "TEXT NOT NULL"), ("approver_id", "TEXT NOT NULL"), ("approver_role", "TEXT"),
        ("decision", "TEXT NOT NULL"),                   # approved | rejected
        ("rationale", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "eval_runs": ("evrun_id", [
        ("evrun_id", "TEXT"), ("ruleset_version", "TEXT"), ("model", "TEXT"), ("mode", "TEXT"),
        ("as_of_date", "TEXT"), ("params_json", "TEXT"), ("created_at", "TEXT NOT NULL")]),
    "eval_cases": ("case_id", [
        ("case_id", "TEXT"), ("evrun_id", "TEXT NOT NULL"), ("quote_id", "TEXT NOT NULL"),
        ("result_json", "TEXT NOT NULL"), ("created_at", "TEXT NOT NULL")]),
}


def _ddl() -> str:
    out: list[str] = []
    for table, (pk, cols) in CHAINED.items():
        body = ",\n    ".join(f"{c} {t}" + (" PRIMARY KEY" if c == pk else "") for c, t in cols)
        out.append(f"CREATE TABLE IF NOT EXISTS {table} (\n    seq INTEGER UNIQUE NOT NULL,\n    {body},\n"
                   f"    prev_hash TEXT NOT NULL,\n    row_hash TEXT NOT NULL\n);")
        out.append(f"CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table} "
                   f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;")
        out.append(f"CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table} "
                   f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;")
    return "\n".join(out)


# Mutable current-state tables (their history is the chained *_events / draft_versions tables).
STATE_DDL = """
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    opp_id TEXT NOT NULL,
    current_dv_id TEXT,
    status TEXT NOT NULL,              -- open | submitted | approved | closed
    owner TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS next_actions (
    action_id TEXT PRIMARY KEY,
    opp_id TEXT NOT NULL,
    draft_id TEXT,
    action_type TEXT NOT NULL,         -- start_requote | continue_requote | track_approval | send_contract | closed
    status TEXT NOT NULL,              -- open | in_progress | done | blocked
    owner TEXT,
    due_date TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    run_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_next_actions_opp ON next_actions(opp_id);
CREATE VIEW IF NOT EXISTS steps AS SELECT * FROM events WHERE type = 'agent_step';
CREATE VIEW IF NOT EXISTS tool_calls AS SELECT * FROM events WHERE type = 'tool_call';
CREATE VIEW IF NOT EXISTS decisions AS SELECT * FROM events WHERE type = 'decision';
"""


def install(db: sqlite3.Connection) -> None:
    db.executescript(_ddl())
    db.executescript(STATE_DDL)


def _hash(table: str, values: list[Any], prev: str) -> str:
    body = json.dumps([table, values, prev], sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def append_chained(db: sqlite3.Connection, table: str, row: dict[str, Any]) -> str:
    """Insert one row into a chained table (caller holds the store lock and commits). Returns the primary key."""
    pk, cols = CHAINED[table]
    names = [c for c, _ in cols]
    unknown = set(row) - set(names)
    if unknown:
        raise KeyError(f"{table}: unknown columns {sorted(unknown)}")
    values = [row.get(n) for n in names]
    last = db.execute(f"SELECT seq, row_hash FROM {table} ORDER BY seq DESC LIMIT 1").fetchone()
    seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
    h = _hash(table, values, prev)
    db.execute(f"INSERT INTO {table} (seq, {', '.join(names)}, prev_hash, row_hash) "
               f"VALUES (?, {', '.join('?' * len(names))}, ?, ?)", (seq, *values, prev, h))
    return row[pk]


def verify_chained(db: sqlite3.Connection) -> dict[str, tuple[bool, int, str | None]]:
    """Recompute every chain. Returns {table: (ok, rows_checked, first_bad_pk)}."""
    result: dict[str, tuple[bool, int, str | None]] = {}
    for table, (pk, cols) in CHAINED.items():
        names = [c for c, _ in cols]
        prev, n, bad = GENESIS, 0, None
        for r in db.execute(f"SELECT seq, {', '.join(names)}, prev_hash, row_hash FROM {table} ORDER BY seq"):
            values = list(r[1:1 + len(names)])
            if r["prev_hash"] != prev or _hash(table, values, prev) != r["row_hash"]:
                bad = r[pk]
                break
            prev, n = r["row_hash"], n + 1
        result[table] = (bad is None, n, bad)
    return result
