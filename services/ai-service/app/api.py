from __future__ import annotations

import statistics
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insureflow_common.app import get_session
from insureflow_common.audit import audit
from insureflow_common.security import CurrentPrincipal, Principal, Role, require_roles

from .engines import fraud, recommendation, risk
from .models import AIConversation, AIMessage, AuditLog, EvalRun, Recommendation, RiskAnalysis

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]
Staff = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE, Role.CLAIMS_ADJUSTER,
                                                   Role.FRAUD_ANALYST, Role.AGENT))]
Admin = Annotated[Principal, Depends(require_roles(Role.ADMIN, Role.SERVICE))]


class RecommendIn(BaseModel):
    customer_id: uuid.UUID | None = None
    # Spec inputs - used directly (anonymous quote journey) or as overrides on top of stored context
    age: int | None = Field(default=None, ge=0, le=100)
    income: float | None = Field(default=None, ge=0)
    family_size: int | None = Field(default=None, ge=1, le=20)
    location: str | None = Field(default=None, max_length=80)
    occupation: str | None = Field(default=None, max_length=80)
    customer_type: Literal["individual", "corporate"] | None = None
    employees: int | None = Field(default=None, ge=1, le=100000)


class RiskIn(BaseModel):
    customer_id: uuid.UUID | None = None
    features: dict | None = None


class FraudIn(BaseModel):
    claim_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    claim_amount: float = Field(gt=0)
    sum_insured: float = Field(gt=0)
    policy_age_days: int = Field(ge=-1, le=36500)
    prior_claims_12m: int = Field(default=0, ge=0)
    evidence_count: int = Field(default=0, ge=0)
    duplicate_evidence: bool = False
    days_to_report: int = Field(default=0, ge=0)
    claim_type: str = "other"
    description: str = Field(default="", max_length=4000)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None


def _subject(p: Principal, requested: uuid.UUID | None) -> uuid.UUID:
    """Customers can only ever act on themselves; staff may pass a customer id."""
    if requested and requested != p.subject and not p.is_staff:
        raise HTTPException(403, "Cannot access another customer's AI profile")
    return requested or p.subject


@router.post("/recommend", tags=["ai"])
async def recommend(body: RecommendIn, p: CurrentPrincipal, request: Request, session: Session):
    overrides = body.model_dump(exclude_none=True, exclude={"customer_id"})
    cid = _subject(p, body.customer_id)
    try:
        result = await request.app.state.assistant.recommend(str(cid), overrides)
    except Exception:
        if not overrides:
            raise HTTPException(503, "Customer context unavailable; provide age, income, family_size")
        result = recommendation.recommend(overrides)  # stateless quote journey
    recs = result["recommendations"]
    session.add(Recommendation(customer_id=cid, input_snapshot=overrides, output={"recommendations": recs},
                               top_policy_code=recs[0]["policy_code"] if recs else None,
                               model_version=result["model_version"]))
    return {"source": "ai", **{k: v for k, v in result.items() if k != "context_meta" or p.is_staff}}


@router.post("/risk-score", tags=["ai"])
async def risk_score(body: RiskIn, p: CurrentPrincipal, request: Request, session: Session):
    cid = _subject(p, body.customer_id)
    if body.features is not None:
        if not p.is_staff:
            raise HTTPException(403, "Raw feature scoring is staff-only")
        result = risk.score(body.features).as_dict()
    else:
        result = await request.app.state.assistant.risk(str(cid))
    session.add(RiskAnalysis(subject_type="customer", subject_id=cid, score=result["risk_score"],
                             band=result["risk_band"], factors=result["factors"], model_version=result["model_version"]))
    await audit(session, AuditLog, actor_id=p.subject, action="ai.risk_score", resource_type="customer",
                resource_id=str(cid), details={"score": result["risk_score"]})
    return {k: v for k, v in result.items() if k != "context_meta" or p.is_staff}


@router.post("/fraud-score", tags=["ai"])
async def fraud_score(body: FraudIn, p: CurrentPrincipal, session: Session):
    if body.customer_id and body.customer_id != p.subject and not p.is_staff:
        raise HTTPException(403, "Forbidden")
    result = fraud.score(body.model_dump())
    session.add(RiskAnalysis(subject_type="claim", subject_id=body.claim_id or body.customer_id or p.subject,
                             score=round(result["fraud_probability"] * 100, 1), band=result["band"],
                             confidence=result["confidence"], factors=result["reasons"],
                             model_version=result["model_version"]))
    await audit(session, AuditLog, actor_id=p.subject, action="ai.fraud_score", resource_type="claim",
                resource_id=str(body.claim_id) if body.claim_id else None,
                details={"p": result["fraud_probability"]})
    return result


@router.post("/chat", tags=["ai"])
async def chat(body: ChatIn, p: CurrentPrincipal, request: Request, session: Session,
               debug: bool = Query(False)):
    conv = await session.get(AIConversation, body.conversation_id) if body.conversation_id else None
    if conv is None:
        conv = AIConversation(customer_id=p.subject, messages=[])
        session.add(conv)
        await session.flush()
    elif conv.customer_id != p.subject:
        raise HTTPException(404, "Not found")
    res = await request.app.state.assistant.chat(str(p.subject), body.message)
    conv.messages.append(AIMessage(role="user", content=body.message, intent=res.intent))
    msg = AIMessage(role="assistant", content=res.answer, intent=res.intent, citations=res.citations,
                    guardrails=res.guardrails, context_meta=res.context_meta,
                    groundedness=res.guardrails.get("groundedness"), latency_ms=res.latency_ms,
                    prompt_tokens=res.tokens.get("prompt"), completion_tokens=res.tokens.get("completion"),
                    model=res.model, prompt_version=res.prompt_version)
    conv.messages.append(msg)
    if res.escalate:
        conv.status = "escalated"
    await session.flush()
    out = {"conversation_id": str(conv.id), "message_id": str(msg.id), "answer": res.answer,
           "citations": res.citations, "intent": res.intent, "escalate": res.escalate,
           "suggestions": {"recommend": ["Compare these plans", "How is the premium calculated?"],
                           "claim_status": ["What documents do I need?", "How long does approval take?"],
                           "premium_due": ["Pay now", "What is the grace period?"]}.get(res.intent, [])}
    if debug and p.has_any(Role.ADMIN):
        out["debug"] = {"guardrails": res.guardrails, "context_meta": res.context_meta,
                        "retrieved": [{k: d[k] for k in ("source", "section", "score")} for d in res.retrieved],
                        "stage_ms": res.stage_ms, "latency_ms": res.latency_ms}
    return out


@router.post("/chat/{message_id}/feedback", status_code=204, tags=["ai"])
async def chat_feedback(message_id: uuid.UUID, p: CurrentPrincipal, session: Session,
                        rating: Literal[1, -1] = Query(...)):
    msg = await session.get(AIMessage, message_id)
    if msg is None or (await session.get(AIConversation, msg.conversation_id)).customer_id != p.subject:
        raise HTTPException(404, "Not found")
    msg.feedback = rating


@router.get("/insights/{customer_id}", tags=["ai"])
async def insights(customer_id: uuid.UUID, _: Staff, request: Request):
    a = request.app.state.assistant
    r = await a.risk(str(customer_id))
    reco = await a.recommend(str(customer_id))
    return {"risk": {k: r[k] for k in ("risk_score", "risk_band", "factors")},
            "cross_sell": reco["recommendations"],
            "next_best_action": (reco["recommendations"][0]["policy_name"] if reco["recommendations"]
                                 else "Retention call: no gaps in cover")}


# ------------------------------------------------------------------ AI monitoring (Admin portal)
@router.get("/admin/ai-metrics", tags=["monitoring"])
async def ai_metrics(_: Staff, session: Session):
    msgs = (await session.execute(select(AIMessage).where(AIMessage.role == "assistant")
                                  .order_by(AIMessage.created_at.desc()).limit(5000))).scalars().all()
    lat = sorted(m.latency_ms for m in msgs if m.latency_ms is not None)
    viol: dict[str, int] = {}
    for m in msgs:
        for v in (m.guardrails or {}).get("violations", []):
            viol[v] = viol.get(v, 0) + 1
    n = len(msgs) or 1
    rated = [m.feedback for m in msgs if m.feedback]
    recos = (await session.execute(select(Recommendation.top_policy_code, func.count())
                                   .group_by(Recommendation.top_policy_code))).all()
    last_eval = (await session.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(1))).scalar_one_or_none()
    return {
        "conversations": n if msgs else 0,
        "avg_groundedness": round(statistics.fmean([m.groundedness for m in msgs if m.groundedness is not None] or [1]), 3),
        "hallucination_rate": round(sum(viol.get(k, 0) for k in ("hallucinated_product", "ungrounded_number")) / n, 4),
        "guardrail_violations": viol,
        "escalation_rate": round(sum(1 for m in msgs if "escalate" in (m.guardrails or {}) or
                                     m.content.startswith("I want to make sure")) / n, 4),
        "latency_p50_ms": lat[len(lat) // 2] if lat else None,
        "latency_p95_ms": lat[int(len(lat) * .95) - 1] if lat else None,
        "thumbs_up_ratio": round(sum(1 for r in rated if r > 0) / len(rated), 3) if rated else None,
        "intents": dict(sorted({m.intent: sum(1 for x in msgs if x.intent == m.intent) for m in msgs}.items())),
        "recommendations_by_product": {k or "none": v for k, v in recos},
        "latest_eval": {"label": last_eval.run_label, "passed": last_eval.passed, "metrics": last_eval.metrics,
                        "at": last_eval.created_at} if last_eval else None,
    }


class EvalRunIn(BaseModel):
    run_label: str = Field(max_length=80)
    git_sha: str | None = Field(default=None, max_length=40)
    passed: bool
    metrics: dict
    failures: list = Field(default_factory=list, max_length=500)


@router.post("/admin/eval-runs", status_code=201, tags=["monitoring"])
async def post_eval(body: EvalRunIn, _: Admin, session: Session):
    run = EvalRun(**body.model_dump())
    session.add(run)
    await session.flush()
    return {"id": str(run.id)}


@router.get("/admin/eval-runs", tags=["monitoring"])
async def list_evals(_: Staff, session: Session, limit: int = Query(20, le=100)):
    rows = (await session.execute(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(limit))).scalars()
    return [{"id": str(r.id), "label": r.run_label, "git_sha": r.git_sha, "passed": r.passed, "metrics": r.metrics,
             "failures": r.failures[:50], "created_at": r.created_at} for r in rows]
