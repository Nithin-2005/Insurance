"""Hybrid retrieval: BM25 keyword + dense vector, fused with Reciprocal Rank Fusion.

* AzureSearchRetriever (prod): Azure AI Search hybrid query (BM25 + HNSW
  vector on text-embedding-3-large) + semantic ranker, filtered by kb type.
* LocalHybridRetriever (offline/dev/harness): same contract; BM25 + hashed
  n-gram embeddings, so the harness runs in CI without cloud dependencies.
"""
from __future__ import annotations

import math
import os
import re
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .kb import Chunk

_TOKEN = re.compile(r"[a-z0-9]+")
STOP = set("a an the of to for and or in on at is are be it this that with by from as can i my me you your do does "
           "what how when which will under after".split())


def _stem(t: str) -> str:
    """Minimal suffix stripping (claims->claim, documents->document); prod uses the en.microsoft analyzer."""
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
        return t[:-1]
    return t


def tokens(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in STOP]


@dataclass
class Hit:
    chunk: Chunk
    score: float


class Retriever(Protocol):
    async def search(self, query: str, *, k: int = 4, kb: list[str] | None = None,
                     product_code: str | None = None) -> list[Hit]: ...


class HashEmbedder:
    """Feature-hashed unigram+bigram embedding (offline stand-in for Azure OpenAI embeddings)."""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        toks = tokens(text)
        grams = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
        v = [0.0] * self.dim
        for g in grams:
            h = zlib.crc32(g.encode()) % self.dim  # stable across processes
            v[h] += 1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


class LocalHybridRetriever:
    def __init__(self, chunks: list[Chunk], embedder: HashEmbedder | None = None, k1: float = 1.4, b: float = 0.75):
        self.chunks, self.emb = chunks, embedder or HashEmbedder()
        self.docs = [tokens(c.indexed_text) for c in chunks]
        self.vecs = [self.emb.embed(c.indexed_text) for c in chunks]
        self.avgdl = sum(map(len, self.docs)) / max(len(self.docs), 1)
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in self.docs]

    def _bm25(self, q: list[str], i: int) -> float:
        dl, tf = len(self.docs[i]), self.tf[i]
        return sum(self.idf.get(t, 0) * tf[t] * (self.k1 + 1) /
                   (tf[t] + self.k1 * (1 - self.b + self.b * dl / self.avgdl)) for t in q if t in tf)

    async def search(self, query, *, k=4, kb=None, product_code=None) -> list[Hit]:
        idx = [i for i, c in enumerate(self.chunks)
               if (not kb or c.kb in kb) and (not product_code or c.product_code in (product_code, None))]
        q = tokens(query)
        qv = self.emb.embed(query)
        bm = sorted(idx, key=lambda i: -self._bm25(q, i))
        dense = sorted(idx, key=lambda i: -sum(a * b for a, b in zip(qv, self.vecs[i])))
        rrf: dict[int, float] = {}
        for ranking in (bm, dense):
            for rank, i in enumerate(ranking[:20]):
                rrf[i] = rrf.get(i, 0) + 1 / (60 + rank)    # RRF, k=60 (same as Azure AI Search)
        best = sorted(rrf, key=lambda i: -rrf[i])[:k]
        # drop chunks with zero lexical overlap AND weak semantic match -> fewer irrelevant contexts
        return [Hit(self.chunks[i], round(rrf[i], 5)) for i in best
                if self._bm25(q, i) > 0 or sum(a * b for a, b in zip(qv, self.vecs[i])) > 0.15]


class AzureSearchRetriever:  # pragma: no cover - requires Azure
    def __init__(self, endpoint: str, index: str, aoai_client, embed_deployment: str) -> None:
        from azure.identity.aio import DefaultAzureCredential
        from azure.search.documents.aio import SearchClient
        self.client = SearchClient(endpoint, index, DefaultAzureCredential())
        self.aoai, self.deployment = aoai_client, embed_deployment
        self.semantic = os.getenv("AZURE_SEARCH_SEMANTIC", "true").lower() != "false"

    async def search(self, query, *, k=4, kb=None, product_code=None) -> list[Hit]:
        from azure.search.documents.models import VectorizedQuery
        vec = (await self.aoai.embeddings.create(model=self.deployment, input=query)).data[0].embedding
        filters = []
        if kb:
            filters.append("search.in(kb, '" + ",".join(kb) + "', ',')")
        if product_code:
            filters.append(f"(product_code eq '{product_code}' or product_code eq null)")
        args = dict(search_text=query, top=k, filter=" and ".join(filters) or None,
                    vector_queries=[VectorizedQuery(vector=vec, k_nearest_neighbors=20, fields="embedding")],
                    select=["id", "source", "kb", "title", "section", "content", "product_code"])
        if self.semantic:
            try:
                return await self._run(query_type="semantic", semantic_configuration_name="kb-semantic", **args)
            except Exception as e:  # noqa: BLE001 - e.g. Free tier / semantic ranker disabled on the service
                if "semantic" not in str(e).lower():
                    raise
                self.semantic = False  # remember: plain hybrid (BM25 + vector, RRF) from now on
        return await self._run(**args)

    async def _run(self, **kw) -> list[Hit]:
        hits = []
        async for d in await self.client.search(**kw):
            hits.append(Hit(Chunk(d["id"], d["source"], d["kb"], d["title"], d["section"], d["content"],
                                  d.get("product_code")), d.get("@search.reranker_score") or d["@search.score"]))
        return hits
