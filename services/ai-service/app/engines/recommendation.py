"""Policy Recommendation Engine.

Pipeline:  eligibility filter -> need-based scoring -> sum-insured sizing ->
risk-adjusted premium estimate -> ranked top-N with rationale + KB citations.
The LLM only *explains* the ranked output; it never chooses products, so a
model hallucination can't put an ineligible product in front of a customer.
"""
from __future__ import annotations

from . import risk as risk_engine
from .catalog import CATALOG, Product, estimate_premium

MODEL_VERSION = "reco-hybrid-1.3.0"
METRO = {"mumbai", "delhi", "new delhi", "bengaluru", "bangalore", "chennai", "kolkata", "hyderabad", "pune",
         "gurugram", "noida"}
TRAVEL_OCC = {"consultant", "sales", "executive", "pilot", "business owner"}


def _round_si(x: float, step: float = 5e5) -> float:
    return max(step, round(x / step) * step)


def _eligible(p: Product, age: int | None, family: int, customer_type: str) -> bool:
    if customer_type == "corporate":
        return p.code == "CORP_GROUP_HEALTH"
    if p.code == "CORP_GROUP_HEALTH":
        return False
    if age is not None and not (p.min_age <= age <= p.max_age):
        return False
    return family <= p.max_members or p.category not in {"health"}


def recommend(inp: dict, *, existing_categories: set[str] | None = None, top_n: int = 3) -> dict:
    age, income = inp.get("age"), float(inp.get("income") or 0)
    family = int(inp.get("family_size") or 1)
    city = (inp.get("location") or "").lower()
    occ = (inp.get("occupation") or "").lower()
    ctype = inp.get("customer_type", "individual")
    employees = int(inp.get("employees") or 0)
    existing = existing_categories or set()

    rs = risk_engine.score({"age": age, "health": inp.get("health"), "occupation": occ, "city": city,
                            "claims": inp.get("claims"), "payments": inp.get("payments")})
    metro = city in METRO
    out = []
    for p in CATALOG.values():
        if not _eligible(p, age, family, ctype):
            continue
        fit, why = 0.0, []
        si = p.min_si
        if p.code == "CORP_GROUP_HEALTH":
            fit, si = 0.95, 5e5
            why.append(f"Group cover for {employees or 'your'} employees with day-one pre-existing disease cover")
        elif p.category == "health" and "health" not in existing:
            if p.code == "SENIOR_CARE":
                fit = 0.9 if (age or 0) >= 60 else 0
                si = 5e5
                why.append("Designed for 60+ with domiciliary care and chronic disease management")
            elif p.code == "FAMILY_FLOATER" and family >= 2 and (age or 0) < 60:
                fit = 0.92
                si = 1.5e6 if metro else 1e6
                why.append(f"One shared sum insured covers all {family} family members")
            elif p.code == "HEALTH_SHIELD" and family == 1 and (age or 0) < 60:
                fit = 0.88
                si = 1e6 if metro else 5e5
                why.append("Essential individual hospitalisation cover")
            if fit and metro:
                why.append("Higher sum insured suggested for metro hospital costs")
        elif p.code == "TERM_LIFE" and "life" not in existing and family >= 2 and income > 0 and (age or 99) <= 55:
            fit = 0.85 if income >= 5e5 else 0.6
            si = min(max(_round_si(income * 10, 2.5e6), p.min_si), p.max_si)
            why.append(f"Income replacement for {family - 1} dependant(s) at ~10x annual income")
        elif p.code == "HOME_SECURE" and income >= 1.5e6 and "home" not in existing:
            fit = 0.45
            si = 5e6
            why.append("Protects home and contents; affordable relative to income")
        elif p.code == "TRAVEL_GLOBAL" and occ in TRAVEL_OCC:
            fit = 0.4
            si = 5e6
            why.append("Frequent business travel profile")
        if fit <= 0:
            continue
        members = employees if p.code == "CORP_GROUP_HEALTH" and employees else (family if p.category == "health" else 1)
        premium = estimate_premium(p, si, age, members, rs.score)
        # Affordability: step the sum insured down before penalising the product (premium <= 10% of income).
        while income and p.code != "CORP_GROUP_HEALTH" and premium > 0.1 * income and si > p.min_si:
            si = max(p.min_si, si - (5e5 if p.category != "life" else 2.5e6))
            premium = estimate_premium(p, si, age, members, rs.score)
            if "Sum insured sized to keep premium within 10% of income" not in why:
                why.append("Sum insured sized to keep premium within 10% of income")
        if income and p.code != "CORP_GROUP_HEALTH" and premium > 0.1 * income:
            fit -= 0.25
            why.append("Premium exceeds 10% of income even at the minimum sum insured")
        if rs.band == "high" and p.category == "health":
            why.append("Premium includes a risk loading; waiting periods apply to declared conditions")
        out.append({"policy_code": p.code, "policy_name": p.name, "category": p.category,
                    "recommended_sum_insured": si, "premium_estimate": premium,
                    "risk_score": rs.score, "fit_score": round(fit, 2), "rationale": why,
                    "source": p.kb_source})
    out.sort(key=lambda r: -r["fit_score"])
    return {"recommendations": out[:top_n], "risk": rs.as_dict(), "model_version": MODEL_VERSION}
