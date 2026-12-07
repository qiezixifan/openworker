"""Per-machine enterprise backend settings.

Kept in ``state_dir()/enterprise.json`` rather than ``config.toml`` so the
desktop can write the address/port from Settings without rewriting a commented
TOML file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from ..secrets import state_dir, write_private_text

SETTINGS_FILENAME = "enterprise.json"


def normalize_base_url(raw: str) -> str:
    """Return a canonical ``scheme://host[:port][/path]`` URL.

    An address without a scheme is treated as ``http`` — the common case for a
    backend on the same machine or LAN while testing. HTTPS is expected for a
    real deployment; the caller can pass it explicitly.
    """
    text = (raw or "").strip().rstrip("/")
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https"):
        raise ValueError("Only http:// and https:// backend URLs are supported.")
    if not parts.hostname:
        raise ValueError("Enter a backend address, for example 127.0.0.1:8787.")
    if parts.username or parts.password:
        raise ValueError("Do not put credentials in the backend URL.")
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{path}"


@dataclass
class EnterpriseSettings:
    base_url: str = ""
    offline_grace_hours: int = 24

    @classmethod
    def load(cls) -> "EnterpriseSettings":
        path = state_dir() / SETTINGS_FILENAME
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        return cls(
            base_url=str(data.get("base_url") or ""),
            offline_grace_hours=int(data.get("offline_grace_hours") or 24),
        )

    def save(self) -> None:
        path = state_dir() / SETTINGS_FILENAME
        payload = json.dumps(
            {
                "base_url": self.base_url,
                "offline_grace_hours": self.offline_grace_hours,
            },
            indent=2,
        )
        write_private_text(path, payload)

    @property
    def configured(self) -> bool:
        return bool(self.base_url)
