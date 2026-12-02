from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

_PWD = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{12,128}$")


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    date_of_birth: date | None = None
    customer_type: Literal["individual", "corporate"] = "individual"

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        if not _PWD.match(v):
            raise ValueError("Password needs 12+ chars with upper, lower, digit and symbol")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)
    otp: str | None = Field(default=None, pattern=r"^\d{6}$")


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
    expires_in: int
    roles: list[str]


class RefreshRequest(BaseModel):
    refresh_token: str


class HealthDeclaration(BaseModel):
    smoker: bool = False
    bmi: float | None = Field(default=None, ge=10, le=70)
    pre_existing_conditions: list[str] = Field(default_factory=list, max_length=20)
    hospitalised_last_5y: bool = False


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    occupation: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    family_size: int | None = Field(default=None, ge=1, le=20)
    annual_income: float | None = Field(default=None, ge=0, le=1e10)
    health_declaration: HealthDeclaration | None = None
    health_consent: bool | None = None
    ai_profiling_consent: bool | None = None


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    full_name: str
    phone: str | None
    date_of_birth: date | None
    gender: str | None
    occupation: str | None
    city: str | None
    state: str | None
    country: str
    family_size: int
    customer_type: str
    status: str
    kyc_status: str
    mfa_enabled: bool
    ai_profiling_consent: bool
    roles: list[str]
    created_at: datetime


class KycRequest(BaseModel):
    doc_type: Literal["aadhaar", "pan", "passport", "driving_license", "cin"]
    doc_number: str = Field(min_length=6, max_length=20)
    blob_uri: str | None = Field(default=None, max_length=500,
                                 description="SAS-uploaded document in Blob Storage (kyc container)")


class KycResponse(BaseModel):
    id: uuid.UUID
    doc_type: str
    doc_number_last4: str
    status: str
    auto_check_score: int | None


class KycDecision(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=300)


class UserStatusUpdate(BaseModel):
    status: Literal["active", "suspended", "closed"]
    reason: str = Field(min_length=3, max_length=300)


class MfaSetupResponse(BaseModel):
    otpauth_uri: str


class MfaVerifyRequest(BaseModel):
    otp: str = Field(pattern=r"^\d{6}$")


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def strong(cls, v: str) -> str:
        if not _PWD.match(v):
            raise ValueError("Password needs 12+ chars with upper, lower, digit and symbol")
        return v
