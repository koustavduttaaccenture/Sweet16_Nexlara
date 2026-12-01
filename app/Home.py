"""Entry point and router. Renewals is the default page; out-of-scope motions are shown greyed out.

Run: .venv/Scripts/streamlit run app/Home.py
"""
import ui_common as ui  # noqa: I001  (sets sys.path)
import streamlit as st

st.set_page_config(page_title="Nexlara · Renewals", page_icon="🔁", layout="wide")

PAGES = {
    "renewals": st.Page("renewals_page.py", title="Renewals", icon="🔁", default=True),
    "quote": st.Page("pages/1_Quote_Draft.py", title="Quote Draft", icon="🧾", url_path="quote_draft"),
    "trace": st.Page("pages/2_Trace_Audit.py", title="Audit Trace", icon="🔎", url_path="audit_trace"),
    "evals": st.Page("pages/3_Evals.py", title="Evals", icon="📊", url_path="evals"),
    "rules": st.Page("pages/4_Rules.py", title="Rules", icon="📏", url_path="rules"),
}
OUT_OF_SCOPE = ["New Deals", "Upsell", "Cross-sell"]

page = st.navigation(list(PAGES.values()), position="hidden")

with st.sidebar:
    st.markdown("### Nexlara")
    for p in PAGES.values():
        st.page_link(p)
    for name in OUT_OF_SCOPE:
        st.markdown(f'<div class="nx-disabled" title="Out of scope for this POC: Renewals only">🚫 {name}</div>',
                    unsafe_allow_html=True)
    st.caption("Out of scope for this POC: Renewals only")
    st.divider()

st.html("""<style>
.nx-disabled { color:#9aa0ae; padding:.35rem .5rem; cursor:not-allowed; font-size:.95rem; }
</style>""")

page.run()
