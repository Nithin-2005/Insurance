"""Policy Service entrypoint + event consumers.

Consumes:
  payment-events  insureflow.payment.completed.v1 -> activate policy / advance due date
  claim-events    insureflow.claim.approved.v1    -> increment claims_count (affects NCB)
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database
from insureflow_common.events import TOPIC_CLAIM, TOPIC_PAYMENT, Event
from insureflow_common.http import ServiceClient

from . import domain
from .api import router
from .models import Benefit, Policy, PolicyType, Outbox
from .seed import CATALOGUE

settings = ServiceSettings(service_name="policy-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def on_payment(evt: Event) -> None:
    if evt.type != "insureflow.payment.completed.v1" or not evt.data.get("policy_id"):
        return
    async with db.sessionmaker() as s:
        pol = await s.get(Policy, uuid.UUID(evt.data["policy_id"]))
        if pol and pol.status in {"pending_payment", "active", "lapsed"}:
            pol.status = "active"
            pol.next_due_date = domain.next_due(pol.next_due_date or date.today(), pol.premium_frequency)
            await s.commit()


async def on_claim(evt: Event) -> None:
    if evt.type != "insureflow.claim.approved.v1":
        return
    async with db.sessionmaker() as s:
        pol = await s.get(Policy, uuid.UUID(evt.data["policy_id"]))
        if pol:
            pol.claims_count += 1
            await s.commit()


async def seed() -> None:
    async with db.sessionmaker() as s:
        if (await s.execute(select(PolicyType.id).limit(1))).first():
            return
        for item in CATALOGUE:
            benefits = item.pop("benefits")
            s.add(PolicyType(**{k: (Decimal(str(v)) if isinstance(v, float) else v) for k, v in item.items()},
                             benefits=[Benefit(**b) for b in benefits]))
            item["benefits"] = benefits
        await s.commit()


async def startup(app) -> None:
    app.state.ai_client = ServiceClient(settings.ai_service_url, timeout=8.0, retries=0)
    app.state.bus.subscribe(TOPIC_PAYMENT, on_payment)
    app.state.bus.subscribe(TOPIC_CLAIM, on_claim)
    if settings.environment in {"local", "test", "dev"}:
        await seed()


app = create_app(settings, title="InsureFlow Policy Service", routers=[router], db=db, on_startup=startup, outbox_model=Outbox)
