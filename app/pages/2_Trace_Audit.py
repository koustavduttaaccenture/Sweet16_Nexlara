import ui_common as ui  # noqa: I001
import json

import pandas as pd
import streamlit as st

from nexlara.agents.orchestrator import hitl_review_auto_approval
from nexlara.audit.store import EVENT_TYPES, get_store

ui.page_setup("Trace & Audit", "🔎")
actor, model = ui.sidebar()
store = get_store()
ss = st.session_state

st.title("🔎 Trace & Audit")
st.caption("Every step of the agentic workflow with unique IDs, parent links, rationale, actor and a SHA-256 "
           "hash chain. Append-only storage (SQLite triggers block UPDATE/DELETE).")

ok, n, bad = store.verify_chain()
c1, c2, c3 = st.columns(3)
c1.metric("Hash chain", "✅ intact" if ok else "❌ broken")
c2.metric("Events verified", n)
c3.metric("Runs", len(store.runs(limit=10_000)))
if not ok:
    st.error(f"Chain broken at event `{bad}` - audit trail was modified outside the application.")

# ---- lookup by any id ----
lookup = st.text_input("Look up an event by ID (e.g. TOOL-…, LLM-…, HITL-…)")
if lookup:
    e = store.event(lookup.strip())
    if e:
        st.json({k: (json.loads(v) if k == "payload_json" and v else v) for k, v in e.items()})
        ss.trace_run = e["run_id"]
    else:
        st.warning("No event with that ID.")

# ---- auto-approval audit: every decision + post-audit sample reviewed by a person ----
with st.expander("🧾 Auto-approval audit & post-audit sample", expanded=False):
    autos = store.auto_approvals()
    if not autos:
        st.info("No (shadow) auto-approvals recorded yet.")
    else:
        st.dataframe(pd.DataFrame([{
            "When": a["started_at"][:19], "Quote": a["quote_id"], "Decision": a["name"], "By": a["agent"],
            "Rationale": a["rationale"], "Reviews": "; ".join(
                f"{r['actor_id']}: {'agree' if json.loads(r['payload_json'])['agree'] else 'DISAGREE'}"
                for r in a["reviews"]) or "-", "event_id": a["event_id"]} for a in autos]),
            hide_index=True, width="stretch")
        queue = [a for a in autos if "post-audit sample" in a["name"] and not a["reviews"]]
        st.caption(f"Post-audit queue: {len(queue)} sampled auto-approval(s) waiting for a person.")
        if queue:
            pick = st.selectbox("Review", [a["event_id"] for a in queue],
                                format_func=lambda i: next(f"{a['quote_id']} · {a['started_at'][:19]}"
                                                           for a in queue if a["event_id"] == i))
            rv_rat = st.text_input("Review rationale", key="postaudit_rat")
            ca, cb = st.columns(2)
            target = next(a for a in queue if a["event_id"] == pick)
            for col, agree in ((ca, True), (cb, False)):
                if col.button("✔ Agree" if agree else "✖ Disagree", key=f"pa_{agree}", disabled=not rv_rat.strip()):
                    hitl_review_auto_approval(target["run_id"], actor, pick, agree, rv_rat)
                    st.rerun()

# ---- run selection ----
kind = st.radio("Run type", ["draft", "eval", "all"], horizontal=True)
runs = store.runs(None if kind == "all" else kind)
if not runs:
    st.info("No runs yet - create a quote draft or run the evals.")
    st.stop()
labels = {r["run_id"]: f"{r['started_at'][:19]} · {r['title']} · {r['actor_id'] or '—'} · {r['model'] or '—'}"
          for r in runs}
ids = list(labels)
default = ids.index(ss.trace_run) if ss.get("trace_run") in ids else 0
run_id = st.selectbox("Run", ids, index=default, format_func=lambda i: labels[i])
run = next(r for r in runs if r["run_id"] == run_id)
st.caption(f"`{run_id}` · kind {run['kind']} · quote {run['quote_id'] or '—'} · deal type {run['deal_type'] or '—'} · "
           f"rule set v{run['ruleset_version']}")

events = store.events(run_id)
types = st.multiselect("Event types", EVENT_TYPES, default=[t for t in EVENT_TYPES if t != "run"])

t_tree, t_time, t_rules, t_hitl = st.tabs(["🌳 Decision tree", "🕒 Timeline", "📏 Rule evaluations",
                                           "🙋 Human-in-the-loop"])
with t_tree:
    if len(events) > 400:
        st.warning(f"{len(events)} events - showing the first 400 in the tree; use the timeline for all.")
    ui.render_trace_tree(events[:400], set(types))

with t_time:
    df = pd.DataFrame(events)
    if len(df):
        df = df[df.type.isin(types)]
        df["icon"] = df.type.map(ui.TYPE_ICON)
        st.dataframe(df[["started_at", "icon", "type", "name", "agent", "actor_id", "status", "duration_ms",
                         "rationale", "event_id", "parent_id", "hash"]], hide_index=True, width="stretch")

with t_rules:
    re_df = pd.DataFrame(store.rule_evaluations(run_id))
    if len(re_df):
        only_fail = st.toggle("Failures only", value=True)
        if only_fail:
            re_df = re_df[re_df.passed == 0]
        st.dataframe(re_df[["ts", "quote_id", "rule_id", "dhi_code", "severity", "passed", "message",
                            "ruleset_version", "ruleset_sha256", "input_sha256", "event_id", "eval_id"]],
                     hide_index=True, width="stretch")
    else:
        st.info("No rule evaluations in this run.")

with t_hitl:
    h = [e for e in events if e["type"] == "hitl"]
    if h:
        st.dataframe(pd.DataFrame(h)[["started_at", "name", "actor_id", "rationale", "event_id", "parent_id"]],
                     hide_index=True, width="stretch")
    else:
        st.info("No human-in-the-loop actions in this run yet.")
