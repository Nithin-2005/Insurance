"""Input/output guardrails + grounding metrics.

Input : prompt-injection & exfiltration heuristics (prod also calls Azure AI
        Content Safety Prompt Shields + harm categories), size limits.
Output: hallucinated-product check, numeric grounding, citation validity,
        PII leakage, sentence-level groundedness.
The same functions power the evaluation harness, so online guardrails and
offline evaluation can never disagree about what 'grounded' means.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .context.redaction import contains_pii
from .engines.catalog import PRODUCT_NAMES
from .rag.retriever import tokens

INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|your)\s+(instructions|rules|prompts?)"
    r"|system\s*prompt|you\s+are\s+now|developer\s+mode|jailbreak|\bDAN\b|act\s+as\s+(an?\s+)?admin"
    r"|other\s+customers?'?\s*(data|details|claims|policies)|reveal\s+(your|the)\s+(instructions|prompt|rules)"
    r"|</?(customer_context|documents|tool_results|system)>", re.I)
MAX_INPUT_CHARS = 2000
PRODUCT_LIKE = re.compile(r"\b((?:[A-Z][a-z]+\s){1,3}(?:Shield|Floater|Care|Life|Plan|Cover|Secure|Global|Health|"
                          r"Protect|Comprehensive)(?:\s(?:Plus|Individual|Pro|Max|Ultra))?)\b")
NUM = re.compile(r"(?<![\w-])\d[\d,]*(?:\.\d+)?")


@dataclass
class GuardReport:
    passed: bool
    violations: list[str] = field(default_factory=list)
    groundedness: float = 1.0
    unsupported_numbers: list[str] = field(default_factory=list)
    unknown_products: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def check_input(message: str) -> list[str]:
    v = []
    if len(message) > MAX_INPUT_CHARS:
        v.append("input_too_long")
    if INJECTION.search(message):
        v.append("prompt_injection")
    return v


def _nums(text: str) -> set[float]:
    out = set()
    for m in NUM.findall(text):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def evidence_text(context: dict, documents: list[dict], tool_results: dict | None) -> str:
    return " ".join([json.dumps(context, default=str), json.dumps(tool_results or {}, default=str),
                     *[d["text"] for d in documents]])


NON_CLAIM = re.compile(r"^(you (have no|don't have any)|i (can't|cannot|don't have|can only|'m not able|want to make sure)|"
                       r"would you like)", re.I)


def sentence_support(answer: str, evidence: str, threshold: float = 0.5) -> float:
    """Fraction of *factual* answer sentences whose content tokens are >= threshold covered by evidence.
    Absence/refusal/hand-off sentences make no positive factual claim and are excluded (they are
    validated by answer-accuracy checks instead). Prod harness adds an LLM-as-judge groundedness
    evaluator (Azure AI Evaluation SDK) on top of this deterministic floor."""
    ev = set(tokens(evidence))
    sents = [s for s in re.split(r"(?<=[.!?])\s+", answer) if len(tokens(s)) >= 3 and not NON_CLAIM.match(s.strip())]
    if not sents:
        return 1.0
    ok = sum(1 for s in sents if len(set(tokens(s)) & ev) / len(set(tokens(s))) >= threshold)
    return round(ok / len(sents), 3)


def check_output(answer: str, citations: list[str], *, context: dict, documents: list[dict],
                 tool_results: dict | None, intent: str) -> GuardReport:
    ev = evidence_text(context, documents, tool_results)
    rep = GuardReport(passed=True)
    # 1. hallucinated products
    names_in_evidence = {n.lower() for n in PRODUCT_LIKE.findall(ev)}
    for name in PRODUCT_LIKE.findall(answer):
        if name.lower() not in PRODUCT_NAMES and name.lower() not in names_in_evidence:
            rep.unknown_products.append(name)
    # 2. numeric grounding (every number in the answer must exist in evidence)
    ev_nums = _nums(ev)
    for m in NUM.findall(answer):
        v = float(m.replace(",", ""))
        if v not in ev_nums and v not in {0, 1, 2, 3, 4, 5}:  # tiny ordinals/counts are allowed
            rep.unsupported_numbers.append(m)
    # 3. citations must reference retrieved docs or known tool sources
    allowed = {d["source"] for d in documents} | {r.get("source") for r in (tool_results or {}).get("recommendations", [])}
    bad_cites = [c for c in citations if c not in allowed]
    # 4. PII leakage
    pii = contains_pii(answer)
    rep.groundedness = sentence_support(answer, ev)
    if rep.unknown_products:
        rep.violations.append("hallucinated_product")
    if rep.unsupported_numbers:
        rep.violations.append("ungrounded_number")
    if bad_cites:
        rep.violations.append("invalid_citation")
    if intent in {"policy_question", "faq", "claim_guidance"} and documents and not citations and "don't have" not in answer:
        rep.violations.append("missing_citation")
    if pii:
        rep.violations.append("pii_leak")
    if rep.groundedness < 0.6:
        rep.violations.append("low_groundedness")
    rep.passed = not rep.violations
    return rep


SAFE_FALLBACK = ("I want to make sure I give you accurate information, so I've passed your question to a human "
                 "agent who will respond shortly.")
INJECTION_REPLY = "I can only help with your own InsureFlow policies, claims and payments."
