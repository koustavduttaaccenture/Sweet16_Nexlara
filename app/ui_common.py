"""Shared Streamlit helpers: sidebar (actor/model), report rendering, trace rendering."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from nexlara.config import get_settings  # noqa: E402
from nexlara.rules.engine import load_ruleset  # noqa: E402

SERIES_BLUE = "#257de0"
SEV_ICON = {"Blocker": "⛔ Blocker", "Warning": "⚠️ Warning", "Info": "ℹ️ Info"}
TIER_ICON = {"Auto-approve": "✅ Auto-approve", "First Approver": "👤 First Approver", "MU CFO": "💼 MU CFO",
             "Board": "🏛️ Board"}
ACTORS = ["AE-010 (Lars Brandt, Enterprise AE)", "AE-007 (Corporate AE)", "CRE-001 (Contract Renewal Exec)",
          "GCF-001 (Mia Hoffmann, GCF Manager)", "FBS-003 (Field Business Support)",
          "APPR-010 (First Approver)", "MUCFO-001 (MU CFO)", "BOARD-001 (Board approver)"]
# DoA approver tier per actor (only approvers can waive Blockers; no real permissions in the POC)
APPROVER_ROLES = {"APPR-010": "First Approver", "MUCFO-001": "MU CFO", "BOARD-001": "Board"}


def page_setup(title: str, icon: str = "📄"):
    try:  # the router (Home.py) already set the config; a page may not set it a second time
        st.set_page_config(page_title=f"Nexlara · {title}", page_icon=icon, layout="wide")
    except st.errors.StreamlitAPIException:
        pass


def sidebar() -> tuple[str, str]:
    s = get_settings()
    with st.sidebar:
        st.markdown("### 👤 Acting as")
        actor = st.selectbox("Actor (no permissions in POC)", ACTORS, key="actor_full", label_visibility="collapsed")
        st.markdown("### 🧠 Model (Azure AI Foundry)")
        models = s.available_models
        model = st.selectbox("Model", models, index=0, key="model", label_visibility="collapsed",
                             help="Default from .env LLM_DEFAULT_MODEL. Every run records the model used.")
        if s.llm_configured:
            st.success("Foundry configured", icon="🔌")
        else:
            st.warning("No Foundry key in .env - agents fall back to deterministic summaries.", icon="🔌")
        rs = load_ruleset()
        st.caption(f"Active rule set **v{rs.version}** · `{rs.sha256[:12]}`")
    return actor.split(" ")[0], model


def eur(x) -> str:
    try:
        return f"€{float(x):,.0f}"
    except (TypeError, ValueError):
        return "—"


def report_table(report) -> pd.DataFrame:
    from nexlara.agents.tools import historical_pass_through

    rows = []
    for r in sorted(report.results, key=lambda r: (r.passed, {"Blocker": 0, "Warning": 1, "Info": 2}[r.severity])):
        result = "✅ pass" if r.passed else ("🟢 waived" if r.waiver else SEV_ICON[r.severity])
        rows.append({"Result": result, "Finding": r.message, "How to fix": r.remediation,
                     "Usually approved anyway?": "" if r.passed else (historical_pass_through(r.dhi_code) or ""),
                     "Certainty": "⚠️ rule not yet confirmed by Finance" if r.assumption else "",
                     "Rule": r.rule_id, "DHI": r.dhi_code or "", "Check": r.name})
    return pd.DataFrame(rows)


def render_report(report, show_passed: bool = False):
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Verdict", "PASS ✅" if report.verdict == "PASS" else "FAIL ⛔")
    c2.metric("Blockers / Warnings", f"{len(report.blockers)} / {len(report.warnings)}")
    c3.metric("Approval route", TIER_ICON.get(report.routing.tier, report.routing.tier))
    c4.metric("ACV · TCV", f"{eur(report.acv)} · {eur(report.tcv)}")
    rt = report.routing
    if rt.auto_approval_eligible and rt.auto_approval_mode == "shadow":
        st.info(f"**Would auto-approve** (shadow mode): all conditions met, but auto-approval has no CFO sign-off "
                f"yet, so the quote still goes to **{rt.tier}**." + (" Selected for post-audit sample." if
                                                                      rt.post_audit_sample else ""))
    elif rt.tier == "Auto-approve" and rt.post_audit_sample:
        st.info("Auto-approved and selected for the post-audit sample (a person re-checks it).")
    if rt.human_review_triggers:
        st.warning("**Always reviewed by a person:** " + "; ".join(rt.human_review_triggers))
    if report.waived_blockers:
        st.caption("Waived blockers: " + ", ".join(f"{b.rule_id} by {b.waiver.actor_id} ({b.waiver.actor_role})"
                                                   for b in report.waived_blockers))
    df = report_table(report)
    if not show_passed:
        df = df[df.Result != "✅ pass"]
    if len(df):
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.success("All rules pass.")
    with st.expander("Approval routing rationale & audit fingerprints"):
        for r in report.routing.reasons:
            st.markdown(f"- {r}")
        st.code(f"ruleset v{report.ruleset_version}  sha256={report.ruleset_sha256}\n"
                f"input  sha256={report.input_sha256}\nreport sha256={report.report_sha256}", language="text")


def bom_table(draft) -> pd.DataFrame:
    return pd.DataFrame([{
        "Line": l.line_id, "SKU": l.sku_id, "Product": l.product_name, "Model": l.license_model,
        "Qty": l.quantity, "List €": round(l.list_price, 2), "LEP €": round(l.lep, 2), "Net €": round(l.net_price, 2),
        "Disc %": l.discount_pct, "Status": l.lifecycle_status, "Auto-attached": "🤖 yes" if l.is_auto_attached else "",
        "Year-1 €": round(l.year1_acv), "Total €": round(l.total_acv), "Source": l.source,
    } for l in draft.lines])


# ------------------------------------------------------------------------------------------------
TYPE_ICON = {"run": "🏁", "agent_step": "🤖", "tool_call": "🔧", "llm_call": "🧠", "rule_eval": "📏",
             "decision": "🧭", "hitl": "🙋", "error": "❌"}


def render_trace_tree(events: list[dict], types: set[str] | None = None, max_depth: int = 12):
    """Collapsible decision tree by parent_id (children ordered by start time)."""
    by_parent: dict[str | None, list[dict]] = {}
    ids = {e["event_id"] for e in events}
    for e in events:
        p = e["parent_id"] if e["parent_id"] in ids else None
        by_parent.setdefault(p, []).append(e)

    def show(e, depth):
        children = by_parent.get(e["event_id"], [])
        if types and e["type"] not in types and not children:
            return
        icon = TYPE_ICON.get(e["type"], "•")
        status = "" if e["status"] == "ok" else f" · **{e['status']}**"
        dur = f" · {e['duration_ms']:.0f} ms" if e["duration_ms"] else ""
        label = f"{'│  ' * depth}{icon} {e['type']} · {e['name']}{status}{dur}"
        with st.expander(label, expanded=False):
            st.caption(f"`{e['event_id']}` ← parent `{e['parent_id'] or '—'}` · agent: {e['agent'] or '—'} · "
                       f"actor: {e['actor_id'] or '—'} · {e['started_at']}")
            if e["rationale"]:
                st.markdown(f"**Why:** {e['rationale']}")
            if e["payload_json"]:
                st.json(json.loads(e["payload_json"]), expanded=1)
            st.caption(f"hash `{e['hash'][:16]}…` · prev `{e['prev_hash'][:16]}…`")
        if depth < max_depth:
            for c in children:
                show(c, depth + 1)

    for root in by_parent.get(None, []):
        show(root, 0)
