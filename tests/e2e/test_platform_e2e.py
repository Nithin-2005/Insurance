"""Platform-level end-to-end test: all six microservices, one shared event bus,
real HTTP between services (in-memory ASGI transport), real outbox relays.

Journey:  register -> KYC -> admin approves (MFA) -> buy policy -> invoice issued (event)
          -> pay premium -> policy active (event) -> AI chat 'premium due?' -> file claim
          (claims->policy HTTP, claims->AI fraud HTTP) -> fast-track approval -> payout (event)
          -> claim paid (event) -> notifications sent for each step.
"""
from __future__ import annotations

import importlib
import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

ROOT = Path(__file__).resolve().parents[2]
os.environ["ENVIRONMENT"] = "test"
SERVICES = ["user", "policy", "claims", "payment", "notification", "ai"]


def _load(name: str, db_path: Path):
    """Import a service's `app` package in isolation (each gets its own insureflow_common/Base)."""
    for mod in [m for m in sys.modules if m == "app" or m.startswith(("app.", "insureflow_common"))]:
        del sys.modules[mod]
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    sys.path[:0] = [str(ROOT / "services" / f"{name}-service"), str(ROOT / "libs" / "common")]
    try:
        main = importlib.import_module("app.main")
        models = importlib.import_module("app.models")
        events = importlib.import_module("insureflow_common.events")
        sec = importlib.import_module("insureflow_common.security")
    finally:
        del sys.path[:2]
    return {"main": main, "app": main.app, "models": models, "events": events, "sec": sec}


class Bus:
    """Shared in-memory bus standing in for Azure Service Bus topics."""
    def __init__(self):
        self.subs, self.log = {}, []

    async def publish(self, topic, event):
        self.log.append(event.type)
        for h in self.subs.get(topic, []):
            await h(event)

    def subscribe(self, topic, handler):
        self.subs.setdefault(topic, []).append(handler)


@pytest.fixture
async def platform(tmp_path):
    bus, svc = Bus(), {}
    for s in SERVICES:
        svc[s] = _load(s, tmp_path / f"{s}.db")
        svc[s]["app"].state.bus = bus
        await svc[s]["app"].state.db.create_all()

    def client(name, base):
        from insureflow_common.http import ServiceClient  # any copy works for the client
        return ServiceClient(base, transport=ASGITransport(app=svc[name]["app"]), retries=0)

    from app.context.builder import ContextBuilder, HttpDataSource  # last loaded = ai-service
    ai = svc["ai"]
    await ai["main"].startup(ai["app"])
    ai["app"].state.assistant.builder = ContextBuilder(HttpDataSource({
        "user": client("user", "http://user"), "policy": client("policy", "http://policy"),
        "claims": client("claims", "http://claims"), "payment": client("payment", "http://payment")}))
    for s in ("policy", "claims", "payment", "notification"):
        await svc[s]["main"].startup(svc[s]["app"])
    svc["claims"]["app"].state.policy_client = client("policy", "http://policy")
    svc["claims"]["app"].state.ai_client = client("ai", "http://ai")
    svc["claims"]["app"].state.blob = svc["claims"]["main"].LocalBlobStore(str(tmp_path / "blobs"))
    svc["notification"]["app"].state.user_client = client("user", "http://user")

    async def relay():  # drain every service's transactional outbox
        for _ in range(4):
            for s in ("user", "policy", "claims", "payment"):
                async with svc[s]["app"].state.db.sessionmaker() as sess:
                    await svc[s]["events"].relay_outbox(sess, svc[s]["models"].Outbox, bus)

    http = {s: AsyncClient(transport=ASGITransport(app=svc[s]["app"]), base_url=f"http://{s}") for s in SERVICES}
    yield svc, http, relay, bus
    for c in http.values():
        await c.aclose()


async def test_customer_journey(platform):
    svc, http, relay, bus = platform
    sec = svc["user"]["sec"]
    pwd = "Str0ng!Passw0rd"
    r = await http["user"].post("/register", json={"email": "meera@example.com", "password": pwd,
                                                   "full_name": "Meera Iyer", "phone": "+919812345678"})
    uid = r.json()["id"]
    await http["user"].put("/profile", headers={"Authorization": "Bearer " + (await http["user"].post(
        "/login", json={"email": "meera@example.com", "password": pwd})).json()["access_token"]},
        json={"date_of_birth": "1990-05-01", "city": "Pune", "family_size": 3, "occupation": "teacher",
              "annual_income": 1100000})
    tok = (await http["user"].post("/login", json={"email": "meera@example.com", "password": pwd})).json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}
    kyc = (await http["user"].post("/verify-kyc", headers=H, json={"doc_type": "pan", "doc_number": "ABCDE1234F"})).json()
    admin = {"Authorization": "Bearer " + sec.issue_token(uuid.uuid4(), ["admin"], mfa=True)[0]}
    assert (await http["user"].post(f"/admin/kyc/{kyc['id']}/decision", headers=admin,
                                    json={"approve": True})).json()["status"] == "verified"

    # AI recommendation via context built from 4 services over HTTP
    reco = (await http["ai"].post("/recommend", headers=H, json={})).json()
    assert reco["recommendations"][0]["policy_code"] == "FAMILY_FLOATER"

    # Buy -> invoice (policy.created -> payment-service)
    pol = (await http["policy"].post("/policies", headers=H, json={
        "policy_type_code": "FAMILY_FLOATER", "sum_insured": "1000000", "age": 36,
        "insured_members": [{"name": "M", "relation": "self", "age": 36}, {"name": "S", "relation": "spouse", "age": 38},
                            {"name": "K", "relation": "child", "age": 6}]})).json()
    await relay()
    inv = (await http["payment"].get("/invoices", headers=H)).json()
    assert len(inv) == 1 and inv[0]["status"] == "issued"

    # AI assistant answers "premium due" from live payment context
    chat = (await http["ai"].post("/chat", headers=H, json={"message": "What premium is due this month?"})).json()
    assert pol["policy_number"] in chat["answer"]

    # Pay -> policy active (payment.completed -> policy-service)
    p = await http["payment"].post("/payment", headers={**H, "Idempotency-Key": "e2e-key-0001"},
                                   json={"invoice_id": inv[0]["id"], "method": "upi", "payment_token": "tok_ok"})
    assert p.json()["status"] == "succeeded"
    await relay()
    assert (await http["policy"].get(f"/policy/{pol['id']}", headers=H)).json()["status"] == "active"

    # Claim -> fast-track approval -> payout -> paid
    c = (await http["claims"].post("/claim", headers=H, json={
        "policy_id": pol["id"], "claim_type": "hospitalisation", "amount_claimed": "18000",
        "incident_date": str(date.today()),  # cover starts today
        "description": "Admitted for viral fever for two days, bills attached."})).json()
    assert c["status"] == "approved"
    await relay()
    final = (await http["claims"].get(f"/claim/{c['id']}", headers=H)).json()
    assert final["status"] == "paid"
    assert [e["to_status"] for e in final["events"]] == ["submitted", "approved", "paid"]

    # Choreography + notifications
    for t in ("insureflow.policy.created.v1", "insureflow.payment.completed.v1", "insureflow.claim.approved.v1",
              "insureflow.payment.payout_completed.v1"):
        assert t in bus.log
    notes = (await http["notification"].get("/notification-history", headers=H)).json()
    assert {n["template_code"] for n in notes} >= {"welcome", "policy_created", "payment_success", "claim_approved"}
    assert all("meera" not in n["destination_masked"][1:4] for n in notes)  # masked
    status = (await http["ai"].post("/chat", headers=H, json={"message": "What is my claim status?"})).json()
    assert c["claim_number"] in status["answer"] and "paid" in status["answer"]
    assert uid
