import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_claims.db")  # CI integration job overrides with PostgreSQL

import pytest
from httpx import ASGITransport, AsyncClient

from app import domain
from app.domain import LocalBlobStore
from app.main import app
from insureflow_common.security import issue_token

CUST = uuid.uuid4()
POLICY = uuid.uuid4()
PDF = b"%PDF-1.7 fake bill"


def hdr(sub=CUST, roles=("customer",), mfa=False):
    return {"Authorization": f"Bearer {issue_token(sub, list(roles), mfa=mfa)[0]}"}


class FakePolicyClient:
    def __init__(self, status="active", start_days_ago=400):
        self.status, self.start = status, date.today() - timedelta(days=start_days_ago)

    async def get_json(self, url, **_):
        return {"id": str(POLICY), "status": self.status, "sum_insured": 500000,
                "start_date": str(self.start), "end_date": str(date.today() + timedelta(days=200))}


class FakeAI:
    def __init__(self, p=None):
        self.p = p

    async def post_json(self, url, json, **_):
        if self.p is None:
            raise ConnectionError("AI down")
        return {"fraud_probability": self.p, "confidence": 0.9, "reasons": [], "model_version": "test"}


@pytest.fixture
async def client(tmp_path):
    await app.state.db.reset()
    app.state.policy_client = FakePolicyClient()
    app.state.ai_client = FakeAI(0.1)
    app.state.blob = LocalBlobStore(str(tmp_path))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


def claim(amount="20000", **kw):
    return {"policy_id": str(POLICY), "claim_type": "hospitalisation", "amount_claimed": amount,
            "incident_date": str(date.today() - timedelta(days=3)),
            "description": "Admitted for dengue fever treatment for four days.", **kw}


def test_state_machine():
    assert domain.transition("submitted", "under_review") == "under_review"
    with pytest.raises(domain.InvalidTransition):
        domain.transition("rejected", "approved")


def test_rule_fallback_flags_early_large_claims():
    r = domain.rule_based_fraud(Decimal("450000"), Decimal("500000"), 10, 3, 0, False)
    assert r["fraud_probability"] >= 0.7 and len(r["reasons"]) == 4


def test_magic_bytes():
    domain.sniff(PDF, "application/pdf")
    with pytest.raises(ValueError):
        domain.sniff(b"MZ\x90 exe", "application/pdf")


async def test_low_risk_small_claim_fast_tracked(client):
    r = await client.post("/claim", json=claim(), headers=hdr())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "approved" and body["fraud_score"] is None  # hidden from customer
    assert [e["to_status"] for e in body["events"]] == ["submitted", "approved"]


async def test_high_risk_goes_to_investigation_and_staff_sees_score(client):
    app.state.ai_client = FakeAI(0.85)
    cid = (await client.post("/claim", json=claim("300000"), headers=hdr())).json()["id"]
    staff = (await client.get(f"/claim/{cid}", headers=hdr(uuid.uuid4(), ("fraud_analyst",)))).json()
    assert staff["status"] == "investigation" and staff["fraud_band"] == "high"


async def test_ai_down_uses_rules_fallback(client):
    app.state.ai_client = FakeAI(None)
    r = await client.post("/claim", json=claim("100000"), headers=hdr())
    assert r.status_code == 201
    staff = (await client.get(f"/claim/{r.json()['id']}", headers=hdr(uuid.uuid4(), ("admin",)))).json()
    assert staff["ai_validation"]["model_version"] == "rules-fallback-1.0"


async def test_lapsed_policy_rejected(client):
    app.state.policy_client = FakePolicyClient(status="lapsed")
    assert (await client.post("/claim", json=claim(), headers=hdr())).json()["status"] == "rejected"


async def test_upload_and_duplicate_evidence(client):
    app.state.ai_client = FakeAI(0.5)
    c1 = (await client.post("/claim", json=claim("100000"), headers=hdr())).json()["id"]
    c2 = (await client.post("/claim", json=claim("120000"), headers=hdr())).json()["id"]
    files = {"file": ("bill.pdf", PDF, "application/pdf")}
    assert (await client.post(f"/claim/{c1}/documents", files=files, headers=hdr())).status_code == 201
    r = await client.post(f"/claim/{c2}/documents", files={"file": ("bill.pdf", PDF, "application/pdf")},
                          headers=hdr())
    assert r.status_code == 201
    staff = (await client.get(f"/claim/{c2}", headers=hdr(uuid.uuid4(), ("admin",)))).json()
    assert staff["status"] == "investigation" and staff["ai_validation"]["duplicate_evidence"]
    bad = await client.post(f"/claim/{c1}/documents", files={"file": ("x.pdf", b"MZ..", "application/pdf")},
                            headers=hdr())
    assert bad.status_code == 415


async def test_adjuster_decisions_and_rbac(client):
    app.state.ai_client = FakeAI(0.5)
    cid = (await client.post("/claim", json=claim("100000"), headers=hdr())).json()["id"]
    assert (await client.put(f"/claim/{cid}", json={"action": "approve"}, headers=hdr())).status_code == 403
    adj = hdr(uuid.uuid4(), ("claims_adjuster",))
    assert (await client.put(f"/claim/{cid}", json={"action": "reject"}, headers=adj)).status_code == 422
    r = await client.put(f"/claim/{cid}", json={"action": "approve", "amount_approved": "90000"}, headers=adj)
    assert r.json()["status"] == "approved" and Decimal(r.json()["amount_approved"]) == 90000
    assert (await client.put(f"/claim/{cid}", json={"action": "reject", "reason": "x"}, headers=adj)).status_code == 409
    # other customers can't read it
    assert (await client.get(f"/claim/{cid}", headers=hdr(uuid.uuid4()))).status_code == 404
