"""Product catalogue view used by the AI engines.

In-cluster this is refreshed from policy-service `/policy-types` (5-min TTL
cache); the static copy below is the offline/harness fallback and is kept in
sync with policy-service seed data + knowledge-base/policy_kb (the harness
fails if a recommended product is missing from either: 'hallucinated product').
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    code: str
    name: str
    category: str
    rate_per_thousand: float
    min_age: int
    max_age: int
    min_si: float
    max_si: float
    max_members: int
    kb_source: str


CATALOG: dict[str, Product] = {p.code: p for p in [
    Product("HEALTH_SHIELD", "Health Shield Individual", "health", 9.5, 18, 65, 3e5, 2.5e6, 1, "policy_kb/health_shield.md"),
    Product("FAMILY_FLOATER", "Family Floater Plus", "health", 12.0, 0, 65, 5e5, 5e6, 6, "policy_kb/family_floater.md"),
    Product("SENIOR_CARE", "Senior Care Health", "health", 28.0, 60, 80, 3e5, 1.5e6, 2, "policy_kb/senior_care.md"),
    Product("TERM_LIFE", "Secure Term Life", "life", 1.2, 18, 60, 2.5e6, 1e8, 1, "policy_kb/term_life.md"),
    Product("MOTOR_COMP", "Motor Comprehensive", "motor", 22.0, 18, 75, 2e5, 5e6, 1, "policy_kb/motor_comprehensive.md"),
    Product("HOME_SECURE", "Home Secure", "home", 0.9, 18, 100, 1e6, 5e7, 1, "policy_kb/home_secure.md"),
    Product("TRAVEL_GLOBAL", "Travel Global", "travel", 4.0, 0, 70, 1e6, 4e7, 6, "policy_kb/travel_global.md"),
    Product("CORP_GROUP_HEALTH", "Corporate Group Health", "group_health", 7.5, 18, 65, 2e5, 1e6, 5000,
            "policy_kb/corporate_group_health.md"),
]}

PRODUCT_NAMES = {p.name.lower() for p in CATALOG.values()}


def estimate_premium(p: Product, sum_insured: float, age: int | None, members: int, risk_score: int | None) -> float:
    """Mirror of policy-service pricing (authoritative quote = policy-service POST /quote)."""
    base = p.rate_per_thousand * sum_insured / 1000
    af = 1.0
    if age is not None and p.category not in {"motor", "home", "travel"}:
        af = next(f for lim, f in [(25, .85), (35, 1.0), (45, 1.3), (55, 1.75), (65, 2.4), (200, 3.2)] if age <= lim)
    mf = 1 + 0.45 * max(members - 1, 0) if p.category != "group_health" else members * 0.9
    rl = 1.0 if risk_score is None else (0.95 if risk_score < 30 else min(1 + (risk_score - 30) / 100, 1.6))
    return round(base * af * mf * rl * 1.18, 2)
