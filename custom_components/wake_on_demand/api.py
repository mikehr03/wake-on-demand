"""Small async client for the Wake on Demand integration API (/v1/...).

It has no Home Assistant imports, so it can be tested on its own.
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

TIMEOUT = aiohttp.ClientTimeout(total=10)


class WodError(Exception):
    """The app could not be reached or answered with an error."""


class WodAuthError(WodError):
    """The token is missing, wrong, or lacks the needed scope."""


def normalize_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "http://" + url
    return url


class WodClient:
    def __init__(self, session: aiohttp.ClientSession, url: str, token: str | None = None) -> None:
        self._session = session
        self.url = normalize_url(url)
        self._token = token or ""

    def _headers(self) -> dict[str, str]:
        return {"X-Wake-Token": self._token} if self._token else {}

    async def _request(self, method: str, path: str, body: dict | None = None) -> dict[str, Any]:
        try:
            async with self._session.request(method, self.url + path, json=body, headers=self._headers(),
                                             timeout=TIMEOUT) as resp:
                if resp.status == 401:
                    raise WodAuthError("unauthorized")
                try:
                    data = await resp.json(content_type=None)
                except (aiohttp.ContentTypeError, ValueError) as err:
                    raise WodError(f"Unexpected answer (HTTP {resp.status})") from err
                if not isinstance(data, dict):
                    raise WodError(f"Unexpected answer (HTTP {resp.status})")
                if resp.status >= 400:
                    raise WodError(data.get("error") or f"HTTP {resp.status}")
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise WodError(f"Cannot reach {self.url}: {err}") from err

    async def state(self) -> dict[str, Any]:
        data = await self._request("GET", "/v1/state")
        if not isinstance(data.get("servers"), dict):
            raise WodError("Answer has no servers; is this Wake on Demand 1.5 or newer?")
        return data

    async def wake(self, server: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/server/{server}/wake")

    async def sleep(self, server: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/server/{server}/sleep")

    async def keep_awake(self, server: str, hours: float) -> dict[str, Any]:
        """hours: 0 ends it, a negative value keeps the server awake until it is ended."""
        return await self._request("POST", f"/v1/server/{server}/keep-awake", {"hours": hours})

    async def run_job(self, job: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/job/{job}/run")

    async def cancel_job(self, job: str) -> dict[str, Any]:
        return await self._request("POST", f"/v1/job/{job}/cancel")

    async def switch(self, server: str, flag: str, enabled: bool) -> dict[str, Any]:
        return await self._request("POST", f"/v1/server/{server}/switch", {"flag": flag, "enabled": enabled})
