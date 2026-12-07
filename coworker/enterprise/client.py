"""HTTP client for the enterprise backend.

Deliberately thin: JSON for auth/manifest, bytes for skill archives. A network
failure becomes ``EnterpriseError(code="unreachable")`` so callers can fall
back to a cached skill set instead of crashing a turn.
"""

from __future__ import annotations

from typing import Any, Optional
from urllib.parse import quote

import httpx


class EnterpriseError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class EnterpriseClient:
    def __init__(self, base_url: str, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # -- plumbing ---------------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str = "",
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> httpx.Response:
        headers = dict(extra_headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.request(
                    method,
                    f"{self.base_url}{path}",
                    headers=headers,
                    json=json_body,
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise EnterpriseError(
                0,
                "unreachable",
                f"Cannot reach the enterprise backend at {self.base_url}: {exc}",
            ) from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            raise EnterpriseError(
                response.status_code,
                str(body.get("code") or "error"),
                str(body.get("error") or f"Backend returned HTTP {response.status_code}."),
            )
        return response

    # -- endpoints --------------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/health").json()

    def branding(self) -> dict[str, Any]:
        """Public deployment branding (name + version label)."""
        return self._request("GET", "/api/v1/branding").json()

    def search_knowledge(
        self, access_token: str, query: str, top_k: int = 5
    ) -> dict[str, Any]:
        """Search the company knowledge base (employee endpoint)."""
        return self._request(
            "POST",
            "/api/v1/knowledge/search",
            token=access_token,
            json_body={"query": query, "top_k": top_k},
        ).json()

    def login(self, username: str, password: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/auth/login",
            json_body={"username": username, "password": password},
        ).json()

    def refresh(self, refresh_token: str) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/v1/auth/refresh",
            json_body={"refresh_token": refresh_token},
        ).json()

    def logout(self, access_token: str) -> None:
        try:
            self._request("POST", "/api/v1/auth/logout", token=access_token)
        except EnterpriseError:
            # Signing out locally must not fail because the network is down.
            pass

    def manifest(
        self, access_token: str, etag: str = ""
    ) -> tuple[int, Optional[dict[str, Any]], str]:
        headers = {"If-None-Match": etag} if etag else None
        response = self._request(
            "GET",
            "/api/v1/skills",
            token=access_token,
            extra_headers=headers,
        )
        if response.status_code == 304:
            return 304, None, etag
        return 200, response.json(), response.headers.get("ETag", "")

    def download(self, access_token: str, name: str, version: int) -> bytes:
        response = self._request(
            "GET",
            f"/api/v1/skills/{quote(name, safe='')}/archive",
            token=access_token,
            params={"version": version},
        )
        return response.content
