"""Dealer marketplace stub — mimics the dealer_k hothouse-api on port 8090.

Why this exists:
    The real dealer_k stack needs Vertex AI in europe-west1 + Cloud SQL Postgres,
    neither of which is reachable from the demo machine. This stub gives the
    Factory's integration layer something to talk to without those preconditions.

What it implements (wire-compatible with dealer_k's hothouse-api):
    GET  /health                  -> { ok: true }
    GET  /sim/status              -> { running, stats, active_customers }
    POST /sim/run-one             -> spawn one synthetic customer journey (returns immediately)
    POST /sim/start, /sim/stop    -> no-op shims that return current status
    GET  /                        -> banner

Each spawned customer walks through the 7-state autonomous flow with realistic
delays so the Factory UI's 4-second polling catches customers in different
states. Multiple customers run concurrently. No LLM, no DB, no external deps.

Run:
    python scripts/dealer_market_stub.py
    # listens on http://127.0.0.1:8090
"""

from __future__ import annotations

import asyncio
import logging
import random
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logger = logging.getLogger(__name__)


# ───── State ────────────────────────────────────────────────────────────────
@dataclass
class Customer:
    id: str
    name: str
    phone: str
    region: str
    vehicle_model: str
    vehicle_trim: str
    pan: str
    state: str = "arrive"
    started_at: datetime = field(default_factory=datetime.utcnow)
    history: list[dict] = field(default_factory=list)
    final: dict | None = None

    def to_active(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "vehicle": f"{self.vehicle_model} {self.vehicle_trim}",
            "region": self.region,
            "state": self.state,
        }


@dataclass
class Stats:
    customers_total: int = 0
    customers_won: int = 0
    customers_lost: int = 0
    quotes_logged: int = 0
    service_events: int = 0


_CUSTOMERS: dict[str, Customer] = {}      # all customers ever, keyed by id
_STATS: Stats = Stats()
_RUNNING: bool = False                     # continuous-sim flag (not used heavily by stub)
_LOCK = asyncio.Lock()


# ───── Customer journey simulator ───────────────────────────────────────────
# Step timings in seconds. Total ≈ 13–16s, so a 4s UI poll catches multiple states.
_STEP_DELAYS = {
    "arrive": 0.6,
    "check_stock": 1.4,
    "stock_found": 0.5,
    "stock_missing": 0.5,
    "dispatcher_request": 1.6,
    "dispatcher_response": 1.6,
    "quote_dealers": 2.6,
    "compare_offers": 1.8,
    "present_deal": 1.4,
    "done": 0.0,
}

_DEALERS = ["TML 3S Bandra", "TML 3S Alpha"]
_REGION_STOCK_BIAS = {
    "Mumbai-West": {"Harrier EV": 0.8, "Nexon EV": 0.7, "Punch EV": 0.6, "Tiago EV": 0.7, "Curvv EV": 0.0},
    "Mumbai-East": {"Harrier EV": 0.4, "Nexon EV": 0.5, "Punch EV": 0.6, "Tiago EV": 0.6, "Curvv EV": 0.0},
}


def _stock_probability(region: str, model: str) -> float:
    table = _REGION_STOCK_BIAS.get(region, {})
    return table.get(model, 0.55)


async def _advance(cust: Customer, state: str, **detail: Any) -> None:
    cust.state = state
    cust.history.append({
        "state": state,
        "ts": datetime.utcnow().isoformat(),
        "detail": detail,
    })
    await asyncio.sleep(_STEP_DELAYS.get(state, 0.5))


async def _run_journey(cust: Customer) -> None:
    """One synthetic customer journey — branches on stock availability."""
    try:
        await _advance(cust, "arrive", rfq_id=f"rfq-stub-{cust.id[:8]}")
        await _advance(cust, "check_stock", model=cust.vehicle_model, region=cust.region)

        in_stock = random.random() < _stock_probability(cust.region, cust.vehicle_model)
        if in_stock:
            await _advance(cust, "stock_found", units=random.randint(1, 4))
        else:
            await _advance(cust, "stock_missing", model=cust.vehicle_model, region=cust.region)
            await _advance(cust, "dispatcher_request",
                           prompt="VSA → Dispatcher: request allocation")
            await _advance(cust, "dispatcher_response",
                           wholesale_cost=random.randint(1_650_000, 2_100_000),
                           available_units_remaining=random.randint(8, 22))

        await _advance(cust, "quote_dealers")

        # Two dealer prices with the Stealer Undercut Algorithm flavour
        base_price = random.randint(1_950_000, 2_550_000)
        winner_dealer = random.choice(_DEALERS)
        loser_dealer = next(d for d in _DEALERS if d != winner_dealer)
        winner_price = base_price - random.randint(35_000, 90_000)
        loser_price = base_price + random.randint(5_000, 40_000)

        await _advance(cust, "compare_offers",
                       winner=winner_dealer,
                       quoted_price=winner_price,
                       runner_up=loser_dealer,
                       runner_up_price=loser_price)

        await _advance(cust, "present_deal",
                       customer=cust.name,
                       vehicle=f"{cust.vehicle_model} {cust.vehicle_trim}",
                       dealer=winner_dealer,
                       on_road_price=winner_price)

        await _advance(cust, "done",
                       best_dealer=winner_dealer,
                       best_price=winner_price)

        cust.final = {
            "success": True,
            "dealer": winner_dealer,
            "price": winner_price,
        }
        async with _LOCK:
            _STATS.customers_won += 1
            _STATS.quotes_logged += 2
    except Exception as exc:  # pragma: no cover — defensive
        logger.exception("journey error for %s", cust.id)
        cust.state = "error"
        cust.final = {"success": False, "reason": str(exc)}
        async with _LOCK:
            _STATS.customers_lost += 1


# ───── App ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("dealer marketplace stub starting on port 8090")
    yield


app = FastAPI(
    title="Dealer Marketplace Stub",
    description=(
        "Wire-compatible stub of dealer_k's hothouse-api. Same endpoints, same "
        "shape, no Postgres / Vertex / Google ADK. Drop in the real hothouse-api "
        "to replace."
    ),
    version="0.1.0-stub",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ───── Request shapes ───────────────────────────────────────────────────────
class RunOneInput(BaseModel):
    name: str | None = None
    phone: str = ""
    region: str = "Mumbai-West"
    vehicle_model: str = "Harrier EV"
    vehicle_trim: str = "LR"
    pan: str = "ABCDE1234F"
    trade_in: str = ""
    prefer_llm: bool = True


class SimStartInput(BaseModel):
    spawn_min_sec: float = 12.0
    spawn_max_sec: float = 22.0


# ───── Random customer generator ────────────────────────────────────────────
_NAMES = ["Rahul Sharma", "Priya Patel", "Amit Kumar", "Neha Singh", "Vikram Reddy",
          "Ananya Joshi", "Karthik Rao", "Meera Kapoor", "Arjun Nair", "Divya Menon"]
_MODELS = [("Harrier EV", "LR"), ("Nexon EV", "Empowered+"), ("Punch EV", "Creative"),
           ("Tiago EV", "XZ+"), ("Curvv EV", "Accomplished+")]
_REGIONS = ["Mumbai-West", "Mumbai-East"]


def _random_profile() -> RunOneInput:
    name = random.choice(_NAMES)
    model, trim = random.choice(_MODELS)
    return RunOneInput(
        name=name,
        phone=f"9{random.randint(100000000, 999999999)}",
        region=random.choice(_REGIONS),
        vehicle_model=model,
        vehicle_trim=trim,
        pan="ABCDE1234F",
        prefer_llm=True,
    )


# ───── Routes ───────────────────────────────────────────────────────────────
@app.get("/")
async def root() -> dict:
    return {
        "service": "dealer-marketplace-stub",
        "note": "Wire-compatible with dealer_k hothouse-api. Drop in the real thing to replace.",
        "endpoints": ["GET /health", "GET /sim/status", "POST /sim/run-one",
                      "POST /sim/start", "POST /sim/stop"],
    }


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/sim/status")
async def sim_status() -> dict:
    active = [c.to_active() for c in _CUSTOMERS.values()
              if c.state != "done" and c.state != "error"]
    return {
        "running": _RUNNING,
        "stats": {
            "customers_total": _STATS.customers_total,
            "customers_won": _STATS.customers_won,
            "customers_lost": _STATS.customers_lost,
            "quotes_logged": _STATS.quotes_logged,
            "service_events": _STATS.service_events,
        },
        "active_customers": active,
    }


@app.post("/sim/run-one")
async def sim_run_one(payload: RunOneInput | None = None) -> dict:
    inp = payload or RunOneInput()
    # If no name given (auto-spawn), generate a random profile
    if not inp.name:
        inp = _random_profile()

    cust = Customer(
        id=f"cust-{uuid.uuid4().hex[:8]}",
        name=inp.name or "Customer",
        phone=inp.phone,
        region=inp.region,
        vehicle_model=inp.vehicle_model,
        vehicle_trim=inp.vehicle_trim,
        pan=inp.pan,
    )
    async with _LOCK:
        _CUSTOMERS[cust.id] = cust
        _STATS.customers_total += 1

    # Kick off the journey in the background — return immediately
    asyncio.create_task(_run_journey(cust))

    return {
        "customer_id": cust.id,
        "profile": {
            "name": cust.name,
            "phone": cust.phone,
            "region": cust.region,
            "vehicle_model": cust.vehicle_model,
            "vehicle_trim": cust.vehicle_trim,
            "trade_in": inp.trade_in,
        },
        "status": await sim_status(),
    }


@app.post("/sim/start")
async def sim_start(payload: SimStartInput | None = None) -> dict:
    """No-op shim — the stub doesn't run the continuous spawner. Returns status."""
    global _RUNNING
    _RUNNING = True
    return await sim_status()


@app.post("/sim/stop")
async def sim_stop() -> dict:
    global _RUNNING
    _RUNNING = False
    return await sim_status()


if __name__ == "__main__":
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="127.0.0.1", port=8090, log_level="info")
