"""Enterprise login state and token renewal.

Tokens live in the SecretStore profile ``enterprise:auth`` — never in the
webview, and never in a world-readable file. Access tokens are renewed a minute
before expiry; a failed renewal clears the profile so the UI asks for a login.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Optional

from ..secrets import SecretStore
from .client import EnterpriseClient, EnterpriseError
from .settings import EnterpriseSettings

PROFILE = "enterprise:auth"


class EnterpriseAuth:
    def __init__(
        self,
        settings: EnterpriseSettings,
        secrets: Optional[SecretStore] = None,
    ) -> None:
        self.settings = settings
        self.secrets = secrets or SecretStore()
        self._lock = threading.RLock()

    # -- persistence ------------------------------------------------------------
    def _read(self) -> Optional[dict[str, Any]]:
        data = self.secrets.get(PROFILE)
        if not isinstance(data, dict):
            return None
        # Tokens belong to the backend that issued them. A changed URL must not
        # silently send an old token to a new service.
        if str(data.get("base_url") or "") != self.settings.base_url:
            return None
        return data

    def _store(self, payload: dict[str, Any]) -> None:
        expires_in = int(payload.get("expires_in") or 1800)
        self.secrets.put(
            PROFILE,
            {
                "base_url": self.settings.base_url,
                "access_token": payload["access_token"],
                "refresh_token": payload["refresh_token"],
                "expires_at": time.time() + expires_in,
                "user": payload.get("user") or {},
            },
        )

    def clear(self) -> None:
        self.secrets.delete(PROFILE)

    # -- public -----------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        data = self._read()
        return {
            "configured": self.settings.configured,
            "base_url": self.settings.base_url,
            "logged_in": bool(data and data.get("access_token")),
            "user": (data or {}).get("user") or None,
            "expires_at": (data or {}).get("expires_at"),
        }

    def login(self, username: str, password: str) -> dict[str, Any]:
        if not self.settings.configured:
            raise EnterpriseError(
                400,
                "not_configured",
                "Set the enterprise backend address first.",
            )
        if not username.strip() or not password:
            raise EnterpriseError(400, "invalid_input", "Enter a username and password.")
        payload = EnterpriseClient(self.settings.base_url).login(username.strip(), password)
        with self._lock:
            self._store(payload)
        return self.status()

    def logout(self) -> dict[str, Any]:
        data = self._read()
        if data and data.get("access_token"):
            EnterpriseClient(self.settings.base_url).logout(str(data["access_token"]))
        with self._lock:
            self.clear()
        return self.status()

    def access_token(self) -> str:
        with self._lock:
            data = self._read()
            if not data or not data.get("access_token"):
                raise EnterpriseError(
                    401,
                    "login_required",
                    "Sign in to the enterprise skill library first.",
                )
            expires_at = float(data.get("expires_at") or 0)
            if expires_at <= time.time() + 60:
                data = self._refresh_locked(data)
            return str(data["access_token"])

    def _refresh_locked(self, data: dict[str, Any]) -> dict[str, Any]:
        try:
            payload = EnterpriseClient(self.settings.base_url).refresh(
                str(data.get("refresh_token") or "")
            )
        except EnterpriseError as exc:
            # Keep the refresh token across a network blip or a backend 5xx:
            # only an explicit auth rejection means the session is gone.
            if exc.status in (400, 401, 403):
                self.clear()
            raise
        self._store(payload)
        refreshed = self._read()
        if refreshed is None:
            raise EnterpriseError(401, "login_required", "Sign in again.")
        return refreshed
