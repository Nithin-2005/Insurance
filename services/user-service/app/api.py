from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.audit import audit
from insureflow_common.crypto import cipher
from insureflow_common.events import TOPIC_USER, Event, stage_event
from insureflow_common.security import (CurrentPrincipal, Principal, Role, decode_token, issue_token,
                                        require_roles)

from . import schemas as s
from .models import AuditLog, KycDocument, Outbox, RefreshToken, User
from .models import Role as RoleRow

router = APIRouter()
ph = PasswordHasher()  # Argon2id, OWASP-recommended parameters
MAX_FAILED_LOGINS = 5
LOCKOUT = timedelta(minutes=15)
# Pre-computed hash so unknown-email logins take the same time (no user enumeration).
_DUMMY_HASH = ph.hash("dummy-password-for-timing")


async def get_session(request: Request):
    async for sess in request.app.state.db.session():
        yield sess

Session = Annotated[AsyncSession, Depends(get_session)]


def _event(type_: str, subject: uuid.UUID, **data) -> Event:
    return Event(type=f"insureflow.user.{type_}.v1", source="/user-service", subject=str(subject), data=data)


async def _role(session: AsyncSession, name: str) -> RoleRow:
    row = (await session.execute(select(RoleRow).where(RoleRow.name == name))).scalar_one_or_none()
    if row is None:
        row = RoleRow(name=name, description=f"{name} role")
        session.add(row)
        await session.flush()
    return row


async def _issue_pair(session: AsyncSession, user: User, mfa: bool) -> s.TokenResponse:
    access, _, ttl = issue_token(user.id, user.role_names, email=user.email, mfa=mfa)
    refresh, jti, rttl = issue_token(user.id, user.role_names, email=user.email, mfa=mfa, token_type="refresh")
    session.add(RefreshToken(user_id=user.id, jti=jti,
                             expires_at=datetime.now(timezone.utc) + timedelta(seconds=rttl)))
    return s.TokenResponse(access_token=access, refresh_token=refresh, expires_in=ttl, roles=user.role_names)


def _profile(u: User) -> s.ProfileResponse:
    return s.ProfileResponse.model_validate({**{c: getattr(u, c) for c in s.ProfileResponse.model_fields
                                                if c != "roles"}, "roles": u.role_names})


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


# ----------------------------------------------------------------------------- auth
@router.post("/register", status_code=201, response_model=s.ProfileResponse, tags=["auth"])
async def register(body: s.RegisterRequest, session: Session, request: Request):
    if (await session.execute(select(User.id).where(func.lower(User.email) == body.email.lower()))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=body.email.lower(), password_hash=ph.hash(body.password), full_name=body.full_name,
                phone=body.phone, date_of_birth=body.date_of_birth, customer_type=body.customer_type)
    user.roles = [await _role(session, Role.CUSTOMER)]
    session.add(user)
    await session.flush()
    stage_event(session, Outbox, TOPIC_USER, _event("registered", user.id, email=user.email, name=user.full_name))
    await audit(session, AuditLog, actor_id=user.id, action="user.register", resource_type="user",
                resource_id=str(user.id), ip=request.client.host if request.client else None)
    return _profile(user)


@router.post("/login", response_model=s.TokenResponse, tags=["auth"])
async def login(body: s.LoginRequest, session: Session, request: Request):
    user = (await session.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if user is None:
        try:
            ph.verify(_DUMMY_HASH, body.password)
        except VerifyMismatchError:
            pass
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if user.locked_until and _aware(user.locked_until) > now:
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked")
    try:
        ph.verify(user.password_hash, body.password)
    except VerifyMismatchError:
        user.failed_login_count += 1
        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until, user.failed_login_count = now + LOCKOUT, 0
        await audit(session, AuditLog, actor_id=user.id, action="auth.login_failed", resource_type="user",
                    resource_id=str(user.id))
        await session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if user.status in {"suspended", "closed"}:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Account is not active")
    mfa_ok = False
    if user.mfa_enabled:
        if not body.otp:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA code required",
                                headers={"X-MFA-Required": "totp"})
        if not pyotp.TOTP(cipher.decrypt(user.mfa_secret_enc)).verify(body.otp, valid_window=1):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid MFA code")
        mfa_ok = True
    if ph.check_needs_rehash(user.password_hash):
        user.password_hash = ph.hash(body.password)
    user.failed_login_count, user.last_login_at = 0, now
    await audit(session, AuditLog, actor_id=user.id, action="auth.login", resource_type="user",
                resource_id=str(user.id), details={"mfa": mfa_ok},
                ip=request.client.host if request.client else None)
    return await _issue_pair(session, user, mfa_ok)


@router.post("/token/refresh", response_model=s.TokenResponse, tags=["auth"])
async def refresh(body: s.RefreshRequest, session: Session):
    claims = decode_token(body.refresh_token, expected_type="refresh")
    rt = (await session.execute(select(RefreshToken).where(RefreshToken.jti == claims["jti"]))).scalar_one_or_none()
    if rt is None or rt.revoked:
        # Reuse of a rotated token => likely theft: revoke the whole family.
        if rt is not None:
            for t in (await session.execute(select(RefreshToken).where(RefreshToken.user_id == rt.user_id))).scalars():
                t.revoked = True
            await session.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Refresh token revoked")
    rt.revoked = True
    user = await session.get(User, uuid.UUID(claims["sub"]))
    if user is None or user.status in {"suspended", "closed"}:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not active")
    return await _issue_pair(session, user, "otp" in claims.get("amr", []))


@router.post("/mfa/setup", response_model=s.MfaSetupResponse, tags=["auth"])
async def mfa_setup(p: CurrentPrincipal, session: Session):
    user = await session.get(User, p.subject)
    secret = pyotp.random_base32()
    user.mfa_secret_enc = cipher.encrypt(secret)
    return s.MfaSetupResponse(otpauth_uri=pyotp.TOTP(secret).provisioning_uri(user.email, issuer_name="InsureFlow AI"))


@router.post("/mfa/verify", status_code=204, tags=["auth"])
async def mfa_verify(body: s.MfaVerifyRequest, p: CurrentPrincipal, session: Session):
    user = await session.get(User, p.subject)
    if not user.mfa_secret_enc or not pyotp.TOTP(cipher.decrypt(user.mfa_secret_enc)).verify(body.otp, valid_window=1):
        raise HTTPException(400, "Invalid code")
    user.mfa_enabled = True
    await audit(session, AuditLog, actor_id=user.id, action="auth.mfa_enabled", resource_type="user",
                resource_id=str(user.id))


@router.post("/password/forgot", status_code=202, tags=["auth"])
async def forgot_password(body: s.ForgotPasswordRequest, session: Session):
    user = (await session.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    if user:
        token, _, _ = issue_token(user.id, [], email=user.email, token_type="reset")
        stage_event(session, Outbox, TOPIC_USER, _event("password_reset_requested", user.id,
                                                        email=user.email, reset_token=token))
    return {"message": "If the account exists, a reset link has been sent."}  # identical response either way


@router.post("/password/reset", status_code=204, tags=["auth"])
async def reset_password(body: s.ResetPasswordRequest, session: Session):
    claims = decode_token(body.token, expected_type="reset")
    user = await session.get(User, uuid.UUID(claims["sub"]))
    if user is None:
        raise HTTPException(400, "Invalid token")
    user.password_hash = ph.hash(body.new_password)
    for t in (await session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id))).scalars():
        t.revoked = True


# ----------------------------------------------------------------------------- profile
@router.get("/profile", response_model=s.ProfileResponse, tags=["profile"])
async def get_profile(p: CurrentPrincipal, session: Session):
    user = await session.get(User, p.subject)
    if user is None:
        raise HTTPException(404, "Not found")
    return _profile(user)


@router.put("/profile", response_model=s.ProfileResponse, tags=["profile"])
async def update_profile(body: s.ProfileUpdate, p: CurrentPrincipal, session: Session):
    user = await session.get(User, p.subject)
    data = body.model_dump(exclude_unset=True)
    if "annual_income" in data:
        user.annual_income_enc = cipher.encrypt(data.pop("annual_income"))
    consent = data.pop("health_consent", None)
    if consent is not None:
        user.health_consent_at = datetime.now(timezone.utc) if consent else None
        if not consent:
            user.health_declaration_enc = None  # withdrawal of consent => erase
    if (hd := data.pop("health_declaration", None)) is not None:
        if not user.health_consent_at:
            raise HTTPException(422, "Explicit consent is required before storing health details")
        user.health_declaration_enc = cipher.encrypt(hd)
    for k, v in data.items():
        setattr(user, k, v)
    stage_event(session, Outbox, TOPIC_USER, _event("profile_updated", user.id, fields=sorted(body.model_fields_set)))
    await audit(session, AuditLog, actor_id=p.subject, action="profile.update", resource_type="user",
                resource_id=str(user.id), details={"fields": sorted(body.model_fields_set)})
    return _profile(user)


# ----------------------------------------------------------------------------- KYC
def _auto_check(doc_type: str, number: str) -> int:
    """Format validation as a first-pass score. Production: Azure AI Document Intelligence
    (ID model) extracts fields from the uploaded image and cross-checks name/DOB."""
    patterns = {"pan": r"^[A-Z]{5}[0-9]{4}[A-Z]$", "aadhaar": r"^[2-9][0-9]{11}$",
                "passport": r"^[A-Z][0-9]{7}$", "driving_license": r"^[A-Z]{2}[0-9]{2}[0-9A-Z]{9,13}$",
                "cin": r"^[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}$"}
    import re
    return 90 if re.match(patterns[doc_type], number.strip().upper()) else 20


@router.post("/verify-kyc", status_code=202, response_model=s.KycResponse, tags=["kyc"])
async def verify_kyc(body: s.KycRequest, p: CurrentPrincipal, session: Session):
    idx = cipher.blind_index(body.doc_number)
    dup = (await session.execute(select(KycDocument).where(KycDocument.doc_number_index == idx,
                                                           KycDocument.user_id != p.subject,
                                                           KycDocument.status != "rejected"))).first()
    score = _auto_check(body.doc_type, body.doc_number)
    if dup:
        score = 0  # same identity document on another account: synthetic-identity red flag
    doc = KycDocument(user_id=p.subject, doc_type=body.doc_type, doc_number_index=idx,
                      doc_number_last4=body.doc_number.strip()[-4:], blob_uri=body.blob_uri,
                      auto_check_score=score, status="rejected" if score < 30 else "pending",
                      rejection_reason="Automated validation failed" if score < 30 else None)
    session.add(doc)
    user = await session.get(User, p.subject)
    user.kyc_status = doc.status
    await session.flush()
    stage_event(session, Outbox, TOPIC_USER, _event("kyc_submitted", p.subject, kyc_id=str(doc.id), status=doc.status))
    await audit(session, AuditLog, actor_id=p.subject, action="kyc.submit", resource_type="kyc",
                resource_id=str(doc.id), details={"score": score, "duplicate": bool(dup)})
    return s.KycResponse(id=doc.id, doc_type=doc.doc_type, doc_number_last4=doc.doc_number_last4,
                         status=doc.status, auto_check_score=score)


# ----------------------------------------------------------------------------- admin
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN, require_mfa=True))]
AdminRead = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.AGENT))]


@router.get("/admin/users", response_model=list[s.ProfileResponse], tags=["admin"])
async def list_users(_: AdminRead, session: Session, status_: str | None = None, q: str | None = None,
                     limit: int = 50, offset: int = 0):
    stmt = select(User).order_by(User.created_at.desc()).limit(min(limit, 200)).offset(offset)
    if status_:
        stmt = stmt.where(User.status == status_)
    if q:
        stmt = stmt.where(func.lower(User.email).contains(q.lower()) | func.lower(User.full_name).contains(q.lower()))
    return [_profile(u) for u in (await session.execute(stmt)).scalars()]


@router.get("/admin/kyc", response_model=list[s.KycResponse], tags=["admin"])
async def pending_kyc(_: AdminRead, session: Session):
    rows = (await session.execute(select(KycDocument).where(KycDocument.status == "pending"))).scalars()
    return [s.KycResponse(id=d.id, doc_type=d.doc_type, doc_number_last4=d.doc_number_last4,
                          status=d.status, auto_check_score=d.auto_check_score) for d in rows]


@router.post("/admin/kyc/{kyc_id}/decision", response_model=s.KycResponse, tags=["admin"])
async def decide_kyc(kyc_id: uuid.UUID, body: s.KycDecision, p: Admin, session: Session):
    doc = await session.get(KycDocument, kyc_id)
    if doc is None:
        raise HTTPException(404, "Not found")
    doc.status = "verified" if body.approve else "rejected"
    doc.reviewed_by, doc.reviewed_at, doc.rejection_reason = p.subject, datetime.now(timezone.utc), body.reason
    user = await session.get(User, doc.user_id)
    user.kyc_status = doc.status
    if body.approve and user.status == "pending_kyc":
        user.status = "active"
    stage_event(session, Outbox, TOPIC_USER, _event("kyc_decided", user.id, approved=body.approve, email=user.email))
    await audit(session, AuditLog, actor_id=p.subject, action="kyc.decision", resource_type="kyc",
                resource_id=str(kyc_id), details={"approve": body.approve, "reason": body.reason})
    return s.KycResponse(id=doc.id, doc_type=doc.doc_type, doc_number_last4=doc.doc_number_last4,
                         status=doc.status, auto_check_score=doc.auto_check_score)


@router.put("/admin/users/{user_id}/status", response_model=s.ProfileResponse, tags=["admin"])
async def set_status(user_id: uuid.UUID, body: s.UserStatusUpdate, p: Admin, session: Session):
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Not found")
    user.status = body.status
    if body.status != "active":
        for t in (await session.execute(select(RefreshToken).where(RefreshToken.user_id == user_id))).scalars():
            t.revoked = True
    stage_event(session, Outbox, TOPIC_USER, _event("status_changed", user.id, status=body.status))
    await audit(session, AuditLog, actor_id=p.subject, action="user.status", resource_type="user",
                resource_id=str(user_id), details=body.model_dump())
    return _profile(user)


@router.get("/admin/stats", tags=["admin"])
async def stats(_: AdminRead, session: Session):
    total = (await session.execute(select(func.count(User.id)))).scalar_one()
    by_status = dict((await session.execute(select(User.status, func.count()).group_by(User.status))).all())
    pending_kyc = (await session.execute(select(func.count()).where(KycDocument.status == "pending"))).scalar_one()
    return {"total_customers": total, "by_status": by_status, "pending_kyc": pending_kyc}


# ----------------------------------------------------------------------------- internal (AI context)
Service = Annotated[Principal, Depends(require_roles(Role.SERVICE, Role.ADMIN))]


@router.get("/internal/users/{user_id}/context", tags=["internal"])
async def user_context(user_id: uuid.UUID, purpose: str, _: Service, session: Session):
    """Purpose-bound projection for the AI Context Builder (data minimisation, DPDP/GDPR)."""
    u = await session.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Not found")
    age = None
    if u.date_of_birth:
        t = date.today()
        age = t.year - u.date_of_birth.year - ((t.month, t.day) < (u.date_of_birth.month, u.date_of_birth.day))
    ctx = {"customer_id": str(u.id), "age": age, "city": u.city, "state": u.state, "country": u.country,
           "occupation": u.occupation, "family_size": u.family_size, "customer_type": u.customer_type,
           "kyc_status": u.kyc_status, "ai_profiling_consent": u.ai_profiling_consent,
           "annual_income": cipher.decrypt(u.annual_income_enc)}
    # Health data only leaves the service for underwriting purposes and only with consent.
    if purpose in {"recommendation", "risk"} and u.health_consent_at:
        ctx["health"] = cipher.decrypt(u.health_declaration_enc)
    return ctx


@router.get("/internal/users/{user_id}/contact", tags=["internal"])
async def user_contact(user_id: uuid.UUID, _: Service, session: Session):
    """Notification-service lookup; contact PII stays owned by user-service."""
    u = await session.get(User, user_id)
    if u is None:
        raise HTTPException(404, "Not found")
    return {"email": u.email, "phone": u.phone, "name": u.full_name}


# ----------------------------------------------------------------------------- OIDC discovery (APIM validate-jwt)
@router.get("/.well-known/openid-configuration", tags=["oidc"], include_in_schema=False)
async def oidc_config(request: Request):
    s_ = request.app.state.settings
    return {"issuer": s_.jwt_issuer, "jwks_uri": f"{s_.jwt_issuer}/.well-known/jwks.json",
            "id_token_signing_alg_values_supported": [s_.jwt_algorithm],
            "token_endpoint": f"{s_.jwt_issuer}/login", "response_types_supported": ["token"]}


@router.get("/.well-known/jwks.json", tags=["oidc"], include_in_schema=False)
async def jwks(request: Request):
    """Publishes only the public key; key rotation = publish new kid first, then switch signing."""
    s_ = request.app.state.settings
    if s_.jwt_algorithm != "RS256" or not s_.jwt_public_key:
        return {"keys": []}
    import json as _json
    from jwt.algorithms import RSAAlgorithm
    jwk = _json.loads(RSAAlgorithm.to_jwk(RSAAlgorithm(RSAAlgorithm.SHA256).prepare_key(s_.jwt_public_key)))
    return {"keys": [{**jwk, "use": "sig", "alg": "RS256", "kid": "insureflow-1"}]}
