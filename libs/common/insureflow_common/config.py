"""Centralised, 12-factor configuration shared by every InsureFlow service.

Values come from environment variables. In AKS they are injected from a
ConfigMap (non-secret) and from Azure Key Vault through the Secrets Store CSI
driver (secrets), so no secret ever lives in the image or in Git.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    service_name: str = "insureflow-service"
    environment: Literal["local", "test", "dev", "staging", "prod"] = "local"
    log_level: str = "INFO"

    # --- Persistence ---------------------------------------------------------
    # Each service owns its own logical database on PostgreSQL Flexible Server.
    database_url: str = "sqlite+aiosqlite:///./local.db"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # --- Identity ------------------------------------------------------------
    jwt_algorithm: Literal["RS256", "HS256"] = "HS256"
    jwt_secret: str = Field(default="dev-only-change-me-32-bytes-minimum!!", repr=False)
    jwt_private_key: str | None = Field(default=None, repr=False)  # user-service only
    jwt_public_key: str | None = Field(default=None, repr=False)
    jwt_issuer: str = "https://auth.insureflow.ai"
    jwt_audience: str = "insureflow-api"
    access_token_ttl_seconds: int = 900          # 15 min
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 7

    # --- Messaging -----------------------------------------------------------
    servicebus_connection: str | None = Field(default=None, repr=False)
    servicebus_namespace: str | None = None  # used with Managed Identity
    event_bus: Literal["memory", "servicebus"] = "memory"

    # --- Storage -------------------------------------------------------------
    blob_account_url: str | None = None
    blob_container: str = "documents"

    # --- Observability -------------------------------------------------------
    applicationinsights_connection_string: str | None = Field(default=None, repr=False)

    # --- HTTP ----------------------------------------------------------------
    cors_origins: list[str] = ["http://localhost:5173"]

    # --- Internal service URLs (cluster DNS in AKS) --------------------------
    user_service_url: str = "http://user-service:8000"
    policy_service_url: str = "http://policy-service:8000"
    claims_service_url: str = "http://claims-service:8000"
    payment_service_url: str = "http://payment-service:8000"
    notification_service_url: str = "http://notification-service:8000"
    ai_service_url: str = "http://ai-service:8000"

    @property
    def is_production(self) -> bool:
        return self.environment in {"staging", "prod"}


@lru_cache
def get_settings() -> ServiceSettings:
    return ServiceSettings()
