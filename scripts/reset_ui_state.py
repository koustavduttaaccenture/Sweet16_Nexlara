"""Reset everything the UI has written, so the app starts as fresh as after a clean checkout.

Removes the audit DB (submissions, approvals, drafts, OOO entries, cached LLM explanations, the whole trace) and the
mock D365 CPQ payloads in exports/. Synthetic data in data/ and config/ is never touched. The audit trail is
append-only by design, so the only way back to a clean state is a new DB file; the app recreates it on start.

By default the removed files are moved to .backups/reset-<timestamp>/ first. Stop Streamlit before running it
(Windows locks the open DB file), then start it again and reload the browser tab (that clears session state).

    .venv/Scripts/python scripts/reset_ui_state.py            # asks, then backs up and resets
    .venv/Scripts/python scripts/reset_ui_state.py --dry-run  # only list what would go
    .venv/Scripts/python scripts/reset_ui_state.py --yes --no-backup
    .venv/Scripts/python scripts/reset_ui_state.py --list               # show backups
    .venv/Scripts/python scripts/reset_ui_state.py --restore [NAME]     # bring one back (default: newest)

A restore first moves the current state to its own backup, so it never loses anything either.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nexlara.config import get_settings  # noqa: E402


def targets() -> list[Path]:
    s = get_settings()
    db = s.path(s.audit_db_path)
    files = [db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm"), db.with_name(db.name + "-journal")]
    exports = s.path("exports")
    if exports.is_dir():
        files += sorted(p for p in exports.iterdir() if p.is_file())
    return [p for p in files if p.exists()]


BACKUPS = ROOT / ".backups"


def _move_out(files: list[Path], backup: Path | None) -> None:
    """Move ``files`` into ``backup`` (keeping repo-relative paths), or delete them when ``backup`` is None."""
    for p in files:
        if backup is None:
            p.unlink()
            continue
        dest = backup / p.relative_to(ROOT) if p.is_relative_to(ROOT) else backup / p.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(p, dest)


def _stamp(prefix: str) -> Path:
    return BACKUPS / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}"


def list_backups() -> list[Path]:
    return sorted((d for d in BACKUPS.iterdir() if d.is_dir()), key=lambda d: d.name) if BACKUPS.is_dir() else []


def restore(name: str | None, yes: bool) -> int:
    backups = list_backups()
    if not backups:
        print("No backups in .backups/.")
        return 1
    src = next((d for d in backups if d.name == name), None) if name else max(backups, key=lambda d: d.stat().st_mtime)
    if src is None:
        print(f"No backup called {name!r}. Available: " + ", ".join(d.name for d in backups))
        return 1
    s = get_settings()
    db = s.path(s.audit_db_path)
    if not db.is_relative_to(ROOT):
        print(f"AUDIT_DB_PATH points outside the repo ({db}); restore it by hand from {src}.")
        return 1
    print(f"Will restore {src.relative_to(ROOT)} ({sum(1 for f in src.rglob('*') if f.is_file())} file(s)).")
    current = targets()
    if current:
        print(f"The current state ({len(current)} file(s)) is moved to its own backup first.")
    if not yes and input("Proceed? [y/N] ").strip().lower() not in ("y", "yes", "t", "tak"):
        print("Cancelled.")
        return 1
    try:
        if current:
            keep = _stamp("before-restore")
            _move_out(current, keep)
            print(f"Current state saved to {keep.relative_to(ROOT)}")
        for f in (f for f in src.rglob("*") if f.is_file()):
            dest = ROOT / f.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)  # copy: the backup stays usable
    except PermissionError as e:
        print(f"\nCould not replace {e.filename}: the file is in use. Stop Streamlit (Ctrl+C) and run this again.")
        return 2
    print(f"Restored {src.name}. Start the app again and reload the browser tab.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="list what would be removed and stop")
    ap.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--no-backup", action="store_true", help="delete instead of moving to .backups/")
    ap.add_argument("--list", action="store_true", help="list backups and stop")
    ap.add_argument("--restore", nargs="?", const="", metavar="NAME", help="restore a backup (default: newest)")
    args = ap.parse_args()

    if args.list:
        for d in list_backups():
            n = sum(1 for f in d.rglob("*") if f.is_file())
            print(f"  {d.name}  ({n} file(s))")
        if not list_backups():
            print("No backups in .backups/.")
        return 0
    if args.restore is not None:
        return restore(args.restore or None, args.yes)

    files = targets()
    if not files:
        print("Nothing to reset: no audit DB and no exports.")
        return 0
    n_exports = sum(1 for p in files if p.parent.name == "exports")
    print("Will remove:")
    for p in files:
        if p.parent.name != "exports":
            print(f"  {p.relative_to(ROOT) if p.is_relative_to(ROOT) else p}  ({p.stat().st_size / 1024:.0f} KB)")
    if n_exports:
        print(f"  exports/  ({n_exports} mock CPQ payload file(s))")
    if args.dry_run:
        return 0
    if not args.yes and input("Proceed? [y/N] ").strip().lower() not in ("y", "yes", "t", "tak"):
        print("Cancelled.")
        return 1

    backup = None if args.no_backup else _stamp("reset")
    try:
        _move_out(files, backup)
    except PermissionError as e:
        print(f"\nCould not remove {e.filename}: the file is in use. Stop Streamlit (Ctrl+C) and run this again.")
        return 2
    print(f"Done.{f' Backup: {backup.relative_to(ROOT)}' if backup else ''}")
    print("Start the app again and reload the browser tab to clear the session state.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
