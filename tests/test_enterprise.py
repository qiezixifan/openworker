"""Enterprise skill library: catalog, on-demand install, shadowing, account purge.

These tests never touch a network. The sync layer's HTTP client is replaced
with an in-memory fake so the catalog/install/uninstall logic runs against real
folders and the real SQLite-free skill store.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
import zipfile
from pathlib import Path

import pytest

from coworker.enterprise import (
    EnterpriseError,
    EnterpriseService,
    EnterpriseSettings,
    EnterpriseSkillSync,
    normalize_base_url,
)
from coworker.enterprise import sync as sync_module
from coworker.skills.store import SkillStore
from coworker.secrets import SecretStore, state_dir


class FakeAuth:
    def __init__(self, logged_in: bool = True, token: str = "test-token") -> None:
        self.logged_in = logged_in
        self.token = token

    def access_token(self) -> str:
        if not self.logged_in:
            raise EnterpriseError(401, "login_required", "sign in")
        return self.token

    def status(self) -> dict:
        return {"logged_in": self.logged_in}

    def clear(self) -> None:
        self.logged_in = False


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return buffer.getvalue()


def _skill_blob(name: str = "demo", body: str = "Do the demo.") -> bytes:
    return _zip(
        {
            f"{name}/SKILL.md": (
                "---\n"
                f"name: {name}\n"
                f"description: {name} description\n"
                "---\n\n"
                f"{body}\n"
            )
        }
    )


def _manifest(*items: tuple[str, bytes]) -> dict:
    skills = []
    for name, blob in items:
        skills.append(
            {
                "name": name,
                "description": f"{name} description",
                "version": 1,
                "sha256": hashlib.sha256(blob).hexdigest(),
                "size_bytes": len(blob),
                "updated_at": "2026-12-06T00:00:00+00:00",
                "mandatory": False,
            }
        )
    return {"revision": 1, "skills": skills}


class FakeClient:
    manifest_data: dict = {"revision": 1, "skills": []}
    archives: dict[str, bytes] = {}
    etag = '"r1"'
    calls: list[str] = []

    def __init__(self, base_url, timeout=20):
        self.base_url = base_url

    def manifest(self, token, etag=""):
        self.calls.append("manifest")
        if etag and etag == self.etag:
            return 304, None, etag
        return 200, self.manifest_data, self.etag

    def download(self, token, name, version):
        self.calls.append(f"download:{name}")
        return self.archives[name]


def _sync(monkeypatch, manifest_data: dict, archives: dict[str, bytes]):
    settings = EnterpriseSettings(base_url="http://backend.test")
    auth = FakeAuth()
    sync = EnterpriseSkillSync(auth, settings)
    FakeClient.manifest_data = manifest_data
    FakeClient.archives = archives
    FakeClient.calls = []
    monkeypatch.setattr(sync_module, "EnterpriseClient", FakeClient)
    return sync


def test_normalize_base_url():
    assert normalize_base_url("127.0.0.1:8787") == "http://127.0.0.1:8787"
    assert normalize_base_url("https://example.com/") == "https://example.com"
    assert normalize_base_url("https://example.com/api/") == "https://example.com/api"
    assert normalize_base_url("") == ""
    with pytest.raises(ValueError):
        normalize_base_url("ftp://example.com")
    with pytest.raises(ValueError):
        normalize_base_url("https://user:pass@example.com")


def test_settings_roundtrip():
    settings = EnterpriseSettings()
    assert settings.load().configured is False
    settings.base_url = "http://127.0.0.1:8787"
    settings.save()
    loaded = EnterpriseSettings.load()
    assert loaded.base_url == "http://127.0.0.1:8787"


def test_catalog_lists_without_installing(monkeypatch):
    blob = _skill_blob()
    sync = _sync(monkeypatch, _manifest(("demo", blob)), {"demo": blob})

    result = sync.catalog()
    assert result["catalog"][0]["name"] == "demo"
    assert result["catalog"][0]["installed"] is False
    assert result["skill_count"] == 0
    # Metadata only: the archive was not requested and nothing landed on disk.
    assert "download:demo" not in FakeClient.calls
    assert not sync.dir.exists()


def test_install_only_the_selected_skill(monkeypatch):
    demo = _skill_blob("demo")
    other = _skill_blob("other")
    sync = _sync(
        monkeypatch,
        _manifest(("demo", demo), ("other", other)),
        {"demo": demo, "other": other},
    )
    sync.catalog()
    result = sync.install("demo")

    assert result["ok"] is True
    assert result["skill_count"] == 1
    assert (sync.dir / "demo" / "SKILL.md").is_file()
    assert not (sync.dir / "other").exists()
    assert "download:demo" in FakeClient.calls
    assert "download:other" not in FakeClient.calls

    # The catalog view now marks exactly that one as installed.
    catalog = sync.catalog()["catalog"]
    by_name = {item["name"]: item for item in catalog}
    assert by_name["demo"]["installed"] is True
    assert by_name["other"]["installed"] is False


def test_uninstall_removes_only_that_skill(monkeypatch):
    demo = _skill_blob("demo")
    other = _skill_blob("other")
    sync = _sync(
        monkeypatch,
        _manifest(("demo", demo), ("other", other)),
        {"demo": demo, "other": other},
    )
    sync.catalog()
    sync.install("demo")
    sync.install("other")
    assert sync.status()["skill_count"] == 2

    result = sync.uninstall("demo")
    assert result["skill_count"] == 1
    assert not (sync.dir / "demo").exists()
    assert (sync.dir / "other" / "SKILL.md").is_file()


def test_catalog_removes_an_administrator_takedown(monkeypatch):
    demo = _skill_blob("demo")
    sync = _sync(monkeypatch, _manifest(("demo", demo)), {"demo": demo})
    sync.catalog()
    sync.install("demo")
    assert (sync.dir / "demo").is_dir()

    # Administrator removes the skill from the catalog.
    FakeClient.manifest_data = {"revision": 2, "skills": []}
    FakeClient.etag = '"r2"'
    result = sync.catalog(force=True)
    assert result["removed"] == ["demo"]
    assert not (sync.dir / "demo").exists()
    assert sync.status()["skill_count"] == 0


def test_installed_skill_survives_a_catalog_refresh(monkeypatch):
    demo = _skill_blob("demo")
    sync = _sync(monkeypatch, _manifest(("demo", demo)), {"demo": demo})
    sync.catalog()
    sync.install("demo")

    # No downloads happen on a refresh; the installed copy stays.
    before = list(FakeClient.calls)
    sync.catalog(force=True)
    assert (sync.dir / "demo" / "SKILL.md").is_file()
    assert "download:demo" not in FakeClient.calls[len(before):]


def test_install_fetches_catalog_when_none_is_cached(monkeypatch):
    demo = _skill_blob("demo")
    sync = _sync(monkeypatch, _manifest(("demo", demo)), {"demo": demo})
    # No catalog() first.
    result = sync.install("demo")
    assert result["ok"] is True
    assert (sync.dir / "demo" / "SKILL.md").is_file()


def test_install_unknown_skill_is_rejected(monkeypatch):
    sync = _sync(monkeypatch, {"revision": 1, "skills": []}, {})
    with pytest.raises(EnterpriseError) as exc:
        sync.install("missing")
    assert exc.value.code == "not_found"


def test_enterprise_wins_name_collision_and_is_read_only():
    settings = EnterpriseSettings(base_url="http://backend.test")
    sync = EnterpriseSkillSync(FakeAuth(), settings)
    sync.dir.mkdir(parents=True, exist_ok=True)
    (sync.dir / "demo").mkdir()
    (sync.dir / "demo" / "SKILL.md").write_text(
        "---\nname: demo\ndescription: enterprise\n---\n\nenterprise body\n",
        encoding="utf-8",
    )
    sync._save_state(
        {
            "base_url": settings.base_url,
            "last_sync": time.time(),
            "skills": {"demo": {"version": 3, "sha256": "x", "mandatory": False}},
        }
    )

    store = SkillStore()
    store.create(name="demo", description="local", instructions="local body")
    rows = store.rows()
    local = next(r for r in rows if r["scope"] == "global")
    enterprise = next(r for r in rows if r["scope"] == "enterprise")
    assert local["shadowed"] is True and local["effective"] is False
    assert enterprise["managed"] is True and enterprise["effective"] is True
    assert enterprise["version"] == 3

    # The local copy can be deleted; the enterprise copy cannot.
    store.delete("demo")
    with pytest.raises(ValueError, match="managed"):
        store.delete("demo")
    with pytest.raises(ValueError, match="managed"):
        store.update("demo", description="nope")


def test_mandatory_cannot_be_disabled():
    settings = EnterpriseSettings(base_url="http://backend.test")
    sync = EnterpriseSkillSync(FakeAuth(), settings)
    sync.dir.mkdir(parents=True, exist_ok=True)
    (sync.dir / "must").mkdir()
    (sync.dir / "must" / "SKILL.md").write_text(
        "---\nname: must\ndescription: must\n---\n\nbody\n", encoding="utf-8"
    )
    sync._save_state(
        {
            "base_url": settings.base_url,
            "last_sync": time.time(),
            "skills": {"must": {"version": 1, "mandatory": True}},
        }
    )
    store = SkillStore()
    with pytest.raises(ValueError, match="mandatory"):
        store.set_enabled("must", False)
    # Even a stale disabled entry must not remove a mandatory skill.
    store._settings_path.write_text(json.dumps({"disabled": ["must"]}), encoding="utf-8")
    assert "must" not in store.disabled_names()


def test_service_purges_on_account_disabled():
    service = EnterpriseService(
        settings=EnterpriseSettings(base_url="http://backend.test"),
        secrets=SecretStore(state_dir() / "secrets.json"),
    )
    service.sync.dir.mkdir(parents=True, exist_ok=True)
    (service.sync.dir / "demo").mkdir()
    (service.sync.dir / "demo" / "SKILL.md").write_text("body", encoding="utf-8")

    def disabled():
        raise EnterpriseError(403, "account_disabled", "disabled")

    with pytest.raises(EnterpriseError):
        service._call(disabled)
    assert not service.sync.dir.exists()


def test_branding_default_without_backend():
    service = EnterpriseService(
        settings=EnterpriseSettings(base_url=""),
        secrets=SecretStore(state_dir() / "secrets.json"),
    )
    assert service.branding() == {"name": "智诚工坊", "version": "1.0"}


def test_branding_uses_cache_when_backend_unreachable(monkeypatch):
    from coworker.enterprise import branding

    service = EnterpriseService(
        settings=EnterpriseSettings(base_url="http://backend.test"),
        secrets=SecretStore(state_dir() / "secrets.json"),
    )
    branding.write_cached("某某科技", "2.0")

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def branding(self):
            raise EnterpriseError(0, "unreachable", "down")

    monkeypatch.setattr(
        "coworker.enterprise.service.EnterpriseClient", FailingClient
    )
    assert service.branding() == {"name": "某某科技", "version": "2.0"}


def test_skill_dirs_include_enterprise_last():
    from coworker.agent import _skill_dirs

    dirs = _skill_dirs(None)
    assert dirs[-1] == state_dir() / "enterprise-skills"
