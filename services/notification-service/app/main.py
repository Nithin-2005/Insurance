"""Notification Service: subscribes to every domain topic and fans out email/SMS.

Contact details are fetched from user-service on demand (never copied into
events beyond what's required), keeping PII ownership with user-service.
"""
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database
from insureflow_common.events import TOPIC_CLAIM, TOPIC_PAYMENT, TOPIC_POLICY, TOPIC_USER, Event
from insureflow_common.http import ServiceClient

from .api import dispatch, router
from .core import DEFAULT_TEMPLATES, ROUTES, ConsoleProvider, render
from .models import Notification, Template

log = logging.getLogger(__name__)
settings = ServiceSettings(service_name="notification-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def handle(evt: Event) -> None:
    route = ROUTES.get(evt.type)
    if not route:
        return
    code, channels, category = route
    data = dict(evt.data)
    recipient = data.get("customer_id") or evt.subject
    contact = {"email": data.get("email"), "phone": data.get("phone")}
    if not contact["email"] and recipient:
        try:
            contact = await app.state.user_client.get_json(f"/internal/users/{recipient}/contact")
        except Exception:
            log.warning("contact lookup failed", extra={"event_type": evt.type})
            return  # message is abandoned -> Service Bus redelivers -> DLQ after max attempts
    if "approved" in data and isinstance(data["approved"], bool):
        data["approved"] = "approved" if data["approved"] else "not approved"
    async with db.sessionmaker() as s:
        for ch in channels:
            dest = contact.get("email") if ch == "email" else contact.get("phone")
            if not dest:
                continue
            if (await s.execute(select(Notification.id).where(Notification.source_event_id == evt.id,
                                                              Notification.channel == ch))).first():
                continue  # duplicate delivery
            t = (await s.execute(select(Template).where(Template.code == code, Template.channel == ch))).scalar_one_or_none()
            if t is None:
                continue
            try:
                await dispatch(s, app.state.provider, channel=ch, to=dest,
                               recipient_id=uuid.UUID(recipient) if recipient else None,
                               subject=render(t.subject or "", data, escape=False),
                               body=render(t.body, data, escape=ch == "email"),
                               template_code=code, category=category, event_id=evt.id)
                await s.commit()
            except IntegrityError:
                await s.rollback()


async def seed_templates() -> None:
    async with db.sessionmaker() as s:
        if (await s.execute(select(Template.id).limit(1))).first():
            return
        s.add_all(Template(code=c, channel=ch, subject=sub, body=b) for c, ch, sub, b in DEFAULT_TEMPLATES)
        await s.commit()


async def startup(app) -> None:
    app.state.provider = ConsoleProvider()
    app.state.user_client = ServiceClient(settings.user_service_url)
    for topic in (TOPIC_USER, TOPIC_POLICY, TOPIC_CLAIM, TOPIC_PAYMENT):
        app.state.bus.subscribe(topic, handle)
    await seed_templates()


app = create_app(settings, title="InsureFlow Notification Service", routers=[router], db=db, on_startup=startup)
