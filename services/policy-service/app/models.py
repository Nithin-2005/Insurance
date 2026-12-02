from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text,
                        UniqueConstraint, Uuid)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, JSONType, Timestamps, UUIDPk
from insureflow_common.events import OutboxMixin

CATEGORIES = ("health", "life", "motor", "home", "travel", "group_health")


class PolicyType(UUIDPk, Timestamps, Base):
    """Product catalogue entry (what admins create/update/delete)."""
    __tablename__ = "policy_types"
    __table_args__ = (
        CheckConstraint(f"category IN {CATEGORIES}", name="category"),
        CheckConstraint("min_age >= 0 AND max_age >= min_age", name="age_range"),
        CheckConstraint("min_sum_insured > 0 AND max_sum_insured >= min_sum_insured", name="si_range"),
    )
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(20), index=True)
    description: Mapped[str] = mapped_column(Text)
    rate_per_thousand: Mapped[Decimal] = mapped_column(Numeric(8, 4))  # annual premium per 1,000 SI
    min_age: Mapped[int] = mapped_column(Integer, default=18)
    max_age: Mapped[int] = mapped_column(Integer, default=65)
    min_sum_insured: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    max_sum_insured: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    term_months: Mapped[int] = mapped_column(Integer, default=12)
    max_members: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    benefits: Mapped[list[Benefit]] = relationship(back_populates="policy_type", lazy="selectin",
                                                   cascade="all, delete-orphan")


class Benefit(UUIDPk, Base):
    __tablename__ = "benefits"
    __table_args__ = (UniqueConstraint("policy_type_id", "name"),)
    policy_type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policy_types.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    coverage_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    waiting_period_days: Mapped[int] = mapped_column(Integer, default=0)
    policy_type: Mapped[PolicyType] = relationship(back_populates="benefits")


class Policy(UUIDPk, Timestamps, Base):
    """A customer's purchased contract."""
    __tablename__ = "policies"
    __table_args__ = (
        CheckConstraint("status IN ('pending_payment','active','lapsed','cancelled','expired')", name="status"),
        CheckConstraint("premium_frequency IN ('monthly','quarterly','annual')", name="frequency"),
        CheckConstraint("end_date > start_date", name="dates"),
        CheckConstraint("sum_insured > 0 AND premium_amount > 0", name="amounts"),
    )
    policy_number: Mapped[str] = mapped_column(String(30), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)  # owned by user-service (no cross-DB FK)
    policy_type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("policy_types.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending_payment", index=True)
    sum_insured: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    premium_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # per instalment
    annual_premium: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    premium_frequency: Mapped[str] = mapped_column(String(10), default="annual")
    next_due_date: Mapped[date | None] = mapped_column(Date, index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date, index=True)
    renewal_count: Mapped[int] = mapped_column(Integer, default=0)
    claims_count: Mapped[int] = mapped_column(Integer, default=0)
    risk_score: Mapped[int | None] = mapped_column(Integer)
    insured_members: Mapped[list] = mapped_column(JSONType, default=list)
    nominee: Mapped[dict | None] = mapped_column(JSONType)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(String(300))
    version: Mapped[int] = mapped_column(Integer, default=1)
    policy_type: Mapped[PolicyType] = relationship(lazy="selectin")

    __mapper_args__ = {"version_id_col": version}  # optimistic locking on concurrent renew/cancel


class AuditLog(AuditMixin, Base):
    pass


class Outbox(OutboxMixin, Base):
    pass
