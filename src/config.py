"""Application configuration.

Side-effects at import time:
- Loads .env from repo root
- If `.secrets/vertex-key.json` exists, configures the Claude Agent SDK to use
  Vertex AI by setting CLAUDE_CODE_USE_VERTEX, GOOGLE_APPLICATION_CREDENTIALS,
  ANTHROPIC_VERTEX_PROJECT_ID, and CLOUD_ML_REGION before any SDK imports.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel

_REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_REPO_ROOT / ".env", override=False)

VERTEX_KEY_PATH = _REPO_ROOT / ".secrets" / "vertex-key.json"


def _configure_vertex_auth() -> dict[str, str] | None:
    """If a Vertex service-account JSON is on disk, wire env vars for the SDK.

    Returns the configured values for logging, or None if no key file was found.
    """
    if not VERTEX_KEY_PATH.is_file():
        return None
    try:
        with open(VERTEX_KEY_PATH, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except Exception:
        return None

    project_id = (
        os.getenv("ANTHROPIC_VERTEX_PROJECT_ID")
        or payload.get("project_id")
        or payload.get("quota_project_id")
    )
    region = os.getenv("CLOUD_ML_REGION", "us-east5")

    # Only set if not already set by an upstream caller — caller env wins.
    os.environ.setdefault("CLAUDE_CODE_USE_VERTEX", "1")
    os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", str(VERTEX_KEY_PATH))
    if project_id:
        os.environ.setdefault("ANTHROPIC_VERTEX_PROJECT_ID", project_id)
    os.environ.setdefault("CLOUD_ML_REGION", region)
    return {
        "project_id": project_id or "(missing in JSON)",
        "region": region,
        "key_path": str(VERTEX_KEY_PATH),
    }


_VERTEX_INFO = _configure_vertex_auth()


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseModel):
    anthropic_api_key: str | None = None
    db_path: str = "./agent2.db"
    model: str = "claude-sonnet-4-6"
    log_level: str = "INFO"
    use_llm: bool = True
    stage_delay_ms: int = 900
    vertex_enabled: bool = False
    vertex_project_id: str | None = None
    vertex_region: str | None = None
    t1_agent_url: str = "http://localhost:9001"
    t1_agent_timeout_s: float = 60.0
    dealer_market_url: str = "http://localhost:8090"
    dealer_market_timeout_s: float = 10.0
    repo_root: Path = _REPO_ROOT


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    use_llm_env = os.getenv("AGENT2_USE_LLM")
    use_llm = True if use_llm_env is None else _truthy(use_llm_env)
    return Settings(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY"),
        db_path=os.getenv("AGENT2_DB_PATH", "./agent2.db"),
        model=os.getenv("AGENT2_MODEL", "claude-sonnet-4-6"),
        log_level=os.getenv("AGENT2_LOG_LEVEL", "INFO"),
        use_llm=use_llm,
        stage_delay_ms=int(os.getenv("AGENT2_STAGE_DELAY_MS", "900")),
        vertex_enabled=bool(_VERTEX_INFO),
        vertex_project_id=(_VERTEX_INFO or {}).get("project_id"),
        vertex_region=(_VERTEX_INFO or {}).get("region"),
        t1_agent_url=os.getenv("T1_AGENT_URL", "http://localhost:9001"),
        t1_agent_timeout_s=float(os.getenv("T1_AGENT_TIMEOUT_SECONDS", "60")),
        dealer_market_url=os.getenv("DEALER_MARKET_URL", "http://localhost:8090"),
        dealer_market_timeout_s=float(os.getenv("DEALER_MARKET_TIMEOUT_SECONDS", "10")),
    )


settings = get_settings()
