"""Explainable risk scorecard (0-100).

Design choices
* Additive scorecard -> every point is attributable to a named factor
  (IRDAI / GDPR Art.22 'meaningful information about the logic involved').
* Feature allow-list: protected attributes (gender, religion, caste,
  ethnicity, marital status) are never read even if present in context.
  The harness asserts score invariance when they change.
* Model card + version stamped on every output; stored in `risk_analysis`.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MODEL_VERSION = "risk-scorecard-2.1.0"
HIGH_HAZARD = {"mining", "construction", "driver", "pilot", "police", "armed forces", "fisherman", "firefighter",
               "electrician", "security guard"}
MEDIUM_HAZARD = {"factory worker", "sales", "delivery", "farmer", "mechanic", "chef", "nurse"}
HIGH_RISK_REGIONS = {"assam", "bihar", "kerala", "odisha", "mumbai", "chennai", "guwahati", "patna"}
ALLOWED_FEATURES = {"age", "health", "occupation", "city", "state", "claims", "payments", "annual_income"}


@dataclass
class RiskResult:
    score: int
    band: str
    factors: list[dict] = field(default_factory=list)
    model_version: str = MODEL_VERSION
    data_completeness: float = 1.0

    def as_dict(self) -> dict:
        return {"risk_score": self.score, "risk_band": self.band, "factors": self.factors,
                "model_version": self.model_version, "data_completeness": round(self.data_completeness, 2)}


def _add(factors: list, name: str, pts: float, detail: str) -> float:
    if pts:
        factors.append({"factor": name, "points": round(pts, 1), "detail": detail})
    return pts


def score(features: dict) -> RiskResult:
    f = {k: v for k, v in features.items() if k in ALLOWED_FEATURES}  # fairness allow-list
    factors: list[dict] = []
    total = 15.0
    known = 0
    age = f.get("age")
    if age is not None:
        known += 1
        pts = 0 if age < 30 else 5 if age < 45 else 12 if age < 60 else 22 if age < 70 else 28
        total += _add(factors, "age", pts, f"Age {age}")
    health = f.get("health") or {}
    if health:
        known += 1
        if health.get("smoker"):
            total += _add(factors, "smoker", 15, "Tobacco use declared")
        bmi = health.get("bmi")
        if bmi and (bmi >= 30 or bmi < 17):
            total += _add(factors, "bmi", 8, f"BMI {bmi} outside healthy range")
        conds = health.get("pre_existing_conditions") or []
        if conds:
            total += _add(factors, "pre_existing", min(6 * len(conds), 18), f"{len(conds)} declared condition(s)")
        if health.get("hospitalised_last_5y"):
            total += _add(factors, "hospitalisation", 8, "Hospitalised in last 5 years")
    occ = (f.get("occupation") or "").lower()
    if occ:
        known += 1
        if occ in HIGH_HAZARD:
            total += _add(factors, "occupation", 12, f"High-hazard occupation ({occ})")
        elif occ in MEDIUM_HAZARD:
            total += _add(factors, "occupation", 5, f"Moderate-hazard occupation ({occ})")
    claims = f.get("claims")
    if claims is not None:
        known += 1
        n = len(claims)
        rejected = sum(1 for c in claims if c.get("status") == "rejected")
        total += _add(factors, "claims_frequency", min(6 * n, 24), f"{n} claim(s) on record")
        total += _add(factors, "rejected_claims", min(5 * rejected, 10), f"{rejected} rejected claim(s)")
    payments = f.get("payments")
    if payments is not None:
        known += 1
        failed = payments.get("failed_payments_12m", 0)
        overdue = sum(1 for i in payments.get("due_invoices", []) if i.get("overdue"))
        total += _add(factors, "payment_reliability", min(3 * failed + 4 * overdue, 12),
                      f"{failed} failed payment(s), {overdue} overdue invoice(s)")
    loc = {(f.get("city") or "").lower(), (f.get("state") or "").lower()}
    if loc & HIGH_RISK_REGIONS:
        known += 1
        total += _add(factors, "region", 4, "Region with elevated flood/vector-borne disease exposure")
    s = int(max(0, min(100, round(total))))
    band = "low" if s < 35 else "medium" if s < 60 else "high"
    factors.sort(key=lambda x: -x["points"])
    return RiskResult(s, band, factors, data_completeness=known / 6)
