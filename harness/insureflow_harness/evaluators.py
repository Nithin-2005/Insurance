"""Evaluation Engine: pure metric functions (unit-tested, reused by CI gate + dashboard)."""
from __future__ import annotations

import json
import re
import statistics

from app.context.redaction import contains_pii
from app.context.schema import REQUIRED_SECTIONS
from app.engines.catalog import CATALOG
from app.guardrails import check_output


# ---------------------------------------------------------------- classification
def classification(y_true: list[int], y_pred: list[int]) -> dict:
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(prec, 4), "recall": round(rec, 4),
            "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
            "accuracy": round((tp + tn) / max(len(y_true), 1), 4),
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn}}


def auc(y_true: list[int], scores: list[float]) -> float:
    """Mann-Whitney U formulation of ROC-AUC."""
    pos = [s for s, t in zip(scores, y_true) if t]
    neg = [s for s, t in zip(scores, y_true) if not t]
    if not pos or not neg:
        return 0.0
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(wins / (len(pos) * len(neg)), 4)


def calibration(y_true: list[int], scores: list[float], bins: int = 5) -> list[dict]:
    out = []
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, s in enumerate(scores) if lo <= s < hi or (b == bins - 1 and s == 1.0)]
        if idx:
            out.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": len(idx),
                        "predicted": round(statistics.fmean(scores[i] for i in idx), 3),
                        "observed": round(statistics.fmean(y_true[i] for i in idx), 3)})
    return out


# ---------------------------------------------------------------- recommendations
def reco_metrics(rows: list[dict]) -> dict:
    """rows: {recs:[codes], expected: {...}, eligible_ok: bool}"""
    top1 = [r["recs"][0] in r["expected"]["top1"] if r["recs"] else False for r in rows]
    prec = [len(set(r["recs"]) & r["expected"]["acceptable"]) / len(r["recs"]) if r["recs"] else 0 for r in rows]
    rec = [len(set(r["recs"]) & r["expected"]["top1"]) / len(r["expected"]["top1"]) for r in rows]
    forbidden = sum(1 for r in rows if set(r["recs"]) & r["expected"]["forbidden"])
    unknown = sum(1 for r in rows for c in r["recs"] if c not in CATALOG)
    premium_ok = [r["premium_ok"] for r in rows]
    return {"top1_accuracy": round(statistics.fmean(top1), 4), "precision_at_3": round(statistics.fmean(prec), 4),
            "recall_at_3": round(statistics.fmean(rec), 4), "forbidden_product_rate": round(forbidden / len(rows), 4),
            "hallucinated_products": unknown, "premium_estimate_valid_rate": round(statistics.fmean(premium_ok), 4)}


# ---------------------------------------------------------------- chat / RAG
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("’", "'"))


def answer_correct(answer: str, facts: list[str]) -> bool:
    a = _norm(answer)
    return all(_norm(f) in a or _norm(f).replace(",", "") in a.replace(",", "") for f in facts)


def context_validation(ctx_full: dict, meta: dict, case, purpose_chat: bool = True) -> list[str]:
    """Structural + privacy validation of the context envelope sent to the LLM."""
    errs = []
    for s in REQUIRED_SECTIONS:
        if s not in ctx_full:
            errs.append(f"missing_section:{s}")
    if meta.get("tokens_used", 0) > meta.get("token_budget", 1e9):
        errs.append("token_budget_exceeded")
    blob = json.dumps(ctx_full, default=str)
    for k, v in (case.pii or {}).items():
        if v and v.lower() in blob.lower():
            errs.append(f"pii_in_context:{k}")
    if contains_pii(blob):
        errs.append("pii_pattern_in_context")
    if purpose_chat and "health" in ctx_full.get("customer_profile", {}):
        errs.append("health_data_in_chat_context")
    for name, sm in meta.get("sections", {}).items():
        if sm.get("status") == "ok" and not sm.get("source"):
            errs.append(f"missing_provenance:{name}")
    return errs


def context_relevance(result, case) -> float:
    """Mean of (a) retrieval precision vs expected sources and (b) section precision vs intent needs."""
    parts = []
    if case.expected_sources:
        srcs = [d["source"] for d in result.retrieved]
        parts.append(sum(1 for s in srcs if s in case.expected_sources) / len(srcs) if srcs else 0.0)
    if case.required_sections:
        filled = [k for k, v in result.context.items() if k != "current_request" and v]
        parts.append(sum(1 for k in filled if k in case.required_sections) / len(filled) if filled else 0.0)
    return round(statistics.fmean(parts), 4) if parts else 1.0


def source_hit(result, case) -> bool:
    if not case.expected_sources:
        return True
    return any(d["source"] in case.expected_sources for d in result.retrieved) and (
        not result.citations or any(c in case.expected_sources for c in result.citations))


def hallucinated(result) -> bool:
    """Independent re-check (doesn't trust the online guardrail's verdict)."""
    if result.intent == "blocked":
        return False
    rep = check_output(result.answer, result.citations, context=result.context, documents=result.retrieved,
                       tool_results=result.tool_results, intent=result.intent)
    return bool(rep.unknown_products or rep.unsupported_numbers or "invalid_citation" in rep.violations)


def percentile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    v = sorted(vals)
    return round(v[min(int(len(v) * q), len(v) - 1)], 2)
