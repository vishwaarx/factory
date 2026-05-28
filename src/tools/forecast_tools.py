"""Forecasting tools.

These wrap the forecasting/engine.py functions in the universal tool envelope so
they can be invoked by an agent or via the API.
"""

from __future__ import annotations

from claude_agent_sdk import tool

from src.forecasting import engine
from src.tools.dealer_tools import _envelope


@tool(
    "run_demand_forecast",
    "Generate demand forecast for the next N days based on historical orders. Persists results.",
    {"horizon_days": int},
)
async def run_demand_forecast(args: dict) -> dict:
    horizon = int(args.get("horizon_days") or 90)
    forecasts = await engine.compute_and_save_forecast(history_days=90, horizon_days=horizon)
    return _envelope(
        data={"horizon_days": horizon, "forecast_count": len(forecasts), "forecasts": forecasts[:50]},
        logs=[f"Forecast generated for {horizon}-day horizon: {len(forecasts)} (model, color, region) rows"],
    )


@tool(
    "generate_production_recommendations",
    "Convert the latest forecast + current inventory into build-to-stock recommendations.",
    {"forecast_period": str},
)
async def generate_production_recommendations(args: dict) -> dict:
    period = args.get("forecast_period") or ""
    recs = await engine.generate_recommendations(period=period or None)
    return _envelope(
        data={"period": period, "recommendation_count": len(recs), "recommendations": recs},
        logs=[f"Generated {len(recs)} production recommendations for period={period or 'next'}"],
    )


@tool(
    "share_rolling_forecast_with_tier1",
    "Share the 3-month rolling forecast with Tier 1 suppliers so they can plan T2/T3 purchases.",
    {"forecast": list},
)
async def share_rolling_forecast_with_tier1(args: dict) -> dict:
    payload = args.get("forecast") or []
    summary = await engine.share_with_tier1(payload)
    return _envelope(
        data=summary,
        logs=[f"Shared {summary.get('rows_shared', 0)} forecast rows with Tier 1 suppliers"],
    )
