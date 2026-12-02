import os
import uuid

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_notif.db")  # CI integration job overrides with PostgreSQL

import pytest
from httpx import ASGITransport, AsyncClient

from app.core import ConsoleProvider, SendResult, mask, render
from app.main import app, handle, seed_templates
from insureflow_common.events import Event
from insureflow_common.security import issue_token

CUST = uuid.uuid4()


def hdr(sub=CUST, roles=("customer",), mfa=False):
    return {"Authorization": f"Bearer {issue_token(sub, list(roles), mfa=mfa)[0]}"}


class FakeUsers:
    async def get_json(self, url, **_):
        return {"email": "asha@example.com", "phone": "+919876543210"}


class FlakyProvider(ConsoleProvider):
    def __init__(self):
        self.calls = 0

    async def send_email(self, to, subject, body):
        self.calls += 1
        return SendResult(False, error="timeout") if self.calls < 2 else SendResult(True, "ok")


@pytest.fixture
async def client():
    await app.state.db.reset()
    await seed_templates()
    app.state.provider = ConsoleProvider()
    app.state.user_client = FakeUsers()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


def test_render_escapes_html_and_masks():
    assert render("<p>{{name}}</p>", {"name": "<script>"}, escape=True) == "<p>&lt;script&gt;</p>"
    assert render("{{ missing }}x", {}, escape=False) == "x"
    assert mask("asha@example.com") == "a***@example.com"
    assert mask("+919876543210").endswith("3210") and "9876" not in mask("+919876543210")


async def test_event_fanout_is_idempotent(client):
    evt = Event(type="insureflow.claim.approved.v1", source="/t",
                data={"customer_id": str(CUST), "claim_number": "CLM-1", "amount": "25000"})
    await handle(evt)
    await handle(evt)  # redelivered
    hist = (await client.get("/notification-history", headers=hdr())).json()
    assert sorted(n["channel"] for n in hist) == ["email", "sms"]
    assert all(n["status"] == "sent" for n in hist)


async def test_direct_send_requires_staff_and_retries(client):
    body = {"to": "x@example.com", "template_code": "payment_failed", "variables": {"reason": "declined"}}
    assert (await client.post("/notify/email", json=body, headers=hdr())).status_code == 403
    app.state.provider = FlakyProvider()
    r = await client.post("/notify/email", json=body, headers=hdr(uuid.uuid4(), ("service",)))
    assert r.status_code == 202 and r.json()["attempts"] == 2 and r.json()["status"] == "sent"
    r = await client.post("/notify/sms", json={"to": "12345", "body": "hi"}, headers=hdr(uuid.uuid4(), ("service",)))
    assert r.status_code == 422
