"""Branding shown by the desktop shell.

The enterprise backend owns the name/version label. The sidecar caches the last
successful read so an offline start still shows the configured brand; with no
backend configured (or no cache), the product default is used.
"""

from __future__ import annotations

import json
from typing import Any

from ..secrets import state_dir, write_private_text

CACHE_FILENAME = "branding.json"
DEFAULT_NAME = "智诚工坊"
DEFAULT_VERSION = "1.0"


def default_branding() -> dict[str, str]:
    return {"name": DEFAULT_NAME, "version": DEFAULT_VERSION}


def _cache_path():
    return state_dir() / CACHE_FILENAME


def read_cached() -> dict[str, str] | None:
    try:
        data = json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    name = str(data.get("name") or "").strip()
    version = str(data.get("version") or "").strip()
    if not name:
        return None
    return {"name": name, "version": version or DEFAULT_VERSION}


def clear_cache() -> None:
    try:
        _cache_path().unlink()
    except FileNotFoundError:
        pass


def write_cached(name: str, version: str) -> None:
    write_private_text(
        _cache_path(),
        json.dumps(
            {
                "name": (name or "").strip() or DEFAULT_NAME,
                "version": (version or "").strip() or DEFAULT_VERSION,
            },
            ensure_ascii=False,
        ),
    )


def normalize(data: Any) -> dict[str, str] | None:
    if not isinstance(data, dict):
        return None
    name = str(data.get("name") or "").strip()
    if not name:
        return None
    version = str(data.get("version") or "").strip() or DEFAULT_VERSION
    return {"name": name, "version": version}
