"""Active approver: primary, secondary when the primary is OOO, blocker when both are OOO."""
from datetime import date

from nexlara.config import get_settings
from nexlara.renewals.approvers import Approver, OooWindow, latest_ooo, load_approvers, resolve_active

D = date(2025, 5, 5)
A = {"P": Approver(approver_id="P", name="Pat", role="First Approver", tier="First Approver", secondary_approver_id="S"),
     "S": Approver(approver_id="S", name="Sam", role="First Approver", tier="First Approver", secondary_approver_id="P")}


def test_primary_when_available():
    r = resolve_active("P", A, D)
    assert (r.approver_id, r.name, r.switched, r.blocker) == ("P", "Pat", False, None)


def test_secondary_when_primary_ooo():
    r = resolve_active("P", A, D, {"P": OooWindow(True, date(2025, 5, 1), date(2025, 5, 10))})
    assert (r.approver_id, r.name, r.switched) == ("S", "Sam", True)
    assert r.reason == "primary OOO 2025-05-01 to 2025-05-10"


def test_window_outside_date_or_cleared_keeps_primary():
    assert resolve_active("P", A, D, {"P": OooWindow(True, date(2025, 6, 1), date(2025, 6, 9))}).approver_id == "P"
    assert resolve_active("P", A, D, {"P": OooWindow(False, None, None)}).approver_id == "P"


def test_both_ooo_is_a_blocker():
    w = OooWindow(True, None, None)
    r = resolve_active("P", A, D, {"P": w, "S": w})
    assert r.approver_id is None and r.blocker == "No approver available"


def test_latest_manual_entry_wins():
    rows = [{"seq": 1, "approver_id": "P", "active": 1, "ooo_from": "2025-05-01", "ooo_to": "2025-05-10"},
            {"seq": 2, "approver_id": "P", "active": 0, "ooo_from": None, "ooo_to": None}]
    assert latest_ooo(rows)["P"].active is False


def test_seed_file_covers_every_first_approver():
    s = get_settings()
    ap = load_approvers(s.path(s.approvers_path))
    assert {f"APPR-{i:03d}" for i in range(1, 11)} <= set(ap)
    assert all(a.secondary_approver_id in ap and a.assumed for a in ap.values())
