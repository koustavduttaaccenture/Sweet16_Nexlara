"""Page 2: renewal Quote Draft, prefilled by code from page 1 and the prior contract.

Works from the URL alone (?opp_id=...). Every edit is re-validated by the Rules Service (no LLM) and logged.
Left: readiness check (Required / Approver will check / Suggestions). Right: products and terms.
"""
from __future__ import annotations

import html
from datetime import timedelta

import ui_common as ui  # noqa: I001  (sets sys.path)
import pandas as pd
import streamlit as st

from nexlara.agents.drafting import make_line, next_line_id, normalise_ramp, recompute
from nexlara.agents.orchestrator import hitl_apply_fix
from nexlara.audit.store import get_store, log_event, run_context, span
from nexlara.config import get_settings
from nexlara.data.renewals import load_renewals
from nexlara.data.repo import get_repo
from nexlara.renewals.approvals import APPROVED, REJECTED, WAITING, all_submissions, latest_by_opp, submit
from nexlara.renewals.approvers import available_approvers, chosen_by_ae, latest_ooo, load_approvers, resolve_active
from nexlara.renewals.prefill import find_renewal, prefill_renewal
from nexlara.renewals.readiness import REQUIRED, REVENUE, REVIEW, SUGGEST, readiness
from nexlara.rules.fixer import add_years
from nexlara.rules.service import RulesService

CSS = """<style>
.nx-note { font-size:.78rem; color:#5b6273; }
.nx-pill { display:inline-flex; border-radius:999px; padding:1px 9px; font-size:.74rem; font-weight:600;
           border:1px solid #cfd3de; color:#5b6273; white-space:nowrap; }
.nx-pill.good { background:#e6f6f1; border-color:#a9dccd; color:#0c7d63; }
.nx-pill.warn { background:#fff5e5; border-color:#f2cf96; color:#9a5b00; }
.nx-pill.bad  { background:#fdecec; border-color:#f1b9b9; color:#b42d2d; }
.nx-pill.accent { background:#f0edff; border-color:#cfc5ff; color:#4a2fc9; }
.nx-acct { display:flex; justify-content:space-between; gap:16px; flex-wrap:wrap; }
.nx-acct h2 { font-size:1.25rem; margin:0; padding:0; }
.nx-deal { display:flex; flex-wrap:wrap; gap:8px 24px; }
.nx-deal .k { font-size:.76rem; color:#5b6273; } .nx-deal .v { font-weight:600; }
.nx-soon { color:#b42d2d; }
.nx-ready { display:flex; justify-content:space-between; align-items:baseline; }
.nx-ready h3 { margin:0; padding:0; font-size:1.1rem; }
.nx-ready .s { font-size:1.4rem; font-weight:700; }
.nx-meter { height:8px; border-radius:999px; background:#f5f6fa; border:1px solid #e1e4ec; overflow:hidden; margin:8px 0 6px; }
.nx-meter > div { height:100%; border-radius:999px; }
.c-good { color:#0c7d63; } .c-warn { color:#9a5b00; } .c-bad { color:#b42d2d; }
.b-good { background:#0c7d63; } .b-warn { background:#e29a1a; } .b-bad { background:#b42d2d; }
.nx-route { border-radius:10px; padding:10px 12px; margin-top:10px; background:#f5f6fa; border:1px solid #e1e4ec; font-size:.86rem; }
.nx-grp { font-size:.72rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em; color:#5b6273; margin:12px 0 6px; }
.nx-grp .cnt { background:#eef0f6; border-radius:999px; padding:0 7px; margin-left:6px; }
.nx-check { border-radius:10px; padding:9px 12px; border:1px solid #e1e4ec; margin-bottom:4px; }
.nx-check.block { background:#fdecec; border-color:#f1b9b9; }
.nx-check.warn { background:#fff5e5; border-color:#f2cf96; }
.nx-check.tip { background:#f0edff; border-color:#cfc5ff; }
.nx-check.kept { background:#e6f6f1; border-color:#a9dccd; }
.nx-check .t { font-weight:600; font-size:.88rem; }
.nx-check .tag { font-size:.64rem; font-weight:700; text-transform:uppercase; letter-spacing:.06em; margin-left:6px;
                 padding:1px 6px; border-radius:4px; background:rgba(0,0,0,.06); color:#5b6273; }
.nx-check .d { font-size:.82rem; color:#5b6273; margin-top:2px; }
</style>"""
GROUPS = [("Required", lambda i: i.cat == REQUIRED), ("Approver will check", lambda i: i.cat in (REVIEW, REVENUE)),
          ("Suggestions", lambda i: i.cat == SUGGEST)]
LEVEL_PILL = {"High": "bad", "Medium": "warn", "Low": "good", "Watch": "warn", "Healthy": "good",
              "Disengaged": "bad", "Cooling": "warn", "Engaged": "good"}


def _e(x) -> str:
    return html.escape(str(x)) if x is not None else ""


ui.page_setup("Quote Draft", "🧾")
actor, model = ui.sidebar()
st.html(CSS)
repo, s, store, rules = get_repo(), get_settings(), get_store(), RulesService()
ss = st.session_state
as_of = ss.get("rw_as_of") or s.as_of

st.page_link("renewals_page.py", label="Back to Renewals", icon="⬅️")

# ------------------------------------------------------------------ which renewal (URL first, then page-1 state)
opp_id = st.query_params.get("opp_id") or ss.get("selected_opp")
if not opp_id:
    st.title("Quote Draft")
    opps = load_renewals(repo, as_of).opps
    pick = st.selectbox("Pick a renewal", [None] + [o.opp_id for o in opps], format_func=lambda i: "-" if i is None
                        else next(f"{o.account_name} · {o.opp_id}" for o in opps if o.opp_id == i))
    if not pick:
        st.info("Open a renewal from the Renewals worklist, or pick one above.")
        st.stop()
    opp_id = pick
st.query_params["opp_id"] = opp_id
ss["selected_opp"] = opp_id

drafts = ss.setdefault("qd", {})
approvers = load_approvers(s.path(s.approvers_path))


def _validate(d, reason):
    with run_context(st_["run_id"], actor):
        return rules.validate(d, reason=reason)


if opp_id not in drafts:
    opp = find_renewal(repo, opp_id, as_of)
    if opp is None:
        st.error(f"{opp_id} is not a renewal opportunity (only renewals are in scope for this POC).")
        st.stop()
    run_id = store.create_run(kind="draft", title=f"Renewal re-quote {opp.account_name} ({opp_id})",
                              deal_type="Renewal", actor_id=actor, model="none",
                              ruleset_version=rules.ruleset.version)
    with run_context(run_id, actor):
        with span("agent_step", "PREFILL renewal draft", agent="Prefill") as sp:
            p = prefill_renewal(repo, opp, approvers, as_of, latest_ooo(store.table_rows("approver_ooo")))
            sp.set(opp_id=opp_id, draft_id=p.draft.quote_id, source_quote=p.source_quote_id, as_of=as_of.isoformat(),
                   fields=[f.model_dump() for f in p.fields], lines=len(p.draft.lines))
        report = rules.validate(p.draft, reason="baseline after prefill")
    drafts[opp_id] = {"run_id": run_id, "prefill": p, "draft": p.draft, "report": report, "kept": set(), "ver": 0}

st_ = drafts[opp_id]
p, draft, report = st_["prefill"], st_["draft"], st_["report"]
opp = p.opp


def _commit(new_draft, reason: str, event: str, payload: dict):
    """Every AE change: log it, re-validate (Rules Service, no LLM), refresh widgets."""
    with run_context(st_["run_id"], actor):
        log_event("hitl", event, agent="AE", payload=payload, rationale=reason)
    st_["draft"] = new_draft
    st_["report"] = _validate(new_draft, reason)
    st_["ver"] += 1
    st.rerun()


# ------------------------------------------------------------------ account header
cur_arr = opp.current_arr or 0
delta = (draft.acv - cur_arr) / cur_arr * 100 if cur_arr else 0
d_cls = "good" if delta >= 0 else "bad" if delta < -10 else "warn"
days = opp.days_to_expiry
exp = "unknown" if days is None else (f"expired {-days} days ago" if days < 0 else f"in {days} days")
aa = p.active_approver
appr = (f"{_e(aa['name'])}" + (" <span class='nx-pill accent'>secondary</span>" if aa["switched"] else "")
        if aa.get("approver_id") else (f"<span class='nx-pill bad'>{_e(aa['blocker'])}</span>" if aa.get("blocker")
                                        else "<span class='nx-note'>not assigned</span>"))
pills = " ".join(f"<span class='nx-pill {LEVEL_PILL.get(v, '')}'>{_e(k)} {_e(v)}</span>" for k, v in
                 (("Risk", opp.risk_level), ("Adoption", opp.adoption_level), ("", opp.engagement_level)) if v)
with st.container(border=True):
    st.markdown(f"""<div class="nx-acct"><div><h2>{_e(opp.account_name)}</h2>
<div class="nx-note">{_e(draft.quote_id)} · {_e(opp.opp_id)} · {_e(opp.segment)} · {_e(opp.geography)} · renewal · owner {_e(opp.owner_ae)}</div>
<div style="margin-top:8px">{pills}</div></div>
<div class="nx-deal"><div><div class="k">Expires</div><div class="v {'nx-soon' if days is not None and days <= 30 else ''}">{_e(exp)} · {_e(opp.contract_expiry)}</div></div>
<div><div class="k">Current ARR</div><div class="v">{ui.eur(cur_arr)}</div></div>
<div><div class="k">Renewal ACV</div><div class="v">{ui.eur(draft.acv)} <span class="nx-pill {d_cls}">{delta:+.1f}%</span></div></div>
<div><div class="k">DoA tier</div><div class="v">{_e(report.routing.tier)}</div></div>
<div><div class="k">Approver</div><div class="v">{appr}</div></div></div></div>""", unsafe_allow_html=True)

srcs = sorted({f.source.split(" · ")[0] for f in p.fields if ".csv" in f.source})
with st.expander(f"Prefilled from: {', '.join(srcs)}" + (f" · prior quote {p.source_quote_id}" if p.source_quote_id
                                                          else " · no prior quote in the data")):
    st.dataframe(pd.DataFrame([f.model_dump() for f in p.fields]).rename(
        columns={"field": "Field", "value": "Value", "source": "Source"}), hide_index=True, width="stretch")

left, right = st.columns([1, 2.1], gap="large")

# ------------------------------------------------------------------ right: products + terms
with right:
    with st.container(border=True):
        st.markdown("#### Products " + ("<span class='nx-note'>· pre-loaded from the current contract "
                                       f"({_e(p.source_quote_id)})</span>" if p.source_quote_id else ""),
                    unsafe_allow_html=True)
        rows = []
        for l in draft.lines:
            base = p.prior_lines.get(l.sku_id)
            ch = []
            if base is None:
                ch.append("New")
            else:
                if l.quantity != base.quantity:
                    ch.append(f"{l.quantity - base.quantity:+,.0f} {l.unit_metric.lower()}")
                if base.net_price and abs(l.net_price - base.net_price) / base.net_price >= 0.005:
                    ch.append(f"{(l.net_price - base.net_price) / base.net_price * 100:+.1f}% price")
            rows.append({"Product": l.product_name, "SKU": l.sku_id,
                         "Model": l.license_model, "Status": l.lifecycle_status,
                         "Current": f"{base.quantity:,.0f} × €{base.net_price:,.2f}" if base else "-",
                         "Qty": l.quantity, "Discount %": l.discount_pct, "Price (€)": round(l.net_price, 2),
                         "Floor (€)": round(l.lep, 2), "Per year (€)": round(l.quantity * l.net_price, 2),
                         "Change": ", ".join(ch) or "No change", "Remove": False})
        if rows:
            edited = st.data_editor(
                pd.DataFrame(rows), key=f"lines_{opp_id}_{st_['ver']}", hide_index=True, width="stretch",
                disabled=[c for c in rows[0] if c not in ("Qty", "Discount %", "Remove")],
                column_config={"Qty": st.column_config.NumberColumn(min_value=0, step=1),
                               "Discount %": st.column_config.NumberColumn(min_value=0, max_value=100, step=0.5),
                               "Price (€)": st.column_config.NumberColumn(format="%.2f"),
                               "Floor (€)": st.column_config.NumberColumn(format="%.2f"),
                               "Per year (€)": st.column_config.NumberColumn(format="%,.0f")})
            new_lines, diff = [], []
            for l, (_, r) in zip(draft.lines, edited.iterrows()):
                if r["Remove"]:
                    diff.append({"line": l.line_id, "sku": l.sku_id, "op": "remove"})
                    continue
                q, dsc = float(r["Qty"]), float(r["Discount %"])
                if abs(q - l.quantity) > 1e-9 or abs(dsc - l.discount_pct) > 1e-9:
                    keep_price = abs(dsc - l.discount_pct) <= 1e-9
                    nl = make_line(repo, l.line_id, l.sku_id, q, discount_pct=None if keep_price else dsc,
                                   net_price=l.net_price if keep_price else None, source="user")
                    diff.append({"line": l.line_id, "sku": l.sku_id, "qty": [l.quantity, q],
                                 "discount_pct": [l.discount_pct, nl.discount_pct]})
                    new_lines.append(nl)
                else:
                    new_lines.append(l)
            if diff:
                d2 = draft.model_copy(deep=True)
                d2.lines = new_lines
                _commit(recompute(d2), "AE edited product lines", "AE EDIT lines", {"changes": diff})
        else:
            st.info("There is no prior contract BOM for this renewal in the data (no quote on the opportunity). "
                    "Add the products the customer has below.")

        cat = repo.catalogue
        active = cat[~cat.product_lifecycle_status.isin(["Deprecated", "Sunset Notice"])]
        fam = opp.product_line

        def _in_line(x: str) -> bool:  # "Bundle" is a product line, not a catalogue family: bundle SKUs are NX-BDL-*
            return "-BDL-" in x if fam == "Bundle" else active.loc[x, "product_family"] == fam

        opts = sorted(active.sku_id, key=lambda x: (not _in_line(x), x))
        a1, a2, a3 = st.columns([3, 1, 1], vertical_alignment="bottom")
        add_sku = a1.selectbox("Add a product", [None] + opts, key=f"add_{opp_id}_{st_['ver']}",
                               format_func=lambda x: "Add a product…" if x is None else
                               f"{active.loc[x, 'product_name']} · {x} · {active.loc[x, 'license_model']}"
                               f" · €{active.loc[x, 'list_price_eur']:,.2f}/{active.loc[x, 'unit_metric']}")
        add_qty = a2.number_input("Qty", min_value=1, value=1, step=1, key=f"addq_{opp_id}_{st_['ver']}")
        if a3.button("Add", disabled=add_sku is None):
            d2 = draft.model_copy(deep=True)
            d2.lines = [*d2.lines, make_line(repo, next_line_id(d2), add_sku, float(add_qty), source="user")]
            _commit(recompute(d2), "AE added a product", "AE ADD line", {"sku": add_sku, "qty": add_qty})
        if fam:
            st.caption(f"{fam} products are listed first (the opportunity's product line). Prices come from the "
                       "catalogue; the discount defaults to the pre-approved band.")

    with st.container(border=True):
        st.markdown("#### Terms")
        t1, t2, t3, t4 = st.columns(4)
        new_start = t1.date_input("Start", value=draft.contract_start, key=f"start_{opp_id}_{st_['ver']}",
                                  help="Prefilled as contract expiry + 1 day (co-termed).")
        years = int(round(draft.contract_years or 1))
        new_term = t2.selectbox("Term (years)", [1, 2, 3, 4, 5], index=min(max(years, 1), 5) - 1,
                                key=f"term_{opp_id}_{st_['ver']}")
        t3.markdown(f"<div class='nx-note'>Licence model</div><b>{_e(draft.license_model)}</b>"
                    f"<div class='nx-note'>Currency {_e(draft.currency)}</div>", unsafe_allow_html=True)
        t4.markdown(f"<div class='nx-note'>MCCA · T&C</div><b>{_e(draft.mcca_status)}</b> · {_e(draft.t_and_c_type)}"
                    f"<div class='nx-note'>Ends {_e(draft.contract_end)}</div>", unsafe_allow_html=True)
        if new_start != draft.contract_start or new_term != years:
            d2 = draft.model_copy(deep=True)
            d2.contract_start = new_start
            d2.contract_end = add_years(new_start, int(new_term)) - timedelta(days=1)
            d2.ramp_pct = normalise_ramp([], int(new_term))
            _commit(recompute(d2), "AE changed terms", "AE EDIT terms",
                    {"start": [str(draft.contract_start), str(new_start)], "term_years": [years, new_term]})

# ------------------------------------------------------------------ left: readiness check
rd = readiness(draft, report, rules.fixes(draft, report), opp, repo.catalogue_dict(), st_["kept"])
with left:
    with st.container(border=True):
        st.markdown(f"""<div class="nx-ready"><h3>⚡ Readiness check</h3><span class="s c-{rd.color}">{rd.score}%</span></div>
<div class="nx-meter"><div class="b-{rd.color}" style="width:{rd.score}%"></div></div>
<div class="c-{rd.color}" style="font-weight:600;font-size:.86rem">{_e(rd.label)}</div>""", unsafe_allow_html=True)
        rt = report.routing
        auto = ("Would be eligible for auto-approval, but auto-approval is in shadow mode (no CFO sign-off), "
                "so it still goes to the approver." if rt.auto_approval_eligible else
                "Not eligible for auto-approval: " + "; ".join(rt.reasons[:3]) if rt.reasons else "")
        st.markdown(f"<div class='nx-route'><b>Route:</b> {_e(rt.tier)} · {appr}<div class='nx-note'>{_e(auto)}</div>"
                    + (f"<div class='nx-note'>{_e(aa['reason'])}</div>" if aa.get("reason") else "") + "</div>",
                    unsafe_allow_html=True)

        for title, pred in GROUPS:
            group = [i for i in rd.items if pred(i)]
            if not group:
                continue
            st.markdown(f"<div class='nx-grp'>{title}<span class='cnt'>{len(group)}</span></div>",
                        unsafe_allow_html=True)
            for i in group:
                kept = i.item_id in st_["kept"]
                lv = "kept" if kept else "block" if i.block else "tip" if i.cat == SUGGEST else "warn"
                rid = f" [{_e(i.rule_id)}]" if i.rule_id else ""
                unconf = "<div class='nx-note'>⚠️ rule not yet confirmed by the business</div>" if i.assumption else ""
                st.markdown(f"<div class='nx-check {lv}'><div class='t'>{_e(i.title)}<span class='tag'>{i.tag}</span>"
                            f"</div><div class='d'>{_e(i.detail)}{rid}</div>{unconf}"
                            + ("<div class='d'><b>Kept as is.</b> Approvers will see it.</div>" if kept else "")
                            + "</div>", unsafe_allow_html=True)
                if kept:
                    continue
                b1, b2 = st.columns([3, 2])
                if i.fix:
                    needs_text = i.fix.patch.get("op") in ("justify_discount", "aai_rationale")
                    val = st.text_input("Text", key=f"val_{i.item_id}_{st_['ver']}",
                                        placeholder="Justification / rationale") if needs_text else None
                    label = ("Apply: " if i.fix.kind == "auto" else "Confirm: ") + i.fix.title
                    if b1.button(label[:60], key=f"fix_{i.item_id}_{st_['ver']}",
                                 type="primary" if i.block else "secondary",
                                 help=i.fix.detail + ("" if i.fix.kind == "auto" else
                                                      " Only you can confirm this evidence."),
                                 disabled=needs_text and not (val or "").strip()):
                        st_["draft"], st_["report"] = hitl_apply_fix(st_["run_id"], actor, draft, i.fix, True,
                                                                     "accepted from readiness check", val)
                        st_["ver"] += 1
                        st.rerun()
                if not i.block and b2.button("Keep as is", key=f"keep_{i.item_id}_{st_['ver']}"):
                    with run_context(st_["run_id"], actor):
                        log_event("hitl", f"KEEP AS IS {i.item_id}", agent="AE", payload=i.model_dump(mode="json"))
                    st_["kept"].add(i.item_id)
                    st.rerun()
        if not rd.items:
            st.markdown("<div class='c-good' style='font-weight:600'>✓ No problems found</div>", unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown("#### Submit")
        blockers = [i for i in rd.items if i.block]
        ooo_now = latest_ooo(store.table_rows("approver_ooo"))
        last = latest_by_opp(all_submissions(store, repo, {opp_id}, approvers, as_of, ooo_now)).get(opp_id)
        last = last if last is not None and last.source == "app" else None
        tier = report.routing.tier
        role_queue = tier in ("MU CFO", "Board")  # routed to the role, not to a named approver
        # A First Approver submission with nobody routed waits in no inbox: let the AE resubmit it to someone.
        orphan = (last is not None and last.status == WAITING and not last.approver_id
                  and last.tier not in ("MU CFO", "Board"))
        if orphan:
            st.warning(f"Submitted ({last.sub_id}) but routed to nobody, so no approver can see it. "
                       "Pick an approver below and resubmit.")
        elif last is not None and last.status == WAITING:
            who = last.tier if last.tier in ("MU CFO", "Board") and not last.approver_id else last.approver_id
            st.info(f"Submitted ({last.sub_id}) to {who}: waiting for a decision.")
        elif last is not None and last.status == APPROVED:
            st.success(f"Approved by {last.decided_by}. Any further change needs re-approval.")
        elif last is not None and last.status == REJECTED:
            st.warning(f"Rejected by {last.decided_by}: {last.decision_rationale}. Fix it and resubmit.")

        routed = resolve_active(opp.primary_approver, approvers, as_of, ooo_now)
        act, no_one = routed, False
        if role_queue:
            st.caption(f"Goes to the {tier} queue (required tier for this quote).")
        elif routed.approver_id:
            st.caption(f"Goes to {routed.name} ({routed.approver_id})"
                       + (f", secondary: {routed.reason}" if routed.switched else ", the primary approver") + ".")
        else:
            pool = available_approvers(approvers, as_of, ooo_now)
            why = routed.reason or "there is no prior quote on this opportunity, so the data names no approver"
            pick = st.selectbox(f"Approver (routing found nobody: {why})", [None] + [a.approver_id for a in pool],
                                key=f"pick_appr_{opp_id}", format_func=lambda i: "Choose an approver" if i is None
                                else f"{approvers[i].name} ({i})")
            if pick:
                act = chosen_by_ae(approvers[pick], routed)
            no_one = pick is None
            if not pool:
                st.markdown("<div class='c-bad nx-note'>No First Approver is available (all OOO).</div>",
                            unsafe_allow_html=True)
        note = st.text_area("Note for approvers", key=f"note_{opp_id}", height=90)
        waiting = last is not None and last.status == WAITING and not orphan
        label = "Resubmit for approval" if last is not None else "Submit for approval"
        if st.button(label, type="primary", disabled=bool(blockers) or waiting or no_one):
            submit(store, run_id=st_["run_id"], actor=actor, opp_id=opp_id, draft=draft, report=report,
                   current_arr=opp.current_arr, active=act, note=note)
            st.rerun()
        if blockers:
            st.markdown(f"<div class='c-bad nx-note'>Resolve {len(blockers)} required item(s) first.</div>",
                        unsafe_allow_html=True)
        st.caption(f"Run `{st_['run_id']}` · ruleset v{report.ruleset_version} · This draft: 0 AI calls "
                   "(rules only; the Renewal Agent is Step 10)")
