"""Intent routing. Fast deterministic rules first; Azure OpenAI classifier
(structured output, temperature 0) only for messages no rule matches."""
from __future__ import annotations

import re

from .schema import Intent

RULES: list[tuple[Intent, re.Pattern]] = [
    ("claim_status", re.compile(r"\b(claim)\b.*\b(status|update|progress|where|approved|track)\b|\bmy claims?\b", re.I)),
    ("premium_due", re.compile(r"\b(premium|payment|invoice|bill)\b.*\b(due|pending|owe|this month|next)\b|\bdue\b.*\bpremium\b", re.I)),
    ("recommend", re.compile(r"\b(suggest|recommend|which|best|should i (buy|get))\b.*\b(policy|plan|insurance|cover)\b|\bpolicy for my\b", re.I)),
    ("claim_guidance", re.compile(r"\b(how (do|can|to)|steps|documents?)\b.*\b(file|submit|raise|make)\b.*\bclaim\b", re.I)),
    ("risk_explain", re.compile(r"\b(risk scor(e|ing)|risk factors?|why .*premium|premium .*high)\b", re.I)),
    ("policy_question", re.compile(r"\b(waiting period|cover(ed|age)?|exclusion|benefit|sum insured|co-?pay(ment)?|maternity|"
                                    r"pre-?existing|free.?look|grace period|no.?claim bonus|cashless|renew)\b", re.I)),
    ("faq", re.compile(r"\b(what is|how does|explain|can i|do you)\b", re.I)),
]
INSURANCE_TERMS = re.compile(r"\b(insur|polic|claim|premium|cover|kyc|nominee|hospital|refund|invoice|health|risk|"
                             r"co-?pay|deductible|waiting)\w*", re.I)


def classify(message: str) -> Intent:
    for intent, rx in RULES:
        if rx.search(message):
            if intent == "faq" and not INSURANCE_TERMS.search(message):
                return "out_of_scope"
            return intent
    return "faq" if INSURANCE_TERMS.search(message) else "out_of_scope"


# Which context sections each intent needs (least-privilege context).
SECTIONS_FOR: dict[Intent, tuple[str, ...]] = {
    "recommend": ("customer_profile", "policy_context", "claim_context", "payment_context"),
    "claim_status": ("claim_context", "policy_context"),
    "premium_due": ("payment_context", "policy_context"),
    "policy_question": ("policy_context",),
    "claim_guidance": ("policy_context", "claim_context"),
    "risk_explain": ("customer_profile", "claim_context", "payment_context"),
    "faq": (),
    "out_of_scope": (),
}
