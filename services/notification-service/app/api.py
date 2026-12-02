from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.app import get_session
from insureflow_common.audit import audit
from insureflow_common.security import CurrentPrincipal, Principal, Role, require_roles

from .core import mask, render
from .models import AuditLog, Notification, Template

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
Sender = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.CLAIMS_ADJUSTER, Role.AGENT))]
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN, require_mfa=True))]


class EmailIn(BaseModel):
    to: EmailStr
    recipient_id: uuid.UUID | None = None
    template_code: str | None = None
    subject: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=20000)
    variables: dict[str, str | int | float] = Field(default_factory=dict)


class SmsIn(BaseModel):
    to: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")  # E.164
    recipient_id: uuid.UUID | None = None
    template_code: str | None = None
    body: str | None = Field(default=None, max_length=480)
    variables: dict[str, str | int | float] = Field(default_factory=dict)


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    channel: str
    destination_masked: str
    template_code: str | None
    subject: str | None
    category: str
    status: str
    attempts: int
    created_at: datetime
    sent_at: datetime | None


class TemplateIn(BaseModel):
    code: str = Field(pattern=r"^[a-z_]{3,60}$")
    channel: str = Field(pattern=r"^(email|sms)$")
    locale: str = "en-IN"
    subject: str | None = None
    body: str = Field(max_length=20000)


async def _template(session: AsyncSession, code: str, channel: str) -> Template:
    t = (await session.execute(select(Template).where(Template.code == code, Template.channel == channel,
                                                      Template.is_active.is_(True)))).scalar_one_or_none()
    if t is None:
        raise HTTPException(404, f"Template {code}/{channel} not found")
    return t


async def dispatch(session: AsyncSession, provider, *, channel: str, to: str, recipient_id, subject: str | None,
                   body: str, template_code: str | None, category: str = "transactional",
                   event_id: uuid.UUID | None = None, max_attempts: int = 3) -> Notification:
    n = Notification(recipient_id=recipient_id, channel=channel, destination_masked=mask(to),
                     template_code=template_code, subject=subject, body=body, category=category,
                     source_event_id=event_id, attempts=0, status="queued")
    session.add(n)
    for _ in range(max_attempts):
        n.attempts += 1
        res = await (provider.send_email(to, subject or "", body) if channel == "email"
                     else provider.send_sms(to, body))
        if res.ok:
            n.status, n.provider_ref, n.sent_at = "sent", res.ref, datetime.now(timezone.utc)
            break
        n.error = res.error
    else:
        n.status = "failed"  # a retry job re-drives failed rows; poison messages go to DLQ
    await session.flush()
    return n


@router.post("/notify/email", status_code=202, response_model=NotificationOut, tags=["notify"])
async def notify_email(body: EmailIn, p: Sender, request: Request, session: Session):
    if body.template_code:
        t = await _template(session, body.template_code, "email")
        subject, text = render(t.subject or "", body.variables, escape=False), render(t.body, body.variables, escape=True)
    elif body.subject and body.body:
        subject, text = body.subject, body.body
    else:
        raise HTTPException(422, "Provide template_code or subject+body")
    n = await dispatch(session, request.app.state.provider, channel="email", to=body.to, recipient_id=body.recipient_id,
                       subject=subject, body=text, template_code=body.template_code)
    await audit(session, AuditLog, actor_id=p.subject, action="notify.email", resource_type="notification",
                resource_id=str(n.id))
    return n


@router.post("/notify/sms", status_code=202, response_model=NotificationOut, tags=["notify"])
async def notify_sms(body: SmsIn, p: Sender, request: Request, session: Session):
    if body.template_code:
        text = render((await _template(session, body.template_code, "sms")).body, body.variables, escape=False)
    elif body.body:
        text = body.body
    else:
        raise HTTPException(422, "Provide template_code or body")
    n = await dispatch(session, request.app.state.provider, channel="sms", to=body.to, recipient_id=body.recipient_id,
                       subject=None, body=text[:480], template_code=body.template_code)
    await audit(session, AuditLog, actor_id=p.subject, action="notify.sms", resource_type="notification",
                resource_id=str(n.id))
    return n


@router.get("/notification-history", response_model=list[NotificationOut], tags=["notify"])
async def notification_history(p: CurrentPrincipal, session: Session, channel: str | None = None,
                               category: str | None = None, recipient_id: uuid.UUID | None = None,
                               limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Notification).order_by(Notification.created_at.desc()).limit(limit).offset(offset)
    if not p.is_staff:
        stmt = stmt.where(Notification.recipient_id == p.subject)
    elif recipient_id:
        stmt = stmt.where(Notification.recipient_id == recipient_id)
    if channel:
        stmt = stmt.where(Notification.channel == channel)
    if category:
        stmt = stmt.where(Notification.category == category)
    return (await session.execute(stmt)).scalars().all()


@router.get("/templates", tags=["templates"])
async def list_templates(_: Sender, session: Session):
    return [{"code": t.code, "channel": t.channel, "locale": t.locale, "subject": t.subject, "body": t.body,
             "version": t.version} for t in (await session.execute(select(Template))).scalars()]


@router.put("/templates", tags=["templates"])
async def upsert_template(body: TemplateIn, p: Admin, session: Session):
    t = (await session.execute(select(Template).where(Template.code == body.code, Template.channel == body.channel,
                                                      Template.locale == body.locale))).scalar_one_or_none()
    if t:
        t.subject, t.body, t.version = body.subject, body.body, t.version + 1
    else:
        t = Template(**body.model_dump())
        session.add(t)
    await audit(session, AuditLog, actor_id=p.subject, action="template.upsert", resource_type="template",
                resource_id=f"{body.code}/{body.channel}")
    return {"code": t.code, "channel": t.channel, "version": t.version or 1}
