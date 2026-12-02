"""Knowledge-base loading + heading-aware chunking.

Chunks keep their document title + section heading prefixed ("contextual
chunk headers") so a chunk like "A 30-day initial waiting period applies"
is still unambiguous about *which* product it belongs to.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

KB_TYPES = {"policy_kb": "policy", "faq": "faq", "claims_rulebook": "claims_rules", "risk_guidelines": "risk"}


@dataclass
class Chunk:
    id: str
    source: str          # e.g. policy_kb/health_shield.md
    kb: str              # policy | faq | claims_rules | risk
    title: str
    section: str
    text: str            # body only
    product_code: str | None = None
    meta: dict = field(default_factory=dict)

    @property
    def indexed_text(self) -> str:
        return f"{self.title} — {self.section}\n{self.text}"


def _split(body: str, max_words: int) -> list[str]:
    paras, out, cur = [p.strip() for p in body.split("\n\n") if p.strip()], [], []
    for p in paras:
        if cur and len(" ".join(cur + [p]).split()) > max_words:
            out.append("\n\n".join(cur))
            cur = []
        cur.append(p)
    if cur:
        out.append("\n\n".join(cur))
    return out


def chunk_markdown(source: str, text: str, max_words: int = 120) -> list[Chunk]:
    kb = KB_TYPES.get(source.split("/")[0], "faq")
    title_m = re.search(r"^# (.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else source
    code_m = re.search(r"\(([A-Z_]{3,})\)", title)
    chunks = []
    for sec in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = sec.partition("\n")
        for i, piece in enumerate(_split(body.strip(), max_words)):
            cid = hashlib.sha1(f"{source}|{heading}|{i}".encode()).hexdigest()[:12]
            chunks.append(Chunk(cid, source, kb, title, heading.strip(), piece,
                                product_code=code_m.group(1) if code_m else None))
    return chunks


def load_kb(root: str | Path) -> list[Chunk]:
    root = Path(root)
    out: list[Chunk] = []
    for p in sorted(root.rglob("*.md")):
        # as_posix: on Windows str() gives "policy_kb\\x.md", which breaks the kb-type lookup and citations
        out.extend(chunk_markdown(p.relative_to(root).as_posix(), p.read_text(encoding="utf-8")))
    return out
