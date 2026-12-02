from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BenefitIn(BaseModel):
    name: str = Field(max_length=120)
    description: str | None = None
    coverage_limit: Decimal | None = Field(default=None, ge=0)
    waiting_period_days: int = Field(default=0, ge=0, le=1460)


class BenefitOut(BenefitIn):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class PolicyTypeIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9_]{3,40}$")
    name: str = Field(max_length=120)
    category: Literal["health", "life", "motor", "home", "travel", "group_health"]
    description: str
    rate_per_thousand: Decimal = Field(gt=0, le=1000)
    min_age: int = Field(default=18, ge=0, le=100)
    max_age: int = Field(default=65, ge=0, le=120)
    min_sum_insured: Decimal = Field(gt=0)
    max_sum_insured: Decimal = Field(gt=0)
    term_months: int = Field(default=12, ge=1, le=480)
    max_members: int = Field(default=1, ge=1, le=5000)
    benefits: list[BenefitIn] = Field(default_factory=list)


class PolicyTypeUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    rate_per_thousand: Decimal | None = Field(default=None, gt=0)
    is_active: bool | None = None
    max_sum_insured: Decimal | None = Field(default=None, gt=0)


class PolicyTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name: str
    category: str
    description: str
    rate_per_thousand: Decimal
    min_age: int
    max_age: int
    min_sum_insured: Decimal
    max_sum_insured: Decimal
    term_months: int
    max_members: int
    is_active: bool
    benefits: list[BenefitOut]


class Member(BaseModel):
    name: str = Field(max_length=120)
    relation: Literal["self", "spouse", "child", "parent", "employee"]
    age: int = Field(ge=0, le=120)


class PolicyCreate(BaseModel):
    policy_type_code: str
    sum_insured: Decimal = Field(gt=0)
    premium_frequency: Literal["monthly", "quarterly", "annual"] = "annual"
    start_date: date | None = None
    insured_members: list[Member] = Field(default_factory=list, max_length=5000)
    nominee: dict | None = None
    age: int | None = Field(default=None, ge=0, le=120, description="Proposer age (for quote)")
    risk_score: int | None = Field(default=None, ge=0, le=100)
    customer_id: uuid.UUID | None = Field(default=None, description="Agents/admins buying on behalf")


class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    policy_number: str
    customer_id: uuid.UUID
    status: str
    sum_insured: Decimal
    premium_amount: Decimal
    annual_premium: Decimal
    premium_frequency: str
    next_due_date: date | None
    start_date: date
    end_date: date
    renewal_count: int
    claims_count: int
    risk_score: int | None
    insured_members: list
    policy_type: PolicyTypeOut


class QuoteOut(BaseModel):
    annual_premium: Decimal
    instalment: Decimal
    breakdown: dict


class CancelOut(BaseModel):
    policy: PolicyOut
    refund_amount: Decimal
