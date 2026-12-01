"""Append-only, hash-chained audit store (SQLite) + tracing context.

Every run / agent step / tool call / LLM call / rule evaluation / decision / HITL action is an event with
a ULID, a parent id and a SHA-256 hash chained to the previous event (tamper evidence).
There is deliberately no UPDATE/DELETE code path; triggers enforce it at the DB level too.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from nexlara import ids
from nexlara.audit import schema as chained_schema
from nexlara.config import get_settings

EVENT_TYPES = ("run", "agent_step", "tool_call", "llm_call", "rule_eval", "decision", "hitl", "error")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,              -- draft | eval | hitl
    quote_id TEXT,
    deal_type TEXT,
    actor_id TEXT,
    model TEXT,
    ruleset_version TEXT,
    title TEXT,
    started_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    run_id TEXT NOT NULL,
    parent_id TEXT,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    agent TEXT,
    actor_id TEXT,
    status TEXT,
    rationale TEXT,
    payload_json TEXT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_ms REAL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_run ON events(run_id);
CREATE TABLE IF NOT EXISTS rule_evaluations (
    eval_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    quote_id TEXT,
    rule_id TEXT NOT NULL,
    dhi_code TEXT,
    ruleset_version TEXT NOT NULL,
    ruleset_sha256 TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    severity TEXT,
    passed INTEGER NOT NULL,
    message TEXT,
    evidence_json TEXT,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rule_eval_run ON rule_evaluations(run_id);
CREATE TABLE IF NOT EXISTS eval_explanations (
    cache_key TEXT PRIMARY KEY,
    quote_id TEXT, model TEXT, ruleset_version TEXT, explanation TEXT, event_id TEXT, ts TEXT
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS rule_eval_no_update BEFORE UPDATE ON rule_evaluations
BEGIN SELECT RAISE(ABORT, 'rule evaluations are append-only'); END;
CREATE TRIGGER IF NOT EXISTS rule_eval_no_delete BEFORE DELETE ON rule_evaluations
BEGIN SELECT RAISE(ABORT, 'rule evaluations are append-only'); END;
"""

GENESIS = "0" * 64


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id(kind: str) -> str:
    """Prefixed time-sortable id, e.g. ``run_01J...`` (see nexlara.ids)."""
    return ids.new_id(kind)


def _json(obj: Any) -> str:
    def default(o):
        if hasattr(o, "model_dump"):
            return o.model_dump(mode="json")
        return str(o)
    return json.dumps(obj, sort_keys=True, default=default, ensure_ascii=False)


class AuditStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        chained_schema.install(self._db)
        self._db.commit()

    @contextmanager
    def _conn(self):
        """Single shared connection, serialised by a lock; commits on success."""
        with self._lock:
            try:
                yield self._db
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    # ---------------- writes (append only) ----------------
    def create_run(self, *, kind: str, title: str, quote_id: str | None = None, deal_type: str | None = None,
                   actor_id: str | None = None, model: str | None = None, ruleset_version: str | None = None) -> str:
        run_id = new_id("run")
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                      (run_id, kind, quote_id, deal_type, actor_id, model, ruleset_version, title, now_iso()))
        return run_id

    def append_event(self, *, event_id: str, run_id: str, parent_id: str | None, type: str, name: str,
                     agent: str | None = None, actor_id: str | None = None, status: str = "ok",
                     rationale: str | None = None, payload: Any = None, started_at: str | None = None,
                     ended_at: str | None = None, duration_ms: float | None = None) -> str:
        assert type in EVENT_TYPES, type
        payload_json = _json(payload) if payload is not None else None
        started_at = started_at or now_iso()
        with self._lock, self._conn() as c:
            row = c.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row["hash"] if row else GENESIS
            body = _json([event_id, run_id, parent_id, type, name, agent, actor_id, status, rationale,
                          payload_json, started_at, ended_at, duration_ms, prev])
            h = hashlib.sha256(body.encode("utf-8")).hexdigest()
            c.execute("INSERT INTO events (event_id, run_id, parent_id, type, name, agent, actor_id, status, rationale,"
                      " payload_json, started_at, ended_at, duration_ms, prev_hash, hash)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (event_id, run_id, parent_id, type, name, agent, actor_id, status, rationale, payload_json,
                       started_at, ended_at, duration_ms, prev, h))
        return event_id

    def append(self, table: str, **row) -> str:
        """Append one row to a chained append-only table (see audit.schema.CHAINED)."""
        with self._lock, self._conn() as c:
            return chained_schema.append_chained(c, table, row)

    def table_rows(self, table: str) -> list[dict]:
        """All rows of a chained table, oldest first."""
        if table not in chained_schema.CHAINED:
            raise KeyError(table)
        with self._conn() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM {table} ORDER BY seq")]

    def verify_all(self) -> dict[str, tuple[bool, int, str | None]]:
        """Verify the events chain and every typed chained table."""
        with self._lock:
            out = {"events": self.verify_chain()}
            out.update(chained_schema.verify_chained(self._db))
        return out

    def append_rule_evaluations(self, *, event_id: str, run_id: str, report) -> None:
        ts = now_iso()
        rows = [(new_id("rule_result"), event_id, run_id, report.quote_id, r.rule_id, r.dhi_code, report.ruleset_version,
                 report.ruleset_sha256, report.input_sha256, r.severity, int(r.passed), r.message, _json(r.evidence), ts)
                for r in report.results]
        with self._lock, self._conn() as c:
            c.executemany("INSERT INTO rule_evaluations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)

    def cache_explanation(self, key: str, quote_id: str, model: str, ruleset_version: str, text: str, event_id: str):
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO eval_explanations VALUES (?,?,?,?,?,?,?)",
                      (key, quote_id, model, ruleset_version, text, event_id, now_iso()))

    # ---------------- reads ----------------
    def runs(self, kind: str | None = None, limit: int = 200) -> list[dict]:
        sql, args = "SELECT * FROM runs", []
        if kind:
            sql, args = sql + " WHERE kind=?", [kind]
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql + " ORDER BY started_at DESC LIMIT ?", [*args, limit])]

    def events(self, run_id: str) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM events WHERE run_id=? ORDER BY started_at, seq", (run_id,))]

    def event(self, event_id: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
            return dict(r) if r else None

    def rule_evaluations(self, run_id: str) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM rule_evaluations WHERE run_id=? ORDER BY ts", (run_id,))]

    def cached_explanation(self, key: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM eval_explanations WHERE cache_key=?", (key,)).fetchone()
            return dict(r) if r else None

    def hitl_decisions(self, quote_id: str | None = None) -> list[dict]:
        sql = ("SELECT e.*, r.quote_id FROM events e JOIN runs r ON r.run_id=e.run_id WHERE e.type='hitl'")
        args: list = []
        if quote_id:
            sql += " AND r.quote_id=?"
            args.append(quote_id)
        with self._conn() as c:
            return [dict(x) for x in c.execute(sql + " ORDER BY e.seq", args)]

    def auto_approvals(self) -> list[dict]:
        """Every (live or shadow) auto-approval decision with its post-audit reviews (read-only join)."""
        with self._conn() as c:
            decisions = [dict(x) for x in c.execute(
                "SELECT e.*, r.quote_id FROM events e JOIN runs r ON r.run_id=e.run_id "
                "WHERE e.type='decision' AND e.name LIKE 'AUTO-APPROVAL%' ORDER BY e.seq")]
            reviews = [dict(x) for x in c.execute(
                "SELECT * FROM events WHERE type='hitl' AND name LIKE 'POST-AUDIT%' ORDER BY seq")]
        by_target: dict[str, list[dict]] = {}
        for r in reviews:
            target = json.loads(r["payload_json"] or "{}").get("reviewed_event_id")
            by_target.setdefault(target, []).append(r)
        for d in decisions:
            d["reviews"] = by_target.get(d["event_id"], [])
        return decisions

    def verify_chain(self) -> tuple[bool, int, str | None]:
        """Recompute every hash. Returns (ok, events_checked, first_bad_event_id)."""
        prev = GENESIS
        n = 0
        with self._conn() as c:
            for r in c.execute("SELECT * FROM events ORDER BY seq"):
                body = _json([r["event_id"], r["run_id"], r["parent_id"], r["type"], r["name"], r["agent"],
                              r["actor_id"], r["status"], r["rationale"], r["payload_json"], r["started_at"],
                              r["ended_at"], r["duration_ms"], prev])
                if r["prev_hash"] != prev or hashlib.sha256(body.encode()).hexdigest() != r["hash"]:
                    return False, n, r["event_id"]
                prev = r["hash"]
                n += 1
        return True, n, None


@lru_cache
def get_store() -> AuditStore:
    s = get_settings()
    return AuditStore(s.path(s.audit_db_path))


# ------------------------------------------------------------------------------------------------
# Tracing context: run id + current parent event id flow through sync/async code via contextvars.
# ------------------------------------------------------------------------------------------------
_run: contextvars.ContextVar[str | None] = contextvars.ContextVar("nexlara_run", default=None)
_parent: contextvars.ContextVar[str | None] = contextvars.ContextVar("nexlara_parent", default=None)
_actor: contextvars.ContextVar[str | None] = contextvars.ContextVar("nexlara_actor", default=None)


def current_run() -> str | None:
    return _run.get()


def current_parent() -> str | None:
    return _parent.get()


@contextmanager
def run_context(run_id: str, actor_id: str | None = None, parent_id: str | None = None):
    t1, t2, t3 = _run.set(run_id), _actor.set(actor_id), _parent.set(parent_id)
    try:
        yield run_id
    finally:
        _run.reset(t1)
        _actor.reset(t2)
        _parent.reset(t3)


class Span:
    """A traced step. Children created inside the `with` block get this span's id as parent_id."""

    def __init__(self, type: str, name: str, agent: str | None, payload: dict | None, rationale: str | None):
        self.event_id = new_id({"run": "run", "agent_step": "step", "tool_call": "tool", "llm_call": "llm",
                                "rule_eval": "eval", "decision": "decision", "hitl": "hitl", "error": "error"}[type])
        self.type, self.name, self.agent = type, name, agent
        self.payload: dict = dict(payload or {})
        self.rationale = rationale
        self.status = "ok"

    def set(self, **kw):
        self.payload.update(kw)


@contextmanager
def span(type: str, name: str, *, agent: str | None = None, payload: dict | None = None,
         rationale: str | None = None, store: AuditStore | None = None):
    store = store or get_store()
    run_id = _run.get()
    sp = Span(type, name, agent, payload, rationale)
    if run_id is None:  # tracing disabled (e.g. unit tests without a run)
        yield sp
        return
    parent = _parent.get()
    token = _parent.set(sp.event_id)
    started, t0 = now_iso(), time.perf_counter()
    try:
        yield sp
    except Exception as exc:
        sp.status = "error"
        sp.payload["error"] = f"{exc.__class__.__name__}: {exc}"
        raise
    finally:
        _parent.reset(token)
        store.append_event(event_id=sp.event_id, run_id=run_id, parent_id=parent, type=sp.type, name=sp.name,
                           agent=sp.agent, actor_id=_actor.get(), status=sp.status, rationale=sp.rationale,
                           payload=sp.payload, started_at=started, ended_at=now_iso(),
                           duration_ms=round((time.perf_counter() - t0) * 1000, 2))


def log_event(type: str, name: str, *, agent: str | None = None, payload: dict | None = None,
              rationale: str | None = None, status: str = "ok", store: AuditStore | None = None) -> str | None:
    """Point-in-time event (decision / HITL action) under the current parent."""
    run_id = _run.get()
    if run_id is None:
        return None
    store = store or get_store()
    sp = Span(type, name, agent, payload, rationale)
    store.append_event(event_id=sp.event_id, run_id=run_id, parent_id=_parent.get(), type=type, name=name,
                       agent=agent, actor_id=_actor.get(), status=status, rationale=rationale, payload=payload)
    return sp.event_id
