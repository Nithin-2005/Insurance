from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.app import get_session
from insureflow_common.audit import audit
from insureflow_common.events import TOPIC_CLAIM, Event, stage_event
from insureflow_common.security import CurrentPrincipal, Principal, Role, ensure_owner_or_staff, require_roles

from . import domain
from .models import AuditLog, Claim, ClaimDocument, ClaimEvent, Outbox

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
Adjuster = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.CLAIMS_ADJUSTER, Role.FRAUD_ANALYST))]
Staff = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.CLAIMS_ADJUSTER, Role.FRAUD_ANALYST,
                                                   Role.SERVICE, Role.AGENT))]


# ------------------------------------------------------------------ schemas
class ClaimCreate(BaseModel):
    policy_id: uuid.UUID
    claim_type: Literal["hospitalisation", "accident", "death", "theft", "fire", "flood", "vehicle_damage",
                        "travel_medical", "other"]
    incident_date: date
    description: str = Field(min_length=20, max_length=4000)
    amount_claimed: Decimal = Field(gt=0, le=Decimal("100000000"))


class ClaimUpdate(BaseModel):
    """Customers may edit/withdraw early; staff take decisions."""
    action: Literal["update", "withdraw", "approve", "reject", "investigate", "mark_paid", "assign"]
    description: str | None = Field(default=None, max_length=4000)
    amount_approved: Decimal | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=500)
    assignee: uuid.UUID | None = None


class DocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    doc_type: str
    file_name: str
    content_type: str
    size_bytes: int
    scan_status: str
    uploaded_at: datetime


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    from_status: str | None
    to_status: str
    actor_type: str
    note: str | None
    created_at: datetime


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    claim_number: str
    policy_id: uuid.UUID
    customer_id: uuid.UUID
    claim_type: str
    incident_date: date
    description: str
    amount_claimed: Decimal
    amount_approved: Decimal | None
    status: str
    fraud_score: float | None
    fraud_band: str | None
    decision_reason: str | None
    created_at: datetime
    documents: list[DocOut]
    events: list[EventOut]


class ClaimStaffOut(ClaimOut):
    ai_validation: dict
    assigned_to: uuid.UUID | None


def _out(c: Claim, p: Principal):
    """Customers don't see raw fraud signals (prevents adversarial probing of the model)."""
    if p.is_staff:
        return ClaimStaffOut.model_validate(c)
    o = ClaimOut.model_validate(c)
    return o.model_copy(update={"fraud_score": None, "fraud_band": None})


def _move(c: Claim, target: str, actor: Principal | None, note: str | None, actor_type: str = "user") -> None:
    try:
        new = domain.transition(c.status, target)
    except domain.InvalidTransition as e:
        raise HTTPException(409, str(e)) from e
    c.events.append(ClaimEvent(from_status=c.status, to_status=new, actor_id=actor.subject if actor else None,
                               actor_type=actor_type, note=note))
    c.status = new


def _evt(kind: str, c: Claim, **data) -> Event:
    return Event(type=f"insureflow.claim.{kind}.v1", source="/claims-service", subject=str(c.id),
                 data={"claim_id": str(c.id), "claim_number": c.claim_number, "policy_id": str(c.policy_id),
                       "customer_id": str(c.customer_id), "status": c.status, **data})


async def _get(session: AsyncSession, claim_id: uuid.UUID, p: Principal) -> Claim:
    c = await session.get(Claim, claim_id)
    if c is None:
        raise HTTPException(404, "Not found")
    ensure_owner_or_staff(p, c.customer_id)
    return c


# ------------------------------------------------------------------ endpoints (spec)
@router.post("/claim", status_code=201, tags=["claims"])
async def file_claim(body: ClaimCreate, p: CurrentPrincipal, request: Request, session: Session):
    if body.incident_date > date.today():
        raise HTTPException(422, "Incident date cannot be in the future")
    auth = {"Authorization": request.headers.get("authorization", "")}
    try:  # policy-service enforces ownership on this call (token forwarded)
        policy = await request.app.state.policy_client.get_json(f"/policy/{body.policy_id}", headers=auth)
    except Exception as e:
        raise HTTPException(422, "Policy not found or not accessible") from e
    start = date.fromisoformat(policy["start_date"])
    end = date.fromisoformat(policy["end_date"])
    in_force = policy["status"] == "active" and start <= body.incident_date <= end
    if body.amount_claimed > Decimal(str(policy["sum_insured"])):
        raise HTTPException(422, "Amount exceeds sum insured")
    since = datetime.now(timezone.utc) - timedelta(days=365)
    prior = (await session.execute(select(func.count()).where(Claim.customer_id == p.subject,
                                                               Claim.created_at >= since))).scalar_one()
    features = {"customer_id": str(p.subject), "claim_amount": float(body.amount_claimed),
                "sum_insured": float(policy["sum_insured"]), "policy_age_days": (body.incident_date - start).days,
                "prior_claims_12m": prior, "evidence_count": 0, "duplicate_evidence": False,
                "claim_type": body.claim_type, "description": body.description,
                "days_to_report": (date.today() - body.incident_date).days}
    try:
        ai = await request.app.state.ai_client.post_json("/fraud-score", features, headers=auth)
    except Exception:
        ai = domain.rule_based_fraud(body.amount_claimed, Decimal(str(policy["sum_insured"])),
                                     features["policy_age_days"], prior, 0, False)
    status, note = domain.initial_status(ai["fraud_probability"], body.amount_claimed, in_force)
    c = Claim(claim_number=domain.claim_number(), policy_id=body.policy_id, customer_id=p.subject,
              claim_type=body.claim_type, incident_date=body.incident_date, description=body.description,
              amount_claimed=body.amount_claimed, fraud_score=ai["fraud_probability"],
              fraud_band=domain.band(ai["fraud_probability"]), ai_validation=ai, status="submitted",
              events=[ClaimEvent(to_status="submitted", actor_id=p.subject, note="Claim filed")])
    session.add(c)
    _move(c, status, None, note, actor_type="ai")
    if status == "approved":
        c.amount_approved, c.decided_at = body.amount_claimed, datetime.now(timezone.utc)
    await session.flush()
    stage_event(session, Outbox, TOPIC_CLAIM, _evt("submitted", c, amount=str(c.amount_claimed)))
    if status == "approved":
        stage_event(session, Outbox, TOPIC_CLAIM, _evt("approved", c, amount=str(c.amount_approved)))
    await audit(session, AuditLog, actor_id=p.subject, action="claim.file", resource_type="claim",
                resource_id=str(c.id), details={"fraud": ai["fraud_probability"], "routed": status})
    await session.refresh(c, ["documents", "events"])
    return _out(c, p)


@router.post("/claim/{claim_id}/documents", status_code=201, response_model=DocOut, tags=["claims"])
async def upload_evidence(claim_id: uuid.UUID, p: CurrentPrincipal, request: Request, session: Session,
                          file: UploadFile = File(...),
                          doc_type: str = Form("evidence", pattern=r"^[a-z_]{3,40}$")):
    c = await _get(session, claim_id, p)
    if c.status not in {"submitted", "under_review", "investigation"}:
        raise HTTPException(409, "Evidence can't be added at this stage")
    data = await file.read(domain.MAX_BYTES + 1)
    try:
        domain.sniff(data, file.content_type or "")
    except ValueError as e:
        raise HTTPException(415, str(e)) from e
    digest = domain.sha256(data)
    dup = (await session.execute(select(ClaimDocument.claim_id).where(ClaimDocument.sha256 == digest,
                                                                      ClaimDocument.claim_id != c.id))).first()
    key = f"claims/{c.id}/{uuid.uuid4()}"
    uri = await request.app.state.blob.put(key, data, file.content_type)
    doc = ClaimDocument(claim_id=c.id, doc_type=doc_type, file_name=(file.filename or "upload")[:255],
                        content_type=file.content_type, size_bytes=len(data), sha256=digest, blob_uri=uri,
                        uploaded_by=p.subject)
    c.documents.append(doc)
    if dup:
        c.ai_validation = {**c.ai_validation, "duplicate_evidence": True,
                           "reasons": [*c.ai_validation.get("reasons", []), "Evidence file reused from another claim"]}
        c.fraud_score = max(c.fraud_score or 0, 0.75)
        c.fraud_band = "high"
        if c.status in {"submitted", "under_review"}:
            _move(c, "investigation", None, "Duplicate evidence detected", actor_type="ai")
    await session.flush()
    stage_event(session, Outbox, TOPIC_CLAIM, _evt("evidence_uploaded", c, document_id=str(doc.id)))
    return doc


@router.get("/claim/{claim_id}", tags=["claims"])
async def get_claim(claim_id: uuid.UUID, p: CurrentPrincipal, session: Session):
    return _out(await _get(session, claim_id, p), p)


@router.put("/claim/{claim_id}", tags=["claims"])
async def update_claim(claim_id: uuid.UUID, body: ClaimUpdate, p: CurrentPrincipal, session: Session):
    c = await _get(session, claim_id, p)
    staff_actions = {"approve", "reject", "investigate", "mark_paid", "assign"}
    if body.action in staff_actions and not p.has_any(Role.ADMIN, Role.CLAIMS_ADJUSTER, Role.FRAUD_ANALYST):
        raise HTTPException(403, "Insufficient role")
    if body.action in {"approve", "reject"} and c.amount_claimed > domain.STP_LIMIT * 10 and not p.mfa:
        raise HTTPException(403, "MFA required for high-value decisions")
    match body.action:
        case "update":
            if c.status != "submitted" and c.status != "under_review":
                raise HTTPException(409, "Claim can no longer be edited")
            if body.description:
                c.description = body.description
        case "withdraw":
            _move(c, "withdrawn", p, body.reason or "Withdrawn by customer")
        case "approve":
            amt = body.amount_approved or c.amount_claimed
            if amt > c.amount_claimed:
                raise HTTPException(422, "Approved amount exceeds claimed amount")
            _move(c, "approved", p, body.reason, actor_type="staff")
            c.amount_approved, c.decided_at, c.decision_reason = amt, datetime.now(timezone.utc), body.reason
            stage_event(session, Outbox, TOPIC_CLAIM, _evt("approved", c, amount=str(amt)))
        case "reject":
            if not body.reason:
                raise HTTPException(422, "A rejection reason is mandatory (regulatory requirement)")
            _move(c, "rejected", p, body.reason, actor_type="staff")
            c.decided_at, c.decision_reason = datetime.now(timezone.utc), body.reason
            stage_event(session, Outbox, TOPIC_CLAIM, _evt("rejected", c, reason=body.reason))
        case "investigate":
            _move(c, "investigation", p, body.reason, actor_type="staff")
        case "mark_paid":
            _move(c, "paid", p, body.reason, actor_type="system")
        case "assign":
            c.assigned_to = body.assignee
    stage_event(session, Outbox, TOPIC_CLAIM, _evt("status_changed", c, action=body.action))
    await audit(session, AuditLog, actor_id=p.subject, action=f"claim.{body.action}", resource_type="claim",
                resource_id=str(c.id), details=body.model_dump(mode="json", exclude_none=True))
    await session.flush()
    return _out(c, p)


@router.get("/claims", tags=["claims"])
async def list_claims(p: CurrentPrincipal, session: Session, status: str | None = None,
                      fraud_band: str | None = None, limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Claim).order_by(Claim.created_at.desc()).limit(limit).offset(offset)
    if not p.is_staff:
        stmt = stmt.where(Claim.customer_id == p.subject)
    if status:
        stmt = stmt.where(Claim.status == status)
    if fraud_band and p.is_staff:
        stmt = stmt.where(Claim.fraud_band == fraud_band)
    return [_out(c, p) for c in (await session.execute(stmt)).scalars()]


# ------------------------------------------------------------------ admin / internal
@router.get("/admin/stats", tags=["admin"])
async def stats(_: Staff, session: Session):
    by_status = dict((await session.execute(select(Claim.status, func.count()).group_by(Claim.status))).all())
    by_band = dict((await session.execute(select(Claim.fraud_band, func.count()).group_by(Claim.fraud_band))).all())
    paid = (await session.execute(select(func.coalesce(func.sum(Claim.amount_approved), 0))
                                  .where(Claim.status.in_(["approved", "paid"])))).scalar_one()
    return {"total_claims": sum(by_status.values()), "by_status": by_status, "by_fraud_band": by_band,
            "pending": by_status.get("under_review", 0) + by_status.get("investigation", 0) +
                       by_status.get("submitted", 0), "approved_amount": str(paid)}


@router.get("/internal/customers/{customer_id}/claims", tags=["internal"])
async def customer_claims(customer_id: uuid.UUID, _: Staff, session: Session):
    rows = (await session.execute(select(Claim).where(Claim.customer_id == customer_id)
                                  .order_by(Claim.created_at.desc()).limit(20))).scalars()
    return [{"claim_id": str(c.id), "claim_number": c.claim_number, "policy_id": str(c.policy_id),
             "type": c.claim_type, "status": c.status, "amount_claimed": float(c.amount_claimed),
             "amount_approved": float(c.amount_approved) if c.amount_approved else None,
             "incident_date": str(c.incident_date), "filed_at": c.created_at.isoformat(),
             "fraud_band": c.fraud_band} for c in rows]
