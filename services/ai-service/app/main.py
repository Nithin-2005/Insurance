"""AI Recommendation Service entrypoint: wires Context Builder, RAG, LLM and engines."""
import os
from pathlib import Path

from insureflow_common.app import create_app
from insureflow_common.config import ServiceSettings
from insureflow_common.db import Database
from insureflow_common.http import ServiceClient

from .api import router
from .context.builder import ContextBuilder, HttpDataSource
from .llm.client import MockLLM
from .orchestrator import Assistant
from .rag.kb import load_kb
from .rag.retriever import LocalHybridRetriever

settings = ServiceSettings(service_name="ai-service")
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)
KB_PATH = os.getenv("KB_PATH", str(Path(__file__).resolve().parents[3] / "knowledge-base"))


def build_assistant(source=None) -> Assistant:
    if os.getenv("AZURE_OPENAI_ENDPOINT"):  # pragma: no cover - cloud wiring
        from openai import AsyncAzureOpenAI  # noqa: F401
        from .llm.client import AzureOpenAIClient
        from .rag.retriever import AzureSearchRetriever
        llm = AzureOpenAIClient()
        retriever = AzureSearchRetriever(os.environ["AZURE_SEARCH_ENDPOINT"], os.getenv("AZURE_SEARCH_INDEX", "insureflow-kb"),
                                         llm.client, os.getenv("AOAI_EMBED_DEPLOYMENT", "text-embedding-3-large"))
    else:
        llm, retriever = MockLLM(), LocalHybridRetriever(load_kb(KB_PATH))
    source = source or HttpDataSource({
        "user": ServiceClient(settings.user_service_url), "policy": ServiceClient(settings.policy_service_url),
        "claims": ServiceClient(settings.claims_service_url), "payment": ServiceClient(settings.payment_service_url)})
    return Assistant(ContextBuilder(source, token_budget=int(os.getenv("CONTEXT_TOKEN_BUDGET", "2500"))), retriever, llm)


async def startup(app) -> None:
    if not hasattr(app.state, "assistant"):
        app.state.assistant = build_assistant()


app = create_app(settings, title="InsureFlow AI Recommendation Service", routers=[router], db=db, on_startup=startup)
