"""Template rendering, channel providers and event -> notification routing."""
from __future__ import annotations

import html
import logging
import re
import secrets
from dataclasses import dataclass

log = logging.getLogger(__name__)
_VAR = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")


def render(text: str, ctx: dict, *, escape: bool) -> str:
    """Logic-less {{var}} substitution; no expression evaluation => no SSTI."""
    def sub(m):
        v = str(ctx.get(m.group(1), ""))
        return html.escape(v) if escape else v
    return _VAR.sub(sub, text)


def mask(dest: str) -> str:
    if "@" in dest:
        user, dom = dest.split("@", 1)
        return f"{user[:1]}***@{dom}"
    return dest[:3] + "*" * max(len(dest) - 7, 0) + dest[-4:]


@dataclass
class SendResult:
    ok: bool
    ref: str | None = None
    error: str | None = None


class ConsoleProvider:
    """Dev provider: logs instead of sending."""
    async def send_email(self, to: str, subject: str, body: str) -> SendResult:
        log.info("EMAIL to=%s subject=%s", mask(to), subject)
        return SendResult(True, f"console-{secrets.token_hex(4)}")

    async def send_sms(self, to: str, body: str) -> SendResult:
        log.info("SMS to=%s", mask(to))
        return SendResult(True, f"console-{secrets.token_hex(4)}")


class AzureCommunicationProvider:  # pragma: no cover - requires Azure
    """Azure Communication Services Email + SMS (Managed Identity, DKIM-verified domain)."""

    def __init__(self, endpoint: str, sender_email: str, sender_phone: str) -> None:
        from azure.communication.email.aio import EmailClient
        from azure.communication.sms.aio import SmsClient
        from azure.identity.aio import DefaultAzureCredential
        cred = DefaultAzureCredential()
        self.email, self.sms = EmailClient(endpoint, cred), SmsClient(endpoint, cred)
        self.sender_email, self.sender_phone = sender_email, sender_phone

    async def send_email(self, to, subject, body):
        poller = await self.email.begin_send({"senderAddress": self.sender_email,
                                              "recipients": {"to": [{"address": to}]},
                                              "content": {"subject": subject, "html": body}})
        r = await poller.result()
        return SendResult(r["status"] == "Succeeded", r["id"])

    async def send_sms(self, to, body):
        [r] = await self.sms.send(from_=self.sender_phone, to=[to], message=body)
        return SendResult(r.successful, r.message_id, r.error_message)


# Event type -> (template code, channels, category)
ROUTES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "insureflow.user.registered.v1": ("welcome", ("email",), "account"),
    "insureflow.user.password_reset_requested.v1": ("password_reset", ("email",), "security"),
    "insureflow.user.kyc_decided.v1": ("kyc_decision", ("email",), "account"),
    "insureflow.policy.created.v1": ("policy_created", ("email",), "policy"),
    "insureflow.policy.renewed.v1": ("policy_renewed", ("email",), "policy"),
    "insureflow.policy.cancelled.v1": ("policy_cancelled", ("email",), "policy"),
    "insureflow.policy.renewal_due.v1": ("renewal_reminder", ("email", "sms"), "renewal"),
    "insureflow.claim.submitted.v1": ("claim_submitted", ("email", "sms"), "claim"),
    "insureflow.claim.status_changed.v1": ("claim_update", ("email",), "claim"),
    "insureflow.claim.approved.v1": ("claim_approved", ("email", "sms"), "claim"),
    "insureflow.claim.rejected.v1": ("claim_rejected", ("email",), "claim"),
    "insureflow.payment.completed.v1": ("payment_success", ("email",), "payment"),
    "insureflow.payment.failed.v1": ("payment_failed", ("email", "sms"), "payment"),
    "insureflow.payment.refunded.v1": ("refund_processed", ("email",), "payment"),
}

DEFAULT_TEMPLATES = [
    ("welcome", "email", "Welcome to InsureFlow AI", "<p>Hi {{name}}, your account is ready. Complete KYC to buy policies.</p>"),
    ("password_reset", "email", "Reset your password", "<p>Use this link within 15 minutes: https://app.insureflow.ai/reset?token={{reset_token}}</p>"),
    ("kyc_decision", "email", "KYC update", "<p>Your KYC verification was {{approved}}.</p>"),
    ("policy_created", "email", "Your {{product}} policy {{policy_number}}", "<p>Premium of INR {{amount}} is due on {{due_date}}.</p>"),
    ("policy_renewed", "email", "Policy {{policy_number}} renewed", "<p>Renewal premium INR {{amount}} due {{due_date}}. No-claim years: {{ncb_years}}.</p>"),
    ("policy_cancelled", "email", "Policy {{policy_number}} cancelled", "<p>Refund due: INR {{refund_amount}}.</p>"),
    ("renewal_reminder", "email", "Renewal due for {{policy_number}}", "<p>Your policy expires on {{end_date}}. Renew to keep continuous cover.</p>"),
    ("renewal_reminder", "sms", None, "InsureFlow: Policy {{policy_number}} expires {{end_date}}. Renew in app."),
    ("claim_submitted", "email", "Claim {{claim_number}} received", "<p>Current status: {{status}}.</p>"),
    ("claim_submitted", "sms", None, "InsureFlow: Claim {{claim_number}} received. Status: {{status}}."),
    ("claim_update", "email", "Update on claim {{claim_number}}", "<p>Your claim is now: {{status}}.</p>"),
    ("claim_approved", "email", "Claim {{claim_number}} approved", "<p>INR {{amount}} approved; payout in 2 working days.</p>"),
    ("claim_approved", "sms", None, "InsureFlow: Claim {{claim_number}} approved for INR {{amount}}."),
    ("claim_rejected", "email", "Claim {{claim_number}} decision", "<p>Reason: {{reason}}. You may appeal within 30 days.</p>"),
    ("payment_success", "email", "Payment received", "<p>INR {{amount}} received. Invoice {{invoice_number}}.</p>"),
    ("payment_failed", "email", "Payment failed", "<p>Your premium payment failed ({{reason}}). Please retry.</p>"),
    ("payment_failed", "sms", None, "InsureFlow: Premium payment failed. Retry in app to avoid lapse."),
    ("refund_processed", "email", "Refund processed", "<p>INR {{amount}} refunded to your original payment method.</p>"),
]
