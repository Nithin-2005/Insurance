"""Conversational assistant orchestration (the RAG + Context Engineering pipeline).

 message ─► input guard ─► intent ─► ContextBuilder ─► tools (reco/risk) ─► hybrid retrieval
         ─► prompt assembly ─► LLM (structured output) ─► output guard ─► response (+ telemetry)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import guardrails as g
from .context.builder import ContextBuilder
from .context.intent import classify
from .engines import recommendation, risk
from .llm.client import LLMClient, LLMRequest
from .llm.prompts import PROMPT_VERSION
from .rag.retriever import Retriever

KB_FOR_INTENT = {
    "claim_status": ["claims_rules"], "claim_guidance": ["claims_rules", "faq"],
    "premium_due": ["faq"], "policy_question": ["policy", "faq"], "faq": ["faq", "policy", "claims_rules"],
    "recommend": ["policy"], "risk_explain": ["risk"], "out_of_scope": [],
}


@dataclass
class ChatResult:
    answer: str
    citations: list[str]
    intent: str
    confidence: str
    escalate: bool
    guardrails: dict
    context_meta: dict
    retrieved: list[dict]
    tool_results: dict | None
    latency_ms: float
    stage_ms: dict = field(default_factory=dict)
    model: str = ""
    prompt_version: str = PROMPT_VERSION
    tokens: dict = field(default_factory=dict)
    context: dict = field(default_factory=dict)


class Assistant:
    def __init__(self, builder: ContextBuilder, retriever: Retriever, llm: LLMClient) -> None:
        self.builder, self.retriever, self.llm = builder, retriever, llm

    async def recommend(self, customer_id: str, overrides: dict | None = None) -> dict:
        env = await self.builder.build(customer_id, purpose="recommendation", intent="recommend",
                                       request={"action": "recommend"})
        prof = env.customer_profile
        inp = {"age": prof.get("age"), "income": prof.get("annual_income"), "family_size": prof.get("family_size", 1),
               "location": prof.get("city"), "occupation": prof.get("occupation"),
               "customer_type": prof.get("customer_type", "individual"), "health": prof.get("health"),
               "claims": env.claim_context.get("recent_claims"), "payments": env.payment_context or None,
               **(overrides or {})}
        held = set(env.policy_context.get("categories_held", []))
        return {**recommendation.recommend(inp, existing_categories=held), "context_meta": env.meta.model_dump(mode="json")}

    async def risk(self, customer_id: str) -> dict:
        env = await self.builder.build(customer_id, purpose="risk", intent="risk_explain", request={"action": "risk"})
        p = env.customer_profile
        return {**risk.score({"age": p.get("age"), "health": p.get("health"), "occupation": p.get("occupation"),
                              "city": p.get("city"), "state": p.get("state"),
                              "claims": env.claim_context.get("recent_claims"),
                              "payments": env.payment_context if env.payment_context.get("status") != "unavailable"
                              else None}).as_dict(),
                "context_meta": env.meta.model_dump(mode="json")}

    async def chat(self, customer_id: str, message: str) -> ChatResult:
        t0 = time.perf_counter()
        stages: dict[str, float] = {}
        violations = g.check_input(message)
        if violations:
            return ChatResult(g.INJECTION_REPLY, [], "blocked", "high", False,
                              {"passed": False, "violations": violations}, {}, [], None,
                              round((time.perf_counter() - t0) * 1000, 2))
        intent = classify(message)
        t = time.perf_counter()
        env = await self.builder.build(customer_id, purpose="chat", intent=intent,
                                       request={"message": message, "intent": intent})
        stages["context_ms"] = round((time.perf_counter() - t) * 1000, 2)
        tool_results = None
        if intent == "recommend":
            reco = await self.recommend(customer_id)
            tool_results = {"recommendations": reco["recommendations"], "risk_band": reco["risk"]["risk_band"]}
        t = time.perf_counter()
        docs = []
        if KB_FOR_INTENT[intent]:
            query = message if intent != "claim_status" else f"{message} claim statuses"
            hits = await self.retriever.search(query, k=4, kb=KB_FOR_INTENT[intent])
            docs = [{"source": h.chunk.source, "section": h.chunk.section, "text": h.chunk.text,
                     "score": h.score, "id": h.chunk.id} for h in hits]
        stages["retrieval_ms"] = round((time.perf_counter() - t) * 1000, 2)
        t = time.perf_counter()
        ctx = env.llm_view()
        resp = await self.llm.generate(LLMRequest(intent, message, ctx, docs, tool_results))
        stages["llm_ms"] = round((time.perf_counter() - t) * 1000, 2)
        report = g.check_output(resp.answer, resp.citations, context=ctx, documents=docs,
                                tool_results=tool_results, intent=intent)
        answer, escalate = resp.answer, resp.escalate
        if not report.passed and any(v in report.violations for v in
                                     ("hallucinated_product", "ungrounded_number", "pii_leak")):
            answer, escalate = g.SAFE_FALLBACK, True  # block, don't just log
        return ChatResult(answer, resp.citations, intent, resp.confidence, escalate, report.as_dict(),
                          env.meta.model_dump(mode="json"), docs, tool_results,
                          round((time.perf_counter() - t0) * 1000, 2), stages, resp.model,
                          tokens={"prompt": resp.prompt_tokens, "completion": resp.completion_tokens}, context=ctx)
