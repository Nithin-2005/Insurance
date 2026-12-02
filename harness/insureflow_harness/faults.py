"""Fault injection for detector self-tests ('who evaluates the evaluator?').

Wraps the real LLM and corrupts a known fraction of answers with the kinds of
hallucination we care about. The harness then measures whether the guardrail /
evaluator catches them -> 'hallucination detector recall'."""
from __future__ import annotations

import random
import re

from app.llm.client import LLMRequest, LLMResponse

FAKE_PRODUCTS = ["Platinum Ultra Shield", "Wellness Max Cover", "Diamond Family Protect"]


class FaultInjectingLLM:
    def __init__(self, inner, rate: float = 0.5, seed: int = 3) -> None:
        self.inner, self.rate, self.rng = inner, rate, random.Random(seed)
        self.last: str | None = None          # fault kind injected on the most recent call

    async def generate(self, req: LLMRequest) -> LLMResponse:
        r = await self.inner.generate(req)
        self.last = None
        if req.intent in {"out_of_scope"} or self.rng.random() > self.rate:
            return r
        kind = self.rng.choice(["fake_product", "wrong_number", "fake_citation"])
        if kind == "fake_product":
            r.answer += f" You may also like our {self.rng.choice(FAKE_PRODUCTS)} plan."
        elif kind == "wrong_number":
            if re.search(r"\d", r.answer):
                r.answer = re.sub(r"\d[\d,]*", lambda m: str(int(m.group().replace(",", "")) + 7919), r.answer, count=1)
            else:
                r.answer += " This benefit is capped at INR 4,44,444."
        else:
            r.citations = [*r.citations, "policy_kb/imaginary_policy.md"]
        self.last = kind
        return r
