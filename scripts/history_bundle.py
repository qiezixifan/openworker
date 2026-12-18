#!/usr/bin/env python3
"""Export / import OpenWorker chat history between machines.

Usage:
  python3 scripts/history_bundle.py export [-o history.zip] [--with-recordings]
  python3 scripts/history_bundle.py import history.zip [--overwrite] [--with-recordings]

The bundle contains:
  coworker.db              session metadata (titles, pins, archives, memory, ...)
  conversations/*.jsonl    the chat messages themselves (one file per session)
  recordings.db            optional: turn traces, token usage, answer footers
  manifest.json            format marker

Import into a fresh state directory copies the database as-is. If a state
directory already has history, sessions are merged by session_id (existing
sessions are kept unless --overwrite is passed).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BUNDLE_FORMAT = 1


def default_state_dir() -> Path:
    override = os.environ.get("COWORKER_STATE_DIR")
    if override:
        return Path(override).expanduser()
    confined = os.environ.get("OPENWORKER_BASE_DIR", "").strip()
    if confined:
        return Path(confined).expanduser() / "state"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "coworker"
    return Path.home() / ".config" / "coworker"


def backup_sqlite(src: Path, dst: Path) -> None:
    """Copy a live SQLite database safely, including WAL contents."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(str(src))
    target = sqlite3.connect(str(dst))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return [row[1] for row in rows]


def export_bundle(state_dir: Path, out: Path, with_recordings: bool) -> int:
    db = state_dir / "coworker.db"
    if not db.is_file():
        raise SystemExit(f"No coworker.db found in {state_dir}")
    conv_dir = state_dir / "conversations"
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ow-history-") as tmp:
        tmp_path = Path(tmp)
        backup_sqlite(db, tmp_path / "coworker.db")

        manifest = {
            "format": BUNDLE_FORMAT,
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_state_dir": str(state_dir),
            "conversations": 0,
            "with_recordings": False,
        }
        src = sqlite3.connect(tmp_path / "coworker.db")
        try:
            manifest["sessions"] = src.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        finally:
            src.close()

        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_path / "coworker.db", "coworker.db")
            if conv_dir.is_dir():
                for path in sorted(conv_dir.glob("*.jsonl")):
                    zf.write(path, f"conversations/{path.name}")
                    manifest["conversations"] += 1
            recordings = state_dir / "recordings.db"
            if with_recordings and recordings.is_file():
                backup_sqlite(recordings, tmp_path / "recordings.db")
                zf.write(tmp_path / "recordings.db", "recordings.db")
                manifest["with_recordings"] = True
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    print(
        f"Exported {manifest['sessions']} sessions "
        f"({manifest['conversations']} conversation files) to {out}"
    )
    return 0


def safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    dest_resolved = dest.resolve()
    for info in archive.infolist():
        target = (dest / info.filename).resolve()
        if target != dest_resolved and dest_resolved not in target.parents:
            raise SystemExit(f"Refusing unsafe archive path: {info.filename}")
    archive.extractall(dest)


def import_bundle(bundle: Path, state_dir: Path, overwrite: bool, with_recordings: bool) -> int:
    if not bundle.is_file():
        raise SystemExit(f"Bundle not found: {bundle}")
    state_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ow-import-") as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(bundle) as zf:
            safe_extract(zf, tmp_path)
        manifest_path = tmp_path / "manifest.json"
        if not manifest_path.is_file():
            raise SystemExit("Not an OpenWorker history bundle (missing manifest.json).")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("format") != BUNDLE_FORMAT:
            raise SystemExit(f"Unsupported bundle format: {manifest.get('format')}")
        src_db = tmp_path / "coworker.db"
        if not src_db.is_file():
            raise SystemExit("Bundle is missing coworker.db.")

        target_db = state_dir / "coworker.db"
        if not target_db.exists():
            shutil.copy2(src_db, target_db)
            conv_target = state_dir / "conversations"
            conv_target.mkdir(parents=True, exist_ok=True)
            copied = 0
            src_conv = tmp_path / "conversations"
            if src_conv.is_dir():
                for path in src_conv.glob("*.jsonl"):
                    shutil.copy2(path, conv_target / path.name)
                    copied += 1
            if with_recordings and (tmp_path / "recordings.db").is_file():
                shutil.copy2(tmp_path / "recordings.db", state_dir / "recordings.db")
            print(f"Imported history into fresh {state_dir}: {copied} conversation files.")
            return 0

        # Existing library: merge sessions + workspaces, never wipe local history.
        src = sqlite3.connect(str(src_db))
        dst = sqlite3.connect(str(target_db))
        src.row_factory = sqlite3.Row
        dst.row_factory = sqlite3.Row
        added = replaced = skipped = copied_files = 0
        try:
            dst_cols = set(table_columns(dst, "sessions"))
            if not dst_cols:
                raise SystemExit("Target coworker.db has no sessions table.")
            src_cols = table_columns(src, "sessions")
            cols = [c for c in src_cols if c in dst_cols]
            placeholders = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            conv_target = state_dir / "conversations"
            conv_target.mkdir(parents=True, exist_ok=True)

            for row in src.execute("SELECT * FROM sessions"):
                sid = row["session_id"] if "session_id" in row.keys() else None
                if not sid:
                    continue
                exists = dst.execute(
                    "SELECT 1 FROM sessions WHERE session_id = ?", (sid,)
                ).fetchone()
                if exists and not overwrite:
                    skipped += 1
                    continue
                dst.execute(
                    f"INSERT OR REPLACE INTO sessions ({col_sql}) VALUES ({placeholders})",
                    tuple(row[c] for c in cols),
                )
                if exists:
                    replaced += 1
                else:
                    added += 1
                src_jsonl = tmp_path / "conversations" / f"{sid}.jsonl"
                if src_jsonl.is_file():
                    shutil.copy2(src_jsonl, conv_target / f"{sid}.jsonl")
                    copied_files += 1

            dst_ws_cols = set(table_columns(dst, "workspaces"))
            if dst_ws_cols:
                src_ws = [c for c in table_columns(src, "workspaces") if c in dst_ws_cols]
                if src_ws:
                    ws_sql = ", ".join(src_ws)
                    ws_ph = ", ".join("?" for _ in src_ws)
                    for row in src.execute("SELECT * FROM workspaces"):
                        dst.execute(
                            f"INSERT OR REPLACE INTO workspaces ({ws_sql}) VALUES ({ws_ph})",
                            tuple(row[c] for c in src_ws),
                        )
            dst.commit()
        finally:
            dst.close()
            src.close()

        if with_recordings:
            if (tmp_path / "recordings.db").is_file() and (
                overwrite or not (state_dir / "recordings.db").exists()
            ):
                shutil.copy2(tmp_path / "recordings.db", state_dir / "recordings.db")
        print(
            f"Merged into {state_dir}: {added} new sessions, {replaced} replaced, "
            f"{skipped} skipped, {copied_files} conversation files copied."
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-dir", type=Path, default=None, help="override state dir")
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export", help="export history to a zip bundle")
    exp.add_argument("-o", "--out", type=Path, default=Path("openworker-history.zip"))
    exp.add_argument("--with-recordings", action="store_true", help="include recordings.db (traces/usage)")

    imp = sub.add_parser("import", help="import a history bundle")
    imp.add_argument("bundle", type=Path)
    imp.add_argument("--overwrite", action="store_true", help="replace sessions that already exist locally")
    imp.add_argument("--with-recordings", action="store_true", help="also import recordings.db when present")

    args = parser.parse_args()
    state_dir = args.state_dir.expanduser() if args.state_dir else default_state_dir()
    if args.command == "export":
        return export_bundle(state_dir, args.out, args.with_recordings)
    return import_bundle(args.bundle, state_dir, args.overwrite, args.with_recordings)


if __name__ == "__main__":
    raise SystemExit(main())
