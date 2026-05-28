"""Tests for the 4 pipeline paths: fast / wip / build / blocked."""

from __future__ import annotations

from datetime import datetime

import pytest

from src.agents import orchestrator
from src.db import repositories
from src.inventory import finished_vehicles, wip_tracker
from src.models.vehicle import VehicleStage
from src.pipeline.path_router import determine_path


async def test_blocked_path_for_tiago_cng(fresh_db):
    """Tiago CNG hits the T3 brass shortage → blocked."""
    route = await determine_path("TIAGO-XZP-CNG", "Flame Red")
    assert route["path"] == "blocked"
    assert "brass" in (route.get("bottleneck") or "").lower()


async def test_build_path_when_nothing_in_stock(fresh_db):
    route = await determine_path("NEXON-XZP-D", "Fearless Purple")
    assert route["path"] == "build"


async def test_fast_path_when_finished_inventory_matches(fresh_db):
    await finished_vehicles.add({
        "vin": "MAT2026FAST001", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "plant": "Sanand", "stockyard": "sanand_factory",
        "produced_at": datetime(2026, 5, 1),
    })
    route = await determine_path("NEXON-XZP-D", "Daytona Grey")
    assert route["path"] == "fast"
    assert route["match"]["vin"] == "MAT2026FAST001"


async def test_wip_path_when_unattached_wip_matches(fresh_db):
    await wip_tracker.add({
        "vin": "MAT2026WIP001", "model_code": "NEXON-XZP-D",
        "color": "Flame Red", "current_stage": "subassembly_chassis",
        "attached_order_id": None, "eta": datetime(2026, 6, 5),
    })
    route = await determine_path("NEXON-XZP-D", "Flame Red")
    assert route["path"] == "wip"
    assert route["match"]["vin"] == "MAT2026WIP001"


# ---- Full orchestrator paths -------------------------------------------------------
async def _stub_dispatch(state: dict) -> dict:
    """Drive dispatch without an LLM by calling the tools directly."""
    from src.tools import dispatch_tools
    from tests._tool_helpers import call_tool
    envs = []
    for tool, args in (
        (dispatch_tools.allocate_vehicle, {"vin": state["vin"]}),
        (dispatch_tools.plan_logistics, {"vin": state["vin"]}),
        (dispatch_tools.track_transit, {"vin": state["vin"]}),
        (dispatch_tools.confirm_receipt, {"vin": state["vin"], "condition": "ok"}),
    ):
        envs.append(await call_tool(tool, args))
    merged = dict(state)
    for e in envs:
        merged.update(e.get("state_update") or {})
    return {
        "vehicle_state": merged,
        "logs": [l for e in envs for l in e.get("logs") or []],
        "dealer_messages": [m for e in envs for m in e.get("dealer_messages") or []],
        "envelopes": envs,
    }


async def _stub_subassembly(state: dict) -> dict:
    from src.tools import subassembly_tools
    from tests._tool_helpers import call_tool
    envs = []
    for tool in (subassembly_tools.run_trim_line, subassembly_tools.run_chassis_line,
                 subassembly_tools.run_final_line, subassembly_tools.run_quality_gate):
        envs.append(await call_tool(tool, {"vin": state["vin"]}))
    merged = dict(state)
    for e in envs:
        merged.update(e.get("state_update") or {})
    return {
        "vehicle_state": merged,
        "logs": [l for e in envs for l in e.get("logs") or []],
        "dealer_messages": [m for e in envs for m in e.get("dealer_messages") or []],
        "envelopes": envs,
    }


async def _stub_factory(state: dict) -> dict:
    from src.tools import factory_tools
    from tests._tool_helpers import call_tool
    bom_env = await call_tool(factory_tools.explode_bom, {"vin": state["vin"], "model_code": state["model_code"]})
    co_env = await call_tool(factory_tools.send_calloff, {
        "vin": state["vin"], "plant": state.get("plant", "Sanand"),
        "parts": bom_env["data"]["parts"],
    })
    ack_env = await call_tool(factory_tools.receive_tier1_ack, {"vin": state["vin"]})
    lock_env = await call_tool(factory_tools.lock_schedule, {"vin": state["vin"]})
    prod_env = await call_tool(factory_tools.run_production, {"vin": state["vin"]})
    envs = [bom_env, co_env, ack_env, lock_env, prod_env]
    merged = dict(state)
    for e in envs:
        merged.update(e.get("state_update") or {})
    return {
        "vehicle_state": merged,
        "logs": [l for e in envs for l in e.get("logs") or []],
        "dealer_messages": [m for e in envs for m in e.get("dealer_messages") or []],
        "envelopes": envs,
    }


async def test_orchestrator_fast_path_skips_factory(fresh_db, monkeypatch):
    await finished_vehicles.add({
        "vin": "MATFAST1", "model_code": "NEXON-XZP-D", "color": "Daytona Grey",
        "plant": "Sanand", "stockyard": "sanand_factory", "produced_at": datetime(2026, 5, 1),
    })

    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)

    order = await orchestrator.submit_demand({
        "model_code": "NEXON-XZP-D", "color": "Daytona Grey", "dealer_id": "BLR-042",
    })
    result = await orchestrator.run_pipeline(order["order_id"])

    assert result["path"] == "fast"
    assert result["vin"] == "MATFAST1"  # reused, not freshly generated
    assert result["agent2_complete"] is True
    assert result["final_state"]["stage"] == VehicleStage.DEALER_RECEIVED.value
    # Reservation flips availability off
    stock = await finished_vehicles.list_all()
    assert stock[0]["available"] is False


async def test_orchestrator_wip_path_attaches_and_resumes(fresh_db, monkeypatch):
    await wip_tracker.add({
        "vin": "MATWIP1", "model_code": "NEXON-XZP-D", "color": "Flame Red",
        "current_stage": "subassembly_chassis", "eta": datetime(2026, 6, 5),
    })

    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: 0.0)  # QC pass

    order = await orchestrator.submit_demand({
        "model_code": "NEXON-XZP-D", "color": "Flame Red", "dealer_id": "BLR-042",
    })
    result = await orchestrator.run_pipeline(order["order_id"])

    assert result["path"] == "wip"
    assert result["vin"] == "MATWIP1"
    assert result["agent2_complete"] is True
    wip_row = await wip_tracker.get("MATWIP1")
    assert wip_row["attached_order_id"] == order["order_id"]


async def test_orchestrator_blocked_path_parks_order(fresh_db, monkeypatch):
    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)

    order = await orchestrator.submit_demand({
        "model_code": "TIAGO-XZP-CNG", "color": "Flame Red", "dealer_id": "BLR-042",
    })
    result = await orchestrator.run_pipeline(order["order_id"])

    assert result["path"] == "blocked"
    assert result["agent2_complete"] is False
    assert "brass" in result["bottleneck"].lower()
    v = await repositories.get_vehicle(result["vin"])
    assert v["stage"] == VehicleStage.BLOCKED_SUPPLY_SHORTAGE.value


async def test_orchestrator_build_path_runs_full_pipeline(fresh_db, monkeypatch):
    monkeypatch.setattr("src.tools.factory_tools.random.random", lambda: 0.0)
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: 0.0)
    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)

    order = await orchestrator.submit_demand({
        "model_code": "NEXON-XZP-D", "color": "Fearless Purple", "dealer_id": "BLR-042",
    })
    result = await orchestrator.run_pipeline(order["order_id"])
    assert result["path"] == "build"
    assert result["agent2_complete"] is True
    assert result["final_state"]["stage"] == VehicleStage.DEALER_RECEIVED.value
