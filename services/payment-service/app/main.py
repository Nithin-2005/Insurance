"""Payment Service + choreography consumers.

policy-events:  created/renewed  -> issue invoice
                cancelled        -> automatic pro-rata refund of latest settled payment
claim-events:   approved         -> claim payout (exactly once per claim: UNIQUE(transactions.claim_id))
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database
from insureflow_common.events import TOPIC_CLAIM, TOPIC_PAYMENT, TOPIC_POLICY, Event, relay_outbox, stage_event

from .api import _evt, build_invoice, do_refund, router
from .gateway import MockGateway
from .models import Outbox, Payment, Transaction

settings = ServiceSettings(service_name="payment-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def on_policy(evt: Event) -> None:
    d = evt.data
    async with db.sessionmaker() as s:
        if evt.type in {"insureflow.policy.created.v1", "insureflow.policy.renewed.v1"}:
            s.add(build_invoice(uuid.UUID(d["customer_id"]), uuid.UUID(d["policy_id"]), d.get("policy_number"),
                                Decimal(d["amount"]), date.fromisoformat(d["due_date"]),
                                f"Premium - {d.get('product', 'policy')} {'renewal' if 'renewed' in evt.type else ''}".strip()))
        elif evt.type == "insureflow.policy.cancelled.v1" and Decimal(d.get("refund_amount", "0")) > 0:
            pay = (await s.execute(select(Payment).where(Payment.policy_id == uuid.UUID(d["policy_id"]),
                                                         Payment.status == "succeeded")
                                   .order_by(Payment.paid_at.desc()).limit(1))).scalar_one_or_none()
            if pay:
                amt = min(Decimal(d["refund_amount"]), pay.amount - pay.refunded_amount)
                await do_refund(s, app.state, pay, amt, f"Policy cancellation: {d.get('reason')}", None)
        await s.commit()
        await relay_outbox(s, Outbox, app.state.bus)


async def on_claim(evt: Event) -> None:
    if evt.type != "insureflow.claim.approved.v1":
        return
    d = evt.data
    async with db.sessionmaker() as s:
        if (await s.execute(select(Transaction.id).where(Transaction.claim_id == uuid.UUID(d["claim_id"])))).first():
            return  # idempotent consumer
        res = await app.state.gateway.payout(d["customer_id"], Decimal(d["amount"]))
        s.add(Transaction(claim_id=uuid.UUID(d["claim_id"]), customer_id=uuid.UUID(d["customer_id"]),
                          type="payout", direction="debit", amount=Decimal(d["amount"]), gateway_ref=res.ref))
        stage_event(s, Outbox, TOPIC_PAYMENT, _evt("payout_completed", uuid.UUID(d["claim_id"]),
                                                   claim_id=d["claim_id"], customer_id=d["customer_id"],
                                                   amount=d["amount"], transaction_ref=res.ref))
        await s.commit()
        await relay_outbox(s, Outbox, app.state.bus)


async def startup(app) -> None:
    app.state.gateway = MockGateway()
    app.state.bus.subscribe(TOPIC_POLICY, on_policy)
    app.state.bus.subscribe(TOPIC_CLAIM, on_claim)


app = create_app(settings, title="InsureFlow Payment Service", routers=[router], db=db, on_startup=startup, outbox_model=Outbox)
