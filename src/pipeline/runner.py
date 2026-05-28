"""Pipeline runner — thin wrapper around the orchestrator that exposes a simple API.

The orchestrator owns the sub-agent calls; the runner is just an ergonomic facade
used by FastAPI routes and the example script.
"""

from __future__ import annotations

from src.agents.orchestrator import run_pipeline, submit_demand
from src.db import repositories
from src.models.vehicle import VehicleStage


async def start_pipeline(order_id: str) -> dict:
    return await run_pipeline(order_id)


async def submit_and_run(demand: dict) -> dict:
    order = await submit_demand(demand)
    return await run_pipeline(order["order_id"])


async def get_status(vin: str) -> dict | None:
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        return None
    logs = await repositories.list_logs(vin)
    calloffs = await repositories.list_calloffs(vin=vin)
    return {
        "vehicle": vehicle,
        "is_terminal": vehicle["stage"] == VehicleStage.DEALER_RECEIVED.value,
        "logs": logs,
        "calloffs": calloffs,
    }
