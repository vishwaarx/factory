"""Orchestrator — routes a dealer demand through the right path:

  fast    → inventory match → reserve + dispatch
  wip     → WIP match → attach order + resume from current stage → dispatch
  build   → factory → subassembly → dispatch
  blocked → no path; park the order, notify dealer

The build path is unchanged from the original implementation. Inventory and
supply-chain checks are NEW stages that sit BEFORE the existing pipeline.
"""

from __future__ import annotations

import asyncio
import logging
import random
import string
import uuid
from datetime import datetime

logger = logging.getLogger(__name__)
_background_tasks: set[asyncio.Task] = set()

from src.config import settings
from src.db import repositories
from src.inventory import finished_vehicles, wip_tracker
from src.integrations import dealer_market_client
from src.dealer_interface import message_bus
from src.models.vehicle import VehicleStage
from src.pipeline.path_router import determine_path
from src.pipeline.synthetic_runner import (
    synthetic_dispatch,
    synthetic_factory,
    synthetic_subassembly,
)

# Mode-aware runner binding. The module-level names `run_factory_agent`,
# `run_subassembly_agent`, `run_dispatch_agent` can be flipped between the
# real LLM-driven sub-agents and the deterministic synthetic runners at
# runtime via `set_mode("llm" | "synthetic")`. Tests still monkeypatch these
# module attributes the usual way.
_MODE: str = "llm" if settings.use_llm else "synthetic"


def _import_llm_runners():
    """Lazy import — keeps the SDK import cost off the startup path when in synthetic mode."""
    from src.agents.dispatch_agent import run_dispatch_agent as _d
    from src.agents.factory_agent import run_factory_agent as _f
    from src.agents.subassembly_agent import run_subassembly_agent as _s
    return _f, _s, _d


def set_mode(mode: str) -> str:
    """Switch the active runners. Returns the new mode."""
    global _MODE, run_factory_agent, run_subassembly_agent, run_dispatch_agent
    mode = (mode or "").lower()
    if mode not in ("llm", "synthetic"):
        raise ValueError(f"unknown mode {mode!r} (expected 'llm' or 'synthetic')")
    if mode == "llm":
        run_factory_agent, run_subassembly_agent, run_dispatch_agent = _import_llm_runners()
    else:
        run_factory_agent = synthetic_factory
        run_subassembly_agent = synthetic_subassembly
        run_dispatch_agent = synthetic_dispatch
    _MODE = mode
    return _MODE


def get_mode() -> str:
    return _MODE


# Initialize bindings based on startup config
if _MODE == "llm":
    try:
        run_factory_agent, run_subassembly_agent, run_dispatch_agent = _import_llm_runners()
    except Exception:
        # If SDK import fails (no API key etc.), fall back to synthetic so the app still runs.
        _MODE = "synthetic"
        run_factory_agent = synthetic_factory
        run_subassembly_agent = synthetic_subassembly
        run_dispatch_agent = synthetic_dispatch
else:
    run_factory_agent = synthetic_factory
    run_subassembly_agent = synthetic_subassembly
    run_dispatch_agent = synthetic_dispatch


def generate_vin(model_code: str) -> str:
    suffix = "".join(random.choices(string.digits, k=6))
    short = model_code.split("-")[0].upper()[:6]
    return f"MAT{short}{suffix}"


async def _ensure_vehicle(order: dict, vin: str, plant: str, stage: str,
                          *, path: str | None = None, source: str | None = None) -> dict:
    vehicle = {
        "vin": vin,
        "order_id": order["order_id"],
        "model_code": order["model_code"],
        "color": order["color"],
        "stage": stage,
        "dealer_id": order["dealer_id"],
        "plant": plant,
        "path": path,
        "source": source,
        "created_at": datetime.utcnow(),
    }
    await repositories.upsert_vehicle(vehicle)
    return vehicle


async def _trigger_dealer_marketplace(order: dict, vin: str) -> None:
    """Fire-and-forget: kick off a customer journey in the dealer_k marketplace
    each time a vehicle reaches DEALER_RECEIVED. Fails silently — the marketplace
    is best-effort and the Factory must keep working even if it's offline.
    """
    async def _do_spawn():
        try:
            result = await dealer_market_client.spawn_customer_for_vehicle(
                model_code=order["model_code"],
                dealer_id=order["dealer_id"],
                customer_name=(order.get("customer_name") or "Factory Hand-off"),
            )
            if result and result.get("customer_id"):
                logger.info("dealer marketplace customer spawned for VIN %s: %s",
                            vin, result["customer_id"])
        except Exception:
            logger.debug("dealer marketplace spawn failed (offline?)", exc_info=True)

    _spawn_background(_do_spawn())


async def _notify_dealer(order: dict, vin: str | None, stage: str, message: str) -> dict:
    msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": order["dealer_id"],
        "vin": vin,
        "stage": stage,
        "message": message,
        "direction": "to_dealer",
        "timestamp": datetime.utcnow().isoformat(),
    }
    await repositories.insert_dealer_message(msg)
    await message_bus.publish(msg)
    return msg


# --- Path-specific drivers --------------------------------------------------------
async def _drive_fast_path(order: dict, match: dict, plant: str) -> dict:
    """Reserve the finished vehicle and run dispatch only."""
    vin = match["vin"]
    reserved = await finished_vehicles.reserve(vin, order["order_id"])
    if not reserved:
        # Lost race — fall back to a fresh determine_path call
        return await run_pipeline(order["order_id"], _retry=True)

    state = {
        "vin": vin,
        "order_id": order["order_id"],
        "model_code": order["model_code"],
        "color": order["color"],
        "dealer_id": order["dealer_id"],
        "plant": match.get("plant") or plant,
        "stage": VehicleStage.SUBASSEMBLY_TESTING.value,  # treat as QC-cleared, ready for dispatch
        "quality_status": "pass",
        "path": "fast",
        "source": "inventory",
    }
    await _ensure_vehicle(order, vin, state["plant"], state["stage"], path="fast", source="inventory")
    await repositories.update_vehicle_stage(
        vin, state["stage"], quality_status="pass", path="fast", source="inventory"
    )

    await _notify_dealer(
        order, vin, VehicleStage.INVENTORY_CHECK.value,
        f"Vehicle in stock. VIN {vin} at {match.get('stockyard')} (age {match.get('age_days', 0)}d). Dispatching immediately.",
    )

    all_logs = [f"FAST path for order {order['order_id']} → existing VIN {vin}"]
    all_messages: list[dict] = []

    d = await run_dispatch_agent(state)
    state = d["vehicle_state"]
    all_logs.extend(d["logs"])
    all_messages.extend(d["dealer_messages"])

    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    state["path"] = "fast"
    state["source"] = "inventory"
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="fast", source="inventory",
    )
    await _trigger_dealer_marketplace(order, vin)
    return {
        "vin": vin,
        "order_id": order["order_id"],
        "path": "fast",
        "final_state": state,
        "logs": all_logs,
        "dealer_messages": all_messages,
        "agent2_complete": True,
    }


def _agents_from_wip_stage(current_stage: str) -> list[str]:
    """Decide which sub-agents to run based on where the WIP vehicle currently is."""
    factory = {
        VehicleStage.FACTORY_BOM.value, VehicleStage.FACTORY_CALLOFF.value,
        VehicleStage.FACTORY_TIER1_ACK.value, VehicleStage.FACTORY_SCHEDULE.value,
        VehicleStage.FACTORY_PRODUCTION.value,
    }
    subassembly = {
        VehicleStage.SUBASSEMBLY_TRIM.value, VehicleStage.SUBASSEMBLY_CHASSIS.value,
        VehicleStage.SUBASSEMBLY_FINAL.value, VehicleStage.SUBASSEMBLY_TESTING.value,
    }
    dispatch = {
        VehicleStage.DISPATCH_ALLOCATE.value, VehicleStage.DISPATCH_LOGISTICS.value,
        VehicleStage.DISPATCH_TRANSIT.value,
    }
    if current_stage in factory:
        return ["subassembly", "dispatch"]
    if current_stage in subassembly:
        return ["subassembly", "dispatch"]
    if current_stage in dispatch:
        return ["dispatch"]
    return ["subassembly", "dispatch"]


async def _drive_wip_path(order: dict, match: dict, plant: str) -> dict:
    vin = match["vin"]
    attached = await wip_tracker.attach_order(vin, order["order_id"])
    if not attached:
        return await run_pipeline(order["order_id"], _retry=True)

    current_stage = match["current_stage"]
    state = {
        "vin": vin,
        "order_id": order["order_id"],
        "model_code": order["model_code"],
        "color": order["color"],
        "dealer_id": order["dealer_id"],
        "plant": plant,
        "stage": current_stage,
        "path": "wip",
        "source": "wip",
    }
    await _ensure_vehicle(order, vin, plant, current_stage, path="wip", source="wip")
    await _notify_dealer(
        order, vin, VehicleStage.WIP_CHECK.value,
        f"Vehicle in production. VIN {vin} at stage {current_stage}. ETA {match.get('eta') or 'TBD'}. Attaching to your order.",
    )

    all_logs = [f"WIP path for order {order['order_id']} → existing VIN {vin} @ {current_stage}"]
    all_messages: list[dict] = []

    for agent in _agents_from_wip_stage(current_stage):
        if agent == "subassembly":
            s = await run_subassembly_agent(state)
            state = s["vehicle_state"]
            all_logs.extend(s["logs"])
            all_messages.extend(s["dealer_messages"])
            if state.get("quality_status") in ("fail", "rework"):
                all_logs.append("QC failed/rework — re-running quality gate")
                s2 = await run_subassembly_agent(state)
                state = s2["vehicle_state"]
                all_logs.extend(s2["logs"])
                all_messages.extend(s2["dealer_messages"])
        elif agent == "dispatch":
            d = await run_dispatch_agent(state)
            state = d["vehicle_state"]
            all_logs.extend(d["logs"])
            all_messages.extend(d["dealer_messages"])

    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    state["path"] = "wip"
    state["source"] = "wip"
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="wip", source="wip",
    )
    await _trigger_dealer_marketplace(order, vin)
    return {
        "vin": vin,
        "order_id": order["order_id"],
        "path": "wip",
        "final_state": state,
        "logs": all_logs,
        "dealer_messages": all_messages,
        "agent2_complete": True,
    }


async def _drive_blocked_path(order: dict, route: dict, plant: str) -> dict:
    vin = generate_vin(order["model_code"])
    state = {
        "vin": vin,
        "order_id": order["order_id"],
        "model_code": order["model_code"],
        "color": order["color"],
        "dealer_id": order["dealer_id"],
        "plant": plant,
        "stage": VehicleStage.BLOCKED_SUPPLY_SHORTAGE.value,
        "path": "blocked",
    }
    await _ensure_vehicle(order, vin, plant, state["stage"], path="blocked")
    bottleneck = route.get("bottleneck") or "Supply chain shortage upstream of Tier 1"
    msg = await _notify_dealer(
        order, vin, VehicleStage.BLOCKED_SUPPLY_SHORTAGE.value,
        f"Cannot commit ETA right now. Supply constraint: {bottleneck}. Order parked; we will re-evaluate when Tier 1 reports recovery.",
    )
    return {
        "vin": vin,
        "order_id": order["order_id"],
        "path": "blocked",
        "bottleneck": bottleneck,
        "final_state": state,
        "logs": [f"BLOCKED: order {order['order_id']} parked. Reason: {bottleneck}"],
        "dealer_messages": [msg],
        "agent2_complete": False,
        "supply_view": route.get("supply_view"),
    }


async def _drive_build_path(order: dict, plant: str) -> dict:
    vin = generate_vin(order["model_code"])
    state = {
        "vin": vin,
        "order_id": order["order_id"],
        "model_code": order["model_code"],
        "color": order["color"],
        "dealer_id": order["dealer_id"],
        "plant": plant,
        "stage": VehicleStage.DEMAND_INTAKE.value,
        "path": "build",
        "source": "new_build",
    }
    await _ensure_vehicle(order, vin, plant, state["stage"], path="build", source="new_build")

    all_logs = [f"BUILD path for order {order['order_id']} → new VIN {vin}"]
    all_messages: list[dict] = []

    f = await run_factory_agent(state)
    state = f["vehicle_state"]
    all_logs.extend(f["logs"])
    all_messages.extend(f["dealer_messages"])

    s = await run_subassembly_agent(state)
    state = s["vehicle_state"]
    all_logs.extend(s["logs"])
    all_messages.extend(s["dealer_messages"])

    if state.get("quality_status") in ("fail", "rework"):
        all_logs.append(f"QC returned {state['quality_status']} — re-running quality gate")
        s2 = await run_subassembly_agent(state)
        state = s2["vehicle_state"]
        all_logs.extend(s2["logs"])
        all_messages.extend(s2["dealer_messages"])

    d = await run_dispatch_agent(state)
    state = d["vehicle_state"]
    all_logs.extend(d["logs"])
    all_messages.extend(d["dealer_messages"])

    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    state["path"] = "build"
    state["source"] = "new_build"
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="build", source="new_build",
    )
    await _trigger_dealer_marketplace(order, vin)
    return {
        "vin": vin,
        "order_id": order["order_id"],
        "path": "build",
        "final_state": state,
        "logs": all_logs,
        "dealer_messages": all_messages,
        "agent2_complete": True,
    }


# --- Non-blocking entry point -----------------------------------------------------
async def start_pipeline_async(order_id: str) -> dict:
    """Kick the pipeline off in the background.

    Returns IMMEDIATELY after path determination + initial dealer message — the
    rest of the pipeline runs as an asyncio task so the UI can stream messages
    via polling without waiting on the request.
    """
    order = await repositories.get_order(order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    model = await repositories.get_model(order["model_code"])
    plant = (model or {}).get("plant", "Sanand")

    route = await determine_path(order["model_code"], order["color"])
    path = route["path"]

    # Blocked = no background work. Return synchronously.
    if path == "blocked":
        return await _drive_blocked_path(order, route, plant)

    # Pre-stage: set up the vehicle row, send first dealer message, then kick off the rest.
    if path == "fast":
        match = route["match"]
        vin = match["vin"]
        reserved = await finished_vehicles.reserve(vin, order["order_id"])
        if not reserved:
            # Lost race — fall back to a fresh decision (synchronous, rare)
            return await run_pipeline(order_id, _retry=True)
        await _ensure_vehicle(order, vin, match.get("plant") or plant,
                              VehicleStage.SUBASSEMBLY_TESTING.value,
                              path="fast", source="inventory")
        await repositories.update_vehicle_stage(
            vin, VehicleStage.SUBASSEMBLY_TESTING.value,
            quality_status="pass", path="fast", source="inventory",
        )
        await _notify_dealer(
            order, vin, VehicleStage.INVENTORY_CHECK.value,
            f"Vehicle in stock. VIN {vin} at {match.get('stockyard')} (age {match.get('age_days', 0)}d). Dispatching immediately.",
        )
        _spawn_background(_drive_fast_path_resume(order, vin, plant))
        return {"order_id": order_id, "vin": vin, "path": "fast", "agent2_complete": False, "started": True}

    if path == "wip":
        match = route["match"]
        vin = match["vin"]
        attached = await wip_tracker.attach_order(vin, order["order_id"])
        if not attached:
            return await run_pipeline(order_id, _retry=True)
        await _ensure_vehicle(order, vin, plant, match["current_stage"], path="wip", source="wip")
        await _notify_dealer(
            order, vin, VehicleStage.WIP_CHECK.value,
            f"Vehicle in production. VIN {vin} at stage {match['current_stage']}. ETA {match.get('eta') or 'TBD'}. Attaching to your order.",
        )
        _spawn_background(_drive_wip_path_resume(order, vin, plant, match["current_stage"]))
        return {"order_id": order_id, "vin": vin, "path": "wip", "agent2_complete": False, "started": True}

    # build
    vin = generate_vin(order["model_code"])
    await _ensure_vehicle(order, vin, plant, VehicleStage.DEMAND_INTAKE.value, path="build", source="new_build")
    _spawn_background(_drive_build_path_resume(order, vin, plant))
    return {"order_id": order_id, "vin": vin, "path": "build", "agent2_complete": False, "started": True}


def _spawn_background(coro) -> None:
    """Run a coroutine without blocking the caller. Logs errors."""
    task = asyncio.create_task(coro)
    _background_tasks.add(task)

    def _on_done(t: asyncio.Task) -> None:
        _background_tasks.discard(t)
        if t.cancelled():
            return
        exc = t.exception()
        if exc:
            logger.exception("Pipeline background task failed", exc_info=exc)

    task.add_done_callback(_on_done)


async def _drive_fast_path_resume(order: dict, vin: str, plant: str) -> None:
    state = {
        "vin": vin, "order_id": order["order_id"], "model_code": order["model_code"],
        "color": order["color"], "dealer_id": order["dealer_id"], "plant": plant,
        "stage": VehicleStage.SUBASSEMBLY_TESTING.value, "quality_status": "pass",
        "path": "fast", "source": "inventory",
    }
    d = await run_dispatch_agent(state)
    state = d["vehicle_state"]
    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="fast", source="inventory",
    )
    await _trigger_dealer_marketplace(order, vin)


async def _drive_wip_path_resume(order: dict, vin: str, plant: str, current_stage: str) -> None:
    state = {
        "vin": vin, "order_id": order["order_id"], "model_code": order["model_code"],
        "color": order["color"], "dealer_id": order["dealer_id"], "plant": plant,
        "stage": current_stage, "path": "wip", "source": "wip",
    }
    for agent in _agents_from_wip_stage(current_stage):
        if agent == "subassembly":
            s = await run_subassembly_agent(state)
            state = s["vehicle_state"]
            if state.get("quality_status") in ("fail", "rework"):
                s2 = await run_subassembly_agent(state)
                state = s2["vehicle_state"]
        elif agent == "dispatch":
            d = await run_dispatch_agent(state)
            state = d["vehicle_state"]
    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="wip", source="wip",
    )
    await _trigger_dealer_marketplace(order, vin)


async def _drive_build_path_resume(order: dict, vin: str, plant: str) -> None:
    state = {
        "vin": vin, "order_id": order["order_id"], "model_code": order["model_code"],
        "color": order["color"], "dealer_id": order["dealer_id"], "plant": plant,
        "stage": VehicleStage.DEMAND_INTAKE.value, "path": "build", "source": "new_build",
    }
    f = await run_factory_agent(state); state = f["vehicle_state"]
    s = await run_subassembly_agent(state); state = s["vehicle_state"]
    if state.get("quality_status") in ("fail", "rework"):
        s2 = await run_subassembly_agent(state); state = s2["vehicle_state"]
    d = await run_dispatch_agent(state); state = d["vehicle_state"]
    state["stage"] = VehicleStage.DEALER_RECEIVED.value
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value,
        receipt_date=state.get("receipt_date") or datetime.utcnow(),
        path="build", source="new_build",
    )
    await _trigger_dealer_marketplace(order, vin)


# --- Synchronous entry point (used by tests + the legacy /pipeline/start route) ---
async def run_pipeline(order_id: str, *, _retry: bool = False) -> dict:
    order = await repositories.get_order(order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    model = await repositories.get_model(order["model_code"])
    plant = (model or {}).get("plant", "Sanand")

    route = await determine_path(order["model_code"], order["color"])
    path = route["path"]

    if path == "fast":
        return await _drive_fast_path(order, route["match"], plant)
    if path == "wip":
        return await _drive_wip_path(order, route["match"], plant)
    if path == "blocked":
        return await _drive_blocked_path(order, route, plant)
    return await _drive_build_path(order, plant)


async def submit_demand(demand: dict) -> dict:
    order_id = demand.get("order_id") or f"ORD-{uuid.uuid4().hex[:8].upper()}"
    order = {
        "order_id": order_id,
        "dealer_id": demand["dealer_id"],
        "model_code": demand["model_code"],
        "color": demand["color"],
        "customer_name": demand.get("customer_name"),
        "order_type": demand.get("order_type", "confirmed"),
        "priority": demand.get("priority", "P2"),
        "requested_eta": demand.get("requested_eta"),
        "created_at": datetime.utcnow(),
    }
    await repositories.insert_order(order)
    return order
