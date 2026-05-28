"""HTTP client for the dealer marketplace agent (dealer_k / Hothouse API).

Talks to the Hothouse REST API at `DEALER_MARKET_URL` (default
`http://localhost:8090`). Same fail-soft contract as t1_client — every call
returns `None` on failure so the Factory's pipeline never breaks if the
marketplace isn't up.

The dealer marketplace runs the 7-agent autonomous-customer flow internally
(VSA, PICA, FIA, DMOA Bandra/Alpha, Dispatcher, Tier-1 spares, plus the SUA
pricing algorithm). Each call to `/sim/run-one` kicks off one full customer
journey: arrive → check_stock → (dispatcher) → quote_dealers → compare →
present_deal → done.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)


def _base_url() -> str:
    return os.getenv("DEALER_MARKET_URL", "http://localhost:8090").rstrip("/")


def _timeout() -> float:
    try:
        return float(os.getenv("DEALER_MARKET_TIMEOUT_SECONDS", "10"))
    except ValueError:
        return 10.0


async def _get(path: str) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            r = await client.get(f"{_base_url()}{path}")
            r.raise_for_status()
            return r.json()
    except Exception as e:
        logger.debug("dealer_market GET %s failed: %s", path, e)
        return None


async def _post(path: str, payload: dict) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            r = await client.post(f"{_base_url()}{path}", json=payload)
            r.raise_for_status()
            return r.json()
    except Exception as e:
        logger.warning("dealer_market POST %s failed: %s", path, e)
        return None


# ─────── Public API ──────────────────────────────────────────────────────────
async def health() -> dict | None:
    """Returns the /health payload or None when unreachable."""
    return await _get("/health")


async def is_online() -> bool:
    h = await health()
    return bool(h and h.get("ok") is True)


async def get_status() -> dict | None:
    """Current Agentic OS simulation state — active customers, stats."""
    return await _get("/sim/status")


# ─────── Mapping Factory's catalog → dealer_k's catalog ──────────────────────
_MODEL_MAP = {
    "NEXON-XZP-D":     ("Nexon EV", "Empowered+"),    # closest dealer_k seed
    "NEXON-EV-MLR":    ("Nexon EV", "LR"),
    "HARRIER-XZAP-DK": ("Harrier EV", "LR"),
    "PUNCH-CRP-AMT":   ("Punch EV", "Creative"),
    "TIAGO-XZP-CNG":   ("Tiago EV", "XZ+"),
}

# dealer_k only seeds Mumbai-West / Mumbai-East. Map Factory dealers to one.
_DEALER_REGION_MAP = {
    "MUM-091": "Mumbai-West",
    "PUN-027": "Mumbai-West",
    "BLR-042": "Mumbai-West",
    "HYD-018": "Mumbai-East",
    "DEL-055": "Mumbai-East",
    "CHN-033": "Mumbai-East",
}


def _map_model(model_code: str) -> tuple[str, str]:
    return _MODEL_MAP.get(model_code, ("Harrier EV", "LR"))


def _map_region(dealer_id: str) -> str:
    return _DEALER_REGION_MAP.get(dealer_id, "Mumbai-West")


# ─────── Customer spawning ───────────────────────────────────────────────────
async def spawn_customer_for_vehicle(
    *, model_code: str, dealer_id: str, customer_name: str | None = None,
) -> dict | None:
    """Kick off a synthetic customer journey for the vehicle that just shipped.

    Maps the Factory's model_code + dealer to dealer_k's vehicle_model + region.
    Returns the spawned customer payload or None on failure.
    """
    vehicle_model, vehicle_trim = _map_model(model_code)
    region = _map_region(dealer_id)
    payload: dict[str, Any] = {
        "name": customer_name or "Factory Hand-off",
        "phone": "",
        "region": region,
        "vehicle_model": vehicle_model,
        "vehicle_trim": vehicle_trim,
        "pan": "ABCDE1234F",
        "prefer_llm": False,  # deterministic for the auto-trigger path
    }
    return await _post("/sim/run-one", payload)


async def spawn_random_customer() -> dict | None:
    """Spawn a fully LLM-generated customer (used by the manual 'Spawn customer' button)."""
    return await _post("/sim/run-one", {"prefer_llm": True})
