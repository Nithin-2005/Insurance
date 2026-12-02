"""All-in-one local runner (no Docker needed).

Boots all six microservices in ONE process, each with its own SQLite database,
wired with a shared in-memory event bus (stand-in for Azure Service Bus) and
in-process HTTP between services. Serves the built React portal too.

    cd frontend && npm ci && npm run build && cd ..
    python scripts/run_local.py            # http://localhost:8080
    python scripts/run_local.py --seed     # + demo customer, admin and data

Each service is still an independent app with its own DB; only the transport
is collapsed for convenience. Use docker-compose for the real topology.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {"user": "users", "policy": "policies", "claims": "claims", "payment": "payments",
            "notification": "notifications", "ai": "ai"}


def load(name: str, data_dir: Path) -> dict:
    for mod in [m for m in sys.modules if m == "app" or m.startswith(("app.", "insureflow_common"))]:
        del sys.modules[mod]
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{data_dir / f'{name}.db'}"
    sys.path[:0] = [str(ROOT / "services" / f"{name}-service"), str(ROOT / "libs" / "common")]
    try:
        mods = {k: importlib.import_module(m) for k, m in
                [("main", "app.main"), ("models", "app.models"), ("events", "insureflow_common.events"),
                 ("http", "insureflow_common.http"), ("sec", "insureflow_common.security")]}
    finally:
        del sys.path[:2]
    mods["app"] = mods["main"].app
    return mods


class Bus:
    def __init__(self):
        self.subs: dict[str, list] = {}

    async def publish(self, topic, event):
        for h in self.subs.get(topic, []):
            try:
                await h(event)
            except Exception as e:  # noqa: BLE001 - isolate consumers like Service Bus does
                print(f"[bus] handler error on {event.type}: {e}")

    def subscribe(self, topic, handler):
        self.subs.setdefault(topic, []).append(handler)


def build(data_dir: Path):
    from httpx import ASGITransport
    from starlette.applications import Starlette
    from starlette.routing import Mount
    from starlette.staticfiles import StaticFiles

    os.environ.setdefault("ENVIRONMENT", "local")
    os.environ.setdefault("JWT_SECRET", "local-all-in-one-secret-32-bytes!!")
    data_dir.mkdir(parents=True, exist_ok=True)
    bus, svc = Bus(), {s: load(s, data_dir) for s in SERVICES}
    for s in svc.values():
        s["app"].state.bus = bus

    def client(name):
        return svc["user"]["http"].ServiceClient(f"http://{name}", transport=ASGITransport(app=svc[name]["app"]), retries=0)

    async def relay_loop():
        while True:
            for s in ("user", "policy", "claims", "payment"):
                async with svc[s]["app"].state.db.sessionmaker() as sess:
                    await svc[s]["events"].relay_outbox(sess, svc[s]["models"].Outbox, bus)
            await asyncio.sleep(0.3)

    @asynccontextmanager
    async def lifespan(_):
        for s in svc.values():
            await s["app"].state.db.create_all()
        for name in ("policy", "claims", "payment", "notification", "ai"):
            await svc[name]["main"].startup(svc[name]["app"])
        svc["policy"]["app"].state.ai_client = client("ai")
        svc["claims"]["app"].state.policy_client = client("policy")
        svc["claims"]["app"].state.ai_client = client("ai")
        svc["notification"]["app"].state.user_client = client("user")
        ai = svc["ai"]["app"].state.assistant
        from app.context.builder import HttpDataSource  # noqa: E402  (ai-service was loaded last)
        ai.builder.source = HttpDataSource({"user": client("user"), "policy": client("policy"),
                                            "claims": client("claims"), "payment": client("payment")})
        task = asyncio.create_task(relay_loop())
        yield
        task.cancel()

    routes = [Mount(f"/api/{prefix}", app=svc[name]["app"]) for name, prefix in SERVICES.items()]
    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        class SPA(StaticFiles):
            async def get_response(self, path, scope):
                try:
                    return await super().get_response(path, scope)
                except Exception:
                    return await super().get_response("index.html", scope)
        routes.append(Mount("/", app=SPA(directory=dist, html=True)))
    return Starlette(routes=routes, lifespan=lifespan), svc


async def create_admin(svc: dict) -> None:
    """Dev-only: bootstrap an admin account directly in user-service's DB (prod admins come from Entra ID groups)."""
    from argon2 import PasswordHasher
    from sqlalchemy import select
    m = svc["user"]["models"]
    async with svc["user"]["app"].state.db.sessionmaker() as s:
        if (await s.execute(select(m.User).where(m.User.email == "admin@demo.in"))).scalar_one_or_none():
            return
        roles = []
        for r in ("admin", "claims_adjuster"):
            row = (await s.execute(select(m.Role).where(m.Role.name == r))).scalar_one_or_none() or m.Role(name=r)
            roles.append(row)
        s.add(m.User(email="admin@demo.in", password_hash=PasswordHasher().hash("Admin!Passw0rd2026"),
                     full_name="Platform Admin", status="active", kyc_status="verified", roles=roles))
        await s.commit()


async def seed(base: str, svc: dict | None = None) -> None:
    """Demo data through the public APIs (same path a real user takes)."""
    if svc:
        await create_admin(svc)
    import httpx
    from datetime import date

    sys.path[:0] = [str(ROOT / "libs" / "common")]
    from insureflow_common.security import issue_token
    async with httpx.AsyncClient(base_url=base, timeout=20) as c:
        pwd = "Demo!Passw0rd2026"
        await c.post("/api/users/register", json={"email": "asha@demo.in", "password": pwd, "full_name": "Asha Rao",
                                                  "phone": "+919845012345"})
        tok = (await c.post("/api/users/login", json={"email": "asha@demo.in", "password": pwd})).json()["access_token"]
        H = {"Authorization": f"Bearer {tok}"}
        await c.put("/api/users/profile", headers=H, json={"date_of_birth": "1989-03-14", "city": "Pune",
                                                         "occupation": "teacher", "family_size": 4, "annual_income": 1400000})
        kyc = (await c.post("/api/users/verify-kyc", headers=H, json={"doc_type": "pan", "doc_number": "ABCPR1234K"})).json()
        admin = {"Authorization": f"Bearer {issue_token(uuid.uuid4(), ['admin'], mfa=True)[0]}"}
        await c.post(f"/api/users/admin/kyc/{kyc['id']}/decision", headers=admin, json={"approve": True})
        for code, si, members in [("FAMILY_FLOATER", "1500000", [{"name": "Asha", "relation": "self", "age": 37},
                                                                 {"name": "Vikram", "relation": "spouse", "age": 39},
                                                                 {"name": "Diya", "relation": "child", "age": 9},
                                                                 {"name": "Kabir", "relation": "child", "age": 5}]),
                                  ("MOTOR_COMP", "800000", [])]:
            await c.post("/api/policies/policies", headers=H, json={"policy_type_code": code, "sum_insured": si, "age": 37,
                                                                    "insured_members": members})
        await asyncio.sleep(1)
        inv = (await c.get("/api/payments/invoices", headers=H)).json()
        await c.post("/api/payments/payment", headers={**H, "Idempotency-Key": "seed-pay-0001"},
                     json={"invoice_id": inv[0]["id"], "method": "upi", "payment_token": "tok_seed"})
        await asyncio.sleep(1)
        pols = (await c.get("/api/policies/policies", headers=H)).json()
        active = next(p for p in pols if p["status"] == "active")
        for amt, desc in [("22000", "Daughter admitted for viral fever for two days; discharge summary attached."),
                          ("185000", "Knee surgery after a fall at home, hospitalised five days.")]:
            await c.post("/api/claims/claim", headers=H, json={"policy_id": active["id"], "claim_type": "hospitalisation",
                                                              "incident_date": str(date.today()), "description": desc,
                                                              "amount_claimed": amt})
        for q in ["What premium is due this month?", "What is my claim status?", "Suggest policy for my family",
                  "Is maternity covered in the family floater?"]:
            await c.post("/api/ai/chat", headers=H, json={"message": q})
        results = ROOT / "reports" / "results.json"
        if results.exists():  # publish the latest harness run for the AI Monitoring page
            import json
            r = json.loads(results.read_text())
            svc_tok = {"Authorization": f"Bearer {issue_token(uuid.uuid4(), ['service'])[0]}"}
            summary = {k: {kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict))} for k, v in r["metrics"].items()}
            await c.post("/api/ai/admin/eval-runs", headers=svc_tok, json={"run_label": r["label"], "passed": r["passed"],
                                                                         "metrics": summary, "failures": r["failures"][:50]})
        print("seeded: customer asha@demo.in /", pwd, "| admin admin@demo.in / Admin!Passw0rd2026")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--data", default=str(ROOT / ".local-data"))
    ap.add_argument("--seed", action="store_true")
    a = ap.parse_args()
    import uvicorn
    app, svc = build(Path(a.data))

    async def serve():
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=a.port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.1)
        print(f"InsureFlow AI running on http://127.0.0.1:{a.port}")
        if a.seed:
            await seed(f"http://127.0.0.1:{a.port}", svc)
        await task
    asyncio.run(serve())


if __name__ == "__main__":
    main()
