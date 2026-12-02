from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, String, Table, Text,
                        Uuid)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, Timestamps, UUIDPk
from insureflow_common.events import OutboxMixin

user_roles = Table(
    "user_roles", Base.metadata,
    Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", Integer, ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True),
)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    description: Mapped[str | None] = mapped_column(String(200))


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('pending_kyc','active','suspended','closed')", name="status"),
    )
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(20))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    gender: Mapped[str | None] = mapped_column(String(20))
    occupation: Mapped[str | None] = mapped_column(String(80))
    city: Mapped[str | None] = mapped_column(String(80))
    state: Mapped[str | None] = mapped_column(String(80))
    country: Mapped[str] = mapped_column(String(2), default="IN")
    family_size: Mapped[int] = mapped_column(Integer, default=1)
    customer_type: Mapped[str] = mapped_column(String(20), default="individual")  # individual|corporate
    # Encrypted (FieldCipher) – special-category data, consent-gated
    annual_income_enc: Mapped[str | None] = mapped_column(Text)
    health_declaration_enc: Mapped[str | None] = mapped_column(Text)
    health_consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_profiling_consent: Mapped[bool] = mapped_column(Boolean, default=False)

    status: Mapped[str] = mapped_column(String(20), default="pending_kyc", index=True)
    kyc_status: Mapped[str] = mapped_column(String(20), default="not_submitted")
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_secret_enc: Mapped[str | None] = mapped_column(Text)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    roles: Mapped[list[Role]] = relationship(secondary=user_roles, lazy="selectin")
    kyc_documents: Mapped[list[KycDocument]] = relationship(back_populates="user", lazy="selectin")

    @property
    def role_names(self) -> list[str]:
        return [r.name for r in self.roles]


class KycDocument(UUIDPk, Timestamps, Base):
    __tablename__ = "kyc_documents"
    __table_args__ = (
        CheckConstraint("doc_type IN ('aadhaar','pan','passport','driving_license','cin')", name="doc_type"),
        CheckConstraint("status IN ('pending','verified','rejected')", name="status"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[str] = mapped_column(String(30))
    doc_number_index: Mapped[str] = mapped_column(String(64), index=True)   # HMAC blind index
    doc_number_last4: Mapped[str] = mapped_column(String(4))
    blob_uri: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    auto_check_score: Mapped[int | None] = mapped_column(Integer)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(String(300))
    user: Mapped[User] = relationship(back_populates="kyc_documents")


class RefreshToken(UUIDPk, Base):
    """Server-side refresh-token registry -> rotation + revocation (logout, suspend)."""
    __tablename__ = "refresh_tokens"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditLog(AuditMixin, Base):
    pass


class Outbox(OutboxMixin, Base):
    pass
