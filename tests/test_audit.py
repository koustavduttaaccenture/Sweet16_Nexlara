import sqlite3

import pytest

from nexlara.audit.store import AuditStore, log_event, run_context, span


@pytest.fixture()
def store(tmp_path):
    return AuditStore(tmp_path / "a.db")


def test_nesting_and_chain(store):
    run = store.create_run(kind="draft", title="t", actor_id="AE-1")
    with run_context(run, "AE-1"):
        with span("agent_step", "outer", store=store) as outer:
            with span("tool_call", "inner", store=store) as inner:
                pass
            log_event("decision", "d", store=store, rationale="because")
    ev = {e["name"]: e for e in store.events(run)}
    assert ev["inner"]["parent_id"] == outer.event_id
    assert ev["outer"]["parent_id"] is None
    assert ev["d"]["parent_id"] == outer.event_id and ev["d"]["actor_id"] == "AE-1"
    assert inner.event_id.startswith("tool_") and outer.event_id.startswith("step_")
    ok, n, bad = store.verify_chain()
    assert ok and n == 3 and bad is None


def test_append_only(store):
    run = store.create_run(kind="draft", title="t")
    with run_context(run):
        log_event("decision", "x", store=store)
    with pytest.raises(sqlite3.DatabaseError):
        with store._conn() as c:
            c.execute("UPDATE events SET name='tampered'")
    with pytest.raises(sqlite3.DatabaseError):
        with store._conn() as c:
            c.execute("DELETE FROM events")


def test_tamper_detected(store):
    run = store.create_run(kind="draft", title="t")
    with run_context(run):
        for i in range(3):
            log_event("decision", f"e{i}", store=store)
    with store._conn() as c:  # simulate an attacker dropping the trigger and editing a row
        c.execute("DROP TRIGGER events_no_update")
        c.execute("UPDATE events SET rationale='forged' WHERE name='e1'")
    ok, n, bad = store.verify_chain()
    assert not ok and n == 1 and bad is not None
