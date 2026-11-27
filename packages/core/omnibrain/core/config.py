"""Environment-based configuration. All settings come from env vars (12-factor); see .env.example."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]
# Well-known local-only default. Accepted only when env is development/test; see Settings._no_dev_secrets_outside_dev.
DEV_SANDBOX_TOKEN = "dev-sandbox-token"  # noqa: S105  # nosec B105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OMNIBRAIN_", env_file=".env", extra="ignore")

    env: str = "development"  # development | test | staging | production
    # Database: app role is subject to RLS; admin (owner) role runs migrations only.
    database_url: str = "postgresql+psycopg://omnibrain_app:omnibrain_app@localhost:5432/omnibrain"
    database_admin_url: str = "postgresql+psycopg://omnibrain_owner:omnibrain_owner@localhost:5432/omnibrain"
    migrations_dir: Path = REPO_ROOT / "infra" / "db" / "migrations"

    # Web / auth
    web_origin: str = "http://localhost:3100"
    rp_id: str = "localhost"
    rp_name: str = "OMNIBRAIN"
    auth_provider: str = "webauthn"  # webauthn | oidc
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    dev_login: bool = False  # only honoured when env == development|test
    session_idle_minutes: int = 30
    session_absolute_hours: int = 12
    step_up_window_minutes: int = 5
    cookie_secure: bool = False
    owner_email: str = "owner@omnibrain.local"

    # Secrets / vault (local encrypted vault; swap for cloud secrets manager via SecretsBackend)
    vault_master_key: str = Field(default="", description="Fernet key (urlsafe base64, 32 bytes)")
    secrets_backend: str = "local"

    # Object storage
    object_store: str = "local"  # local | s3
    object_store_path: Path = REPO_ROOT / "data" / "objects"
    s3_bucket: str | None = None
    s3_endpoint: str | None = None

    # Models
    model_routes_file: Path = REPO_ROOT / "config" / "model_routes.yaml"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    model_mode: str = "auto"  # auto | mock | live — auto => live only if a provider key exists

    # Embeddings: fastembed (local ONNX), hash (deterministic dev/test), openai
    embedding_provider: str = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    fastembed_cache: Path = REPO_ROOT / "data" / "models"
    reranker: str = "lexical"  # none | lexical | cross_encoder

    # Sandbox
    sandbox_url: str = "http://localhost:8100"
    sandbox_token: str = DEV_SANDBOX_TOKEN

    # Web research
    web_search_provider: str = "mock"  # mock | brave | tavily
    web_search_api_key: str | None = None
    egress_allowlist: str = "en.wikipedia.org,www.rbi.org.in,www.incometaxindia.gov.in,cbic-gst.gov.in,www.mca.gov.in,developers.facebook.com,developers.google.com"

    # Observability
    otel_exporter_endpoint: str | None = None
    service_name: str = "omnibrain"
    log_level: str = "INFO"

    # Push notifications (VAPID)
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    vapid_subject: str = "mailto:owner@omnibrain.local"

    # Bridge
    bridge_ca_dir: Path = REPO_ROOT / "data" / "bridge-ca"
    bridge_gateway_url: str = "https://localhost:8443"

    # Execution defaults (Section 17.18)
    tool_timeout_s: int = 60
    model_timeout_s: int = 120
    task_timeout_interactive_min: int = 30
    task_timeout_scheduled_h: int = 24
    approval_ttl_c3_c4_h: int = 24
    approval_ttl_c5_c8_h: int = 72
    max_steps_per_task: int = 24
    worker_lease_s: int = 30
    # Feature flag: highest action class whose tools are enabled at all (ADR-005 safe default).
    max_enabled_action_class: str = "C4"

    @property
    def is_dev(self) -> bool:
        return self.env in ("development", "test")

    @property
    def dev_login_enabled(self) -> bool:
        return self.dev_login and self.is_dev

    @model_validator(mode="after")
    def _no_dev_secrets_outside_dev(self) -> Settings:
        if not self.is_dev and self.sandbox_token in ("", DEV_SANDBOX_TOKEN):
            raise ValueError("OMNIBRAIN_SANDBOX_TOKEN must be set outside development/test (run scripts/gen_secrets.py)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
