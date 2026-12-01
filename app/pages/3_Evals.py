import ui_common as ui  # noqa: I001
import altair as alt
import pandas as pd
import streamlit as st

from nexlara.config import get_settings
from nexlara.data.repo import get_repo
from nexlara.evals.replay import CATEGORIES, cached_explanation, explain_quote, kpis, record_ae_decision, replay_all
from nexlara.rules.engine import list_versions, load_ruleset

ui.page_setup("Evals", "📊")
actor, model = ui.sidebar()
settings = get_settings()
repo = get_repo()
ss = st.session_state

st.title("📊 Evals - historical outcome vs. assistant outcome")
st.caption("Every historical quote is rebuilt and replayed through the Rules Service. Where the assistant still "
           "predicts rejection, it shows the minimal changes needed to pass all rules. The AE keeps the final decision.")

c1, c2 = st.columns([1, 3])
versions = list_versions()
version = c1.selectbox("Rule set", versions, index=versions.index(load_ruleset().version))
if c2.button("▶ Run historical replay", type="primary") or ("replay" in ss and ss.replay.ruleset_version != version):
    with st.spinner("Replaying 85 quotes through the Rules Service…"):
        ss.replay = replay_all(actor, version)

if "replay" not in ss:
    st.info("Click **Run historical replay** (deterministic, ~5 s, no LLM).")
    st.stop()

rr = ss.replay
df = rr.df.copy()
df["category_label"] = df.category.map(CATEGORIES)
st.caption(f"Replay run `{rr.run_id}` · rule set v{rr.ruleset_version}")

f1, f2 = st.columns([1, 3])
dt = f1.radio("Deal type", ["All", "New", "Renewal"], horizontal=True)
view = df if dt == "All" else df[df.deal_type == dt]
k = kpis(view)

# ---- KPI tiles ----
m = st.columns(4)
m[0].metric("Rejections caught pre-submission", f"{k['rejections_caught_pre_submission']} / {k['rejections']}",
            f"{(k['caught_rate'] or 0):.0%} of rejections", delta_color="off")
m[1].metric("Approval rate: historical → projected", f"{k['historical_approval_rate']:.0%} → "
            f"{k['projected_approval_rate']:.0%}",
            help="Projected = historical approvals + caught rejections that pass all rules after the minimal fix "
                 "plan, over decided quotes. Assumes fixed quotes would be approved.")
m[2].metric("Approval cycle days avoidable", f"{k['approval_cycle_days_avoided']:,.0f}",
            help="Sum of days_in_approval of rejected versions the assistant would have caught and fixed.")
m[3].metric("Approved despite blockers", k["approved_with_blockers"],
            f"{k['approved_with_blockers_bypass']} never recorded as waived (bypass)", delta_color="off",
            help="GCF: a documented waiver (approver at the tier, timestamp, rationale) is legitimate; an approval "
                 "where the blocker was never recorded as waived is a bypass.")
m2 = st.columns(4)
m2[0].metric("Root-cause match", f"{(k['root_cause_match_rate'] or 0):.0%}",
             help="Share of rejections whose rejection_reason_code maps to a rule the assistant flagged.")
m2[1].metric("First-pass rate (v1, historical)", f"{k['historical_first_pass_rate_v1']:.0%}")
m2[2].metric("Auto-approval eligible after fixes", f"{k['auto_approval_rate_after_fixes']:.0%}",
             help="Historical quotes were not built from the pre-approved catalogue, so discounts exceed the "
                  "pre-approved bands. New drafts default to the bands and can auto-approve.")
m2[3].metric("Quotes replayed", k["quotes"])
m3 = st.columns(4)
m3[0].metric("First-pass rate (our definition)",
             f"{k['first_pass_rate_per_opp']:.0%}" if k["first_pass_rate_per_opp"] is not None else "—",
             f"GCF-reported FY24: {k['first_pass_reported_fy24']:.0%}", delta_color="off",
             help=f"First DECIDED submission per opportunity ({k['first_pass_opportunities']} opportunities). "
                  f"Excluded: {k['first_pass_excluded_quotes']} drafts / quotes still in approval. The 54% is GCF Ops "
                  "reporting for the whole FY24 book; this extract is a sample, so the two are not measured the same way.")
m3[1].metric("Approvals per revision", f"{k['approvals_per_revision'] or 0:.2f}",
             f"DoA-mandated {k['mandated_per_revision'] or 0:.2f} · habit {(k['habit_share'] or 0):.0%}",
             delta_color="off",
             help="Approvals on decided revisions vs the number the DoA tier mandates; the excess is habit "
                  "(re-reviews), not mandate. Industry median 1.3, top quartile 1.0.")
m3[2].metric("Would auto-approve as-is (shadow)", k["auto_approval_eligible_as_is"],
             help="Quotes meeting every auto-approval condition without fixes. Auto-approval runs in shadow mode "
                  "until the CFO signs off the governance.")
m3[3].metric("ML score accuracy (advisory)", f"{(k['ml_score_accuracy'] or 0):.0%}",
             help="Share of decided quotes where score >= 0.5 matched the outcome. GCF: advisory only, most AEs "
                  "ignore it - not used by any rule.")

# ---- category chart (single series) + table view ----
counts = view.category_label.value_counts().rename_axis("Outcome").reset_index(name="Quotes")
chart = (alt.Chart(counts).mark_bar(color=ui.SERIES_BLUE, cornerRadiusEnd=4, size=18)
         .encode(x=alt.X("Quotes:Q", title="Quotes", axis=alt.Axis(grid=True, tickMinStep=1)),
                 y=alt.Y("Outcome:N", sort="-x", title=None, axis=alt.Axis(labelLimit=400)),
                 tooltip=["Outcome", "Quotes"])
         .properties(height=40 * len(counts) + 20, title="Historical outcome vs. assistant prediction"))
text = chart.mark_text(align="left", dx=4, color="#666666").encode(text="Quotes:Q")
st.altair_chart(chart + text, width="stretch")

with st.expander("By deal type (table)"):
    st.dataframe(df.pivot_table(index="category_label", columns="deal_type", values="quote_id", aggfunc="count",
                                fill_value=0), width="stretch")

cat_filter = f2.multiselect("Outcome", list(CATEGORIES.values()), default=[])
tbl = view if not cat_filter else view[view.category_label.isin(cat_filter)]
st.dataframe(tbl[["quote_id", "version", "deal_type", "deal_motion", "account", "historical_status",
                  "rejection_reason", "assistant_verdict", "category_label", "root_cause_matched", "blockers",
                  "warnings", "fixes_needed", "auto_fixes", "ae_actions", "verdict_after_fixes", "tier_after_fixes",
                  "days_in_approval", "ml_score"]],
             hide_index=True, width="stretch")

# ---- quote detail ----
st.divider()
st.subheader("🔍 Quote detail")
qid = st.selectbox("Quote", tbl.quote_id.tolist())
if not qid:
    st.stop()
row = df[df.quote_id == qid].iloc[0]
d = rr.details[qid]
a, b = st.columns(2)
with a:
    st.markdown("#### 📜 Historical")
    st.markdown(f"Status **{row.historical_status}** · reason `{row.rejection_reason or '—'}` · "
                f"{row.days_in_approval or '—'} days in approval · ML score {row.ml_score}")
    ev = repo.events_for_quote(qid)
    st.dataframe(ev[["timestamp", "event_type", "actor_role", "comment_text"]], hide_index=True, width="stretch")
    fl = repo.flags_for_quote(qid)
    if len(fl):
        st.dataframe(fl[["flag_code", "severity", "status", "approver_comment"]], hide_index=True, width="stretch")
with b:
    st.markdown("#### 🤖 Assistant")
    st.markdown(f"**{CATEGORIES[row.category]}**")
    ui.render_report(d["report"])

st.markdown("#### 🛠️ Minimal changes to pass all rules")
if d["fixes"]:
    st.dataframe(pd.DataFrame([{"#": i + 1, "Rule": f.rule_id, "Change": f.title, "Detail": f.detail,
                                "Who": "🤖 assistant" if f.kind == "auto" else "🙋 AE evidence"}
                               for i, f in enumerate(d["fixes"])]), hide_index=True, width="stretch")
    fr = d["fixed_report"]
    st.markdown(f"After these changes: **{fr.verdict}** · route **{fr.routing.tier}** · ACV {ui.eur(fr.acv)} "
                f"(was {ui.eur(d['report'].acv)})")
else:
    st.success("No changes needed - all rules pass.")

st.markdown("#### 💬 Plain-language explanation")
exp_model = st.selectbox("Explanation model", settings.available_models,
                         index=settings.available_models.index(settings.llm_reasoning_model)
                         if settings.llm_reasoning_model in settings.available_models else 0)
cached = cached_explanation(qid, exp_model, rr.ruleset_version)
if cached:
    st.markdown(cached)
elif st.button("Explain with LLM", disabled=not settings.llm_configured):
    with st.spinner(f"{exp_model} is explaining {qid}…"):
        try:
            text, _ = explain_quote(qid, d, exp_model, actor, rr.ruleset_version)
            st.markdown(text)
        except Exception as e:  # noqa: BLE001
            st.error(f"LLM explanation failed: {e}")
if not settings.llm_configured:
    st.caption("Configure Azure Foundry in .env to enable LLM explanations.")

st.markdown("#### 🙋 AE decision")
rat = st.text_input("Rationale", key=f"ae_rat_{qid}")
x1, x2, x3 = st.columns(3)
for col, dec in ((x1, "Accept recommended changes"), (x2, "Accept partially / renegotiate"), (x3, "Dismiss")):
    if col.button(dec, key=f"{dec}_{qid}"):
        eid = record_ae_decision(rr.run_id, actor, qid, dec, rat)
        st.success(f"Recorded `{eid}`")
