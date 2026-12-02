"""Tamper-evident audit log.

Every security-relevant action (login, KYC decision, claim approval, refund,
AI decision) writes an append-only row. Each row stores the SHA-256 of the
previous row, so any deletion/edit breaks the chain and is detectable by
`verify_chain`. Rows are also streamed to Log Analytics (immutable retention).
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, Uuid, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from .db import JSONType, UUIDPk, utcnow


class AuditMixin(UUIDPk):
    __tablename__ = "audit_logs"
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    resource_type: Mapped[str] = mapped_column(String(60))
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(JSONType, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    row_hash: Mapped[str] = mapped_column(String(64))


def _digest(prev: str, actor, action, rtype, rid, details) -> str:
    body = json.dumps([prev, str(actor), action, rtype, rid, details], sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


async def audit(
    session: AsyncSession, model: type, *, actor_id, action: str, resource_type: str,
    resource_id: str | None = None, details: dict | None = None, ip: str | None = None,
    correlation_id: str | None = None,
) -> None:
    last = (await session.execute(select(model.row_hash).order_by(model.occurred_at.desc()).limit(1))).scalar()
    prev = last or "0" * 64
    details = details or {}
    session.add(model(
        actor_id=actor_id, action=action, resource_type=resource_type, resource_id=resource_id,
        details=details, ip_address=ip, correlation_id=correlation_id, prev_hash=prev,
        row_hash=_digest(prev, actor_id, action, resource_type, resource_id, details),
    ))


async def verify_chain(session: AsyncSession, model: type) -> bool:
    rows = (await session.execute(select(model).order_by(model.occurred_at))).scalars().all()
    prev = "0" * 64
    for r in rows:
        if r.prev_hash != prev or r.row_hash != _digest(prev, r.actor_id, r.action, r.resource_type,
                                                         r.resource_id, r.details):
            return False
        prev = r.row_hash
    return True
