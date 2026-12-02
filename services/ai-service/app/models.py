from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, JSONType, Timestamps, UUIDPk, utcnow


class Recommendation(UUIDPk, Base):
    __tablename__ = "recommendations"
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    input_snapshot: Mapped[dict] = mapped_column(JSONType)       # features used (for reproducibility)
    output: Mapped[dict] = mapped_column(JSONType)               # ranked list
    top_policy_code: Mapped[str | None] = mapped_column(String(40), index=True)
    model_version: Mapped[str] = mapped_column(String(40))
    feedback: Mapped[str | None] = mapped_column(String(20))     # accepted|dismissed|purchased
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class RiskAnalysis(UUIDPk, Base):
    __tablename__ = "risk_analysis"
    __table_args__ = (
        CheckConstraint("subject_type IN ('customer','claim')", name="subject_type"),
        CheckConstraint("score >= 0 AND score <= 100", name="score_range"),
    )
    subject_type: Mapped[str] = mapped_column(String(10))        # customer risk or claim fraud
    subject_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    score: Mapped[float] = mapped_column(Float)                  # risk 0-100 / fraud prob*100
    band: Mapped[str] = mapped_column(String(10), index=True)
    confidence: Mapped[float | None] = mapped_column(Float)
    factors: Mapped[list] = mapped_column(JSONType, default=list)
    model_version: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AIConversation(UUIDPk, Timestamps, Base):
    __tablename__ = "ai_conversations"
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    channel: Mapped[str] = mapped_column(String(20), default="web")
    status: Mapped[str] = mapped_column(String(20), default="open")   # open|escalated|closed
    messages: Mapped[list[AIMessage]] = relationship(back_populates="conversation", lazy="selectin",
                                                     order_by="AIMessage.created_at", cascade="all, delete-orphan")


class AIMessage(UUIDPk, Base):
    __tablename__ = "ai_messages"
    __table_args__ = (CheckConstraint("role IN ('user','assistant')", name="role"),)
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    intent: Mapped[str | None] = mapped_column(String(30), index=True)
    citations: Mapped[list] = mapped_column(JSONType, default=list)
    guardrails: Mapped[dict] = mapped_column(JSONType, default=dict)
    context_meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    groundedness: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[float | None] = mapped_column(Float)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str | None] = mapped_column(String(60))
    prompt_version: Mapped[str | None] = mapped_column(String(30))
    feedback: Mapped[int | None] = mapped_column(Integer)  # +1 / -1 thumbs
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    conversation: Mapped[AIConversation] = relationship(back_populates="messages")


class EvalRun(UUIDPk, Base):
    """Harness results persisted for the Admin 'AI Monitoring' + 'Harness Dashboard' pages."""
    __tablename__ = "ai_eval_runs"
    run_label: Mapped[str] = mapped_column(String(80))
    git_sha: Mapped[str | None] = mapped_column(String(40))
    passed: Mapped[bool] = mapped_column()
    metrics: Mapped[dict] = mapped_column(JSONType)
    failures: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuditLog(AuditMixin, Base):
    pass
