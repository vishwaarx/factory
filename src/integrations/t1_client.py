"""HTTP client for the Tier 1 agent service.

Talks to the FastAPI wrapper at `T1_AGENT_URL` (default `http://localhost:9001`).
All callers are async and tolerant of failures — if the service is down we
return None and let the caller fall back to its simulated behaviour, so the
demo never fails mid-pipeline.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def _base_url() -> str:
    return os.getenv("T1_AGENT_URL", "http://localhost:9001").rstrip("/")


def _timeout() -> float:
    try:
        return float(os.getenv("T1_AGENT_TIMEOUT_SECONDS", "60"))
    except ValueError:
        return 60.0


async def _get(path: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            r = await client.get(f"{_base_url()}{path}")
            r.raise_for_status()
            return r.json()
    except Exception as e:
        logger.debug("T1 GET %s failed: %s", path, e)
        return None


async def _post(path: str, payload: dict) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            r = await client.post(f"{_base_url()}{path}", json=payload)
            r.raise_for_status()
            return r.json()
    except Exception as e:
        logger.warning("T1 POST %s failed: %s", path, e)
        return None


# ─────── Public API ──────────────────────────────────────────────────────────
async def health() -> dict | None:
    """Return T1's health payload, or None if unreachable."""
    return await _get("/api/t1/health")


async def is_online() -> bool:
    h = await health()
    return bool(h and h.get("status") == "ok")


async def get_inventory() -> dict | None:
    return await _get("/api/t1/inventory")


async def get_history(limit: int = 20) -> dict | None:
    return await _get(f"/api/t1/history?limit={limit}")


async def get_config() -> dict | None:
    return await _get("/api/t1/config")


async def build(order_id: str, vehicle_type: str, quantity: int,
                deadline: str) -> dict | None:
    """Send a factory trigger to T1. Returns the SubAssemblyReport dict, or None on failure."""
    return await _post("/api/t1/build", {
        "order_id": order_id,
        "vehicle_type": vehicle_type,
        "quantity": quantity,
        "deadline": deadline,
        "trigger_source": "factory",
    })


async def fulfill(order_id: str, vehicle_type: str, quantity: int,
                  deadline: str, parts_requested: list[str]) -> dict | None:
    return await _post("/api/t1/fulfill", {
        "order_id": order_id,
        "vehicle_type": vehicle_type,
        "quantity": quantity,
        "deadline": deadline,
        "parts_requested": parts_requested,
    })


async def reset() -> dict | None:
    return await _post("/api/t1/reset", {})
