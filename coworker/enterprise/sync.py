"""Catalog + on-demand installation of administrator-managed skills.

Logging in no longer downloads anything. The desktop fetches the catalog
(name/description/version metadata only); the user chooses a skill in
Settings → Skills → Add skill → Enterprise skill library, and only that
archive is downloaded. Installed skills live in ``enterprise-skills/`` and are
loaded exactly like local skills.

A catalog refresh (manual, or the background metadata check) does three things:

* removes an installed skill the administrator has taken down;
* notices an account disabled by the administrator (the service purges then);
* never downloads or updates a skill the user did not choose.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ..secrets import state_dir, write_private_text
from ..skills.store import SkillStore, validate_name
from .auth import EnterpriseAuth
from .client import EnterpriseClient, EnterpriseError
from .settings import EnterpriseSettings

logger = logging.getLogger("coworker.enterprise")

STATE_FILENAME = "enterprise-skills.json"


class EnterpriseSkillSync:
    def __init__(
        self,
        auth: EnterpriseAuth,
        settings: EnterpriseSettings,
    ) -> None:
        self.auth = auth
        self.settings = settings
        self.dir = state_dir() / "enterprise-skills"
        self.state_path = state_dir() / STATE_FILENAME
        self._lock = threading.RLock()

    # -- state ------------------------------------------------------------------
    def _load_state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_state(self, state: dict[str, Any]) -> None:
        write_private_text(
            self.state_path,
            json.dumps(state, indent=2, ensure_ascii=False),
        )

    def status(self) -> dict[str, Any]:
        state = self._load_state()
        installed = state.get("skills") if isinstance(state.get("skills"), dict) else {}
        catalog = state.get("catalog") if isinstance(state.get("catalog"), list) else []
        last_catalog = float(
            state.get("last_catalog") or state.get("last_sync") or 0
        )
        return {
            # `skill_count` is the number the user downloaded, not the whole catalog.
            "skill_count": len(installed),
            "available_count": len(catalog),
            "installed": sorted(installed),
            "skills": sorted(installed),
            "revision": state.get("catalog_revision"),
            "catalog_revision": state.get("catalog_revision"),
            "last_sync": last_catalog or None,
            "last_checked": state.get("last_checked"),
            "stale": False,
            "offline_grace_hours": self.settings.offline_grace_hours,
        }

    # -- catalog ----------------------------------------------------------------
    def catalog(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            return self._catalog_locked(force)

    def _catalog_locked(self, force: bool = False) -> dict[str, Any]:
        state = self._load_state()
        if state.get("base_url") and state.get("base_url") != self.settings.base_url:
            self.purge("backend changed")
            state = {}

        token = self.auth.access_token()
        client = EnterpriseClient(self.settings.base_url)
        etag = "" if force else str(state.get("etag") or "")
        status, data, new_etag = client.manifest(token, etag)
        now = time.time()

        if status == 304 and state.get("catalog") is not None:
            catalog = state.get("catalog") or []
        else:
            if status == 304:
                # No cached catalog (state was reset) — fetch the real body.
                status, data, new_etag = client.manifest(token, "")
            if not isinstance(data, dict) or not isinstance(data.get("skills"), list):
                raise EnterpriseError(
                    0, "bad_manifest", "The backend returned an invalid skill catalog."
                )
            catalog = [
                item
                for item in data["skills"]
                if isinstance(item, dict) and item.get("name")
            ]
            state["catalog"] = catalog
            state["etag"] = new_etag
            state["catalog_revision"] = data.get("revision")

        # Reconcile: a skill the administrator removed from the catalog is
        # removed locally. Installed skills are never auto-downloaded.
        names = {str(item.get("name")) for item in catalog}
        installed = state.get("skills") if isinstance(state.get("skills"), dict) else {}
        removed: list[str] = []
        for name in list(installed):
            if name not in names:
                self._remove(name)
                del installed[name]
                removed.append(name)

        state["skills"] = installed
        state["base_url"] = self.settings.base_url
        state["last_catalog"] = now
        state["last_checked"] = now
        state["last_sync"] = now  # backward-compatible with the Account page
        self._save_state(state)
        return {
            "ok": True,
            "catalog": self._catalog_view(catalog, installed),
            "installed": sorted(installed),
            "removed": removed,
            **self.status(),
        }

    def _catalog_view(
        self, catalog: list[dict[str, Any]], installed: dict[str, Any]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in catalog:
            name = str(item.get("name") or "")
            if not name:
                continue
            local = installed.get(name) if isinstance(installed.get(name), dict) else None
            local_version = int((local or {}).get("version") or 0)
            version = int(item.get("version") or 0)
            out.append(
                {
                    "name": name,
                    "display_name": str(item.get("display_name") or name),
                    "description": str(item.get("description") or ""),
                    "version": version,
                    "sha256": str(item.get("sha256") or ""),
                    "size_bytes": int(item.get("size_bytes") or 0),
                    "updated_at": item.get("updated_at"),
                    "mandatory": bool(item.get("mandatory")),
                    "installed": local is not None,
                    "installed_version": local_version or None,
                    "update_available": bool(local is not None and local_version != version),
                }
            )
        return out

    # -- install / uninstall ----------------------------------------------------
    def install(self, name: str, version: Optional[int] = None) -> dict[str, Any]:
        try:
            name = validate_name(name)
        except ValueError as exc:
            raise EnterpriseError(400, "invalid_name", str(exc)) from exc

        with self._lock:
            state = self._load_state()
            catalog = state.get("catalog") if isinstance(state.get("catalog"), list) else []
            item = next(
                (i for i in catalog if str(i.get("name")) == name), None
            )
            if item is None:
                self._catalog_locked(force=True)
                state = self._load_state()
                catalog = state.get("catalog") if isinstance(state.get("catalog"), list) else []
                item = next(
                    (i for i in catalog if str(i.get("name")) == name), None
                )
            if item is None:
                raise EnterpriseError(
                    404,
                    "not_found",
                    f"'{name}' is not in the enterprise skill library.",
                )

            target_version = int(item.get("version") or 0)
            if version is not None and int(version) != target_version:
                raise EnterpriseError(
                    400,
                    "version_unavailable",
                    "Only the latest available version can be installed.",
                )

            token = self.auth.access_token()
            blob = EnterpriseClient(self.settings.base_url).download(
                token, name, target_version
            )
            actual = hashlib.sha256(blob).hexdigest()
            expected = str(item.get("sha256") or "")
            if expected and actual != expected:
                raise EnterpriseError(
                    0,
                    "integrity",
                    f"Skill '{name}' failed integrity verification.",
                )

            self._install(name, blob)
            installed = state.get("skills") if isinstance(state.get("skills"), dict) else {}
            installed[name] = {
                "version": target_version,
                "sha256": actual,
                "mandatory": bool(item.get("mandatory")),
                "updated_at": item.get("updated_at"),
            }
            state["skills"] = installed
            state["base_url"] = self.settings.base_url
            state["last_install"] = time.time()
            self._save_state(state)
            logger.info("installed enterprise skill %s v%s", name, target_version)
            return {
                "ok": True,
                "name": name,
                "version": target_version,
                **self.status(),
            }

    def uninstall(self, name: str) -> dict[str, Any]:
        try:
            name = validate_name(name)
        except ValueError as exc:
            raise EnterpriseError(400, "invalid_name", str(exc)) from exc
        with self._lock:
            state = self._load_state()
            installed = state.get("skills") if isinstance(state.get("skills"), dict) else {}
            self._remove(name)
            installed.pop(name, None)
            state["skills"] = installed
            self._save_state(state)
            logger.info("removed enterprise skill %s", name)
            return {"ok": True, "name": name, **self.status()}

    # -- filesystem -------------------------------------------------------------
    def _install(self, name: str, blob: bytes) -> None:
        store = SkillStore()
        try:
            preview = store.stage_upload(blob, f"{name}.zip")
        except ValueError as exc:
            raise EnterpriseError(0, "bad_skill", str(exc)) from exc
        staged = store.staged_dir(str(preview.get("token") or ""))
        try:
            if str(preview.get("name") or "").lower() != name.lower():
                raise EnterpriseError(
                    0,
                    "bad_skill",
                    f"Skill archive contained '{preview.get('name')}', expected '{name}'.",
                )
            self.dir.mkdir(parents=True, exist_ok=True)
            target = self.dir / name
            backup = None
            if target.exists():
                backup = self.dir / f".old-{name}-{uuid.uuid4().hex}"
                os.rename(target, backup)
            os.rename(staged, target)
            if backup is not None:
                shutil.rmtree(backup, ignore_errors=True)
        except Exception:
            shutil.rmtree(staged, ignore_errors=True)
            raise

    def _remove(self, name: str) -> None:
        try:
            safe = validate_name(name)
        except ValueError:
            return
        shutil.rmtree(self.dir / safe, ignore_errors=True)

    def purge(self, reason: str = "") -> dict[str, Any]:
        """Delete every locally installed enterprise skill."""
        with self._lock:
            shutil.rmtree(self.dir, ignore_errors=True)
            try:
                self.state_path.unlink()
            except FileNotFoundError:
                pass
            logger.info("enterprise skill cache purged: %s", reason or "requested")
            return {"ok": True, "purged": True, "reason": reason}
