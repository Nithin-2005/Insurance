"""The context envelope contract.

Every LLM call receives exactly this structure (validated), so prompts are
reproducible, diffable and testable. `_meta` carries provenance, freshness,
token accounting and what was redacted/dropped - which the harness asserts on.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Intent = Literal["recommend", "claim_status", "premium_due", "policy_question", "faq", "claim_guidance",
                 "risk_explain", "out_of_scope"]
Purpose = Literal["chat", "recommendation", "risk", "fraud"]


class SectionMeta(BaseModel):
    source: str                      # e.g. "claims-service:/internal/customers/{id}/claims"
    fetched_at: datetime
    tokens: int = 0
    truncated: bool = False
    status: Literal["ok", "unavailable", "skipped"] = "ok"


class ContextMeta(BaseModel):
    context_version: str = "ctx-1.2"
    customer_id: str
    purpose: Purpose
    intent: Intent
    token_budget: int
    tokens_used: int = 0
    sections: dict[str, SectionMeta] = Field(default_factory=dict)
    redactions: int = 0
    dropped: list[str] = Field(default_factory=list)
    build_ms: float = 0.0


class ContextEnvelope(BaseModel):
    customer_profile: dict[str, Any] = Field(default_factory=dict)
    current_request: dict[str, Any] = Field(default_factory=dict)
    policy_context: dict[str, Any] = Field(default_factory=dict)
    claim_context: dict[str, Any] = Field(default_factory=dict)
    payment_context: dict[str, Any] = Field(default_factory=dict)
    meta: ContextMeta = Field(alias="_meta")

    model_config = {"populate_by_name": True}

    def llm_view(self) -> dict:
        """What the model sees (meta stripped - the model doesn't need plumbing)."""
        return self.model_dump(exclude={"meta"})


REQUIRED_SECTIONS = ("customer_profile", "current_request", "policy_context", "claim_context", "payment_context")
