"""Domain events (CloudEvents 1.0 envelope) over Azure Service Bus.

Reliability: services write events to a local `outbox` table in the same DB
transaction as the state change, and a relay publishes them. That gives
at-least-once delivery without distributed transactions; consumers are
idempotent on `event.id`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, Field
from sqlalchemy import DateTime, String, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from .db import JSONType, UUIDPk, utcnow

log = logging.getLogger(__name__)

# Topic names on the Service Bus namespace
TOPIC_USER = "user-events"
TOPIC_POLICY = "policy-events"
TOPIC_CLAIM = "claim-events"
TOPIC_PAYMENT = "payment-events"


class Event(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    specversion: str = "1.0"
    type: str                     # e.g. "insureflow.claim.submitted.v1"
    source: str                   # e.g. "/claims-service"
    subject: str | None = None    # aggregate id
    time: datetime = Field(default_factory=utcnow)
    correlation_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


Handler = Callable[[Event], Awaitable[None]]


class EventBus(Protocol):
    async def publish(self, topic: str, event: Event) -> None: ...
    def subscribe(self, topic: str, handler: Handler) -> None: ...


class InMemoryEventBus:
    """Used for local dev and tests; same contract as Service Bus."""

    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self.published: list[tuple[str, Event]] = []

    async def publish(self, topic: str, event: Event) -> None:
        self.published.append((topic, event))
        for h in self._subs.get(topic, []):
            try:
                await h(event)
            except Exception:  # isolate consumer failures
                log.exception("handler failed", extra={"event_type": event.type})

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._subs[topic].append(handler)


class ServiceBusEventBus:  # pragma: no cover - requires Azure
    """Azure Service Bus topics/subscriptions. Auth via Workload Identity (no keys)."""

    def __init__(self, subscription: str, *, namespace: str | None = None, connection_string: str | None = None) -> None:
        from azure.servicebus.aio import ServiceBusClient

        if connection_string:  # local Service Bus emulator
            self._client = ServiceBusClient.from_connection_string(connection_string)
        else:                  # AKS: Workload Identity, no secrets
            from azure.identity.aio import DefaultAzureCredential
            self._client = ServiceBusClient(f"{namespace}.servicebus.windows.net", DefaultAzureCredential())
        self._subscription = subscription
        self._tasks: list[asyncio.Task] = []

    async def publish(self, topic: str, event: Event) -> None:
        from azure.servicebus import ServiceBusMessage

        async with self._client.get_topic_sender(topic) as sender:
            await sender.send_messages(ServiceBusMessage(
                event.model_dump_json(), message_id=str(event.id), subject=event.type,
                correlation_id=event.correlation_id, content_type="application/cloudevents+json"))

    def subscribe(self, topic: str, handler: Handler) -> None:
        async def _pump() -> None:
            async with self._client.get_subscription_receiver(topic, self._subscription) as rx:
                async for msg in rx:
                    try:
                        await handler(Event.model_validate_json(str(msg)))
                        await rx.complete_message(msg)
                    except Exception:
                        log.exception("dead-lettering after handler failure")
                        await rx.abandon_message(msg)  # retried, then DLQ after MaxDeliveryCount
        self._tasks.append(asyncio.create_task(_pump()))


class OutboxMixin(UUIDPk):
    """Mix into a service's Base to get its own `outbox` table."""

    __tablename__ = "outbox"
    topic: Mapped[str] = mapped_column(String(80))
    event_type: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def stage_event(session: AsyncSession, outbox_cls: type, topic: str, event: Event) -> None:
    """Persist event in the caller's transaction (transactional outbox)."""
    session.add(outbox_cls(topic=topic, event_type=event.type, payload=json.loads(event.model_dump_json())))


async def relay_outbox(session: AsyncSession, outbox_cls: type, bus: EventBus, batch: int = 100) -> int:
    rows = (await session.execute(
        select(outbox_cls).where(outbox_cls.published_at.is_(None)).order_by(outbox_cls.created_at).limit(batch)
    )).scalars().all()
    for row in rows:
        await bus.publish(row.topic, Event.model_validate(row.payload))
        row.published_at = utcnow()
    await session.commit()
    return len(rows)
