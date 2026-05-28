"""Forecast routes — trigger run, fetch latest forecast, fetch recommendations."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from src.forecasting import engine

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


class RunForecastIn(BaseModel):
    horizon_days: int = 90


@router.post("/run")
async def trigger_run(payload: RunForecastIn | None = None) -> dict:
    horizon = (payload.horizon_days if payload else 90) or 90
    return await engine.run_forecast_cycle(horizon_days=horizon)


@router.get("/latest")
async def latest_forecast() -> dict:
    rows = await engine.get_latest_forecast()
    return {"count": len(rows), "forecast": rows}


@router.get("/recommendations")
async def latest_recommendations(period: str | None = None) -> dict:
    rows = await engine.list_recommendations(period=period)
    return {"count": len(rows), "period": period, "recommendations": rows}
