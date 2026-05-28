"""FastAPI app entry point.

Wires:
- /api/dealer/*     dealer-facing routes (Dealer agent boundary)
- /api/dashboard/*  management dashboard KPIs and alerts
- /api/pipeline/*   pipeline trigger + status
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.db.database import close_db, init_db
from src.dealer_interface.routes import router as dealer_router
from src.dealer_interface.inventory_routes import router as inventory_router
from src.dealer_interface.supplier_routes import router as supplier_router
from src.forecasting import scheduler as forecast_scheduler
from src.management.routes import router as dashboard_router
from src.management.forecast_routes import router as forecast_router
from src.pipeline.runner import get_status, start_pipeline

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    forecast_scheduler.start()
    yield
    await forecast_scheduler.stop()
    await close_db()


app = FastAPI(
    title="Factory — TML Supply Chain",
    description=(
        "Tata Motors Factory agent: orchestrator for Production, Subassembly, and Dispatch.\n\n"
        "**Boundaries:** never communicates with the customer; communicates only with the Dealer agent. "
        "The Factory only talks to Tier 1 suppliers. Terminal state is `DEALER_RECEIVED`."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(dealer_router)
app.include_router(inventory_router)
app.include_router(supplier_router)
app.include_router(dashboard_router)
app.include_router(forecast_router)

pipeline_router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


class StartIn(BaseModel):
    order_id: str


@pipeline_router.post("/start")
async def pipeline_start(payload: StartIn) -> dict:
    """Start the Factory pipeline for a previously submitted order."""
    try:
        result = await start_pipeline(payload.order_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return result


@pipeline_router.get("/status/{vin}")
async def pipeline_status(vin: str) -> dict:
    status = await get_status(vin)
    if not status:
        raise HTTPException(status_code=404, detail=f"VIN {vin} not found")
    return status


@pipeline_router.get("/thoughts")
async def pipeline_thoughts(vin: str | None = None, limit: int = 100) -> dict:
    """Recent agent thoughts. Pass ?vin=... to scope to one vehicle."""
    from src.db import repositories
    rows = await repositories.list_thoughts(vin=vin, limit=limit)
    return {"thoughts": rows, "count": len(rows)}


@pipeline_router.get("/live")
async def pipeline_live() -> dict:
    """All in-flight vehicles + recently-terminal ones, enriched with model display name."""
    from datetime import datetime, timedelta
    from src.db import repositories
    from src.db.database import get_db

    vehicles = await repositories.list_vehicles()
    db = await get_db()
    cur = await db.execute("SELECT model_code, display_name FROM models")
    model_display = {r["model_code"]: r["display_name"] for r in await cur.fetchall()}

    # Keep terminal vehicles visible for 5 minutes so users can see what just completed.
    cutoff = (datetime.utcnow() - timedelta(minutes=5)).isoformat()
    out: list[dict] = []
    for v in vehicles:
        v["model_display"] = model_display.get(v["model_code"], v["model_code"])
        in_flight = v["stage"] not in ("dealer_received", "blocked_supply_shortage")
        recent_terminal = (v.get("updated_at") or "") >= cutoff
        if in_flight or recent_terminal:
            out.append(v)
    return {"vehicles": out, "count": len(out)}


app.include_router(pipeline_router)


# --- Runtime config (mode toggle + speed slider) ---
config_router = APIRouter(prefix="/api/config", tags=["config"])


class ModeIn(BaseModel):
    mode: str  # "llm" or "synthetic"


class SpeedIn(BaseModel):
    stage_delay_ms: int


@config_router.get("")
async def get_config() -> dict:
    from src.agents import orchestrator
    from src.config import settings
    import os
    return {
        "mode": orchestrator.get_mode(),
        "stage_delay_ms": int(os.getenv("AGENT2_STAGE_DELAY_MS", "900")),
        "vertex": {
            "enabled": settings.vertex_enabled,
            "project_id": settings.vertex_project_id,
            "region": settings.vertex_region,
        },
        "model": settings.model,
    }


@config_router.post("/mode")
async def post_mode(payload: ModeIn) -> dict:
    from src.agents import orchestrator
    try:
        new_mode = orchestrator.set_mode(payload.mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"mode": new_mode}


@config_router.post("/speed")
async def post_speed(payload: SpeedIn) -> dict:
    import os
    delay = max(0, min(5000, int(payload.stage_delay_ms)))
    os.environ["AGENT2_STAGE_DELAY_MS"] = str(delay)
    return {"stage_delay_ms": delay}


app.include_router(config_router)


# --- T1 agent status proxy ---
t1_router = APIRouter(prefix="/api/t1", tags=["t1"])


@t1_router.get("/status")
async def t1_status() -> dict:
    from src.config import settings
    from src.integrations import t1_client
    h = await t1_client.health()
    online = bool(h and h.get("status") == "ok")
    return {
        "online": online,
        "url": settings.t1_agent_url,
        "health": h,
    }


@t1_router.get("/inventory")
async def t1_inventory() -> dict:
    from src.integrations import t1_client
    inv = await t1_client.get_inventory()
    if inv is None:
        return {"online": False, "items": {}, "total_skus": 0, "total_units": 0}
    return {"online": True, **inv}


@t1_router.get("/history")
async def t1_history(limit: int = 20) -> dict:
    from src.integrations import t1_client
    h = await t1_client.get_history(limit)
    if h is None:
        return {"online": False, "count": 0, "items": []}
    return {"online": True, **h}


app.include_router(t1_router)


# --- Dealer marketplace (dealer_k) status proxy + manual trigger ---
dealer_market_router = APIRouter(prefix="/api/dealer-market", tags=["dealer-market"])


@dealer_market_router.get("/status")
async def dealer_market_status() -> dict:
    from src.config import settings
    from src.integrations import dealer_market_client
    h = await dealer_market_client.health()
    online = bool(h and h.get("ok") is True)
    sim_status = await dealer_market_client.get_status() if online else None
    return {
        "online": online,
        "url": settings.dealer_market_url,
        "health": h,
        "sim": sim_status,
    }


@dealer_market_router.post("/spawn")
async def dealer_market_spawn() -> dict:
    """Manually kick off an LLM-generated customer journey in dealer_k.

    Used by the 'Spawn customer' button in the Dealer Marketplace tab.
    """
    from src.integrations import dealer_market_client
    result = await dealer_market_client.spawn_random_customer()
    if result is None:
        raise HTTPException(status_code=503, detail="Dealer marketplace unreachable")
    return result


app.include_router(dealer_market_router)

# Static files (CSS/JS). Mounted before the catch-all so they take precedence.
if _STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "agent2-tml"}


@app.get("/")
async def root_html() -> FileResponse:
    index_path = _STATIC_DIR / "index.html"
    if index_path.is_file():
        return FileResponse(str(index_path))
    raise HTTPException(status_code=404, detail="UI not built")


@app.get("/api/info")
async def api_info() -> dict:
    return {
        "service": "Factory — TML Supply Chain",
        "version": "0.1.0",
        "boundary": "The Factory communicates ONLY with the Dealer agent (never customers). Production talks ONLY to Tier 1.",
        "terminal_stage": "dealer_received",
        "endpoints": [
            "POST /api/dealer/demand",
            "POST /api/dealer/demand/run",
            "GET  /api/dealer/status/{vin}",
            "GET  /api/dealer/messages/{dealer_id}",
            "POST /api/dealer/receipt/{vin}",
            "GET  /api/inventory/finished",
            "GET  /api/inventory/finished/{model_code}",
            "GET  /api/inventory/wip",
            "GET  /api/inventory/components",
            "GET  /api/inventory/supply-chain",
            "GET  /api/dashboard",
            "GET  /api/dashboard/alerts",
            "POST /api/forecast/run",
            "GET  /api/forecast/latest",
            "GET  /api/forecast/recommendations",
            "POST /api/pipeline/start",
            "GET  /api/pipeline/status/{vin}",
        ],
    }
