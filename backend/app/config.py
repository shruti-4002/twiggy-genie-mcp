"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
ROOT_DIR = BACKEND_DIR.parent
DEFAULT_DATA_DIR = ROOT_DIR / "data"

# Load backend/.env then root/.env if present (do not override already-set env vars)
load_dotenv(BACKEND_DIR / ".env", override=False)
load_dotenv(ROOT_DIR / ".env", override=False)

_DEV_JWT_FALLBACK = "twiggy-genie-insecure-dev-jwt-secret-change-in-prod-9f3a21c8"


def normalize_database_url(raw_url: str) -> str:
    """Normalize postgres:// URLs and handle PostgreSQL driver/SSL cleanly."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://") and "+" not in url.split("://", 1)[0]:
        # Prefer psycopg (v3) if installed, else fallback to psycopg2/default
        try:
            import psycopg  # noqa: F401

            url = "postgresql+psycopg://" + url[len("postgresql://") :]
        except ImportError:
            pass
    return url


class Settings:
    """Runtime settings for Twiggy Genie backend."""

    def __init__(self) -> None:
        default_sqlite = f"sqlite:///{(BACKEND_DIR / 'twiggy_genie.db').as_posix()}"
        raw_db_url = os.getenv("DATABASE_URL") or default_sqlite
        self.database_url: str = normalize_database_url(raw_db_url)

        jwt_secret = os.getenv("JWT_SECRET", "").strip()
        if not jwt_secret:
            logger.warning(
                "JWT_SECRET environment variable is missing; using development fallback secret. "
                "Set JWT_SECRET in production."
            )
            jwt_secret = _DEV_JWT_FALLBACK
        self.jwt_secret: str = jwt_secret
        self.jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
        self.jwt_expiry_hours: int = int(os.getenv("JWT_EXPIRY_HOURS", "24"))

        raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000")
        self.allowed_origins: list[str] = [
            origin.strip() for origin in raw_origins.split(",") if origin.strip()
        ]

        self.data_dir: Path = Path(os.getenv("DATA_DIR", str(DEFAULT_DATA_DIR)))
        self.order_step_seconds: int = int(os.getenv("ORDER_STEP_SECONDS", "20"))
        self.enable_simulator: bool = os.getenv("ENABLE_SIMULATOR", "true").lower() in {
            "1",
            "true",
            "yes",
        }

        raw_mcp_hosts = os.getenv(
            "MCP_ALLOWED_HOSTS",
            "localhost:*,127.0.0.1:*,testserver,testclient",
        )
        self.mcp_allowed_hosts: list[str] = [
            host.strip() for host in raw_mcp_hosts.split(",") if host.strip()
        ]
        render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
        if render_host and render_host not in self.mcp_allowed_hosts:
            self.mcp_allowed_hosts.append(render_host)
            self.mcp_allowed_hosts.append(f"{render_host}:*")

        self.mcp_disable_dns_rebinding: bool = os.getenv(
            "MCP_DISABLE_DNS_REBINDING", "false"
        ).lower() in {"1", "true", "yes"}

        self.port: int = int(os.getenv("PORT", "8000"))
        self.mcp_internal_url: str = (
            os.getenv("MCP_INTERNAL_URL") or ""
        ).strip() or f"http://127.0.0.1:{self.port}/mcp"

        # LLM configuration
        self.llm_provider: str = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
        self.gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        self.groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
        self.groq_model: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
