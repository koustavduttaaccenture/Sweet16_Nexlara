import ui_common as ui  # noqa: I001  (sets sys.path)
import streamlit as st

from nexlara.config import get_settings
from nexlara.data.repo import get_repo

ui.page_setup("Quote Draft Assistant", "🧾")
actor, model = ui.sidebar()

st.title("🧾 Nexlara Quote Draft Assistant")
st.caption("POC · Microsoft Agent Framework · Azure AI Foundry · deterministic Rules Service · full audit trail")

st.markdown("""
**From Excel to an agent that drafts, validates and explains** - before the quote ever reaches an approver.

| Page | What it shows |
|---|---|
| **1 · Quote Draft** | The AE/CRE enters deal data (or describes it in plain language). The Orchestrator routes to the **New Deal agent** (Net New / Upsell / Cross-sell) or the **Renewal agent** (Renewal / Restructure), which builds the draft, validates it with the Rules Service and proposes fixes. The seller accepts/rejects each fix and makes the final decision. |
| **2 · Trace & Audit** | Every run, agent step, LLM call, tool call, rule evaluation, decision and human action - with unique IDs, parent links, rationale and a tamper-evident hash chain. |
| **3 · Evals** | Replays all historical quotes: historical outcome vs. assistant outcome, the minimal changes needed to pass every rule, and the value KPIs. |
| **4 · Rules** | The consolidated, versioned rule sets (CPQ + Pricing App + DMT + DHI + Legal + ASC 606 + DoA) and their diff. |
""")

repo = get_repo()
s = get_settings()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Opportunities", len(repo.opportunities))
c2.metric("Historical quotes", len(repo.quotes))
c3.metric("Catalogue SKUs", len(repo.catalogue))
c4.metric("Default model", s.llm_default_model)

st.subheader("Baseline KPIs (internal reporting)")
st.dataframe(repo.t["kpis"], hide_index=True, width="stretch")
