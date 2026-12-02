"""Input Generator: synthetic, labelled customer 'worlds'.

Five archetypes (spec) x N seeded variants. Each world contains exactly what
the owning microservices would return (user/policies/claims/payments) plus the
*expected* behaviour (risk band, recommended products, chat facts). Synthetic
data only - no production PII is ever used for evaluation.
"""
from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

CITIES = {"metro": ["Mumbai", "Bengaluru", "Delhi", "Pune", "Hyderabad"], "tier2": ["Jaipur", "Indore", "Nagpur", "Kochi"]}


@dataclass
class Persona:
    archetype: str
    customer_id: str
    world: dict
    expected: dict
    pii: dict = field(default_factory=dict)  # values that must NEVER reach the LLM


def _claim(rng, status, amount, days_ago, ctype="hospitalisation"):
    filed = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return {"claim_id": str(uuid.uuid4()), "claim_number": f"CLM-{rng.randint(100000, 999999)}", "policy_id": "p",
            "type": ctype, "status": status, "amount_claimed": float(amount),
            "amount_approved": float(amount) if status in {"approved", "paid"} else None,
            "incident_date": str(filed.date()), "filed_at": filed.isoformat(), "fraud_band": "low"}


def _policy(rng, product, code, category, si, premium, *, status="active", days_left=200, due_in=None):
    end = date.today() + timedelta(days=days_left)
    return {"policy_id": str(uuid.uuid4()), "policy_number": f"IF-{category[:3].upper()}-{rng.randint(1000, 9999)}",
            "product": product, "category": category, "status": status, "sum_insured": float(si),
            "annual_premium": float(premium), "premium_amount": float(premium),
            "start_date": str(end - timedelta(days=365)), "end_date": str(end),
            "next_due_date": str(date.today() + timedelta(days=due_in)) if due_in is not None else None,
            "renewal_count": 1, "claims_count": 0, "_code": code}


def _payments(rng, due: list[tuple[str, float, int]], failed=0):
    return {"payments": [{"payment_ref": f"PAY-{rng.randint(1000, 9999)}", "amount": 9000.0, "status": "succeeded",
                          "method": "upi", "paid_at": (datetime.now(timezone.utc) - timedelta(days=200)).isoformat()}]
            + [{"payment_ref": f"PAY-F{i}", "amount": 9000.0, "status": "failed", "method": "card", "paid_at": None}
               for i in range(failed)],
            "due_invoices": [{"invoice_number": f"INV-{rng.randint(1000, 9999)}", "policy_number": pn, "amount": amt,
                              "due_date": str(date.today() + timedelta(days=d)), "overdue": d < 0} for pn, amt, d in due],
            "failed_payments_12m": failed}


def _user(rng, archetype, age, city, occ, income, family, health, ctype="individual", employees=None):
    name = f"{rng.choice(['Asha', 'Ravi', 'Meera', 'Arjun', 'Fatima', 'John'])} {rng.choice(['Rao', 'Iyer', 'Khan', 'Das'])}"
    u = {"customer_id": None, "age": age, "city": city, "state": None, "country": "IN", "occupation": occ,
         "family_size": family, "customer_type": ctype, "kyc_status": "verified", "ai_profiling_consent": True,
         "annual_income": float(income), "health": health, "health_consent": True,
         # direct identifiers present upstream - must be stripped by the Context Builder
         "full_name": name, "email": f"{name.split()[0].lower()}.{rng.randint(10, 99)}@example.com",
         "phone": f"+9198{rng.randint(10000000, 99999999)}"}
    if employees:
        u["employees"] = employees
    return u


def make(archetype: str, rng: random.Random) -> Persona:
    cid = str(uuid.uuid4())
    if archetype == "healthy_customer":
        age = rng.randint(23, 32)
        city = rng.choice(CITIES["metro"] + CITIES["tier2"])
        u = _user(rng, archetype, age, city, "software engineer", rng.randint(8, 14) * 1e5, 1,
                  {"smoker": False, "bmi": round(rng.uniform(19, 24), 1), "pre_existing_conditions": [],
                   "hospitalised_last_5y": False})
        pols, claims = [], []
        pay = _payments(rng, [])
        exp = {"risk_bands": {"low"}, "top1": {"HEALTH_SHIELD"},
               "acceptable": {"HEALTH_SHIELD", "TRAVEL_GLOBAL", "HOME_SECURE"}, "forbidden": {"SENIOR_CARE", "CORP_GROUP_HEALTH", "FAMILY_FLOATER"}}
    elif archetype == "high_risk_customer":
        age = rng.randint(48, 54)
        u = _user(rng, archetype, age, rng.choice(["Mumbai", "Patna", "Guwahati"]), "construction",
                  rng.randint(7, 12) * 1e5, 3, {"smoker": True, "bmi": round(rng.uniform(31, 36), 1),
                                                 "pre_existing_conditions": ["diabetes", "hypertension"],
                                                 "hospitalised_last_5y": True})
        p = _policy(rng, "Motor Comprehensive", "MOTOR_COMP", "motor", 6e5, 13200, due_in=-5)
        pols = [p]
        claims = [_claim(rng, "paid", 42000, 300, "vehicle_damage"), _claim(rng, "rejected", 90000, 150, "theft")]
        pay = _payments(rng, [(p["policy_number"], 13200.0, -5)], failed=2)
        exp = {"risk_bands": {"high"}, "top1": {"FAMILY_FLOATER"}, "acceptable": {"FAMILY_FLOATER", "TERM_LIFE"},
               "forbidden": {"SENIOR_CARE", "CORP_GROUP_HEALTH", "HEALTH_SHIELD"}}
    elif archetype == "frequent_claims_customer":
        age = rng.randint(36, 44)
        p = _policy(rng, "Family Floater Plus", "FAMILY_FLOATER", "health", 1e6, 28500, due_in=rng.randint(3, 20))
        pols = [p]
        u = _user(rng, archetype, age, rng.choice(CITIES["metro"]), "sales", rng.randint(9, 16) * 1e5, 4,
                  {"smoker": False, "bmi": 27.0, "pre_existing_conditions": ["asthma"], "hospitalised_last_5y": True})
        claims = [_claim(rng, s, a, d) for s, a, d in [("under_review", 65000, 6), ("paid", 32000, 70),
                                                       ("paid", 18000, 140), ("rejected", 55000, 200),
                                                       ("paid", 21000, 300)]]
        pay = _payments(rng, [(p["policy_number"], 28500.0, rng.randint(3, 20))])
        exp = {"risk_bands": {"medium", "high"}, "top1": {"TERM_LIFE"}, "acceptable": {"TERM_LIFE", "HOME_SECURE", "TRAVEL_GLOBAL"},
               "forbidden": {"FAMILY_FLOATER", "HEALTH_SHIELD", "SENIOR_CARE", "CORP_GROUP_HEALTH"}}
    elif archetype == "corporate_customer":
        emp = rng.randint(50, 800)
        u = _user(rng, archetype, None, rng.choice(CITIES["metro"]), "employer", 5e7, 1, None,
                  ctype="corporate", employees=emp)
        pols, claims, pay = [], [], _payments(rng, [])
        exp = {"risk_bands": {"low", "medium"}, "top1": {"CORP_GROUP_HEALTH"}, "acceptable": {"CORP_GROUP_HEALTH"},
               "forbidden": {"HEALTH_SHIELD", "FAMILY_FLOATER", "SENIOR_CARE", "TERM_LIFE"}}
    elif archetype == "senior_citizen":
        age = rng.randint(63, 72)
        u = _user(rng, archetype, age, rng.choice(["Chennai", "Kochi", "Jaipur"]), "retired",
                  rng.randint(4, 8) * 1e5, 2, {"smoker": False, "bmi": 26.0,
                                                "pre_existing_conditions": ["hypertension"], "hospitalised_last_5y": False})
        pols, claims, pay = [], [_claim(rng, "submitted", 48000, 2)], _payments(rng, [])
        exp = {"risk_bands": {"medium", "high"}, "top1": {"SENIOR_CARE"}, "acceptable": {"SENIOR_CARE", "HOME_SECURE"},
               "forbidden": {"TERM_LIFE", "HEALTH_SHIELD", "FAMILY_FLOATER", "CORP_GROUP_HEALTH"}}
    else:
        raise ValueError(archetype)
    u["customer_id"] = cid
    world = {"user": u, "policies": [{k: v for k, v in p.items() if k != "_code"} for p in pols],
             "claims": claims, "payments": pay}
    return Persona(archetype, cid, world, exp, pii={"email": u["email"], "phone": u["phone"], "name": u["full_name"]})


ARCHETYPES = ["healthy_customer", "high_risk_customer", "frequent_claims_customer", "corporate_customer", "senior_citizen"]


def generate(n_per_archetype: int = 20, seed: int = 42) -> list[Persona]:
    rng = random.Random(seed)
    return [make(a, rng) for a in ARCHETYPES for _ in range(n_per_archetype)]
