"""Payment gateway port + invoice PDF rendering.

PCI-DSS scope reduction: the browser tokenises the card/UPI mandate directly
with the PSP (Razorpay/Stripe hosted fields). Our API only ever sees an opaque
`payment_token`; no PAN/CVV touches InsureFlow infrastructure.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class GatewayResult:
    ok: bool
    ref: str | None
    error: str | None = None


class MockGateway:
    name = "mock"

    async def charge(self, token: str, amount: Decimal, currency: str, idempotency_key: str) -> GatewayResult:
        if token.startswith("tok_fail"):
            return GatewayResult(False, None, "card_declined")
        return GatewayResult(True, f"pay_{secrets.token_hex(8)}")

    async def refund(self, gateway_ref: str, amount: Decimal) -> GatewayResult:
        return GatewayResult(True, f"rfnd_{secrets.token_hex(8)}")

    async def payout(self, customer_id: str, amount: Decimal) -> GatewayResult:
        return GatewayResult(True, f"pout_{secrets.token_hex(8)}")


def _esc(t: str) -> str:
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_invoice_pdf(lines: list[str], title: str = "InsureFlow AI - Tax Invoice") -> bytes:
    """Dependency-free single-page PDF (production swaps in a branded template via WeasyPrint)."""
    content = ["BT", "/F1 18 Tf", "50 790 Td", f"({_esc(title)}) Tj", "/F1 11 Tf"]
    for ln in lines:
        content += ["0 -20 Td", f"({_esc(ln)}) Tj"]
    content.append("ET")
    stream = "\n".join(content).encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)
