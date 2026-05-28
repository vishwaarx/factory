"""Alert engine — derives active alerts from the current DB state."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from src.db import repositories
from src.models.vehicle import VehicleStage


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


async def active_alerts() -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []

    # 1) Quality holds
    held = await repositories.list_vehicles(stage=VehicleStage.SUBASSEMBLY_TESTING.value)
    for v in held:
        if v.get("quality_status") in ("fail", "rework"):
            alerts.append({
                "severity": "P2" if v["quality_status"] == "rework" else "P1",
                "type": "quality_hold",
                "vin": v["vin"],
                "dealer_id": v["dealer_id"],
                "message": f"VIN {v['vin']} held at QC ({v['quality_status']})",
            })

    # 2) Tier 1 call-offs not confirmed
    calloffs = await repositories.list_calloffs()
    for c in calloffs:
        if c["status"] == "cannot_fulfill":
            alerts.append({
                "severity": "P1",
                "type": "tier1_cannot_fulfill",
                "vin": c["vin"],
                "supplier_id": c["supplier_id"],
                "message": f"{c['supplier_name']} cannot fulfil call-off {c['calloff_id']} — line stop risk",
            })
        elif c["status"] == "partial":
            alerts.append({
                "severity": "P2",
                "type": "tier1_partial",
                "vin": c["vin"],
                "supplier_id": c["supplier_id"],
                "message": f"{c['supplier_name']} partial fulfilment on {c['calloff_id']}",
            })

    # 3) Blocked orders (parked due to supply chain shortage)
    blocked = await repositories.list_vehicles(stage=VehicleStage.BLOCKED_SUPPLY_SHORTAGE.value)
    for v in blocked:
        alerts.append({
            "severity": "P1",
            "type": "order_blocked_supply",
            "vin": v["vin"],
            "dealer_id": v["dealer_id"],
            "message": f"Order parked for VIN {v['vin']} due to upstream supply constraint",
        })

    # 4) Stale-in-transit (in transit > 2 days from dispatch_date)
    transit = await repositories.list_vehicles(stage=VehicleStage.DISPATCH_TRANSIT.value)
    now = datetime.utcnow()
    for v in transit:
        dd = _parse(v.get("dispatch_date"))
        if dd and (now - dd).days > 2:
            alerts.append({
                "severity": "P2",
                "type": "transit_delayed",
                "vin": v["vin"],
                "dealer_id": v["dealer_id"],
                "message": f"VIN {v['vin']} in transit > 2 days",
            })

    return alerts
