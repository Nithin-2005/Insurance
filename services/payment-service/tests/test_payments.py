import os
import uuid
from datetime import date

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_payment.db")  # CI integration job overrides with PostgreSQL

import pytest
from httpx import ASGITransport, AsyncClient

from app.gateway import MockGateway
from app.main import app, on_claim, on_policy
from insureflow_common.events import Event, InMemoryEventBus
from insureflow_common.security import issue_token

CUST, POL = uuid.uuid4(), uuid.uuid4()


def hdr(sub=CUST, roles=("customer",), mfa=False):
    return {"Authorization": f"Bearer {issue_token(sub, list(roles), mfa=mfa)[0]}"}


@pytest.fixture
async def client():
    await app.state.db.reset()
    app.state.gateway = MockGateway()
    app.state.bus = InMemoryEventBus()
    await on_policy(Event(type="insureflow.policy.created.v1", source="/t", data={
        "customer_id": str(CUST), "policy_id": str(POL), "policy_number": "IF-HEA-1", "amount": "11800.00",
        "due_date": str(date.today()), "product": "Health Shield"}))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _invoice(c):
    inv = (await c.get("/invoices", headers=hdr())).json()
    assert len(inv) == 1
    return inv[0]


async def test_invoice_gst_split_and_pdf(client):
    inv = await _invoice(client)
    assert inv["subtotal"] == "10000.00" and inv["tax"] == "1800.00"
    r = await client.get(f"/invoice/{inv['id']}?format=pdf", headers=hdr())
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert (await client.get(f"/invoice/{inv['id']}", headers=hdr(uuid.uuid4()))).status_code == 404


async def test_payment_idempotent_and_emits_event(client):
    inv = await _invoice(client)
    h = {**hdr(), "Idempotency-Key": "key-12345678"}
    body = {"invoice_id": inv["id"], "method": "upi", "payment_token": "tok_ok"}
    r1 = await client.post("/payment", json=body, headers=h)
    r2 = await client.post("/payment", json=body, headers=h)
    assert r1.status_code == 201 and r1.json()["status"] == "succeeded"
    assert r1.json()["id"] == r2.json()["id"]
    assert len((await client.get("/payments", headers=hdr())).json()) == 1
    # second key on already-paid invoice is rejected
    r3 = await client.post("/payment", json=body, headers={**hdr(), "Idempotency-Key": "other-key-1"})
    assert r3.status_code == 409


async def test_failed_payment(client):
    inv = await _invoice(client)
    r = await client.post("/payment", json={"invoice_id": inv["id"], "method": "card", "payment_token": "tok_fail"},
                          headers={**hdr(), "Idempotency-Key": "fail-key-01"})
    assert r.json()["status"] == "failed" and r.json()["failure_reason"] == "card_declined"


async def test_refund_limits_and_mfa(client):
    inv = await _invoice(client)
    pay = (await client.post("/payment", json={"invoice_id": inv["id"], "method": "upi", "payment_token": "tok_ok"},
                             headers={**hdr(), "Idempotency-Key": "key-abcdefgh"})).json()
    body = {"payment_id": pay["id"], "amount": "5000", "reason": "goodwill"}
    assert (await client.post("/refund", json=body, headers=hdr())).status_code == 403
    assert (await client.post("/refund", json=body, headers=hdr(uuid.uuid4(), ("admin",)))).status_code == 403
    admin = hdr(uuid.uuid4(), ("admin",), mfa=True)
    r = await client.post("/refund", json=body, headers=admin)
    assert r.json()["payment_status"] == "partially_refunded"
    over = await client.post("/refund", json={**body, "amount": "7000"}, headers=admin)
    assert over.status_code == 422


async def test_claim_payout_exactly_once(client):
    evt = Event(type="insureflow.claim.approved.v1", source="/t",
                data={"claim_id": str(uuid.uuid4()), "customer_id": str(CUST), "amount": "25000"})
    await on_claim(evt)
    await on_claim(evt)  # redelivery
    payouts = [e for _, e in app.state.bus.published if e.type == "insureflow.payment.payout_completed.v1"]
    assert len(payouts) == 1
