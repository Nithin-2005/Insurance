from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, JSONType, Timestamps, UUIDPk, utcnow
from insureflow_common.events import OutboxMixin

STATUSES = ("submitted", "under_review", "investigation", "approved", "rejected", "paid", "withdrawn")


class Claim(UUIDPk, Timestamps, Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES}", name="status"),
        CheckConstraint("claim_type IN ('hospitalisation','accident','death','theft','fire','flood',"
                        "'vehicle_damage','travel_medical','other')", name="claim_type"),
        CheckConstraint("amount_claimed > 0", name="amount_positive"),
        CheckConstraint("amount_approved IS NULL OR amount_approved <= amount_claimed", name="approved_le_claimed"),
        CheckConstraint("fraud_score IS NULL OR (fraud_score >= 0 AND fraud_score <= 1)", name="fraud_range"),
    )
    claim_number: Mapped[str] = mapped_column(String(30), unique=True)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)      # policy-service aggregate
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)    # user-service aggregate
    claim_type: Mapped[str] = mapped_column(String(30))
    incident_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    amount_claimed: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    amount_approved: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)
    fraud_score: Mapped[float | None] = mapped_column()
    fraud_band: Mapped[str | None] = mapped_column(String(10), index=True)  # low|medium|high
    ai_validation: Mapped[dict] = mapped_column(JSONType, default=dict)     # checks, reasons, model version
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    decision_reason: Mapped[str | None] = mapped_column(String(500))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1)
    documents: Mapped[list[ClaimDocument]] = relationship(back_populates="claim", lazy="selectin",
                                                          cascade="all, delete-orphan")
    events: Mapped[list[ClaimEvent]] = relationship(back_populates="claim", lazy="selectin",
                                                    order_by="ClaimEvent.created_at", cascade="all, delete-orphan")
    __mapper_args__ = {"version_id_col": version}


class ClaimDocument(UUIDPk, Base):
    __tablename__ = "claim_documents"
    __table_args__ = (
        CheckConstraint("size_bytes > 0 AND size_bytes <= 10485760", name="size_limit"),
        CheckConstraint("scan_status IN ('pending','clean','infected')", name="scan_status"),
    )
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(40))
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)  # duplicate-evidence detection
    blob_uri: Mapped[str] = mapped_column(String(500))
    scan_status: Mapped[str] = mapped_column(String(10), default="pending")
    extracted: Mapped[dict] = mapped_column(JSONType, default=dict)  # Document Intelligence output
    uploaded_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claim: Mapped[Claim] = relationship(back_populates="documents")


class ClaimEvent(UUIDPk, Base):
    """Immutable status-history timeline shown in 'Track Claim'."""
    __tablename__ = "claim_events"
    claim_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    actor_type: Mapped[str] = mapped_column(String(20), default="user")  # user|staff|system|ai
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claim: Mapped[Claim] = relationship(back_populates="events")


class AuditLog(AuditMixin, Base):
    pass


class Outbox(OutboxMixin, Base):
    pass
