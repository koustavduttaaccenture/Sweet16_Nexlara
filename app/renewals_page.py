"""Page 1: Renewals worklist. Every row is computed from the CSVs (no hardcoded rows).

Ordering and next actions are deterministic (src/nexlara/renewals/priority.py, next_action.py).
Filters and sort live in session state, so "Back to Renewals" returns to the same view.
"""
from __future__ import annotations

import datetime as dt
import html
from datetime import date

import ui_common as ui  # noqa: I001  (sets sys.path)
import streamlit as st

import approver_view

from nexlara.audit.store import get_store, log_event, run_context
from nexlara.config import get_settings
from nexlara.ids import new_id
from nexlara.renewals.approvals import QUOTE_STATUS, all_submissions, latest_by_opp
from nexlara.renewals.approvers import ActiveApprover, latest_ooo, load_approvers, resolve_active
from nexlara.data.renewals import RenewalOpp, load_renewals
from nexlara.data.repo import get_repo
from nexlara.renewals.next_action import LABELS, derive_next_action
from nexlara.renewals.priority import (BUCKETS, PriorityWeights, caption, expiry_bucket, priority_scores,
                                       sort_by_expiry, sort_by_priority)

QUOTE_PAGE = "pages/1_Quote_Draft.py"
SORTS = {"expiry": "Expiry, then ARR", "priority": "Priority score"}
RISK_PILL = {"High": "bad", "Medium": "warn", "Low": "good"}
ADOPTION_PILL = {"Low": "bad", "Watch": "warn", "Healthy": "good"}
ENGAGEMENT_PILL = {"Disengaged": "bad", "Cooling": "warn", "Engaged": "good"}
COLUMNS = [("Account", 2.3), ("Opportunity ID", 1.45), ("Days to expiry", 1.05), ("Current ARR (EUR)", 1.15),
           ("Renewal risk", 1.0), ("Adoption", 1.0), ("Engagement", 1.2), ("Approver", 1.6), ("NEXT ACTION", 1.65),
           ("Status", 1.5), ("AI cost so far", 0.85)]

CSS = """<style>
.nx-h { font-size:.72rem; font-weight:700; letter-spacing:.04em; text-transform:uppercase; color:#5b6273; }
.nx-cell { font-size:.86rem; color:#1b1e27; line-height:1.3; }
.nx-note { font-size:.74rem; color:#5b6273; }
.nx-soon { color:#b42d2d; font-weight:700; }
.nx-num { text-align:right; font-variant-numeric: tabular-nums; }
.nx-pill { display:inline-flex; align-items:center; border-radius:999px; padding:1px 9px; font-size:.74rem;
           font-weight:600; border:1px solid #cfd3de; color:#5b6273; white-space:nowrap; }
.nx-pill.good { background:#e6f6f1; border-color:#a9dccd; color:#0c7d63; }
.nx-pill.warn { background:#fff5e5; border-color:#f2cf96; color:#9a5b00; }
.nx-pill.bad  { background:#fdecec; border-color:#f1b9b9; color:#b42d2d; }
.nx-pill.accent { background:#f0edff; border-color:#cfc5ff; color:#4a2fc9; }
.nx-rowsep { border-top:1px solid #e1e4ec; margin:.15rem 0 .35rem 0; }
[class*="st-key-na_send_contract"] button { background:#e6f6f1; border:1px solid #0c7d63; color:#0c7d63; }
[class*="st-key-na_track_approval"] button { background:#eef0f6; border:1px solid #cfd3de; color:#5b6273; }
.nx-top { display:flex; align-items:center; gap:12px; padding:10px 4px 14px; border-bottom:1px solid #e1e4ec; margin-bottom:12px; }
.nx-brand { font-weight:700; font-size:1.15rem; letter-spacing:-.01em; }
.nx-brand span { color:#4a2fc9; }
.nx-seg { display:inline-flex; border:1px solid #cfd3de; border-radius:999px; padding:3px; background:#f5f6fa; }
.nx-seg span { border-radius:999px; padding:5px 14px; font-weight:600; font-size:.86rem; color:#5b6273; }
.nx-seg span.on { background:#5b3fe0; color:#fff; }
.nx-seg span.off { color:#b0b5c2; cursor:not-allowed; }
.nx-grp { font-size:.74rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em; color:#5b6273; margin:6px 0 8px; }
.nx-alert { border-radius:12px; padding:12px 16px; background:#fff3dd; border:1px solid #f2c77a; border-left:5px solid #e29a1a; }
.nx-alert.late { background:#fdeaea; border-color:#f1b9b9; border-left-color:#b42d2d; }
.nx-alert-t { font-weight:700; font-size:1rem; color:#6b3f00; }
.nx-alert.late .nx-alert-t { color:#8a1f1f; }
.nx-alert-d { font-size:.88rem; color:#6b4a1a; margin-top:2px; }
.nx-check { border-radius:10px; padding:9px 12px; border:1px solid #e1e4ec; margin-bottom:6px; }
.nx-check.block { background:#fdecec; border-color:#f1b9b9; }
.nx-check.warn { background:#fff5e5; border-color:#f2cf96; }
.nx-check.tip { background:#f0edff; border-color:#cfc5ff; }
.nx-check .t { font-weight:600; font-size:.88rem; }
.nx-check .tag { font-size:.64rem; font-weight:700; text-transform:uppercase; letter-spacing:.06em; margin-left:6px;
                 padding:1px 6px; border-radius:4px; background:rgba(0,0,0,.06); color:#5b6273; }
.nx-check .d { font-size:.82rem; color:#5b6273; margin-top:2px; }
[class*="st-key-na_"] button p { font-size:.8rem; white-space:nowrap; }
</style>"""


# ---------------------------------------------------------------- data
@st.cache_data(show_spinner="Loading renewals from the D365 mock...")
def _load(as_of_iso: str) -> tuple[list[dict], dict]:
    res = load_renewals(get_repo(), date.fromisoformat(as_of_iso))
    return [o.model_dump() for o in res.opps], res.filter_used


def _keep(key: str, default):
    """Widget state that survives page switches (Streamlit drops widget keys of pages not rendered)."""
    wkey = f"w_{key}"
    if wkey not in st.session_state:
        st.session_state[wkey] = st.session_state.get(key, default)
    return wkey


def _save(*keys: str):
    for k in keys:
        st.session_state[k] = st.session_state[f"w_{k}"]


# ---------------------------------------------------------------- cell renderers
def _e(x) -> str:
    return html.escape(str(x)) if x is not None else ""


def _pill(label: str | None, cls: str, sub: str = "") -> str:
    if not label:
        return '<span class="nx-note">-</span>'
    s = f'<span class="nx-pill {cls}">{_e(label)}</span>'
    return s + (f'<div class="nx-note">{_e(sub)}</div>' if sub else "")


def _days(d: int | None) -> str:
    if d is None:
        return '<span class="nx-note">unknown</span>'
    if d < 0:
        return f'<span class="nx-soon">Overdue</span><div class="nx-note">{-d} days ago</div>'
    return f'<span class="{"nx-soon" if d <= 30 else ""}">{d} days</span><div class="nx-note">{_e(expiry_bucket(d))}</div>'


def _status(o: RenewalOpp) -> str:
    sub = subs.get(o.opp_id)
    if sub is not None and sub.source == "app":
        txt = {"waiting": f"waiting on {sub.approver_id or 'nobody'}", "approved": f"approved by {sub.decided_by}",
               "rejected": f"rejected by {sub.decided_by}: {sub.decision_rationale}"}[sub.status]
        return f"{_e(o.stage)}<div class='nx-note'>submitted {_e(sub.sub_id[:12])}… · {_e(txt)}</div>"
    q = (f'<div class="nx-note">quote {_e(o.latest_quote_status)} · {_e(o.latest_quote_id)}</div>'
         if o.latest_quote_id else '<div class="nx-note">no quote yet</div>')
    return f"{_e(o.stage)}{q}"


def _approver(a: ActiveApprover) -> str:
    tip = "title='Approver names and secondary assignments are ASSUMED placeholders until confirmed'"
    if a.blocker:
        return (f"<span class='nx-pill bad'>{_e(a.blocker)}</span>"
                f"<div class='nx-note'>{_e(a.primary_id)}: {_e(a.reason)}; secondary also out</div>")
    if not a.approver_id:
        return "<span class='nx-note'>not assigned</span>"
    if a.switched:
        return (f"<span {tip}><b>{_e(a.name)}</b> <span class='nx-pill accent'>secondary</span></span>"
                f"<div class='nx-note'>{_e(a.primary_id)} {_e(a.reason)}</div>")
    return f"<span {tip}><b>{_e(a.name)}</b></span><div class='nx-note'>primary · {_e(a.approver_id)}</div>"


def _cells(o: RenewalOpp, ap: ActiveApprover) -> list[str]:
    weak = "" if o.match_quality == "exact" else ' <span class="nx-pill warn" title="matched by account name only">weak match</span>'
    more = f'<div class="nx-note">+{o.other_contracts} other contract(s)</div>' if o.other_contracts else ""
    cre = "CRE engaged" if o.cre_engagement_started else "CRE not started"
    nps = f"NPS {o.nps:.0f}" if o.nps is not None else "NPS -"
    return [
        f"<b>{_e(o.account_name)}</b>{weak}<div class='nx-note'>{_e(o.segment)} · {_e(o.geography)} · {_e(o.owner_ae)}</div>{more}",
        f"<span class='nx-note'>{_e(o.opp_id)}</span>",
        _days(o.days_to_expiry),
        f"<div class='nx-num'><b>{ui.eur(o.current_arr)}</b></div>",
        _pill(o.risk_level, RISK_PILL.get(o.risk_level or "", ""), f"score {o.risk_score:.2f}" if o.risk_score is not None else ""),
        _pill(o.adoption_level, ADOPTION_PILL.get(o.adoption_level or "", ""),
              f"score {o.adoption_score:.2f}" if o.adoption_score is not None else ""),
        _pill(o.engagement_level, ENGAGEMENT_PILL.get(o.engagement_level or "", ""), f"{nps} · {cre}"),
        _approver(ap),
        None,  # NEXT ACTION is a real button
        _status(o),
        "<span class='nx-note' title='Cost tracking is added in Step 12'>-</span>",
    ]


def _on_action(o: RenewalOpp, action_type: str):
    if action_type in ("start_requote", "continue_requote"):
        st.session_state["selected_opp"] = o.opp_id
        st.session_state["_goto_quote"] = o.opp_id  # switched at the top of the next run (not inside a callback)
    elif action_type == "track_approval" and (sub := subs.get(o.opp_id)) is not None:
        st.toast(f"{o.account_name}: waiting on {sub.approver_id or 'nobody'} since {sub.created_at[:10]}"
                 + (f" ({sub.routing_reason})" if sub.routing_reason else ""))
    else:
        st.toast(f"{LABELS[action_type]} for {o.account_name}: contract sending is not built yet.")


# ---------------------------------------------------------------- page
if (goto := st.session_state.pop("_goto_quote", None)) is not None:
    st.switch_page(QUOTE_PAGE, query_params={"opp_id": goto})

ui.page_setup("Renewals", "🔁")
actor, model = ui.sidebar()
st.html(CSS)
s = get_settings()
ss = st.session_state

# Header bar, as in the prototype: brand left, "view as" switch right.
h1, h2 = st.columns([5, 1.3], vertical_alignment="center")
h1.markdown('<div class="nx-brand">Nexlara <span>Renewals</span></div>', unsafe_allow_html=True)
if ss.get("w_persona") is None:  # segmented control can be deselected: fall back to AE
    ss["w_persona"] = ss.get("persona") or "AE"
with h2:
    st.segmented_control("View as", ["AE", "Approver"], key="w_persona", label_visibility="collapsed")
_save("persona")
st.markdown("<div class='nx-top'></div>", unsafe_allow_html=True)
store = get_store()
approvers = load_approvers(s.path(s.approvers_path))
ooo_overrides = latest_ooo(store.table_rows("approver_ooo"))

if ss.persona == "Approver":
    c_asof, _ = st.columns([1.1, 6])
    with c_asof:
        st.date_input("As of", key=_keep("rw_as_of", s.as_of))
    _save("rw_as_of")
    rows_raw, _f = _load(ss["w_rw_as_of"].isoformat())
    approver_view.render(store=get_store(), repo=get_repo(), approvers=approvers,
                         opps=[RenewalOpp(**r) for r in rows_raw], as_of=ss["w_rw_as_of"], ooo=ooo_overrides,
                         keep=_keep, save=_save)
    st.stop()

f1, f2, f3, f4, f5, f6 = st.columns([1.1, 1.3, 1.2, 1.2, 1.4, 1.5])
with f1:
    st.date_input("As of", key=_keep("rw_as_of", s.as_of), help="Days to expiry are counted from this date "
                  "(AS_OF_DATE in .env; default today). Set it for reproducible demos and evals.")
rows_raw, filter_used = _load(ss["w_rw_as_of"].isoformat())
opps = [RenewalOpp(**r) for r in rows_raw]
as_of = ss["w_rw_as_of"]
subs = latest_by_opp(all_submissions(store, get_repo(), {o.opp_id for o in opps}, approvers, as_of, ooo_overrides))
actions = {o.opp_id: derive_next_action(o.stage, QUOTE_STATUS[subs[o.opp_id].status] if o.opp_id in subs
                                        else o.latest_quote_status) for o in opps}
weights = PriorityWeights(s.priority_w_expiry, s.priority_w_value, s.renewal_horizon_days)
active = {o.opp_id: resolve_active(o.primary_approver, approvers, as_of, ooo_overrides) for o in opps}

with f2:
    st.multiselect("Expiry", BUCKETS, key=_keep("rw_bucket", []), placeholder="Any")
with f3:
    st.multiselect("Risk", ["High", "Medium", "Low"], key=_keep("rw_risk", []), placeholder="Any")
with f4:
    st.multiselect("Owner AE", sorted({o.owner_ae for o in opps if o.owner_ae}), key=_keep("rw_owner", []),
                   placeholder="Any")
with f5:
    st.multiselect("Next action", list(LABELS.values()), key=_keep("rw_action", []), placeholder="Any")
with f6:
    st.radio("Sort", list(SORTS), format_func=SORTS.get, key=_keep("rw_sort", "expiry"), horizontal=True)
_save("rw_as_of", "rw_bucket", "rw_risk", "rw_owner", "rw_action", "rw_sort")

shown = [o for o in opps
         if (not ss.rw_bucket or expiry_bucket(o.days_to_expiry) in ss.rw_bucket)
         and (not ss.rw_risk or o.risk_level in ss.rw_risk)
         and (not ss.rw_owner or o.owner_ae in ss.rw_owner)
         and (not ss.rw_action or actions[o.opp_id].label in ss.rw_action)]
shown = sort_by_priority(shown, weights) if ss.rw_sort == "priority" else sort_by_expiry(shown)
open_ = [o for o in opps if actions[o.opp_id].action_type != "closed"]


def _set_at_risk_filter():
    ss["w_rw_risk"] = ss["rw_risk"] = ["High", "Medium"]


tab_list, tab_health = st.tabs(["My renewals", "Health"])

with tab_list:
    # "Most at risk, waiting on you": open, not Low risk, and the AE owns the next move (start / continue / send).
    mine = {"start_requote", "continue_requote", "send_contract"}
    waiting = [o for o in open_ if o.risk_level in ("High", "Medium") and actions[o.opp_id].action_type in mine]
    scores = priority_scores(waiting, weights)
    waiting.sort(key=lambda o: (o.risk_level != "High", -scores[o.opp_id], o.opp_id))
    if waiting:
        top = waiting[0]
        late = top.risk_level == "High" or (top.days_to_expiry or 0) < 0
        exp = (f"expired {-top.days_to_expiry} days ago" if (top.days_to_expiry or 0) < 0
               else f"expires in {top.days_to_expiry} days")
        st.markdown("<div class='nx-grp'>Most at risk, waiting on you</div>", unsafe_allow_html=True)
        a1, a2 = st.columns([5, 1.3], vertical_alignment="center")
        a1.markdown(
            f"<div class='nx-alert {'late' if late else ''}'><div class='nx-alert-t'>{_e(top.risk_level)} risk: "
            f"{_e(top.account_name)}</div><div class='nx-alert-d'>{exp} · {ui.eur(top.current_arr)} ARR · "
            f"{_e(top.stage)}</div><div style='margin-top:6px'>"
            f"{_pill(top.adoption_level and 'Adoption ' + top.adoption_level, ADOPTION_PILL.get(top.adoption_level or '', ''))} "
            f"{_pill(top.engagement_level, ENGAGEMENT_PILL.get(top.engagement_level or '', ''))}</div></div>",
            unsafe_allow_html=True)
        na_top = actions[top.opp_id]
        a2.button(na_top.label, key=f"alert_{top.opp_id}", type="primary", on_click=_on_action,
                  args=(top, na_top.action_type))
        if len(waiting) > 1:
            st.button(f"{len(waiting) - 1} more at risk in your list →", type="tertiary", on_click=_set_at_risk_filter)

    if opps and all((o.days_to_expiry or 0) < 0 for o in opps):
        st.info("Every contract in the sample data ends before the selected date, so all rows are Overdue. "
                "Set **As of** (or AS_OF_DATE in .env) to e.g. 2025-05-01 to see a realistic spread.")

    with st.container(border=True):
        t1, t2 = st.columns([3, 2])
        t1.markdown("<h3 style='margin:0'>My renewals</h3>", unsafe_allow_html=True)
        t2.markdown(f"<div class='nx-note' style='text-align:right'>{_e(caption(len(shown), len(opps), ss.rw_sort))}"
                    "</div>", unsafe_allow_html=True)
        widths = [w for _, w in COLUMNS]
        head = st.columns(widths, gap="small")
        for col, (name, _) in zip(head, COLUMNS):
            col.markdown(f"<div class='nx-h'>{_e(name)}</div>", unsafe_allow_html=True)
        if not shown:
            st.markdown("No renewals match the filters.")
        for o in shown:
            st.markdown("<div class='nx-rowsep'></div>", unsafe_allow_html=True)
            cols = st.columns(widths, gap="small", vertical_alignment="center")
            na = actions[o.opp_id]
            for col, cell in zip(cols, _cells(o, active[o.opp_id])):
                if cell is not None:
                    col.markdown(f"<div class='nx-cell'>{cell}</div>", unsafe_allow_html=True)
                    continue
                with col:
                    if na.clickable:
                        st.button(na.label, key=f"na_{na.action_type}_{o.opp_id}",
                                  type="primary" if na.style == "primary" else "secondary",
                                  on_click=_on_action, args=(o, na.action_type))
                    else:
                        st.markdown("<span class='nx-pill'>Closed</span>", unsafe_allow_html=True)

with tab_health:
    st.caption("Portfolio health of open renewals (bands set by the business from the data).")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Open renewals", len(open_))
    m2.metric("ARR up for renewal", ui.eur(sum(o.current_arr or 0 for o in open_)))
    m3.metric("Overdue", sum(1 for o in open_ if (o.days_to_expiry or 0) < 0))
    m4.metric("High risk", sum(1 for o in open_ if o.risk_level == "High"))
    h1, h2, h3 = st.columns(3)
    for col, title, attr, order in ((h1, "Renewal risk", "risk_level", ("High", "Medium", "Low")),
                                    (h2, "Adoption", "adoption_level", ("Low", "Watch", "Healthy")),
                                    (h3, "Engagement", "engagement_level", ("Disengaged", "Cooling", "Engaged"))):
        col.markdown(f"**{title}**")
        col.dataframe([{"Level": lv, "Renewals": sum(1 for o in open_ if getattr(o, attr) == lv),
                        "ARR (EUR)": ui.eur(sum(o.current_arr or 0 for o in open_ if getattr(o, attr) == lv))}
                       for lv in order], hide_index=True, width="stretch")

def _ooo_panel():
    """Manual out-of-office toggle (stored append-only in approver_ooo and logged as a dec_ decision)."""
    if not approvers:
        st.caption("config/approvers.csv not found.")
        return
    with st.form("ooo_form", clear_on_submit=False):
        c1, c2, c3 = st.columns([1.4, 1.6, 2])
        who = c1.selectbox("Approver", list(approvers), format_func=lambda i: f"{approvers[i].name} ({i})")
        span = c2.date_input("Out of office (from - to)", value=(as_of, as_of))
        why = c3.text_input("Reason", placeholder="e.g. holiday")
        b1, b2 = st.columns([1, 5])
        mark = b1.form_submit_button("Mark out of office", type="primary")
        clear = b2.form_submit_button("Clear out of office")
    if not (mark or clear):
        return
    if mark and (not isinstance(span, tuple) or len(span) != 2):
        st.error("Pick a from and a to date.")
        return
    start, end = (span if mark else (None, None))
    ooo_id = new_id("ooo")
    run_id = store.create_run(kind="hitl", title=f"Approver OOO change {who}", actor_id=actor)
    with run_context(run_id, actor_id=actor):
        dec = log_event("decision", f"OOO {'set' if mark else 'cleared'} {who}", agent="AE",
                        payload={"approver_id": who, "ooo_from": start and start.isoformat(),
                                 "ooo_to": end and end.isoformat(), "ooo_id": ooo_id, "actor_type": "ae"},
                        rationale=why or ("out of office" if mark else "back in office"))
    store.append("approver_ooo", ooo_id=ooo_id, approver_id=who, ooo_from=start and start.isoformat(),
                 ooo_to=end and end.isoformat(), active=int(bool(mark)), set_by=actor,
                 reason=f"{why or ''} [{dec}]".strip(), created_at=dt.datetime.now(dt.timezone.utc).isoformat())
    st.rerun()


with st.expander("Approver out of office"):
    st.caption("Renewals route to the secondary approver while the primary is out of office on the As of date. "
               "Approver names and secondary assignments are ASSUMED placeholders (config/approvers.csv).")
    _ooo_panel()
    current = {k: w for k, w in ooo_overrides.items() if w.active}
    if current:
        st.markdown("**Currently marked out:** " + ", ".join(
            f"{approvers[k].name if k in approvers else k} ({w.ooo_from} to {w.ooo_to})" for k, w in current.items()))

with st.expander("Data source and filter used"):
    st.json(filter_used)
    st.caption("AI cost is a placeholder until Step 12.")

