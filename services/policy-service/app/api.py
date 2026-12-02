from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.app import get_session
from insureflow_common.audit import audit
from insureflow_common.events import TOPIC_POLICY, Event, stage_event
from insureflow_common.security import CurrentPrincipal, Principal, Role, ensure_owner_or_staff, require_roles

from . import domain
from . import schemas as s
from .models import AuditLog, Benefit, Outbox, Policy, PolicyType

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN, require_mfa=True))]
Staff = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.AGENT, Role.SERVICE))]


def _evt(kind: str, p: Policy, **data) -> Event:
    return Event(type=f"insureflow.policy.{kind}.v1", source="/policy-service", subject=str(p.id),
                 data={"policy_id": str(p.id), "policy_number": p.policy_number,
                       "customer_id": str(p.customer_id), **data})


async def _type_by_code(session: AsyncSession, code: str) -> PolicyType:
    pt = (await session.execute(select(PolicyType).where(PolicyType.code == code))).scalar_one_or_none()
    if pt is None or not pt.is_active:
        raise HTTPException(404, "Unknown or inactive policy type")
    return pt


async def _owned(session: AsyncSession, policy_id: uuid.UUID, p: Principal) -> Policy:
    pol = await session.get(Policy, policy_id)
    if pol is None:
        raise HTTPException(404, "Not found")
    ensure_owner_or_staff(p, pol.customer_id)
    return pol


# ------------------------------------------------------------------ catalogue (product management)
@router.get("/policy-types", response_model=list[s.PolicyTypeOut], tags=["catalogue"])
async def list_types(session: Session, category: str | None = None):
    stmt = select(PolicyType).where(PolicyType.is_active.is_(True)).order_by(PolicyType.name)
    if category:
        stmt = stmt.where(PolicyType.category == category)
    return (await session.execute(stmt)).scalars().all()


@router.post("/policy-types", status_code=201, response_model=s.PolicyTypeOut, tags=["catalogue"])
async def create_type(body: s.PolicyTypeIn, p: Admin, session: Session):
    if body.max_age < body.min_age or body.max_sum_insured < body.min_sum_insured:
        raise HTTPException(422, "Invalid ranges")
    pt = PolicyType(**body.model_dump(exclude={"benefits"}),
                    benefits=[Benefit(**b.model_dump()) for b in body.benefits])
    session.add(pt)
    await session.flush()
    await audit(session, AuditLog, actor_id=p.subject, action="policy_type.create", resource_type="policy_type",
                resource_id=str(pt.id))
    await session.refresh(pt, ["benefits"])
    return pt


@router.put("/policy-types/{type_id}", response_model=s.PolicyTypeOut, tags=["catalogue"])
async def update_type(type_id: uuid.UUID, body: s.PolicyTypeUpdate, p: Admin, session: Session):
    pt = await session.get(PolicyType, type_id)
    if pt is None:
        raise HTTPException(404, "Not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(pt, k, v)
    await audit(session, AuditLog, actor_id=p.subject, action="policy_type.update", resource_type="policy_type",
                resource_id=str(pt.id), details=body.model_dump(mode="json", exclude_unset=True))
    return pt


@router.delete("/policy-types/{type_id}", status_code=204, tags=["catalogue"])
async def retire_type(type_id: uuid.UUID, p: Admin, session: Session):
    """Soft-delete: products with in-force policies can't be hard-deleted (FK RESTRICT)."""
    pt = await session.get(PolicyType, type_id)
    if pt is None:
        raise HTTPException(404, "Not found")
    pt.is_active = False
    await audit(session, AuditLog, actor_id=p.subject, action="policy_type.retire", resource_type="policy_type",
                resource_id=str(pt.id))


@router.get("/compare", response_model=list[s.PolicyTypeOut], tags=["catalogue"])
async def compare(session: Session, codes: Annotated[list[str], Query(max_length=4)]):
    rows = (await session.execute(select(PolicyType).where(PolicyType.code.in_(codes)))).scalars().all()
    return sorted(rows, key=lambda r: codes.index(r.code))


@router.post("/quote", response_model=s.QuoteOut, tags=["catalogue"])
async def get_quote(body: s.PolicyCreate, session: Session):
    pt = await _type_by_code(session, body.policy_type_code)
    return domain.quote(pt.rate_per_thousand, body.sum_insured, age=body.age, category=pt.category,
                        members=max(len(body.insured_members), 1), frequency=body.premium_frequency,
                        risk_score=body.risk_score)


# ------------------------------------------------------------------ customer policies (spec endpoints)
@router.post("/policies", status_code=201, response_model=s.PolicyOut, tags=["policies"])
async def create_policy(body: s.PolicyCreate, p: CurrentPrincipal, session: Session):
    pt = await _type_by_code(session, body.policy_type_code)
    customer_id = body.customer_id if (body.customer_id and p.is_staff) else p.subject
    if not (pt.min_sum_insured <= body.sum_insured <= pt.max_sum_insured):
        raise HTTPException(422, f"Sum insured must be between {pt.min_sum_insured} and {pt.max_sum_insured}")
    members = max(len(body.insured_members), 1)
    if members > pt.max_members:
        raise HTTPException(422, f"{pt.name} covers at most {pt.max_members} members")
    for m in body.insured_members:
        if not (pt.min_age <= m.age <= pt.max_age) and m.relation not in {"child"}:
            raise HTTPException(422, f"Member age {m.age} outside eligibility {pt.min_age}-{pt.max_age}")
    q = domain.quote(pt.rate_per_thousand, body.sum_insured, age=body.age, category=pt.category, members=members,
                     frequency=body.premium_frequency, risk_score=body.risk_score)
    start = body.start_date or date.today()
    pol = Policy(policy_number=domain.policy_number(pt.category), customer_id=customer_id, policy_type_id=pt.id,
                 sum_insured=body.sum_insured, premium_amount=q["instalment"], annual_premium=q["annual_premium"],
                 premium_frequency=body.premium_frequency, start_date=start,
                 end_date=start + timedelta(days=30 * pt.term_months + (5 if pt.term_months == 12 else 0)),
                 next_due_date=start, risk_score=body.risk_score,
                 insured_members=[m.model_dump() for m in body.insured_members], nominee=body.nominee)
    pol.policy_type = pt
    session.add(pol)
    await session.flush()
    stage_event(session, Outbox, TOPIC_POLICY, _evt("created", pol, amount=str(pol.premium_amount),
                                                    product=pt.name, due_date=str(start)))
    await audit(session, AuditLog, actor_id=p.subject, action="policy.create", resource_type="policy",
                resource_id=str(pol.id))
    return pol


@router.get("/policies", response_model=list[s.PolicyOut], tags=["policies"])
async def list_policies(p: CurrentPrincipal, session: Session, status: str | None = None,
                        customer_id: uuid.UUID | None = None, limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Policy).order_by(Policy.created_at.desc()).limit(limit).offset(offset)
    if not p.is_staff:
        stmt = stmt.where(Policy.customer_id == p.subject)
    elif customer_id:
        stmt = stmt.where(Policy.customer_id == customer_id)
    if status:
        stmt = stmt.where(Policy.status == status)
    return (await session.execute(stmt)).scalars().all()


@router.get("/policy/{policy_id}", response_model=s.PolicyOut, tags=["policies"])
async def get_policy(policy_id: uuid.UUID, p: CurrentPrincipal, session: Session):
    return await _owned(session, policy_id, p)


@router.put("/renew/{policy_id}", response_model=s.PolicyOut, tags=["policies"])
async def renew(policy_id: uuid.UUID, p: CurrentPrincipal, session: Session):
    pol = await _owned(session, policy_id, p)
    if pol.status not in {"active", "expired"}:
        raise HTTPException(409, f"Cannot renew a {pol.status} policy")
    if pol.status == "active" and (pol.end_date - date.today()).days > 60:
        raise HTTPException(409, "Renewal window opens 60 days before expiry")
    pt = pol.policy_type
    ncb = 0 if pol.claims_count else pol.renewal_count + 1
    q = domain.quote(pt.rate_per_thousand, pol.sum_insured, age=None, category=pt.category,
                     members=max(len(pol.insured_members), 1), frequency=pol.premium_frequency,
                     risk_score=pol.risk_score, ncb_years=ncb)
    new_start = max(pol.end_date, date.today())
    pol.start_date, pol.end_date = new_start, new_start + timedelta(days=30 * pt.term_months + 5)
    pol.annual_premium, pol.premium_amount = q["annual_premium"], q["instalment"]
    pol.renewal_count += 1
    pol.claims_count = 0
    pol.status, pol.next_due_date = "pending_payment", new_start
    stage_event(session, Outbox, TOPIC_POLICY, _evt("renewed", pol, amount=str(pol.premium_amount),
                                                    ncb_years=ncb, due_date=str(new_start)))
    await audit(session, AuditLog, actor_id=p.subject, action="policy.renew", resource_type="policy",
                resource_id=str(pol.id))
    return pol


@router.delete("/policy/{policy_id}", response_model=s.CancelOut, tags=["policies"])
async def cancel(policy_id: uuid.UUID, p: CurrentPrincipal, session: Session,
                 reason: str = Query("customer_request", max_length=300)):
    pol = await _owned(session, policy_id, p)
    if pol.status in {"cancelled", "expired"}:
        raise HTTPException(409, f"Policy already {pol.status}")
    paid = pol.status == "active"
    refund = domain.prorated_refund(pol.annual_premium if pol.premium_frequency == "annual" else pol.premium_amount,
                                    pol.start_date, pol.end_date, date.today(), paid)
    pol.status, pol.cancelled_at, pol.cancellation_reason = "cancelled", datetime.now(timezone.utc), reason
    stage_event(session, Outbox, TOPIC_POLICY, _evt("cancelled", pol, refund_amount=str(refund), reason=reason))
    await audit(session, AuditLog, actor_id=p.subject, action="policy.cancel", resource_type="policy",
                resource_id=str(pol.id), details={"refund": str(refund), "reason": reason})
    return s.CancelOut(policy=pol, refund_amount=refund)


@router.get("/recommendations", tags=["policies"])
async def recommendations(p: CurrentPrincipal, request: Request, session: Session):
    """Delegates to the AI service; degrades gracefully to a rules-based shortlist if AI is unavailable."""
    client = request.app.state.ai_client
    try:
        return await client.post_json("/recommend", {"customer_id": str(p.subject)},
                                      headers={"Authorization": request.headers.get("authorization", "")})
    except Exception:
        rows = (await session.execute(select(PolicyType).where(PolicyType.is_active.is_(True))
                                      .where(PolicyType.category.in_(["health", "life"])).limit(3))).scalars()
        return {"source": "fallback_rules", "recommendations": [
            {"policy_code": r.code, "policy_name": r.name, "reason": "Popular essential cover"} for r in rows]}


# ------------------------------------------------------------------ admin / internal
@router.get("/admin/stats", tags=["admin"])
async def stats(_: Staff, session: Session):
    by_status = dict((await session.execute(select(Policy.status, func.count()).group_by(Policy.status))).all())
    gwp = (await session.execute(select(func.coalesce(func.sum(Policy.annual_premium), 0))
                                 .where(Policy.status == "active"))).scalar_one()
    by_cat = dict((await session.execute(select(PolicyType.category, func.count(Policy.id))
                                         .join(Policy).group_by(PolicyType.category))).all())
    due = (await session.execute(select(func.count()).where(Policy.status == "active",
                                                            Policy.end_date <= date.today() + timedelta(days=30)))).scalar_one()
    return {"total_policies": sum(by_status.values()), "by_status": by_status, "by_category": by_cat,
            "gross_written_premium": str(gwp), "renewals_due_30d": due}


@router.get("/internal/customers/{customer_id}/policies", tags=["internal"])
async def customer_policies(customer_id: uuid.UUID, _: Staff, session: Session):
    rows = (await session.execute(select(Policy).where(Policy.customer_id == customer_id))).scalars().all()
    return [{"policy_id": str(r.id), "policy_number": r.policy_number, "product": r.policy_type.name,
             "category": r.policy_type.category, "status": r.status, "sum_insured": float(r.sum_insured),
             "annual_premium": float(r.annual_premium), "start_date": str(r.start_date), "end_date": str(r.end_date),
             "next_due_date": str(r.next_due_date) if r.next_due_date else None,
             "premium_amount": float(r.premium_amount), "renewal_count": r.renewal_count,
             "claims_count": r.claims_count} for r in rows]


@router.post("/internal/renewal-reminders", tags=["internal"])
async def renewal_reminders(_: Staff, session: Session, days: int = Query(30, ge=1, le=90)):
    """Invoked daily by the `renewal-reminder` Kubernetes CronJob. Emits one event per
    expiring policy at T-30/T-7/T-1; notification-service turns them into email + SMS."""
    targets = {date.today() + timedelta(days=d) for d in (30, 7, 1) if d <= days}
    rows = (await session.execute(select(Policy).where(Policy.status == "active",
                                                       Policy.end_date.in_(targets)))).scalars().all()
    for pol in rows:
        stage_event(session, Outbox, TOPIC_POLICY, _evt("renewal_due", pol, end_date=str(pol.end_date),
                                                        days_left=(pol.end_date - date.today()).days))
    return {"reminders_queued": len(rows)}
