"""Facade used by the sidecar routes and the background refresh thread."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional

from ..secrets import SecretStore
from .auth import EnterpriseAuth
from .branding import (
    clear_cache as clear_branding_cache,
    default_branding,
    normalize as normalize_branding,
    read_cached as read_cached_branding,
    write_cached as write_cached_branding,
)
from .client import EnterpriseClient, EnterpriseError
from .settings import EnterpriseSettings, normalize_base_url
from .sync import EnterpriseSkillSync

logger = logging.getLogger("coworker.enterprise")

# The background loop only refreshes catalog metadata — it never downloads a
# skill the user did not choose. It detects admin takedowns and disabled accounts.
REFRESH_SECONDS = 15 * 60


class EnterpriseService:
    def __init__(
        self,
        settings: Optional[EnterpriseSettings] = None,
        secrets: Optional[SecretStore] = None,
    ) -> None:
        self.settings = settings or EnterpriseSettings.load()
        self.auth = EnterpriseAuth(self.settings, secrets)
        self.sync = EnterpriseSkillSync(self.auth, self.settings)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- helpers ----------------------------------------------------------------
    def _call(self, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except EnterpriseError as exc:
            if exc.code == "account_disabled":
                # The backend has disabled this account: cached skills must not
                # outlive the account on this machine.
                self.sync.purge("account disabled")
                self.auth.clear()
            raise

    def status(self) -> dict[str, Any]:
        out = self.auth.status()
        out["sync"] = self.sync.status()
        return out

    def branding(self) -> dict[str, str]:
        """Deployment brand for the desktop UI.

        No backend configured -> product default. A configured but unreachable
        backend -> last cached brand, else the default.
        """
        if not self.settings.configured:
            return default_branding()
        try:
            payload = EnterpriseClient(
                self.settings.base_url, timeout=3.0
            ).branding()
        except EnterpriseError:
            return read_cached_branding() or default_branding()
        normalized = normalize_branding(payload)
        if normalized is None:
            return read_cached_branding() or default_branding()
        write_cached_branding(normalized["name"], normalized["version"])
        return normalized

    # -- configuration ----------------------------------------------------------
    def configure(self, base_url: str) -> dict[str, Any]:
        try:
            new_url = normalize_base_url(base_url)
        except ValueError as exc:
            raise EnterpriseError(400, "invalid_url", str(exc)) from exc

        old_url = self.settings.base_url
        if new_url != old_url:
            # Tokens, cached skills and cached branding belong to the old service.
            self.auth.clear()
            self.sync.purge("backend changed")
            clear_branding_cache()
            self.settings.base_url = new_url
            self.settings.save()

        reachable = True
        error = ""
        if new_url:
            try:
                EnterpriseClient(new_url).health()
            except EnterpriseError as exc:
                reachable = False
                error = exc.message
        out = self.status()
        out.update({"reachable": reachable, "error": error})
        return out

    # -- account ----------------------------------------------------------------
    def login(self, username: str, password: str) -> dict[str, Any]:
        self._call(lambda: self.auth.login(username, password))
        catalog_error = ""
        try:
            # Metadata only: logging in must NOT download the whole library.
            self.sync.catalog(force=True)
        except EnterpriseError as exc:
            logger.warning("initial enterprise catalog load failed: %s", exc.message)
            catalog_error = exc.message
        except Exception:
            logger.exception("initial enterprise catalog load failed")
            catalog_error = "The enterprise skill catalog could not be loaded yet."
        out = self.status()
        if catalog_error:
            out["catalog_error"] = catalog_error
        return out

    def logout(self) -> dict[str, Any]:
        self._call(self.auth.logout)
        # Installed skills stay on this machine; they are user-chosen copies.
        return self.status()

    # -- catalog / selection ----------------------------------------------------
    def catalog(self, force: bool = False) -> dict[str, Any]:
        return self._call(lambda: self.sync.catalog(force=force))

    def search_knowledge(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Search the enterprise knowledge base through the sidecar's login."""
        query = (query or "").strip()
        if not query:
            return {"results": []}

        def call() -> dict[str, Any]:
            token = self.auth.access_token()
            return EnterpriseClient(self.settings.base_url).search_knowledge(
                token, query, top_k
            )

        return self._call(call)

    def install(self, name: str) -> dict[str, Any]:
        result = self._call(lambda: self.sync.install(name))
        out = self.status()
        out["result"] = result
        return out

    def uninstall(self, name: str) -> dict[str, Any]:
        result = self._call(lambda: self.sync.uninstall(name))
        out = self.status()
        out["result"] = result
        return out

    def sync_now(self) -> dict[str, Any]:
        """Refresh catalog metadata (manual button); never downloads skills."""
        result = self._call(lambda: self.sync.catalog(force=True))
        out = self.status()
        out["result"] = result
        return out

    # -- background -------------------------------------------------------------
    def start_background(self) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            try:
                if self.auth.status().get("logged_in"):
                    self._call(self.sync.catalog)
            except Exception:
                logger.exception("enterprise startup catalog refresh failed")
            while not self._stop.wait(REFRESH_SECONDS):
                try:
                    if self.auth.status().get("logged_in"):
                        # Metadata only: detects takedowns and disabled accounts.
                        self._call(self.sync.catalog)
                except EnterpriseError as exc:
                    logger.info("enterprise catalog refresh skipped: %s", exc.message)
                except Exception:
                    logger.exception("enterprise catalog refresh failed")

        self._thread = threading.Thread(
            target=loop, name="enterprise-skill-catalog", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None
