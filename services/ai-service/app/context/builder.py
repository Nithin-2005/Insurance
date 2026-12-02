"""Context Builder - the heart of the Context Engineering layer.

Steps (each one observable in `_meta` and asserted by the harness):
 1. Intent -> required sections (least-privilege context).
 2. Parallel fan-out to owning services with per-source timeouts; a failed
    source degrades to {"status": "unavailable"} instead of failing the call.
 3. Purpose-bound minimisation (health data only for underwriting purposes,
    and only with consent - enforced upstream by user-service too).
 4. Feature derivation: raw rows -> compact facts the model actually needs
    (tenure, claims frequency, next due amount...). Cheaper and less noisy.
 5. PII redaction.
 6. Token budgeting with priority-ordered, item-level truncation.
 7. Short-TTL cache keyed by (customer, purpose, intent).
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import date, datetime, timezone
from typing import Any, Protocol

from .intent import SECTIONS_FOR
from .redaction import redact
from .schema import ContextEnvelope, ContextMeta, Intent, Purpose, SectionMeta


def count_tokens(obj: Any) -> int:
    """tiktoken (o200k_base) when installed, else ~4 chars/token heuristic."""
    text = obj if isinstance(obj, str) else json.dumps(obj, default=str, separators=(",", ":"))
    try:
        import tiktoken
        return len(tiktoken.get_encoding("o200k_base").encode(text))
    except Exception:
        return max(1, len(text) // 4)


class DataSource(Protocol):
    async def user(self, customer_id: str, purpose: str) -> dict: ...
    async def policies(self, customer_id: str) -> list[dict]: ...
    async def claims(self, customer_id: str) -> list[dict]: ...
    async def payments(self, customer_id: str) -> dict: ...


class HttpDataSource:
    """Reads from the owning microservices' /internal endpoints (service identity)."""

    def __init__(self, clients: dict) -> None:
        self.c = clients

    async def user(self, cid, purpose):
        return await self.c["user"].get_json(f"/internal/users/{cid}/context", params={"purpose": purpose})

    async def policies(self, cid):
        return await self.c["policy"].get_json(f"/internal/customers/{cid}/policies")

    async def claims(self, cid):
        return await self.c["claims"].get_json(f"/internal/customers/{cid}/claims")

    async def payments(self, cid):
        return await self.c["payment"].get_json(f"/internal/customers/{cid}/payments")


# Lower number = more important = trimmed last.
PRIORITY = {"current_request": 0, "claim_context": 1, "payment_context": 2, "policy_context": 3, "customer_profile": 4}


class ContextBuilder:
    def __init__(self, source: DataSource, *, token_budget: int = 2500, timeout_s: float = 2.0,
                 cache_ttl_s: float = 30.0) -> None:
        self.source, self.budget, self.timeout, self.ttl = source, token_budget, timeout_s, cache_ttl_s
        self._cache: dict[tuple, tuple[float, dict]] = {}

    async def _fetch(self, name: str, coro) -> tuple[Any, SectionMeta]:
        now = datetime.now(timezone.utc)
        try:
            data = await asyncio.wait_for(coro, self.timeout)
            return data, SectionMeta(source=name, fetched_at=now)
        except Exception:
            return None, SectionMeta(source=name, fetched_at=now, status="unavailable")

    async def _raw(self, cid: str, purpose: str, sections: tuple[str, ...]) -> dict:
        key = (cid, purpose, sections)
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        tasks = {}
        if "customer_profile" in sections or purpose in {"recommendation", "risk"}:
            tasks["user"] = self._fetch("user-service", self.source.user(cid, purpose))
        if {"policy_context", "customer_profile"} & set(sections):
            tasks["policies"] = self._fetch("policy-service", self.source.policies(cid))
        if {"claim_context", "customer_profile"} & set(sections):
            tasks["claims"] = self._fetch("claims-service", self.source.claims(cid))
        if {"payment_context", "customer_profile"} & set(sections):
            tasks["payments"] = self._fetch("payment-service", self.source.payments(cid))
        results = dict(zip(tasks, await asyncio.gather(*tasks.values())))
        self._cache[key] = (time.monotonic(), results)
        return results

    # ---------------------------------------------------------------- derivations
    @staticmethod
    def _policy_ctx(pols: list[dict]) -> dict:
        active = [p for p in pols if p["status"] in {"active", "pending_payment"}]
        return {
            "active_policies": [{k: p[k] for k in ("policy_number", "product", "category", "status", "sum_insured",
                                                   "end_date", "next_due_date", "premium_amount")} for p in active],
            "total_sum_insured": sum(p["sum_insured"] for p in active),
            "categories_held": sorted({p["category"] for p in active}),
            "lapsed_or_cancelled": sum(1 for p in pols if p["status"] in {"lapsed", "cancelled"}),
            "renewals_due_30d": [p["policy_number"] for p in active
                                 if (date.fromisoformat(p["end_date"]) - date.today()).days <= 30],
        }

    @staticmethod
    def _claim_ctx(claims: list[dict]) -> dict:
        open_ = [c for c in claims if c["status"] in {"submitted", "under_review", "investigation"}]
        return {
            "open_claims": [{k: c[k] for k in ("claim_number", "type", "status", "amount_claimed", "filed_at")}
                            for c in open_],
            "recent_claims": [{k: c[k] for k in ("claim_number", "type", "status", "amount_claimed",
                                                 "amount_approved")} for c in claims[:5]],
            "claims_last_12m": sum(1 for c in claims if (datetime.now(timezone.utc) - datetime.fromisoformat(
                c["filed_at"]).astimezone(timezone.utc)).days <= 365),
            "total_claimed": sum(c["amount_claimed"] for c in claims),
        }

    @staticmethod
    def _payment_ctx(pay: dict) -> dict:
        due = sorted(pay.get("due_invoices", []), key=lambda i: i["due_date"])
        succeeded = [p for p in pay.get("payments", []) if p["status"] == "succeeded"]
        return {
            "due_invoices": due,
            "next_due": due[0] if due else None,
            "total_due": round(sum(i["amount"] for i in due), 2),
            "overdue_count": sum(1 for i in due if i.get("overdue")),
            "last_payment": succeeded[0] if succeeded else None,
            "failed_payments_12m": pay.get("failed_payments_12m", 0),
        }

    @staticmethod
    def _profile(user: dict | None, claims: list | None, payments: dict | None, purpose: str) -> dict:
        if not user:
            return {}
        prof = {k: user.get(k) for k in ("age", "city", "state", "occupation", "family_size", "customer_type",
                                         "kyc_status", "employees")}
        if purpose in {"recommendation", "risk"}:
            prof["annual_income"] = user.get("annual_income")
            if user.get("health") is not None:
                prof["health"] = user["health"]
        prof["claims_history_count"] = len(claims or [])
        prof["payment_reliability"] = ("good" if not (payments or {}).get("failed_payments_12m") else "issues")
        return {k: v for k, v in prof.items() if v is not None}

    # ---------------------------------------------------------------- budget
    def _fit(self, env: dict, meta: ContextMeta) -> None:
        for name in env:
            meta.sections.setdefault(name, SectionMeta(source="derived", fetched_at=datetime.now(timezone.utc)))
            meta.sections[name].tokens = count_tokens(env[name])
        used = sum(s.tokens for s in meta.sections.values())
        for name in sorted(env, key=lambda n: -PRIORITY[n]):          # least important first
            if used <= self.budget:
                break
            sec = env[name]
            for key, val in list(sec.items()):                        # trim long lists item by item
                while isinstance(val, list) and len(val) > 1 and used > self.budget:
                    val.pop()
                    meta.sections[name].truncated = True
                    used = sum(count_tokens(env[n]) for n in env)
            if used > self.budget and name != "current_request":
                env[name] = {"_omitted": "token budget"}
                meta.dropped.append(name)
                used = sum(count_tokens(env[n]) for n in env)
        for name in env:
            meta.sections[name].tokens = count_tokens(env[name])
        meta.tokens_used = used

    # ---------------------------------------------------------------- public
    async def build(self, customer_id: str, *, purpose: Purpose, intent: Intent, request: dict) -> ContextEnvelope:
        t0 = time.perf_counter()
        sections = SECTIONS_FOR[intent] if purpose == "chat" else (
            "customer_profile", "policy_context", "claim_context", "payment_context")
        raw = await self._raw(customer_id, purpose, sections)
        meta = ContextMeta(customer_id=customer_id, purpose=purpose, intent=intent, token_budget=self.budget)
        data = {k: v[0] for k, v in raw.items()}
        src = {k: v[1] for k, v in raw.items()}
        env: dict[str, dict] = {"current_request": dict(request), "customer_profile": {}, "policy_context": {},
                                "claim_context": {}, "payment_context": {}}
        if "customer_profile" in sections:
            env["customer_profile"] = self._profile(data.get("user"), data.get("claims"), data.get("payments"), purpose)
            if "user" in src:
                meta.sections["customer_profile"] = src["user"]
        for sec, key, fn in (("policy_context", "policies", self._policy_ctx),
                             ("claim_context", "claims", self._claim_ctx),
                             ("payment_context", "payments", self._payment_ctx)):
            if sec not in sections:
                meta.sections[sec] = SectionMeta(source="intent-filter", fetched_at=datetime.now(timezone.utc),
                                                 status="skipped")
            elif data.get(key) is None:
                env[sec] = {"status": "unavailable"}
                meta.sections[sec] = src.get(key) or SectionMeta(source=key, fetched_at=datetime.now(timezone.utc),
                                                                  status="unavailable")
            else:
                env[sec] = fn(data[key])
                meta.sections[sec] = src[key]
        redacted, n = redact(env)
        meta.redactions = n
        self._fit(redacted, meta)
        meta.build_ms = round((time.perf_counter() - t0) * 1000, 2)
        return ContextEnvelope(**redacted, _meta=meta)
