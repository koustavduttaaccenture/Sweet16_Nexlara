import ui_common as ui  # noqa: I001
from datetime import date

import pandas as pd
import streamlit as st

from nexlara.agents.drafting import DraftRequest, LineRequest
from nexlara.agents.orchestrator import (hitl_amend_after_approval, hitl_apply_fix, hitl_final_decision,
                                         hitl_set_evidence, hitl_waive_blocker, run_draft_assistant)
from nexlara.audit.store import log_event, run_context
from nexlara.config import get_settings
from nexlara.data.repo import get_repo
from nexlara.models import Attestations, deal_type_for
from nexlara.rules.service import RulesService

ui.page_setup("Quote Draft", "✍️")
actor, model = ui.sidebar()
repo = get_repo()
settings = get_settings()
ss = st.session_state

st.title("✍️ Quote Draft")
st.caption("Enter what you know - the assistant fills the rest from D365, validates with the Rules Service and "
           "explains every issue. **You make the final decision.**")

# ------------------------------------------------------------------------------------------------
# Input form
# ------------------------------------------------------------------------------------------------
opps = repo.opportunities
opp_labels = ["— no opportunity (enter manually) —"] + [
    f"{r.opp_id} · {r.account_name} · {r.deal_motion} · {r.account_segment} · {r.opp_stage}" for r in opps.itertuples()]
DEMOS = {"OPP-2025-00004": "New deal demo (Corporate upsell)", "OPP-2025-00118": "Renewal demo (high risk)"}

with st.container(border=True):
    st.markdown("#### 1 · Deal context")
    c0, c00 = st.columns([3, 1])
    opp_label = c0.selectbox("D365 opportunity", opp_labels, key="opp_label",
                             help="Pick an opportunity to pull account, segment, geography, motion and term from D365.")
    c00.caption("Demo picks: " + " · ".join(f"`{k}` {v}" for k, v in DEMOS.items()))
    opp_id = None if opp_label.startswith("—") else opp_label.split(" · ")[0]
    opp = repo.get_opportunity(opp_id) if opp_id else None

    c1, c2, c3, c4 = st.columns(4)
    account = c1.text_input("Account name", value=(opp or {}).get("account_name", ""), disabled=bool(opp))
    segment = c2.selectbox("Segment", ["Corporate", "Enterprise"],
                           index=["Corporate", "Enterprise"].index((opp or {}).get("account_segment", "Corporate")),
                           disabled=bool(opp))
    geo_opts = ["DACH", "North America", "Benelux", "Nordics", "ANZ"]
    geo = (opp or {}).get("geography", "DACH")
    geography = c3.selectbox("Geography", geo_opts, index=geo_opts.index(geo) if geo in geo_opts else 0,
                             disabled=bool(opp))
    motions = ["(from opportunity / infer)", "Net New", "Upsell", "Cross-sell", "Renewal", "Restructure"]
    motion_sel = c4.selectbox("Deal motion", motions)
    motion = None if motion_sel.startswith("(") else motion_sel

    c5, c6, c7, c8 = st.columns(4)
    default_term = int((opp or {}).get("contract_years") or 1)
    term = c5.number_input("Term (years)", 1, 5, value=min(default_term, 5))
    set_start = c6.checkbox("Set contract start", value=False)
    start = c6.date_input("Contract start", value=date(2026, 1, 1), disabled=not set_start)
    currency = c7.selectbox("Currency", ["EUR", "USD", "AUD", "GBP", "CHF"])
    lic = c8.selectbox("Header license model", ["Subscription", "Subscription+Overage", "Consumption", "Perpetual"])

    c9, c10, c11 = st.columns(3)
    tc = c9.selectbox("T&C type", ["Standard", "MCCA Fallback", "Custom"])
    mcca = c10.selectbox("MCCA status", ["Signed", "In Negotiation", "Not Signed"])
    ramp_txt = c11.text_input("Ramp % per year (optional)", placeholder="e.g. 60, 100, 100",
                              help="Share of full annual value billed in each contract year.")

    st.markdown("#### 2 · Products")
    cat = repo.catalogue
    sku_opts = sorted(cat.sku_id.tolist())
    if "bom_input" not in ss:
        ss.bom_input = pd.DataFrame({"sku_id": pd.Series(dtype="str"), "quantity": pd.Series(dtype="float"),
                                     "discount_pct": pd.Series(dtype="float")})
    bom_df = st.data_editor(
        ss.bom_input, num_rows="dynamic", key="bom_editor", width="stretch",
        column_config={
            "sku_id": st.column_config.SelectboxColumn("SKU", options=sku_opts, required=True,
                                                       help="Catalogue SKU (Pricing App replacement)"),
            "quantity": st.column_config.NumberColumn("Quantity", min_value=0, step=1),
            "discount_pct": st.column_config.NumberColumn("Discount % (blank = pre-approved band)", min_value=0,
                                                          max_value=100),
        })
    with st.expander("SKU catalogue reference"):
        st.dataframe(cat[["sku_id", "product_name", "product_family", "unit_metric", "license_model", "list_price_eur",
                          "lep_eur", "standard_discount_ceiling_pct", "pre_approved_config_eligible",
                          "pre_approved_discount_band_pct", "product_lifecycle_status"]], hide_index=True)

    request_text = st.text_area(
        "Or describe the deal in your own words (the agent will build / complete the BOM)",
        placeholder="e.g. 3-year HCM deal for 2,000 users incl. payroll and learning, 15% off, standard support",
        height=80)
    n1, n2 = st.columns(2)
    notes = n1.text_input("Submission notes for approvers (optional)")
    contact = n2.text_input("Customer contact (optional)")

    with st.expander("Evidence already available (only you can confirm these)"):
        e1, e2, e3 = st.columns(3)
        legal = e1.checkbox("Legal sign-off on custom T&C")
        alloc = e1.checkbox("Revenue allocation schedule attached")
        ffs = e2.checkbox("Includes fixed-fee services")
        sow = e2.checkbox("Signed SoW attached", disabled=not ffs)
        vc_est = e2.checkbox("Variable consideration estimate (overage / usage) from Revenue Accounting",
                             help="ASC 606: overage and usage revenue estimated and constrained at inception.")
        bypass_doc = e3.checkbox("Written approval record for any bypass")
        just = e3.text_input("Discount justification")

    deal_type_preview = deal_type_for(motion or (opp or {}).get("deal_motion") or
                                      ("Renewal" if "renew" in request_text.lower() else "Net New"))
    agent_name = "🔁 Renewal agent" if deal_type_preview == "Renewal" else "🆕 New Deal agent"
    use_llm = st.toggle("Use LLM agent (Azure Foundry)", value=settings.llm_configured,
                        help="Off = deterministic draft + Rules Service only.")
    go = st.button(f"Generate quote draft → {agent_name}", type="primary")

if go:
    lines = [LineRequest(sku_id=r.sku_id, quantity=float(r.quantity or 1),
                         discount_pct=None if pd.isna(r.discount_pct) else float(r.discount_pct))
             for r in bom_df.dropna(subset=["sku_id"]).itertuples()]
    try:
        ramp = [float(x) for x in ramp_txt.replace(";", ",").split(",") if x.strip()]
    except ValueError:
        st.error("Ramp must be comma-separated numbers")
        st.stop()
    req = DraftRequest(
        opp_id=opp_id, account_name=None if opp else account, segment=None if opp else segment,
        geography=None if opp else geography, deal_motion=motion, currency=currency,
        contract_start=start if set_start else None, term_years=int(term), license_model=lic, mcca_status=mcca,
        t_and_c_type=tc, ramp_pct=ramp, lines=lines, request_text=request_text, submission_notes=notes,
        customer_contact=contact,
        attestations=Attestations(legal_signoff_nonstandard_tc=legal or None, revenue_allocation_schedule=alloc or None,
                                  has_fixed_fee_services=ffs, sow_signed=sow if ffs else None,
                                  bypass_documentation_attached=bypass_doc or None,
                                  variable_consideration_estimate=vc_est or None,
                                  discount_justification=just or None))
    with st.spinner(f"{agent_name} is drafting, validating and explaining…"):
        res = run_draft_assistant(req, actor_id=actor, model=model, use_llm=use_llm)
    ss.result, ss.draft, ss.report = res, res.draft, res.report
    ss.decision = None

# ------------------------------------------------------------------------------------------------
# Results
# ------------------------------------------------------------------------------------------------
if "result" not in ss:
    st.info("Fill in what you know and click **Generate quote draft**.")
    st.stop()

res, draft, report = ss.result, ss.draft, ss.report
rules = RulesService()

st.divider()
h1, h2, h3, h4 = st.columns([2, 1, 1, 1])
h1.markdown(f"### {draft.account_name or 'Draft'} · `{draft.quote_id}` v{draft.version}")
h2.metric("Agent", res.agent_name)
h3.metric("Deal type", res.deal_type)
h4.metric("LLM", "used" if res.llm_used else "not used")
cA, cB = st.columns([3, 1])
cA.caption(f"Run `{res.run_id}` · actor {actor} · model {model if res.llm_used else '—'}")
if cB.button("🔎 Open trace for this run"):
    ss.trace_run = res.run_id
    st.switch_page("pages/2_Trace_Audit.py")
if res.error:
    st.warning(f"LLM step skipped: {res.error}")

tab_a, tab_q, tab_v, tab_f, tab_d = st.tabs(["🤖 Assistant", "🧾 Quote draft", "📏 Validation",
                                             "🛠️ Fixes & evidence (HITL)", "✅ Decision"])

with tab_a:
    st.markdown(res.narrative)
    if res.changes:
        st.markdown("**Changes the agent made (need your confirmation):**")
        st.dataframe(pd.DataFrame(res.changes), hide_index=True, width="stretch")
    inferred = {k: v for k, v in draft.field_sources.items() if v == "agent_inferred"}
    if inferred or res.changes:
        st.markdown(f"**Inferred fields:** {', '.join(inferred) or 'none'}")
        cc1, cc2 = st.columns([3, 1])
        why = cc1.text_input("Comment (optional)", key="confirm_comment")
        if cc2.button("✔ Confirm inferred values & agent changes"):
            with run_context(res.run_id, actor):
                log_event("hitl", "CONFIRM inferred values & agent changes", agent="Human", rationale=why or None,
                          payload={"inferred_fields": inferred, "agent_changes": res.changes,
                                   "quote_version": draft.version})
            st.success("Confirmation recorded in the audit trail.")

with tab_q:
    hdr = {"Account": draft.account_name, "Segment": draft.segment, "Geography": draft.geography,
           "Deal motion": draft.deal_motion, "Currency": draft.currency, "Start": draft.contract_start,
           "End": draft.contract_end, "Term (yrs)": draft.contract_years, "T&C": draft.t_and_c_type,
           "MCCA": draft.mcca_status, "Ramp %": draft.ramp_pct, "ACV": ui.eur(draft.acv), "TCV": ui.eur(draft.tcv),
           "Year-1 ACV": ui.eur(draft.year1_acv)}
    src = draft.field_sources
    key_map = {"Account": "account_name", "Segment": "segment", "Geography": "geography", "Deal motion": "deal_motion",
               "Start": "contract_start", "Term (yrs)": "term_years"}
    st.dataframe(pd.DataFrame([{"Field": k, "Value": str(v), "Source": src.get(key_map.get(k, ""), "")}
                               for k, v in hdr.items()]), hide_index=True, width="stretch")
    if src.get("preloaded_from_quote"):
        st.info(f"BOM preloaded from previous quote **{src['preloaded_from_quote']}** (D365 CPQ).")
    st.dataframe(ui.bom_table(draft), hide_index=True, width="stretch")
    if draft.deal_type == "Renewal" and (risk := repo.get_renewal_risk(draft.account_name)):
        st.markdown("**Renewal health signals**")
        st.dataframe(pd.DataFrame([risk]), hide_index=True, width="stretch")

with tab_v:
    ui.render_report(report, show_passed=st.toggle("Show passed rules", value=False))

with tab_f:
    fixes = rules.fixes(draft, report)
    if not fixes:
        st.success("No open issues - nothing to fix.")
    rationale = st.text_input("Your rationale for the decisions below (recorded in the audit trail)",
                              key="fix_rationale")
    for f in fixes:
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 1, 1])
            badge = "🤖 assistant can apply" if f.kind == "auto" else "🙋 needs your evidence/decision"
            c1.markdown(f"**{f.title}** · `{f.rule_id}` · {badge}\n\n{f.detail}")
            val = None
            if f.patch.get("op") in ("justify_discount", "aai_rationale"):
                val = c1.text_input("Text", key=f"val_{f.fix_id}", placeholder="Rationale / justification")
            accept_label = "Apply" if f.kind == "auto" else "Confirm"
            if c2.button(accept_label, key=f"acc_{f.fix_id}", type="primary"):
                ss.draft, ss.report = hitl_apply_fix(res.run_id, actor, draft, f, True, rationale, val)
                st.rerun()
            if c3.button("Reject", key=f"rej_{f.fix_id}"):
                hitl_apply_fix(res.run_id, actor, draft, f, False, rationale)
                st.toast(f"Rejected {f.fix_id} - recorded")
    with st.expander("Manually set evidence"):
        ev_field = st.selectbox("Evidence", ["mcca_status", "legal_signoff_nonstandard_tc", "sow_signed",
                                             "revenue_allocation_schedule", "variable_consideration_estimate",
                                             "bypass_documentation_attached", "commercialisation_path_approved"])
        if st.button("Mark as provided"):
            value = "Signed" if ev_field == "mcca_status" else True
            ss.draft, ss.report = hitl_set_evidence(res.run_id, actor, draft, ev_field, value, rationale)
            st.rerun()
    with st.expander("🛡️ Waive a Blocker (approvers only)"):
        role = ui.APPROVER_ROLES.get(actor)
        st.caption("Only the approver with authority at the quote's DoA tier can waive a Blocker. Actor, timestamp "
                   "and rationale are recorded; an approval without a recorded waiver counts as a bypass.")
        if not role:
            st.info("Switch the sidebar actor to an approver (APPR-010, MUCFO-001, BOARD-001) to waive.")
        elif not report.blockers:
            st.success("No open blockers.")
        else:
            w_rule = st.selectbox("Blocker", [b.rule_id for b in report.blockers])
            w_rat = st.text_area("Waiver rationale (required)", key="waiver_rationale")
            if st.button(f"Waive as {role}", disabled=not w_rat.strip()):
                try:
                    ss.draft, ss.report = hitl_waive_blocker(res.run_id, actor, role, draft, w_rule, w_rat)
                    st.rerun()
                except PermissionError as e:
                    st.error(str(e))

with tab_d:
    st.markdown(f"Current verdict: **{report.verdict}** · route **{report.routing.tier}** · "
                f"open blockers: {', '.join(b.rule_id for b in report.blockers) or 'none'}")
    d_rat = st.text_area("Decision rationale", key="decision_rationale",
                         placeholder="Required when submitting with open blockers")
    st.caption("Sellers cannot waive Blockers. Submitting with open blockers asks the approver at the DoA tier for "
               "a documented waiver.")
    d1, d2, d3, d4 = st.columns(4)
    decision = None
    if d1.button("📤 Submit to approval", disabled=report.verdict != "PASS", type="primary"):
        decision = "submit"
    if d2.button("⚠️ Submit & request waiver", disabled=report.verdict == "PASS" or not d_rat.strip(),
                 help="You keep the final decision - the request and its rationale are audited."):
        decision = "submit_requesting_waiver"
    if d3.button("💾 Save as draft"):
        decision = "save_draft"
    if d4.button("🗑️ Discard"):
        decision = "discard"
    if decision:
        ss.decision = hitl_final_decision(res.run_id, actor, draft, report, decision, d_rat)
    if ss.get("decision"):
        st.success(f"Decision recorded: **{ss.decision['decision']}**")
        st.json(ss.decision)

    if (ss.get("decision") or {}).get("decision", "").startswith("submit"):
        st.markdown("#### ✏️ Change after approval")
        _admin = (rules.ruleset.spec.get("post_approval_changes") or {}).get("administrative_fields") or []
        st.caption("Every change is logged (who, what, when, why). "
                   + (f"Administrative fields ({', '.join(_admin)}) skip re-approval; everything else - "
                      "**including close date** - needs re-approval." if _admin else
                      "Every new revision goes back into the approval chain: **all changes need re-approval** "
                      "(no administrative exemptions defined by the business)."))
        a1, a2, a3 = st.columns(3)
        new_account = a1.text_input("Account name", value=draft.account_name, key="amend_account")
        new_contact = a2.text_input("Customer contact", value=draft.customer_contact, key="amend_contact")
        new_close = a3.date_input("Close date", value=draft.close_date or date.today(), key="amend_close")
        a_rat = st.text_input("Why (required)", key="amend_rationale")
        if st.button("Record change", disabled=not a_rat.strip()):
            changes = {k: v for k, v, old in (("account_name", new_account, draft.account_name),
                                               ("customer_contact", new_contact, draft.customer_contact),
                                               ("close_date", new_close, draft.close_date)) if v != old}
            if not changes:
                st.info("Nothing changed.")
            else:
                ss.draft, cls, new_rep = hitl_amend_after_approval(res.run_id, actor, draft, changes, a_rat)
                if new_rep is not None:
                    ss.report = new_rep
                if cls["requires_reapproval"]:
                    st.warning(f"Re-approval required ({', '.join(cls['material'])}): {cls['reason']}.")
                else:
                    st.success("Administrative change recorded - no re-approval needed.")
