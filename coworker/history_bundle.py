"""Portable chat-history bundles (export / import as a zip).

Used by the local sidecar's Settings ▸ 历史记录 card and mirroring the standalone
``scripts/history_bundle.py`` helper. A bundle contains ``coworker.db`` (session
metadata), ``conversations/*.jsonl`` (messages) and a small ``manifest.json``.
Secrets, preferences and enterprise credentials are never included.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BUNDLE_FORMAT = 1
MAX_IMPORT_BYTES = 512 * 1024 * 1024


class HistoryBundleError(ValueError):
    """The uploaded history bundle is missing, malformed or unsafe."""


def _backup_sqlite(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(str(src))
    target = sqlite3.connect(str(dst))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def export_bundle(state_dir: Path, with_recordings: bool = False) -> bytes:
    state_dir = Path(state_dir)
    db = state_dir / "coworker.db"
    if not db.is_file():
        raise FileNotFoundError("未找到聊天历史数据库 coworker.db。")
    conv_dir = state_dir / "conversations"
    with tempfile.TemporaryDirectory(prefix="ow-history-export-") as tmp:
        tmp_path = Path(tmp)
        backup = tmp_path / "coworker.db"
        _backup_sqlite(db, backup)
        conn = sqlite3.connect(str(backup))
        try:
            sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        finally:
            conn.close()
        manifest = {
            "format": BUNDLE_FORMAT,
            "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sessions": sessions,
            "conversations": 0,
            "with_recordings": False,
        }
        out = tmp_path / "history.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(backup, "coworker.db")
            if conv_dir.is_dir():
                for path in sorted(conv_dir.glob("*.jsonl")):
                    zf.write(path, f"conversations/{path.name}")
                    manifest["conversations"] += 1
            if with_recordings:
                recordings = state_dir / "recordings.db"
                if recordings.is_file():
                    rec_backup = tmp_path / "recordings.db"
                    _backup_sqlite(recordings, rec_backup)
                    zf.write(rec_backup, "recordings.db")
                    manifest["with_recordings"] = True
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return out.read_bytes()


def _safe_extract(archive: zipfile.ZipFile, dest: Path) -> None:
    root = dest.resolve()
    for info in archive.infolist():
        target = (dest / info.filename).resolve()
        if target != root and root not in target.parents:
            raise HistoryBundleError("压缩包包含不安全的路径。")
    archive.extractall(dest)


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def import_bundle(
    data: bytes,
    state_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not data:
        raise HistoryBundleError("上传的文件为空。")
    if len(data) > MAX_IMPORT_BYTES:
        raise HistoryBundleError("历史压缩包过大。")
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ow-history-import-") as tmp:
        tmp_path = Path(tmp)
        try:
            with zipfile.ZipFile(__import__("io").BytesIO(data)) as zf:
                _safe_extract(zf, tmp_path)
        except zipfile.BadZipFile as exc:
            raise HistoryBundleError("请选择有效的历史记录压缩包（.zip）。") from exc

        manifest_path = tmp_path / "manifest.json"
        if not manifest_path.is_file():
            raise HistoryBundleError("不是 OpenWorker 历史记录压缩包（缺少 manifest.json）。")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise HistoryBundleError("历史记录清单损坏。") from exc
        if manifest.get("format") != BUNDLE_FORMAT:
            raise HistoryBundleError("不支持的历史记录压缩包格式。")
        src_db = tmp_path / "coworker.db"
        if not src_db.is_file():
            raise HistoryBundleError("历史压缩包缺少 coworker.db。")

        target_db = state_dir / "coworker.db"
        conv_target = state_dir / "conversations"
        conv_target.mkdir(parents=True, exist_ok=True)
        src_conv = tmp_path / "conversations"

        if not target_db.exists():
            shutil.copy2(src_db, target_db)
            copied = 0
            if src_conv.is_dir():
                for path in src_conv.glob("*.jsonl"):
                    shutil.copy2(path, conv_target / path.name)
                    copied += 1
            return {
                "fresh": True,
                "added": int(manifest.get("sessions", copied)),
                "replaced": 0,
                "skipped": 0,
                "copied": copied,
            }

        src = sqlite3.connect(str(src_db))
        dst = sqlite3.connect(str(target_db), timeout=30)
        src.row_factory = sqlite3.Row
        dst.row_factory = sqlite3.Row
        added = replaced = skipped = copied_files = 0
        try:
            dst.execute("PRAGMA busy_timeout = 30000")
            dst_cols = set(_table_columns(dst, "sessions"))
            if not dst_cols:
                raise HistoryBundleError("本机历史数据库缺少 sessions 表。")
            cols = [c for c in _table_columns(src, "sessions") if c in dst_cols]
            if not cols:
                raise HistoryBundleError("历史压缩包中的 sessions 表格式不兼容。")
            col_sql = ", ".join(cols)
            placeholders = ", ".join("?" for _ in cols)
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
                src_jsonl = src_conv / f"{sid}.jsonl"
                if src_jsonl.is_file():
                    shutil.copy2(src_jsonl, conv_target / f"{sid}.jsonl")
                    copied_files += 1

            dst_ws_cols = set(_table_columns(dst, "workspaces"))
            if dst_ws_cols:
                src_ws = [c for c in _table_columns(src, "workspaces") if c in dst_ws_cols]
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
        return {
            "fresh": False,
            "added": added,
            "replaced": replaced,
            "skipped": skipped,
            "copied": copied_files,
        }
