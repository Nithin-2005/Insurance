"""Claim state machine, AI-validation orchestration and evidence handling."""
from __future__ import annotations

import hashlib
import secrets
from datetime import date
from decimal import Decimal
from pathlib import Path

TRANSITIONS: dict[str, set[str]] = {
    "submitted": {"under_review", "investigation", "approved", "rejected", "withdrawn"},
    "under_review": {"approved", "rejected", "investigation", "withdrawn"},
    "investigation": {"approved", "rejected"},
    "approved": {"paid"},
    "rejected": set(),
    "paid": set(),
    "withdrawn": set(),
}

STP_LIMIT = Decimal("50000")  # straight-through-processing ceiling for low-risk claims

ALLOWED_TYPES = {
    "application/pdf": b"%PDF",
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG",
}
MAX_BYTES = 10 * 1024 * 1024


class InvalidTransition(ValueError):
    pass


def transition(current: str, target: str) -> str:
    if target not in TRANSITIONS[current]:
        raise InvalidTransition(f"{current} -> {target} not allowed")
    return target


def claim_number() -> str:
    return f"CLM-{date.today():%y%m%d}-{secrets.token_hex(3).upper()}"


def band(score: float) -> str:
    return "high" if score >= 0.7 else "medium" if score >= 0.4 else "low"


def rule_based_fraud(amount: Decimal, sum_insured: Decimal, policy_age_days: int,
                     prior_claims: int, evidence_count: int, duplicate_evidence: bool) -> dict:
    """Deterministic fallback used when the AI service is unavailable (graceful degradation)."""
    score, reasons = 0.05, []
    ratio = float(amount / sum_insured) if sum_insured else 1.0
    if ratio > 0.8:
        score += 0.30; reasons.append("Claim exceeds 80% of sum insured")
    if policy_age_days < 30:
        score += 0.30; reasons.append("Claim within 30 days of inception")
    if prior_claims >= 3:
        score += 0.20; reasons.append(f"{prior_claims} prior claims in 12 months")
    if evidence_count == 0:
        score += 0.10; reasons.append("No supporting evidence uploaded")
    if duplicate_evidence:
        score += 0.35; reasons.append("Evidence file reused from another claim")
    score = min(score, 0.99)
    return {"fraud_probability": round(score, 3), "confidence": 0.6, "reasons": reasons,
            "model_version": "rules-fallback-1.0"}


def initial_status(fraud_score: float, amount: Decimal, policy_active: bool) -> tuple[str, str]:
    if not policy_active:
        return "rejected", "Policy not in force on submission"
    b = band(fraud_score)
    if b == "high":
        return "investigation", "Routed to Special Investigation Unit (high fraud probability)"
    if b == "low" and amount <= STP_LIMIT:
        return "approved", "Fast-track approval: low risk and within STP limit"
    return "under_review", "Assigned to claims adjuster"


def sniff(content: bytes, declared: str) -> None:
    """Magic-byte check: the declared MIME must match file content (OWASP file upload)."""
    magic = ALLOWED_TYPES.get(declared)
    if magic is None:
        raise ValueError(f"Unsupported content type {declared}")
    if not content.startswith(magic):
        raise ValueError("File content does not match declared type")
    if len(content) > MAX_BYTES:
        raise ValueError("File exceeds 10 MB")


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class LocalBlobStore:
    """Local dev stand-in for Azure Blob Storage (same interface as AzureBlobStore)."""

    def __init__(self, root: str = "./.blobs") -> None:
        self.root = Path(root)

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return f"file://{p.resolve()}"


class AzureBlobStore:  # pragma: no cover - requires Azure
    """Private container, Managed Identity auth, Defender for Storage malware scan on upload.
    Clients never get account keys; downloads use short-lived user-delegation SAS."""

    def __init__(self, account_url: str, container: str) -> None:
        from azure.identity.aio import DefaultAzureCredential
        from azure.storage.blob.aio import BlobServiceClient
        self._svc = BlobServiceClient(account_url, credential=DefaultAzureCredential())
        self._container = container

    async def put(self, key: str, data: bytes, content_type: str) -> str:
        from azure.storage.blob import ContentSettings
        blob = self._svc.get_blob_client(self._container, key)
        await blob.upload_blob(data, overwrite=False, content_settings=ContentSettings(content_type=content_type))
        return blob.url
