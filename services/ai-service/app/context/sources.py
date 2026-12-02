"""In-memory DataSource with the same contract as HttpDataSource.
Used by unit tests and the evaluation harness (synthetic customer 'worlds')."""
from __future__ import annotations

import asyncio


class StaticDataSource:
    def __init__(self, worlds: dict[str, dict], *, latency_s: float = 0.0, fail: set[str] | None = None) -> None:
        self.worlds, self.latency, self.fail = worlds, latency_s, fail or set()

    async def _get(self, section: str, cid: str):
        if self.latency:
            await asyncio.sleep(self.latency)
        if section in self.fail:
            raise ConnectionError(f"{section} unavailable")
        return self.worlds[cid][section]

    async def user(self, cid, purpose):
        u = dict(await self._get("user", cid))
        if purpose not in {"recommendation", "risk"} or not u.get("health_consent", True):
            u.pop("health", None)      # mirrors user-service purpose binding
        u.pop("health_consent", None)
        return u

    async def policies(self, cid):
        return await self._get("policies", cid)

    async def claims(self, cid):
        return await self._get("claims", cid)

    async def payments(self, cid):
        return await self._get("payments", cid)
