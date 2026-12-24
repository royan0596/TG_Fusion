from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BASE_DIR.parent

DATABASE_URL: str = os.environ.get(
    "SAAS_DATABASE_URL",
    "postgresql+asyncpg://starcore:starcore_dev_change_me@127.0.0.1:5432/starcore_saas",
)

JWT_SECRET: str = os.environ.get(
    "SAAS_JWT_SECRET",
    "dev-starcore-saas-jwt-secret-change-in-production-32b",
)
JWT_ALGORITHM: str = "HS256"
ACCESS_TOKEN_TTL_SECONDS: int = int(os.environ.get("SAAS_ACCESS_TOKEN_TTL", str(60 * 60 * 24)))
REFRESH_TOKEN_TTL_SECONDS: int = int(os.environ.get("SAAS_REFRESH_TOKEN_TTL", str(60 * 60 * 24 * 14)))

SESSION_ENC_KEY: str = os.environ.get(
    "SAAS_SESSION_ENC_KEY",
    "dev-starcore-session-aes256-key-change-in-prod",
)

UPLOAD_ROOT: Path = Path(
    os.environ.get("SAAS_UPLOAD_DIR") or (BASE_DIR / "saas_uploads")
).resolve()
MAX_UPLOAD_BYTES: int = int(os.environ.get("SAAS_MAX_UPLOAD_MB", "25")) * 1024 * 1024

CORS_ORIGINS: list[str] = [
    origin.strip()
    for origin in os.environ.get(
        "SAAS_CORS_ORIGINS",
        "http://127.0.0.1:5179,http://localhost:5179,http://127.0.0.1:8090,http://localhost:8090",
    ).split(",")
    if origin.strip()
]

FRONTEND_DIST_DIR: Path = REPO_ROOT / "frontend" / "saas" / "dist"
