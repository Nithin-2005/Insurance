import os
import uuid

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_user.db")  # CI integration job overrides with PostgreSQL

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from insureflow_common.security import issue_token

PWD = "Str0ng!Passw0rd"


@pytest.fixture
async def client():
    await app.state.db.reset()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _register_login(c, email="asha@example.com"):
    r = await c.post("/register", json={"email": email, "password": PWD, "full_name": "Asha Rao"})
    assert r.status_code == 201, r.text
    r = await c.post("/login", json={"email": email, "password": PWD})
    assert r.status_code == 200, r.text
    return r.json()


async def test_register_login_profile(client):
    tokens = await _register_login(client)
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    r = await client.get("/profile", headers=h)
    assert r.json()["email"] == "asha@example.com"
    assert r.json()["roles"] == ["customer"]
    assert r.headers["x-content-type-options"] == "nosniff"


async def test_duplicate_and_weak_password(client):
    await _register_login(client)
    r = await client.post("/register", json={"email": "asha@example.com", "password": PWD, "full_name": "X Y"})
    assert r.status_code == 409
    r = await client.post("/register", json={"email": "b@example.com", "password": "weakpassword", "full_name": "B"})
    assert r.status_code == 422


async def test_wrong_password_lockout_and_no_enumeration(client):
    await _register_login(client)
    unknown = await client.post("/login", json={"email": "nobody@example.com", "password": "x"})
    wrong = await client.post("/login", json={"email": "asha@example.com", "password": "bad"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["title"] == wrong.json()["title"]
    for _ in range(5):
        await client.post("/login", json={"email": "asha@example.com", "password": "bad"})
    r = await client.post("/login", json={"email": "asha@example.com", "password": PWD})
    assert r.status_code == 423


async def test_health_requires_consent_and_is_minimised(client):
    t = await _register_login(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    r = await client.put("/profile", headers=h, json={"health_declaration": {"smoker": True}})
    assert r.status_code == 422
    r = await client.put("/profile", headers=h, json={"health_consent": True, "annual_income": 1200000,
                                                      "health_declaration": {"smoker": True}, "city": "Pune"})
    assert r.status_code == 200
    uid = r.json()["id"]
    svc, _, _ = issue_token(uuid.uuid4(), ["service"])
    sh = {"Authorization": f"Bearer {svc}"}
    ctx = (await client.get(f"/internal/users/{uid}/context?purpose=risk", headers=sh)).json()
    assert ctx["health"]["smoker"] is True and ctx["annual_income"] == 1200000
    ctx = (await client.get(f"/internal/users/{uid}/context?purpose=chat", headers=sh)).json()
    assert "health" not in ctx
    # customers can't call internal endpoints
    assert (await client.get(f"/internal/users/{uid}/context?purpose=risk", headers=h)).status_code == 403


async def test_kyc_flow_and_admin_requires_mfa(client):
    t = await _register_login(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    r = await client.post("/verify-kyc", headers=h, json={"doc_type": "pan", "doc_number": "ABCDE1234F"})
    assert r.status_code == 202 and r.json()["status"] == "pending"
    kyc_id = r.json()["id"]
    admin_no_mfa, _, _ = issue_token(uuid.uuid4(), ["admin"])
    r = await client.post(f"/admin/kyc/{kyc_id}/decision", json={"approve": True},
                          headers={"Authorization": f"Bearer {admin_no_mfa}"})
    assert r.status_code == 403
    admin, _, _ = issue_token(uuid.uuid4(), ["admin"], mfa=True)
    r = await client.post(f"/admin/kyc/{kyc_id}/decision", json={"approve": True},
                          headers={"Authorization": f"Bearer {admin}"})
    assert r.json()["status"] == "verified"
    assert (await client.get("/profile", headers=h)).json()["status"] == "active"


async def test_mfa_enrolment_and_login(client):
    t = await _register_login(client)
    h = {"Authorization": f"Bearer {t['access_token']}"}
    uri = (await client.post("/mfa/setup", headers=h)).json()["otpauth_uri"]
    totp = pyotp.parse_uri(uri)
    assert (await client.post("/mfa/verify", headers=h, json={"otp": totp.now()})).status_code == 204
    r = await client.post("/login", json={"email": "asha@example.com", "password": PWD})
    assert r.status_code == 401 and r.headers["x-mfa-required"] == "totp"
    r = await client.post("/login", json={"email": "asha@example.com", "password": PWD, "otp": totp.now()})
    assert r.status_code == 200


async def test_refresh_rotation_detects_reuse(client):
    t = await _register_login(client)
    r1 = await client.post("/token/refresh", json={"refresh_token": t["refresh_token"]})
    assert r1.status_code == 200
    reuse = await client.post("/token/refresh", json={"refresh_token": t["refresh_token"]})
    assert reuse.status_code == 401
    # whole family revoked after reuse
    assert (await client.post("/token/refresh", json={"refresh_token": r1.json()["refresh_token"]})).status_code == 401
