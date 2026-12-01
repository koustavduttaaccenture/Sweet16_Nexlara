import ui_common as ui  # noqa: I001
import difflib

import pandas as pd
import streamlit as st

from nexlara.rules.engine import EVALUATORS, list_versions, load_ruleset

ui.page_setup("Rules", "📏")
actor, model = ui.sidebar()

st.title("📏 Rules Service - consolidated & versioned")
st.caption("One deterministic rule set replacing checks spread across D365 CPQ, the Pricing App, the Deal Modelling "
           "Tool, DHI, Legal, Revenue Accounting (ASC 606) and DoA. Published versions are immutable; every "
           "evaluation records version + SHA-256.")

versions = list_versions()
active = load_ruleset().version
v = st.selectbox("Version", versions, index=versions.index(active),
                 format_func=lambda x: f"v{x}" + (" (active)" if x == active else ""))
rs = load_ruleset(v)
spec = rs.spec
c1, c2, c3, c4 = st.columns(4)
c1.metric("Version", f"v{rs.version}")
c2.metric("Rules", len(rs.rules))
c3.metric("Owner", spec.get("owner", "—"))
c4.metric("SHA-256", rs.sha256[:12])
st.markdown("**Changelog:** " + " · ".join(spec.get("changelog", [])))

rows = []
for r in rs.rules:
    rows.append({"Rule": r["id"], "DHI": r.get("dhi_code", ""), "Name": r["name"], "Category": r["category"],
                 "Replaces": r.get("source_system", ""), "Severity": ui.SEV_ICON[r["severity"]],
                 "Params": ", ".join(f"{k}={val}" for k, val in (r.get("params") or {}).items()),
                 "Assumption": "⚠️ yes" if r.get("assumption") else "",
                 "Historical rejection codes": ", ".join(r.get("rejection_codes", [])),
                 "Implemented": "✅" if r["id"] in EVALUATORS else "❌"})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

a, b = st.columns(2)
with a:
    st.markdown("#### Delegation of Authority routing" + (" ⚠️ assumption" if spec["doa"].get("assumption") else ""))
    st.dataframe(pd.DataFrame(spec["doa"]["tiers"]), hide_index=True)
    st.markdown("Escalate to MU CFO when: " + ", ".join(spec["doa"].get("escalate_to_mu_cfo_when", [])))
with b:
    st.markdown("#### Auto-approval conditions" + (" ⚠️ assumption" if spec["auto_approval"].get("assumption") else ""))
    mode = spec["auto_approval"].get("mode", "live")
    if mode == "shadow":
        st.warning("**Shadow mode**: eligibility is computed, logged and sampled, but quotes still go to the DoA "
                   "tier (no CFO sign-off on auto-approval governance yet).")
    st.json(spec["auto_approval"])
for key, title in (("waivers", "Blocker waivers"), ("post_approval_changes", "Changes after approval")):
    if spec.get(key):
        with st.expander(title):
            st.json(spec[key])

st.markdown("#### Compare versions")
o1, o2 = st.columns(2)
left = o1.selectbox("From", versions, index=0)
right = o2.selectbox("To", versions, index=len(versions) - 1)
diff = difflib.unified_diff(load_ruleset(left).raw_text.splitlines(), load_ruleset(right).raw_text.splitlines(),
                            f"rules_v{left}.yaml", f"rules_v{right}.yaml", lineterm="", n=1)
st.code("\n".join(diff) or "No differences.", language="diff")

with st.expander(f"Raw YAML v{v}"):
    st.code(rs.raw_text, language="yaml")
