"""Pricing & lifecycle rules (pure functions -> trivially unit-testable)."""
from __future__ import annotations

import secrets
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

FREQ_FACTOR = {"annual": Decimal("1.00"), "quarterly": Decimal("1.02"), "monthly": Decimal("1.05")}
INSTALMENTS = {"annual": 1, "quarterly": 4, "monthly": 12}
GST = Decimal("0.18")


def age_factor(age: int | None, category: str) -> Decimal:
    if age is None or category in {"motor", "home", "travel"}:
        return Decimal("1.0")
    bands = [(25, "0.85"), (35, "1.00"), (45, "1.30"), (55, "1.75"), (65, "2.40"), (200, "3.20")]
    return next(Decimal(f) for limit, f in bands if age <= limit)


def risk_loading(risk_score: int | None) -> Decimal:
    """0-100 AI risk score -> underwriting loading. Capped at +60% (regulatory fairness cap)."""
    if risk_score is None:
        return Decimal("1.0")
    if risk_score < 30:
        return Decimal("0.95")
    return min(Decimal("1.0") + Decimal(risk_score - 30) / Decimal(100), Decimal("1.6"))


def quote(rate_per_thousand: Decimal, sum_insured: Decimal, *, age: int | None, category: str,
          members: int, frequency: str, risk_score: int | None, ncb_years: int = 0) -> dict:
    base = rate_per_thousand * sum_insured / 1000
    member_factor = Decimal("1.0") + Decimal("0.45") * max(members - 1, 0)       # family floater
    ncb = max(Decimal("1.0") - Decimal("0.05") * min(ncb_years, 5), Decimal("0.75"))  # no-claim bonus
    annual_net = base * age_factor(age, category) * member_factor * risk_loading(risk_score) * ncb
    annual_gross = annual_net * (1 + GST) * FREQ_FACTOR[frequency]
    q = Decimal("0.01")
    return {
        "annual_premium": annual_gross.quantize(q, ROUND_HALF_UP),
        "instalment": (annual_gross / INSTALMENTS[frequency]).quantize(q, ROUND_HALF_UP),
        "breakdown": {"base": str(base.quantize(q)), "age_factor": str(age_factor(age, category)),
                      "member_factor": str(member_factor), "risk_loading": str(risk_loading(risk_score)),
                      "ncb_factor": str(ncb), "gst": str(GST), "frequency_factor": str(FREQ_FACTOR[frequency])},
    }


def policy_number(category: str) -> str:
    return f"IF-{category[:3].upper()}-{date.today():%y%m}-{secrets.token_hex(4).upper()}"


def prorated_refund(annual_premium: Decimal, start: date, end: date, cancel_on: date, paid: bool,
                    free_look_days: int = 15) -> Decimal:
    """Full refund in free-look period; otherwise unexpired portion minus 10% admin charge."""
    if not paid:
        return Decimal("0.00")
    if (cancel_on - start).days <= free_look_days:
        return annual_premium
    total = (end - start).days or 1
    remaining = max((end - cancel_on).days, 0)
    return (annual_premium * Decimal(remaining) / Decimal(total) * Decimal("0.90")).quantize(Decimal("0.01"))


def next_due(start: date, frequency: str) -> date:
    return start + timedelta(days={"annual": 365, "quarterly": 91, "monthly": 30}[frequency])
