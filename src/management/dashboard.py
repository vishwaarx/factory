"""KPI computation for the management dashboard."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from src.db import repositories
from src.forecasting import engine as forecast_engine
from src.inventory import (
    component_stock,
    finished_vehicles,
    supply_chain,
    wip_tracker,
)
from src.models.vehicle import VehicleStage

FACTORY_STAGES = {
    VehicleStage.FACTORY_BOM.value,
    VehicleStage.FACTORY_CALLOFF.value,
    VehicleStage.FACTORY_TIER1_ACK.value,
    VehicleStage.FACTORY_SCHEDULE.value,
    VehicleStage.FACTORY_PRODUCTION.value,
}
SUBASSEMBLY_STAGES = {
    VehicleStage.SUBASSEMBLY_TRIM.value,
    VehicleStage.SUBASSEMBLY_CHASSIS.value,
    VehicleStage.SUBASSEMBLY_FINAL.value,
    VehicleStage.SUBASSEMBLY_TESTING.value,
}
DISPATCH_STAGES = {
    VehicleStage.DISPATCH_ALLOCATE.value,
    VehicleStage.DISPATCH_LOGISTICS.value,
    VehicleStage.DISPATCH_TRANSIT.value,
}


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


async def compute_kpis(plant_capacity_per_day: int = 200) -> dict[str, Any]:
    vehicles = await repositories.list_vehicles()
    orders = await repositories.list_orders()
    calloffs = await repositories.list_calloffs()

    factory_count = sum(1 for v in vehicles if v["stage"] in FACTORY_STAGES)
    subassembly_count = sum(1 for v in vehicles if v["stage"] in SUBASSEMBLY_STAGES)
    dispatch_count = sum(1 for v in vehicles if v["stage"] in DISPATCH_STAGES)
    delivered_count = sum(1 for v in vehicles if v["stage"] == VehicleStage.DEALER_RECEIVED.value)
    quality_hold = sum(
        1 for v in vehicles
        if v["stage"] == VehicleStage.SUBASSEMBLY_TESTING.value and v.get("quality_status") in ("fail", "rework")
    )
    in_transit = sum(1 for v in vehicles if v["stage"] == VehicleStage.DISPATCH_TRANSIT.value)

    # Avg cycle time (order created → dealer received)
    cycle_times: list[float] = []
    for v in vehicles:
        if v["stage"] != VehicleStage.DEALER_RECEIVED.value:
            continue
        created = _parse(v.get("created_at"))
        received = _parse(v.get("receipt_date"))
        if created and received:
            cycle_times.append((received - created).total_seconds() / 86400.0)
    avg_cycle_days = round(sum(cycle_times) / len(cycle_times), 2) if cycle_times else None

    # Tier 1 on-time = fraction of call-offs with status confirmed
    if calloffs:
        on_time = sum(1 for c in calloffs if c["status"] == "confirmed") / len(calloffs)
        tier1_otp = round(on_time * 100, 1)
    else:
        tier1_otp = None

    fulfilled = delivered_count
    fill_rate = round(100 * fulfilled / len(orders), 1) if orders else None

    # Path mix from delivered vehicles
    path_counts: dict[str, int] = {"fast": 0, "wip": 0, "build": 0, "blocked": 0}
    for v in vehicles:
        if v.get("path"):
            path_counts[v["path"]] = path_counts.get(v["path"], 0) + 1
    total_routed = sum(path_counts.values())
    fast_path_pct = round(100 * path_counts["fast"] / total_routed, 1) if total_routed else None

    # Inventory KPIs
    finished_summary = await finished_vehicles.get_summary()
    wip_stage_summary = await wip_tracker.stage_summary()
    component_rows = await component_stock.list_all()
    components_total = len(component_rows)
    components_low = sum(1 for c in component_rows if c.get("qty_available", 0) <= 0)

    # Supply chain health
    depth_rows = await supply_chain.list_all()
    sc_total = len(depth_rows)
    sc_ok = sum(1 for d in depth_rows if d.get("can_fulfill"))
    sc_health_pct = round(100 * sc_ok / sc_total, 1) if sc_total else None

    # Forecast accuracy proxy — over last 30d, compare forecast for current period
    # to actual orders placed for that period. Rough — useful as a signal.
    latest_forecast = await forecast_engine.get_latest_forecast()
    forecast_accuracy_pct: float | None = None
    if latest_forecast:
        from datetime import date
        current_month = date.today().strftime("%Y-%m")
        forecast_for_now = [f for f in latest_forecast if f["period"] == current_month]
        if forecast_for_now:
            forecast_qty = sum(f["forecasted_qty"] for f in forecast_for_now)
            actual_this_month = sum(1 for o in orders if (o.get("created_at") or "").startswith(current_month))
            if forecast_qty:
                err = abs(forecast_qty - actual_this_month) / forecast_qty
                forecast_accuracy_pct = round(max(0.0, 100 * (1.0 - err)), 1)

    blocked_count = sum(1 for v in vehicles if v["stage"] == VehicleStage.BLOCKED_SUPPLY_SHORTAGE.value)

    return {
        "factory": {
            "in_progress": factory_count,
            "produced_today": factory_count + subassembly_count + dispatch_count + delivered_count,
            "capacity_per_day": plant_capacity_per_day,
            "utilization_pct": round(
                100 * (factory_count + subassembly_count + dispatch_count + delivered_count) / plant_capacity_per_day,
                1,
            ) if plant_capacity_per_day else None,
        },
        "subassembly": {
            "in_progress": subassembly_count,
            "quality_holds": quality_hold,
        },
        "dispatch": {
            "in_progress": dispatch_count,
            "in_transit": in_transit,
            "delivered_to_dealer": delivered_count,
        },
        "orders": {
            "total": len(orders),
            "fulfilled": fulfilled,
            "fill_rate_pct": fill_rate,
            "blocked": blocked_count,
        },
        "inventory": {
            "finished": finished_summary,
            "wip_by_stage": wip_stage_summary,
            "components_total": components_total,
            "components_low_stock": components_low,
        },
        "path_mix": {
            "counts": path_counts,
            "fast_path_pct": fast_path_pct,
        },
        "supply_chain_health_pct": sc_health_pct,
        "forecast_accuracy_pct_30d": forecast_accuracy_pct,
        "tier1_on_time_pct": tier1_otp,
        "avg_cycle_time_days": avg_cycle_days,
    }


async def per_dealer_view() -> list[dict[str, Any]]:
    """Throughput per dealer — how many vehicles in each phase, per dealer."""
    dealers = await repositories.list_dealers()
    out = []
    for d in dealers:
        vs = await repositories.list_vehicles(dealer_id=d["dealer_id"])
        out.append({
            "dealer_id": d["dealer_id"],
            "city": d["city"],
            "total_vehicles": len(vs),
            "in_factory": sum(1 for v in vs if v["stage"] in FACTORY_STAGES),
            "in_subassembly": sum(1 for v in vs if v["stage"] in SUBASSEMBLY_STAGES),
            "in_dispatch": sum(1 for v in vs if v["stage"] in DISPATCH_STAGES),
            "received": sum(1 for v in vs if v["stage"] == VehicleStage.DEALER_RECEIVED.value),
        })
    return out
