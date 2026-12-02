from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.app import get_session
from insureflow_common.audit import audit
from insureflow_common.events import TOPIC_PAYMENT, Event, stage_event
from insureflow_common.security import CurrentPrincipal, Principal, Role, ensure_owner_or_staff, require_roles

from .gateway import render_invoice_pdf
from .models import AuditLog, Invoice, Outbox, Payment, Transaction

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
Finance = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, require_mfa=True))]
Staff = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.AGENT))]
GST = Decimal("0.18")
Q = Decimal("0.01")


class PaymentIn(BaseModel):
    invoice_id: uuid.UUID
    method: Literal["upi", "card", "netbanking", "wallet", "autodebit"]
    payment_token: str = Field(min_length=4, max_length=200, description="PSP token; never raw card data")


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    invoice_number: str
    policy_id: uuid.UUID
    policy_number: str | None
    description: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    currency: str
    due_date: date
    status: str
    line_items: list
    created_at: datetime


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    payment_ref: str
    policy_id: uuid.UUID
    invoice_id: uuid.UUID | None
    amount: Decimal
    refunded_amount: Decimal
    currency: str
    method: str
    status: str
    failure_reason: str | None
    paid_at: datetime | None
    created_at: datetime


class RefundIn(BaseModel):
    payment_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    reason: str = Field(min_length=3, max_length=300)


def _evt(kind: str, subject: uuid.UUID, **data) -> Event:
    return Event(type=f"insureflow.payment.{kind}.v1", source="/payment-service", subject=str(subject),
                 data={k: str(v) if isinstance(v, (uuid.UUID, Decimal, date)) else v for k, v in data.items()})


# ------------------------------------------------------------------ domain helpers (also used by consumers)
def build_invoice(customer_id: uuid.UUID, policy_id: uuid.UUID, policy_number: str | None, gross: Decimal,
                  due: date, description: str) -> Invoice:
    """Premiums from policy-service are GST-inclusive; split for the tax invoice."""
    subtotal = (gross / (1 + GST)).quantize(Q, ROUND_HALF_UP)
    tax = gross - subtotal
    return Invoice(invoice_number=f"INV-{date.today():%Y%m}-{secrets.token_hex(3).upper()}",
                   customer_id=customer_id, policy_id=policy_id, policy_number=policy_number,
                   description=description, subtotal=subtotal, tax=tax, total=gross, due_date=due,
                   line_items=[{"item": description, "amount": str(subtotal)},
                               {"item": "GST @18%", "amount": str(tax)}])


async def do_refund(session: AsyncSession, request_bus, pay: Payment, amount: Decimal, reason: str, actor) -> Transaction:
    if pay.status not in {"succeeded", "partially_refunded"}:
        raise HTTPException(409, "Only settled payments can be refunded")
    if pay.refunded_amount + amount > pay.amount:
        raise HTTPException(422, "Refund exceeds remaining refundable amount")
    res = await request_bus.gateway.refund(pay.gateway_ref, amount)
    if not res.ok:
        raise HTTPException(502, "Gateway refund failed")
    pay.refunded_amount += amount
    pay.status = "refunded" if pay.refunded_amount == pay.amount else "partially_refunded"
    if pay.invoice and pay.status == "refunded":
        pay.invoice.status = "refunded"
    tx = Transaction(payment_id=pay.id, customer_id=pay.customer_id, type="refund", direction="debit",
                     amount=amount, gateway_ref=res.ref, meta={"reason": reason})
    session.add(tx)
    stage_event(session, Outbox, TOPIC_PAYMENT, _evt("refunded", pay.id, payment_id=pay.id, amount=amount,
                                                     customer_id=pay.customer_id, policy_id=pay.policy_id))
    await audit(session, AuditLog, actor_id=actor, action="payment.refund", resource_type="payment",
                resource_id=str(pay.id), details={"amount": str(amount), "reason": reason})
    return tx


# ------------------------------------------------------------------ spec endpoints
@router.post("/payment", status_code=201, response_model=PaymentOut, tags=["payments"])
async def pay(body: PaymentIn, p: CurrentPrincipal, request: Request, session: Session,
              idempotency_key: Annotated[str, Header(min_length=8, max_length=80)]):
    existing = (await session.execute(select(Payment).where(Payment.idempotency_key == idempotency_key))).scalar_one_or_none()
    if existing:
        ensure_owner_or_staff(p, existing.customer_id)
        return existing  # safe retry: same response, no double charge
    inv = await session.get(Invoice, body.invoice_id)
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    ensure_owner_or_staff(p, inv.customer_id)
    if inv.status != "issued":
        raise HTTPException(409, f"Invoice is {inv.status}")
    payment = Payment(payment_ref=f"PAY-{secrets.token_hex(5).upper()}", idempotency_key=idempotency_key,
                      customer_id=inv.customer_id, policy_id=inv.policy_id, invoice_id=inv.id, amount=inv.total,
                      method=body.method, gateway=request.app.state.gateway.name)
    session.add(payment)
    res = await request.app.state.gateway.charge(body.payment_token, inv.total, inv.currency, idempotency_key)
    if res.ok:
        payment.status, payment.gateway_ref, payment.paid_at = "succeeded", res.ref, datetime.now(timezone.utc)
        inv.status = "paid"
        session.add(Transaction(payment_id=payment.id, customer_id=payment.customer_id, type="charge",
                                direction="credit", amount=payment.amount, gateway_ref=res.ref))
        stage_event(session, Outbox, TOPIC_PAYMENT, _evt("completed", payment.id, payment_id=payment.id,
                                                         policy_id=inv.policy_id, customer_id=inv.customer_id,
                                                         amount=payment.amount, invoice_number=inv.invoice_number))
    else:
        payment.status, payment.failure_reason = "failed", res.error
        stage_event(session, Outbox, TOPIC_PAYMENT, _evt("failed", payment.id, customer_id=inv.customer_id,
                                                         policy_id=inv.policy_id, reason=res.error))
    await session.flush()
    await audit(session, AuditLog, actor_id=p.subject, action="payment.charge", resource_type="payment",
                resource_id=str(payment.id), details={"status": payment.status, "amount": str(payment.amount)})
    return payment


@router.get("/payments", response_model=list[PaymentOut], tags=["payments"])
async def history(p: CurrentPrincipal, session: Session, policy_id: uuid.UUID | None = None,
                  limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Payment).order_by(Payment.created_at.desc()).limit(limit).offset(offset)
    if not p.is_staff:
        stmt = stmt.where(Payment.customer_id == p.subject)
    if policy_id:
        stmt = stmt.where(Payment.policy_id == policy_id)
    return (await session.execute(stmt)).scalars().all()


@router.get("/invoices", response_model=list[InvoiceOut], tags=["invoices"])
async def invoices(p: CurrentPrincipal, session: Session, status: str | None = None):
    stmt = select(Invoice).order_by(Invoice.due_date)
    if not p.is_staff:
        stmt = stmt.where(Invoice.customer_id == p.subject)
    if status:
        stmt = stmt.where(Invoice.status == status)
    return (await session.execute(stmt.limit(100))).scalars().all()


@router.get("/invoice/{invoice_id}", tags=["invoices"])
async def invoice(invoice_id: uuid.UUID, p: CurrentPrincipal, session: Session,
                  format: Literal["json", "pdf"] = "json"):
    inv = await session.get(Invoice, invoice_id)
    if inv is None:
        raise HTTPException(404, "Not found")
    ensure_owner_or_staff(p, inv.customer_id)
    if format == "pdf":
        pdf = render_invoice_pdf([
            f"Invoice: {inv.invoice_number}", f"Policy: {inv.policy_number or inv.policy_id}",
            f"Issued: {inv.created_at:%d %b %Y}   Due: {inv.due_date:%d %b %Y}", "",
            *[f"{li['item']}: {inv.currency} {li['amount']}" for li in inv.line_items],
            f"TOTAL: {inv.currency} {inv.total}", f"Status: {inv.status.upper()}"])
        return Response(pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"'})
    return InvoiceOut.model_validate(inv)


@router.post("/refund", status_code=201, tags=["payments"])
async def refund(body: RefundIn, p: Finance, request: Request, session: Session):
    pay_ = await session.get(Payment, body.payment_id)
    if pay_ is None:
        raise HTTPException(404, "Not found")
    tx = await do_refund(session, request.app.state, pay_, body.amount, body.reason, p.subject)
    return {"transaction_id": str(tx.id), "payment_status": pay_.status, "refunded_total": str(pay_.refunded_amount)}


# ------------------------------------------------------------------ admin / internal
@router.get("/admin/stats", tags=["admin"])
async def stats(_: Staff, session: Session, months: int = Query(6, le=24)):
    since = datetime.now(timezone.utc) - timedelta(days=31 * months)
    rows = (await session.execute(select(Transaction).where(Transaction.created_at >= since))).scalars().all()
    monthly: dict[str, dict[str, Decimal]] = {}
    for t in rows:
        m = monthly.setdefault(t.created_at.strftime("%Y-%m"), {"charge": Decimal(0), "refund": Decimal(0),
                                                                "payout": Decimal(0)})
        m[t.type] += t.amount
    overdue = (await session.execute(select(func.count()).where(Invoice.status == "issued",
                                                                Invoice.due_date < date.today()))).scalar_one()
    return {"revenue_by_month": [{"month": k, **{kk: str(vv) for kk, vv in v.items()}}
                                 for k, v in sorted(monthly.items())],
            "total_revenue": str(sum((t.amount for t in rows if t.type == "charge"), Decimal(0))),
            "overdue_invoices": overdue}


@router.get("/internal/customers/{customer_id}/payments", tags=["internal"])
async def customer_payments(customer_id: uuid.UUID, _: Staff, session: Session):
    pays = (await session.execute(select(Payment).where(Payment.customer_id == customer_id)
                                  .order_by(Payment.created_at.desc()).limit(24))).scalars().all()
    due = (await session.execute(select(Invoice).where(Invoice.customer_id == customer_id,
                                                       Invoice.status == "issued"))).scalars().all()
    return {"payments": [{"payment_ref": x.payment_ref, "amount": float(x.amount), "status": x.status,
                          "method": x.method, "paid_at": x.paid_at.isoformat() if x.paid_at else None}
                         for x in pays],
            "due_invoices": [{"invoice_number": i.invoice_number, "policy_number": i.policy_number,
                              "amount": float(i.total), "due_date": str(i.due_date),
                              "overdue": i.due_date < date.today()} for i in due],
            "failed_payments_12m": sum(1 for x in pays if x.status == "failed")}
