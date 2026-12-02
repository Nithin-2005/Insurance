"""LLM port with two adapters.

AzureOpenAIClient  - GPT-4o via Azure OpenAI, keyless (Entra ID), structured
                     outputs, temperature 0.1, retries, token accounting.
MockLLM            - deterministic, extractive. Lets the full pipeline +
                     evaluation harness run offline in CI and in local dev.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..rag.retriever import tokens
from .prompts import RESPONSE_SCHEMA, SYSTEM, render_user_turn


@dataclass
class LLMRequest:
    intent: str
    message: str
    context: dict
    documents: list[dict]
    tool_results: dict | None = None


@dataclass
class LLMResponse:
    answer: str
    citations: list[str]
    confidence: str = "medium"
    escalate: bool = False
    model: str = "mock"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    raw: dict = field(default_factory=dict)


class LLMClient(Protocol):
    async def generate(self, req: LLMRequest) -> LLMResponse: ...


class AzureOpenAIClient:  # pragma: no cover - requires Azure
    def __init__(self, endpoint: str | None = None, deployment: str | None = None) -> None:
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider
        from openai import AsyncAzureOpenAI
        self.deployment = deployment or os.getenv("AOAI_CHAT_DEPLOYMENT", "gpt-4o")
        self.client = AsyncAzureOpenAI(
            azure_endpoint=endpoint or os.environ["AZURE_OPENAI_ENDPOINT"], api_version="2024-10-21", max_retries=3,
            azure_ad_token_provider=get_bearer_token_provider(DefaultAzureCredential(),
                                                              "https://cognitiveservices.azure.com/.default"))

    async def generate(self, req: LLMRequest) -> LLMResponse:
        t0 = time.perf_counter()
        r = await self.client.chat.completions.create(
            model=self.deployment, temperature=0.1, max_tokens=500, seed=7,
            response_format={"type": "json_schema", "json_schema": RESPONSE_SCHEMA},
            messages=[{"role": "system", "content": SYSTEM},
                      {"role": "user", "content": render_user_turn(req.context, req.documents, req.tool_results,
                                                                   req.message, req.intent)}])
        data = json.loads(r.choices[0].message.content)
        return LLMResponse(data["answer"], data["citations"], data["confidence"], data["escalate"], r.model,
                           r.usage.prompt_tokens, r.usage.completion_tokens, (time.perf_counter() - t0) * 1000, data)


def _inr(x: float) -> str:
    """Indian digit grouping: 1500000 -> 15,00,000."""
    s = f"{x:.2f}".rstrip("0").rstrip(".") if x % 1 else f"{int(x)}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ",".join([head[max(i - 2, 0):i] for i in range(len(head), 0, -2)][::-1])
        whole = f"{head},{tail}"
    return whole + (f".{frac}" if frac else "")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


class MockLLM:
    """Grounded-by-construction extractive responder (offline stand-in)."""

    model = "mock-extractive-1.0"

    def _best_sentences(self, question: str, docs: list[dict], n: int = 2) -> tuple[list[str], list[str]]:
        q = set(tokens(question))
        scored = []
        for d in docs:
            head = set(tokens(d.get("section", "")))
            for s in _sentences(d["text"]):
                overlap = len(q & set(tokens(s)))
                if overlap:
                    scored.append((overlap + 0.5 * len(q & head), s, d["source"]))
        scored.sort(key=lambda t: -t[0])
        picked = scored[:n]
        return [s for _, s, _ in picked], sorted({src for *_, src in picked})

    async def generate(self, req: LLMRequest) -> LLMResponse:
        t0 = time.perf_counter()
        ctx, docs = req.context, req.documents
        ans, cites, conf, esc = "", [], "high", False
        if req.intent == "out_of_scope":
            ans, conf = ("I can help with InsureFlow policies, claims, payments and recommendations. "
                         "I'm not able to help with that request."), "high"
        elif req.intent == "claim_status":
            cc = ctx.get("claim_context", {})
            claims = cc.get("open_claims") or cc.get("recent_claims") or []
            if cc.get("status") == "unavailable":
                ans, conf, esc = "I can't reach the claims system right now. Please try again shortly.", "low", True
            elif not claims:
                ans = "You don't have any claims on record."
            else:
                parts = [f"Your {c['type']} claim {c['claim_number']} for INR {_inr(c['amount_claimed'])} is "
                         f"currently {c['status'].replace('_', ' ')}." for c in claims[:3]]
                expl, src = self._best_sentences(claims[0]["status"].replace("_", " ") + " means claim", docs, 1)
                ans = " ".join(parts + expl)
                cites = src
        elif req.intent == "premium_due":
            pc = ctx.get("payment_context", {})
            if pc.get("status") == "unavailable":
                ans, conf, esc = "I can't reach the payments system right now.", "low", True
            elif not pc.get("due_invoices"):
                ans = "You have no premiums due right now."
            else:
                parts = [f"INR {_inr(i['amount'])} is due on {i['due_date']} for policy {i['policy_number']}"
                         + (" and is overdue" if i.get("overdue") else "") + "." for i in pc["due_invoices"][:3]]
                if pc.get("overdue_count"):
                    expl, cites = self._best_sentences("grace period premium lapses", docs, 1)
                    parts += expl
                ans = " ".join(parts)
        elif req.intent == "recommend":
            recs = (req.tool_results or {}).get("recommendations", [])
            if not recs:
                ans, conf, esc = "I couldn't find a suitable product for your profile; an advisor can help.", "low", True
            else:
                r = recs[0]
                ans = (f"I recommend {r['policy_name']} with a sum insured of INR {_inr(r['recommended_sum_insured'])}"
                       f" at an estimated premium of INR {_inr(r['premium_estimate'])} per year. "
                       f"{r['rationale'][0]}.")
                if len(recs) > 1:
                    ans += f" You could also consider {recs[1]['policy_name']}."
                cites = sorted({x["source"] for x in recs[:2]})
        else:  # policy_question / faq / claim_guidance / risk_explain
            sents, src = self._best_sentences(req.message, docs, 2)
            if not sents:
                ans, conf, esc = ("I don't have that information in our policy documents. "
                                  "Would you like me to connect you with an agent?"), "low", True
            else:
                ans, cites = " ".join(sents), src
                conf = "high" if len(sents) == 2 else "medium"
        lat = (time.perf_counter() - t0) * 1000
        return LLMResponse(ans, cites, conf, esc, self.model,
                           prompt_tokens=len(render_user_turn(ctx, docs, req.tool_results, req.message, req.intent)) // 4,
                           completion_tokens=len(ans) // 4, latency_ms=lat)
