"""Azure AI Search index definition + ingestion pipeline.

Run (CI 'kb-ingest' job or manually):
    python -m app.rag.indexer --kb ../../knowledge-base --endpoint $SEARCH_ENDPOINT --index insureflow-kb
Creates (or updates) the index from INDEX_SCHEMA first, then embeds and upserts the chunks.
Idempotent: chunk ids are content-addressed, so re-runs upsert only.
"""
from __future__ import annotations

import argparse
import asyncio
import os

from .kb import load_kb

EMBED_DIM = int(os.getenv("AOAI_EMBED_DIM", "3072"))  # 3072 = text-embedding-3-large, 1536 = -3-small / ada-002
SEARCH_API_VERSION = "2024-07-01"

INDEX_SCHEMA = {
    "name": "insureflow-kb",
    "fields": [
        {"name": "id", "type": "Edm.String", "key": True, "filterable": True},
        {"name": "source", "type": "Edm.String", "filterable": True, "facetable": True},
        {"name": "kb", "type": "Edm.String", "filterable": True, "facetable": True},
        {"name": "product_code", "type": "Edm.String", "filterable": True},
        {"name": "title", "type": "Edm.String", "searchable": True},
        {"name": "section", "type": "Edm.String", "searchable": True},
        {"name": "content", "type": "Edm.String", "searchable": True, "analyzer": "en.microsoft"},
        {"name": "embedding", "type": "Collection(Edm.Single)", "searchable": True,
         "dimensions": EMBED_DIM, "vectorSearchProfile": "hnsw-profile"},
    ],
    "vectorSearch": {
        "algorithms": [{"name": "hnsw", "kind": "hnsw",
                        "hnswParameters": {"m": 4, "efConstruction": 400, "efSearch": 500, "metric": "cosine"}}],
        "profiles": [{"name": "hnsw-profile", "algorithm": "hnsw"}],
    },
    "semantic": {"configurations": [{"name": "kb-semantic", "prioritizedFields": {
        "titleField": {"fieldName": "title"},
        "prioritizedContentFields": [{"fieldName": "content"}],
        "prioritizedKeywordsFields": [{"fieldName": "section"}]}}]},
}


def index_definition(index: str) -> dict:
    return {**INDEX_SCHEMA, "name": index}


async def ensure_index(endpoint: str, index: str, cred) -> None:  # pragma: no cover - requires Azure
    """PUT the index definition via REST (independent of the SDK's model classes, which change across majors)."""
    import httpx
    tok = (await cred.get_token("https://search.azure.com/.default")).token
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.put(f"{endpoint.rstrip('/')}/indexes('{index}')", params={"api-version": SEARCH_API_VERSION},
                        headers={"Authorization": f"Bearer {tok}", "Prefer": "return=minimal"},
                        json=index_definition(index))
        if r.status_code >= 400:
            raise RuntimeError(f"creating index '{index}' failed: {r.status_code} {r.text}")


async def ingest(kb_root: str, endpoint: str, index: str) -> int:  # pragma: no cover - requires Azure
    from azure.identity.aio import DefaultAzureCredential, get_bearer_token_provider
    from azure.search.documents.aio import SearchClient
    from openai import AsyncAzureOpenAI

    cred = DefaultAzureCredential()
    await ensure_index(endpoint, index, cred)
    aoai = AsyncAzureOpenAI(azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"], api_version="2024-10-21",
                            azure_ad_token_provider=get_bearer_token_provider(
                                cred, "https://cognitiveservices.azure.com/.default"))
    chunks = load_kb(kb_root)
    docs = []
    for i in range(0, len(chunks), 16):  # batch embeddings
        batch = chunks[i:i + 16]
        emb = await aoai.embeddings.create(model=os.getenv("AOAI_EMBED_DEPLOYMENT", "text-embedding-3-large"),
                                           input=[c.indexed_text for c in batch])
        docs += [{"id": c.id, "source": c.source, "kb": c.kb, "product_code": c.product_code, "title": c.title,
                  "section": c.section, "content": c.text, "embedding": e.embedding} for c, e in zip(batch, emb.data)]
    async with SearchClient(endpoint, index, cred) as sc:
        await sc.merge_or_upload_documents(docs)
    await cred.close()
    return len(docs)


if __name__ == "__main__":  # pragma: no cover
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb", default="../../knowledge-base")
    ap.add_argument("--endpoint", default=os.getenv("AZURE_SEARCH_ENDPOINT"))
    ap.add_argument("--index", default=os.getenv("AZURE_SEARCH_INDEX", "insureflow-kb"))
    a = ap.parse_args()
    print(f"indexed {asyncio.run(ingest(a.kb, a.endpoint, a.index))} chunks")
