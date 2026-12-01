"""Approver persona on page 1: "Waiting for me" inbox -> review -> approve / reject (each a dec_ decision).

Approvers decide; the Rules Service still decides validity (no approval while open Blockers remain).
Inbox routing: First Approver tier -> the routed approver (primary, or secondary when the primary is OOO);
MU CFO / Board tier -> the placeholder approver of that tier (ASSUMED until the business names them).
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import ui_common as ui
from nexlara.audit.store import run_context
from nexlara.renewals.approvals import (APPROVED, EXTRA_APPROVERS, REJECTED, WAITING, Submission, all_submissions,
                                        decide, superseded)
from nexlara.renewals.readiness import REQUIRED, readiness
from nexlara.rules.service import RulesService

TIER_RANK = {"Auto-approve": 0, "First Approver": 1, "MU CFO": 2, "Board": 3}


def _e(x) -> str:
    return html.escape(str(x)) if x is not None else ""


def _identities(approvers) -> dict[str, tuple[str, str]]:
    ids = {k: (a.name, a.tier) for k, a in approvers.items()}
    ids.update(EXTRA_APPROVERS)
    return ids


def _tier(sub: Submission, rules: RulesService) -> str:
    return sub.tier or rules.validate(sub.snapshot).routing.tier


def _mine(sub: Submission, me: str, my_role: str, rules: RulesService) -> bool:
    tier = _tier(sub, rules)
    if TIER_RANK.get(tier, 1) >= 2:
        return my_role == tier
    return sub.approver_id == me


def render(*, store, repo, approvers, opps, as_of, ooo, keep, save):
    ss = st.session_state
    rules = RulesService()
    idents = _identities(approvers)
    c1, c2 = st.columns([2, 3])
    with c1:
        st.selectbox("Acting as approver", list(idents), key=keep("appr_me", next(iter(idents))),
                     format_func=lambda i: f"{idents[i][0]} ({i}) · {idents[i][1]}")
    save("appr_me")
    me = ss["appr_me"]
    my_name, my_role = idents[me]
    c2.caption("Approver names, secondary assignments and the MU CFO / Board identities are ASSUMED placeholders "
               "(config/approvers.csv).")

    by_opp = {o.opp_id: o for o in opps}
    subs = all_submissions(store, repo, set(by_opp), approvers, as_of, ooo)
    gone = superseded(subs)  # replaced by a resubmit: no longer waiting anywhere
    subs = [s for s in subs if s.sub_id not in gone or s.status != WAITING]
    waiting = [s for s in subs if s.status == WAITING and _mine(s, me, my_role, rules)]
    decided = [s for s in subs if s.decided_by == me]

    if ss.get("review_sub"):
        sub = next((s for s in subs if s.sub_id == ss["review_sub"]), None)
        if sub is None:
            ss.pop("review_sub")
        else:
            _review(store, repo, rules, sub, by_opp.get(sub.opp_id), me, my_role)
            return

    t_wait, t_done = st.tabs([f"Waiting for me ({len(waiting)})", f"Decided by me ({len(decided)})"])
    with t_wait:
        if not waiting:
            others = {}
            for s in subs:
                if s.status == WAITING:
                    who = s.approver_id if TIER_RANK.get(_tier(s, rules), 1) < 2 else _tier(s, rules)
                    who = who or "nobody"  # primary and secondary both OOO -> no approver available
                    others[who] = others.get(who, 0) + 1
            st.info("Nothing is waiting for you." + (" Waiting with: " + ", ".join(
                f"{idents[k][0] if k in idents else k} ({n})" for k, n in sorted(others.items())) if others else
                " Submit a renewal from the AE view to see it here."))
        for s in sorted(waiting, key=lambda s: s.created_at):
            o = by_opp.get(s.opp_id)
            delta = (s.acv - s.current_arr) / s.current_arr * 100 if s.acv and s.current_arr else None
            exp = "" if not o or o.days_to_expiry is None else (
                f" · expired {-o.days_to_expiry} days ago" if o.days_to_expiry < 0 else f" · expires in {o.days_to_expiry} days")
            routed = f" · routed to you: {_e(s.routing_reason)}" if s.routing_reason else ""
            a1, a2 = st.columns([5, 1.1], vertical_alignment="center")
            a1.markdown(
                f"<div class='nx-alert'><div class='nx-alert-t'>Approval needed: {_e(s.account_name)}</div>"
                f"<div class='nx-alert-d'>Renewal · {ui.eur(s.acv)} / yr"
                + (f" ({delta:+.1f}% vs current ARR)" if delta is not None else "") + f"{exp} · submitted "
                f"{_e(s.created_at[:10])} · {_e(_tier(s, rules))}{routed}</div>"
                f"<div class='nx-note'>{_e(s.sub_id)} · {'D365 historical' if s.source == 'd365' else 'from this app'}"
                "</div></div>", unsafe_allow_html=True)
            if a2.button("Review", key=f"rev_{s.sub_id}", type="primary"):
                ss["review_sub"] = s.sub_id
                st.rerun()
    with t_done:
        if decided:
            st.dataframe(pd.DataFrame([{"Account": s.account_name, "Submission": s.sub_id,
                                        "Decision": s.status.capitalize(), "Reason": s.decision_rationale,
                                        "Renewal ACV": ui.eur(s.acv), "When": (s.decided_at or "")[:16]}
                                       for s in decided]), hide_index=True, width="stretch")
        else:
            st.caption("You have not decided anything yet.")


def _review(store, repo, rules, sub: Submission, opp, me: str, my_role: str):
    ss = st.session_state
    if st.button("← Waiting for me", type="tertiary"):
        ss.pop("review_sub")
        st.rerun()
    snap = sub.snapshot
    if sub.run_id:
        with run_context(sub.run_id, me):
            report = rules.validate(snap, reason=f"approver review of {sub.sub_id}")
    else:
        report = rules.validate(snap)
    tier = report.routing.tier
    delta = (snap.acv - sub.current_arr) / sub.current_arr * 100 if sub.current_arr else None

    with st.container(border=True):
        st.markdown(f"<h3 style='margin:0'>{_e(sub.account_name)}</h3><div class='nx-note'>{_e(sub.sub_id)} · "
                    f"{_e(sub.opp_id)} · renewal · submitted {_e(sub.created_at[:10])} by {_e(sub.submitted_by or 'D365')}"
                    "</div>", unsafe_allow_html=True)
        m = st.columns(5)
        m[0].metric("Renewal ACV", ui.eur(snap.acv), f"{delta:+.1f}% vs current ARR" if delta is not None else None)
        m[1].metric("Current ARR", ui.eur(sub.current_arr))
        m[2].metric("DoA tier", tier)
        m[3].metric("Rules", "PASS" if report.verdict == "PASS" else f"FAIL ({len(report.blockers)} blockers)")
        m[4].metric("Term", f"{snap.contract_start} to {snap.contract_end}")
        if sub.routing_reason:
            st.caption(f"Routed to you because {sub.routing_reason}.")

    prior = {}
    if opp and opp.prior_quote_id and opp.prior_quote_id != sub.draft_id:
        prior = {l.sku_id: l for l in repo.bom_lines(opp.prior_quote_id)}
    rows = []
    for l in snap.lines:
        b = prior.get(l.sku_id)
        rows.append({"Product": l.product_name, "SKU": l.sku_id, "Current": f"{b.quantity:,.0f} × €{b.net_price:,.2f}"
                     if b else "-", "Renewal": f"{l.quantity:,.0f} × €{l.net_price:,.2f}",
                     "Discount %": l.discount_pct, "Below floor": "yes" if l.net_price < l.lep - 0.01 else "",
                     "Per year (€)": round(l.quantity * l.net_price, 2), "Change": "Added" if prior and not b else ""})
    for sku, b in prior.items():
        if sku not in {l.sku_id for l in snap.lines}:
            rows.append({"Product": b.product_name, "SKU": sku, "Current": f"{b.quantity:,.0f} × €{b.net_price:,.2f}",
                         "Renewal": "-", "Discount %": None, "Below floor": "", "Per year (€)": 0, "Change": "Removed"})
    st.markdown("#### Products")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    rd = readiness(snap, report, [], opp, repo.catalogue_dict())
    st.markdown(f"#### What the Rules Service found ({len(rd.items)})")
    for i in rd.items:
        lv = "block" if i.cat == REQUIRED else "tip" if i.cat == "suggest" else "warn"
        st.markdown(f"<div class='nx-check {lv}'><div class='t'>{_e(i.title)}<span class='tag'>{i.tag}</span></div>"
                    f"<div class='d'>{_e(i.detail)}" + (f" [{_e(i.rule_id)}]" if i.rule_id else "") + "</div></div>",
                    unsafe_allow_html=True)
    if sub.note:
        st.markdown(f"**Note from the AE:** {_e(sub.note)}")

    if sub.status != WAITING:
        st.success(f"Already {sub.status} by {sub.decided_by}: {sub.decision_rationale or ''}")
        return
    authority = TIER_RANK.get(my_role, 1) >= TIER_RANK.get(tier, 1)
    with st.container(border=True):
        st.markdown("#### Your decision")
        why = st.text_area("Reason (required to reject; shown to the AE)", key=f"why_{sub.sub_id}")
        b1, b2, _ = st.columns([1, 1, 3])
        can_approve = authority and not report.blockers
        if b1.button("Approve", type="primary", disabled=not can_approve):
            decide(store, sub, approver_id=me, approver_role=my_role, decision=APPROVED, rationale=why, report=report)
            ss.pop("review_sub")
            st.toast(f"Approved {sub.account_name}")
            st.rerun()
        if b2.button("Reject", disabled=not why.strip()):
            decide(store, sub, approver_id=me, approver_role=my_role, decision=REJECTED, rationale=why, report=report)
            ss.pop("review_sub")
            st.toast(f"Rejected {sub.account_name}: the AE sees your reason")
            st.rerun()
        if not authority:
            st.caption(f"This quote needs {tier} authority; you are {my_role}.")
        elif report.blockers:
            st.caption("Cannot approve while Blockers are open: the AE must fix them (or an approver at the DoA tier "
                       "documents a waiver). You can reject with a reason.")
