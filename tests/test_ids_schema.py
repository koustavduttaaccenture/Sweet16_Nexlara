"""Step 1 acceptance: tables exist, IDs sort, chained tables append and verify."""
import sqlite3

import pytest

from nexlara import ids
from nexlara.audit.store import AuditStore
from nexlara.config import Settings

EXPECTED_TABLES = {"runs", "events", "rule_evaluations", "llm_calls", "hitl_requests", "hitl_responses",
                   "draft_versions", "drafts", "next_actions", "next_action_events", "approver_ooo",
                   "eval_runs", "eval_cases", "ruleset_registry"}
EXPECTED_VIEWS = {"steps", "tool_calls", "decisions"}


@pytest.fixture()
def store(tmp_path):
    return AuditStore(tmp_path / "t.db")


def test_ids_sort_chronologically_and_carry_prefix():
    made = [ids.new_id("step") for _ in range(5000)]
    assert made == sorted(made) and len(set(made)) == 5000
    assert all(i.startswith("step_") for i in made)
    assert ids.kind_of(made[0]) == "step" and ids.kind_of("junk") is None
    for kind, prefix in ids.PREFIXES.items():
        assert ids.new_id(kind).startswith(prefix + "_")
    with pytest.raises(ValueError):
        ids.new_id("nope")


def test_tables_and_views_exist(store):
    rows = store._db.execute("SELECT name, type FROM sqlite_master").fetchall()
    tables = {r[0] for r in rows if r[1] == "table"}
    views = {r[0] for r in rows if r[1] == "view"}
    assert EXPECTED_TABLES <= tables and EXPECTED_VIEWS <= views


def test_chained_tables_append_only_and_verifiable(store):
    store.append("approver_ooo", ooo_id=ids.new_id("ooo"), approver_id="APPR-001", ooo_from="2025-05-01",
                 ooo_to="2025-05-10", active=1, set_by="AE-001", reason="holiday", created_at="2025-04-01")
    store.append("approver_ooo", ooo_id=ids.new_id("ooo"), approver_id="APPR-001", ooo_from=None, ooo_to=None,
                 active=0, set_by="AE-001", reason="back", created_at="2025-04-02")
    assert store.verify_all()["approver_ooo"] == (True, 2, None)
    with pytest.raises(sqlite3.DatabaseError):
        store._db.execute("UPDATE approver_ooo SET reason='x'")
    with pytest.raises(sqlite3.DatabaseError):
        store._db.execute("DELETE FROM approver_ooo")
    with pytest.raises(KeyError):
        store.append("approver_ooo", bogus=1)


def test_settings_fallbacks(monkeypatch):
    s = Settings(_env_file=None, llm_default_model="m0", llm_model_renewal_agent="", as_of_date="2025-05-01")
    assert s.model_for("renewal_agent") == "m0" and s.as_of.isoformat() == "2025-05-01"
    assert Settings(_env_file=None, llm_model_eval_analyst="m2").model_for("eval_analyst") == "m2"
    assert Settings(_env_file=None).compare_models == ["claude-opus-5-5", "gpt-5.2-1"]
