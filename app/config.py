"""Central settings. The product name and domain live here only."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field


def _default_db() -> str:
    # Vercel's file system is read-only except /tmp, and /tmp is not persistent.
    if os.environ.get("VERCEL"):
        return "sqlite:////tmp/zugklar.db"
    return "sqlite:///" + os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "zugklar.db")


@dataclass
class Settings:
    product_name: str = os.environ.get("PRODUCT_NAME", "ZUGklar")
    app_domain: str = os.environ.get("APP_DOMAIN", "zugklar.de")
    database_url: str = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or _default_db()
    secret_key: str = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    max_upload_mb: int = int(os.environ.get("MAX_UPLOAD_MB", "10"))
    https_only: bool = bool(os.environ.get("VERCEL"))
    is_demo_storage: bool = field(default=False)

    def __post_init__(self):
        self.is_demo_storage = self.database_url.startswith("sqlite:////tmp")


settings = Settings()
