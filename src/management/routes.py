"""FastAPI routes for the management dashboard."""

from __future__ import annotations

from fastapi import APIRouter

from src.management import alerts as alerts_module
from src.management import dashboard as dashboard_module

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
async def dashboard_root() -> dict:
    kpis = await dashboard_module.compute_kpis()
    per_dealer = await dashboard_module.per_dealer_view()
    return {"kpis": kpis, "per_dealer": per_dealer}


@router.get("/alerts")
async def dashboard_alerts() -> dict:
    items = await alerts_module.active_alerts()
    return {"count": len(items), "alerts": items}
