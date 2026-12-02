"""Resilient service-to-service HTTP client.

* Timeouts on every call, bounded retries with exponential back-off on
  idempotent requests, and a simple circuit breaker so one slow dependency
  can't exhaust worker capacity (bulkhead).
* Machine identity: in AKS, Entra Workload Identity issues the token; locally
  we mint a short-lived `service` role JWT.
"""
from __future__ import annotations

import asyncio
import time
import uuid

import httpx

from .security import issue_token


class CircuitOpen(RuntimeError):
    pass


class ServiceClient:
    def __init__(self, base_url: str, *, timeout: float = 3.0, retries: int = 2,
                 failure_threshold: int = 5, reset_after: float = 30.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout, transport=transport)
        self.retries, self.failure_threshold, self.reset_after = retries, failure_threshold, reset_after
        self._failures, self._opened_at = 0, 0.0

    def _token(self) -> str:
        tok, _, _ = issue_token(uuid.UUID(int=0), ["service"], token_type="access")
        return tok

    async def request(self, method: str, url: str, **kw) -> httpx.Response:
        if self._failures >= self.failure_threshold and time.monotonic() - self._opened_at < self.reset_after:
            raise CircuitOpen(url)
        headers = {"Authorization": f"Bearer {self._token()}", **kw.pop("headers", {})}
        attempts = self.retries + 1 if method in {"GET", "PUT", "DELETE"} else 1
        for i in range(attempts):
            try:
                r = await self._client.request(method, url, headers=headers, **kw)
                if r.status_code < 500:
                    self._failures = 0
                    return r
            except httpx.TransportError:
                pass
            self._failures += 1
            self._opened_at = time.monotonic()
            if i < attempts - 1:
                await asyncio.sleep(0.2 * 2 ** i)
        raise CircuitOpen(url) if self._failures >= self.failure_threshold else httpx.HTTPError(f"{method} {url} failed")

    async def get_json(self, url: str, **kw):
        r = await self.request("GET", url, **kw)
        r.raise_for_status()
        return r.json()

    async def post_json(self, url: str, json: dict, **kw):
        r = await self.request("POST", url, json=json, **kw)
        r.raise_for_status()
        return r.json()
