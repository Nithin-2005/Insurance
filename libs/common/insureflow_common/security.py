"""JWT issuing/validation + RBAC dependencies.

* The User Service is the only holder of the signing key (RS256 in prod, key in
  Azure Key Vault). All other services only hold the public key / JWKS.
* Azure API Management also validates the token at the edge (validate-jwt
  policy), so services perform defence-in-depth validation, not first-line.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import ServiceSettings, get_settings


class Role(StrEnum):
    CUSTOMER = "customer"
    AGENT = "agent"
    CLAIMS_ADJUSTER = "claims_adjuster"
    FRAUD_ANALYST = "fraud_analyst"
    ADMIN = "admin"
    SERVICE = "service"  # machine-to-machine (client-credentials)


@dataclass(frozen=True)
class Principal:
    subject: uuid.UUID
    roles: frozenset[str]
    email: str | None = None
    mfa: bool = False
    token_id: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)

    def has_any(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    @property
    def is_staff(self) -> bool:
        return self.has_any(Role.ADMIN, Role.CLAIMS_ADJUSTER, Role.FRAUD_ANALYST, Role.AGENT, Role.SERVICE)


def _signing_key(s: ServiceSettings) -> str:
    if s.jwt_algorithm == "RS256":
        if not s.jwt_private_key:
            raise RuntimeError("RS256 requires JWT_PRIVATE_KEY (mounted from Key Vault)")
        return s.jwt_private_key
    return s.jwt_secret


def _verify_key(s: ServiceSettings) -> str:
    if s.jwt_algorithm == "RS256":
        if not s.jwt_public_key:
            raise RuntimeError("RS256 requires JWT_PUBLIC_KEY")
        return s.jwt_public_key
    return s.jwt_secret


def issue_token(
    subject: uuid.UUID,
    roles: list[str],
    *,
    email: str | None = None,
    mfa: bool = False,
    token_type: str = "access",
    settings: ServiceSettings | None = None,
) -> tuple[str, str, int]:
    """Return (jwt, jti, ttl_seconds)."""
    s = settings or get_settings()
    ttl = s.access_token_ttl_seconds if token_type == "access" else s.refresh_token_ttl_seconds
    now = datetime.now(timezone.utc)
    jti = str(uuid.uuid4())
    claims = {
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "sub": str(subject),
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(seconds=ttl),
        "jti": jti,
        "typ": token_type,
        "roles": roles,
        "email": email,
        "amr": ["pwd", "otp"] if mfa else ["pwd"],
    }
    return jwt.encode(claims, _signing_key(s), algorithm=s.jwt_algorithm), jti, ttl


def decode_token(token: str, *, expected_type: str = "access", settings: ServiceSettings | None = None) -> dict:
    s = settings or get_settings()
    try:
        claims = jwt.decode(
            token,
            _verify_key(s),
            algorithms=[s.jwt_algorithm],  # pin algorithm: blocks alg=none / alg-confusion
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "jti"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"}) from exc
    if claims.get("typ") != expected_type:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong token type")
    return claims


_bearer = HTTPBearer(auto_error=False)


async def get_principal(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token",
                            headers={"WWW-Authenticate": "Bearer"})
    c = decode_token(creds.credentials)
    return Principal(
        subject=uuid.UUID(c["sub"]),
        roles=frozenset(c.get("roles", [])),
        email=c.get("email"),
        mfa="otp" in c.get("amr", []),
        token_id=c.get("jti"),
    )


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_roles(*roles: str, require_mfa: bool = False):
    """RBAC guard. Admin / privileged actions additionally demand an MFA-backed token."""

    async def _guard(p: CurrentPrincipal) -> Principal:
        if not p.has_any(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        if require_mfa and not p.mfa and Role.SERVICE not in p.roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "MFA required for this operation")
        return p

    return _guard


def ensure_owner_or_staff(p: Principal, owner_id: uuid.UUID) -> None:
    """Object-level authorisation (OWASP API1: BOLA)."""
    if p.subject != owner_id and not p.is_staff:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")  # don't leak existence
