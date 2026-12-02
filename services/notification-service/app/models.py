from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from insureflow_common.audit import AuditMixin
from insureflow_common.db import Base, JSONType, Timestamps, UUIDPk


class Template(UUIDPk, Timestamps, Base):
    __tablename__ = "templates"
    __table_args__ = (UniqueConstraint("code", "channel", "locale"),
                      CheckConstraint("channel IN ('email','sms')", name="channel"))
    code: Mapped[str] = mapped_column(String(60), index=True)
    channel: Mapped[str] = mapped_column(String(10))
    locale: Mapped[str] = mapped_column(String(10), default="en-IN")
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Notification(UUIDPk, Timestamps, Base):
    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("source_event_id", "channel"),  # idempotent event consumption
        CheckConstraint("status IN ('queued','sent','failed','suppressed')", name="status"),
        CheckConstraint("channel IN ('email','sms')", name="channel"),
    )
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    channel: Mapped[str] = mapped_column(String(10))
    destination_masked: Mapped[str] = mapped_column(String(120))   # a***@x.com / +91******1234
    template_code: Mapped[str | None] = mapped_column(String(60))
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(30), default="transactional", index=True)
    status: Mapped[str] = mapped_column(String(10), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(String(300))
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(AuditMixin, Base):
    pass
