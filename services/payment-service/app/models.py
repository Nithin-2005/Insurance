from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Numeric, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, JSONType, Timestamps, UUIDPk, utcnow
from insureflow_common.events import OutboxMixin


class Invoice(UUIDPk, Timestamps, Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("status IN ('issued','paid','void','refunded')", name="status"),
        CheckConstraint("total = subtotal + tax", name="total_math"),
        CheckConstraint("subtotal >= 0 AND tax >= 0", name="non_negative"),
    )
    invoice_number: Mapped[str] = mapped_column(String(30), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    policy_number: Mapped[str | None] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(200))
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    tax: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    due_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(10), default="issued", index=True)
    line_items: Mapped[list] = mapped_column(JSONType, default=list)


class Payment(UUIDPk, Timestamps, Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("refunded_amount >= 0 AND refunded_amount <= amount", name="refund_le_amount"),
        CheckConstraint("status IN ('initiated','succeeded','failed','refunded','partially_refunded')", name="status"),
        CheckConstraint("method IN ('upi','card','netbanking','wallet','autodebit')", name="method"),
    )
    payment_ref: Mapped[str] = mapped_column(String(40), unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True)  # exactly-once charge
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    policy_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    refunded_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    method: Mapped[str] = mapped_column(String(12))
    gateway: Mapped[str] = mapped_column(String(30), default="mock")
    gateway_ref: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="initiated", index=True)
    failure_reason: Mapped[str | None] = mapped_column(String(200))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    invoice: Mapped[Invoice | None] = relationship(lazy="selectin")


class Transaction(UUIDPk, Base):
    """Append-only money-movement ledger (charges, refunds, claim payouts)."""
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("type IN ('charge','refund','payout')", name="type"),
        CheckConstraint("direction IN ('credit','debit')", name="direction"),
        CheckConstraint("amount > 0", name="amount_positive"),
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payments.id", ondelete="RESTRICT"), index=True)
    claim_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True, unique=True)  # one payout per claim
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    type: Mapped[str] = mapped_column(String(10))
    direction: Mapped[str] = mapped_column(String(6))   # from the insurer's perspective
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    gateway_ref: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="succeeded")
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class AuditLog(AuditMixin, Base):
    pass


class Outbox(OutboxMixin, Base):
    pass
