import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_policy.db")  # CI integration job overrides with PostgreSQL

import pytest
from httpx import ASGITransport, AsyncClient

from app import domain
from app.main import app, on_payment, seed
from insureflow_common.events import Event
from insureflow_common.security import issue_token

CUST = uuid.uuid4()


def hdr(sub=CUST, roles=("customer",), mfa=False):
    return {"Authorization": f"Bearer {issue_token(sub, list(roles), mfa=mfa)[0]}"}


@pytest.fixture
async def client():
    await app.state.db.reset()
    await seed()
    from insureflow_common.http import ServiceClient
    app.state.ai_client = ServiceClient("http://127.0.0.1:9", timeout=0.3, retries=0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


# ---------- pure pricing rules
def test_age_and_risk_factors_monotonic():
    assert domain.age_factor(25, "health") < domain.age_factor(50, "health") < domain.age_factor(70, "health")
    assert domain.age_factor(70, "motor") == 1
    assert domain.risk_loading(95) == Decimal("1.6")  # capped


def test_quote_family_and_frequency():
    single = domain.quote(Decimal("12"), Decimal("500000"), age=30, category="health", members=1,
                          frequency="annual", risk_score=None)
    family = domain.quote(Decimal("12"), Decimal("500000"), age=30, category="health", members=4,
                          frequency="annual", risk_score=None)
    monthly = domain.quote(Decimal("12"), Decimal("500000"), age=30, category="health", members=1,
                           frequency="monthly", risk_score=None)
    assert family["annual_premium"] > single["annual_premium"]
    assert monthly["annual_premium"] > single["annual_premium"]


def test_refund_rules():
    start = date.today() - timedelta(days=5)
    assert domain.prorated_refund(Decimal("1000"), start, start + timedelta(days=365), date.today(), True) == 1000
    start = date.today() - timedelta(days=200)
    r = domain.prorated_refund(Decimal("1000"), start, start + timedelta(days=365), date.today(), True)
    assert 0 < r < 500
    assert domain.prorated_refund(Decimal("1000"), start, start + timedelta(days=365), date.today(), False) == 0


# ---------- API
async def test_buy_view_pay_cancel(client):
    r = await client.post("/policies", headers=hdr(), json={
        "policy_type_code": "FAMILY_FLOATER", "sum_insured": "1000000", "age": 34,
        "insured_members": [{"name": "A", "relation": "self", "age": 34},
                            {"name": "B", "relation": "spouse", "age": 32},
                            {"name": "C", "relation": "child", "age": 4}]})
    assert r.status_code == 201, r.text
    pol = r.json()
    assert pol["status"] == "pending_payment"
    await on_payment(Event(type="insureflow.payment.completed.v1", source="/t", data={"policy_id": pol["id"]}))
    got = (await client.get(f"/policy/{pol['id']}", headers=hdr())).json()
    assert got["status"] == "active"
    # another customer cannot see it (BOLA)
    assert (await client.get(f"/policy/{pol['id']}", headers=hdr(uuid.uuid4()))).status_code == 404
    r = await client.delete(f"/policy/{pol['id']}", headers=hdr())
    assert r.status_code == 200 and Decimal(r.json()["refund_amount"]) == Decimal(pol["annual_premium"])


async def test_eligibility_enforced(client):
    r = await client.post("/policies", headers=hdr(), json={
        "policy_type_code": "SENIOR_CARE", "sum_insured": "500000",
        "insured_members": [{"name": "A", "relation": "self", "age": 40}]})
    assert r.status_code == 422
    r = await client.post("/policies", headers=hdr(), json={"policy_type_code": "HEALTH_SHIELD", "sum_insured": "10"})
    assert r.status_code == 422


async def test_renewal_window(client):
    pol = (await client.post("/policies", headers=hdr(), json={"policy_type_code": "HEALTH_SHIELD",
                                                               "sum_insured": "500000"})).json()
    await on_payment(Event(type="insureflow.payment.completed.v1", source="/t", data={"policy_id": pol["id"]}))
    assert (await client.put(f"/renew/{pol['id']}", headers=hdr())).status_code == 409


async def test_product_admin_requires_mfa(client):
    body = {"code": "PET_CARE", "name": "Pet Care", "category": "health", "description": "Pets",
            "rate_per_thousand": "5", "min_sum_insured": "10000", "max_sum_insured": "100000"}
    assert (await client.post("/policy-types", json=body, headers=hdr(roles=("admin",)))).status_code == 403
    assert (await client.post("/policy-types", json=body, headers=hdr(roles=("admin",), mfa=True))).status_code == 201
    cmp_ = await client.get("/compare?codes=HEALTH_SHIELD&codes=FAMILY_FLOATER")
    assert [x["code"] for x in cmp_.json()] == ["HEALTH_SHIELD", "FAMILY_FLOATER"]


async def test_recommendation_fallback_when_ai_down(client):
    r = await client.get("/recommendations", headers=hdr())
    assert r.json()["source"] == "fallback_rules"
