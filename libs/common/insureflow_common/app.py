"""Service bootstrap: one place for middleware, error format, health and telemetry."""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import ServiceSettings
from .db import Database
import asyncio

from .events import EventBus, InMemoryEventBus, relay_outbox

correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


class JsonFormatter(logging.Formatter):
    """Structured logs -> Container Insights / Log Analytics. Never log tokens or PII."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": correlation_id.get(),
        }
        for k in ("service", "event_type", "status", "path", "duration_ms"):
            if hasattr(record, k):
                payload[k] = getattr(record, k)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[h], force=True)


def _problem(status: int, title: str, detail=None) -> JSONResponse:
    """RFC 7807 problem+json; no stack traces leak to clients (OWASP A05)."""
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "detail": detail,
         "correlation_id": correlation_id.get()},
        status_code=status, media_type="application/problem+json",
    )


def create_app(
    settings: ServiceSettings,
    *,
    title: str,
    routers: list,
    db: Database | None = None,
    bus: EventBus | None = None,
    on_startup: Callable | None = None,
    outbox_model: type | None = None,
) -> FastAPI:
    configure_logging(settings.log_level)
    log = logging.getLogger(settings.service_name)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.applicationinsights_connection_string:  # pragma: no cover
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(connection_string=settings.applicationinsights_connection_string)
        if db and settings.environment in {"local", "test"}:
            await db.create_all()
        if on_startup:
            await on_startup(app)
        relay = None
        if db and outbox_model is not None and settings.environment != "test":
            async def _relay_loop():  # transactional-outbox publisher
                while True:
                    try:
                        async with db.sessionmaker() as s:
                            n = await relay_outbox(s, outbox_model, app.state.bus)
                        await asyncio.sleep(0.2 if n else 1.0)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        log.exception("outbox relay error")
                        await asyncio.sleep(5)
            relay = asyncio.create_task(_relay_loop())
        yield
        if relay:
            relay.cancel()
        if db:
            await db.engine.dispose()

    app = FastAPI(
        title=title, version="1.0.0", lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.db = db
    if bus is None and settings.event_bus == "servicebus":  # pragma: no cover - requires broker
        from .events import ServiceBusEventBus
        bus = ServiceBusEventBus(settings.service_name, namespace=settings.servicebus_namespace,
                                 connection_string=settings.servicebus_connection)
    app.state.bus = bus or InMemoryEventBus()

    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-Correlation-ID"],
    )

    @app.middleware("http")
    async def _context(request: Request, call_next):
        cid = request.headers.get("x-correlation-id") or str(uuid.uuid4())
        correlation_id.set(cid)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers.update({
            "X-Correlation-ID": cid,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
            "Cache-Control": "no-store",
        })
        log.info("request", extra={"service": settings.service_name, "path": request.url.path,
                                   "status": response.status_code,
                                   "duration_ms": round((time.perf_counter() - start) * 1000, 2)})
        return response

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException):
        resp = _problem(exc.status_code, exc.detail if isinstance(exc.detail, str) else "Error",
                        None if isinstance(exc.detail, str) else exc.detail)
        if exc.headers:
            resp.headers.update(exc.headers)
        return resp

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return _problem(422, "Validation failed", [
            {"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()])

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):  # pragma: no cover
        log.exception("unhandled error")
        return _problem(500, "Internal server error")

    @app.get("/health/live", tags=["ops"], include_in_schema=False)
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["ops"], include_in_schema=False)
    async def ready():
        ok = await db.ping() if db else True
        return JSONResponse({"status": "ok" if ok else "degraded"}, status_code=200 if ok else 503)

    for r in routers:
        app.include_router(r)
    return app


async def get_session(request: Request):
    """Request-scoped AsyncSession; commits on success, rolls back on error."""
    async for sess in request.app.state.db.session():
        yield sess
