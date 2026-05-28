"""Integration test for the full pipeline.

We stub out the LLM-driven sub-agent runners and let each one call its tools
sequentially. This verifies the orchestrator wiring, DB persistence, and the
terminal-state invariant — without burning API tokens.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from src.agents import orchestrator
from src.db import repositories
from src.models.vehicle import VehicleStage
from src.tools import dispatch_tools, factory_tools, subassembly_tools
from tests._tool_helpers import call_tool


async def _stub_factory(vehicle_state: dict) -> dict:
    """Call the factory tools in order without an LLM."""
    vin = vehicle_state["vin"]
    bom_env = await call_tool(factory_tools.explode_bom, {"vin": vin, "model_code": vehicle_state["model_code"]})
    co_env = await call_tool(factory_tools.send_calloff, {
        "vin": vin, "plant": vehicle_state.get("plant", "Sanand"),
        "parts": bom_env["data"]["parts"],
    })
    ack_env = await call_tool(factory_tools.receive_tier1_ack, {"vin": vin})
    lock_env = await call_tool(factory_tools.lock_schedule, {"vin": vin})
    prod_env = await call_tool(factory_tools.run_production, {"vin": vin})
    envelopes = [bom_env, co_env, ack_env, lock_env, prod_env]
    state = dict(vehicle_state)
    for e in envelopes:
        state.update(e.get("state_update") or {})
    return {
        "vehicle_state": state,
        "logs": [l for e in envelopes for l in e.get("logs") or []],
        "dealer_messages": [m for e in envelopes for m in e.get("dealer_messages") or []],
        "envelopes": envelopes,
    }


async def _stub_subassembly(vehicle_state: dict) -> dict:
    vin = vehicle_state["vin"]
    envs = []
    for tool in (subassembly_tools.run_trim_line, subassembly_tools.run_chassis_line,
                 subassembly_tools.run_final_line, subassembly_tools.run_quality_gate):
        envs.append(await call_tool(tool, {"vin": vin}))
    state = dict(vehicle_state)
    for e in envs:
        state.update(e.get("state_update") or {})
    return {
        "vehicle_state": state,
        "logs": [l for e in envs for l in e.get("logs") or []],
        "dealer_messages": [m for e in envs for m in e.get("dealer_messages") or []],
        "envelopes": envs,
    }


async def _stub_dispatch(vehicle_state: dict) -> dict:
    vin = vehicle_state["vin"]
    envs = []
    for tool, args in (
        (dispatch_tools.allocate_vehicle, {"vin": vin}),
        (dispatch_tools.plan_logistics, {"vin": vin}),
        (dispatch_tools.track_transit, {"vin": vin}),
        (dispatch_tools.confirm_receipt, {"vin": vin, "condition": "ok"}),
    ):
        envs.append(await call_tool(tool, args))
    state = dict(vehicle_state)
    for e in envs:
        state.update(e.get("state_update") or {})
    return {
        "vehicle_state": state,
        "logs": [l for e in envs for l in e.get("logs") or []],
        "dealer_messages": [m for e in envs for m in e.get("dealer_messages") or []],
        "envelopes": envs,
    }


async def test_full_pipeline_reaches_dealer_received(fresh_db, monkeypatch):
    # Force deterministic Tier 1 confirm + QC pass so the rework loop isn't exercised here.
    monkeypatch.setattr("src.tools.factory_tools.random.random", lambda: 0.0)
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: 0.0)

    # Stub the LLM-driven runners
    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)

    # Submit a demand
    order = await orchestrator.submit_demand({
        "model_code": "NEXON-XZP-D", "color": "Daytona Grey",
        "dealer_id": "BLR-042", "customer_name": "Integration Test",
        "priority": "P2", "order_type": "confirmed",
    })

    result = await orchestrator.run_pipeline(order["order_id"])

    assert result["agent2_complete"] is True
    assert result["final_state"]["stage"] == VehicleStage.DEALER_RECEIVED.value

    v = await repositories.get_vehicle(result["vin"])
    assert v["stage"] == VehicleStage.DEALER_RECEIVED.value
    assert v["receipt_date"] is not None

    # The dealer received messages at multiple stages, not just the end
    messages = await repositories.list_dealer_messages(dealer_id="BLR-042")
    stages_communicated = {m["stage"] for m in messages}
    assert VehicleStage.FACTORY_SCHEDULE.value in stages_communicated  # VIN + ETA
    assert VehicleStage.DISPATCH_LOGISTICS.value in stages_communicated  # transporter
    assert VehicleStage.DEALER_RECEIVED.value in stages_communicated  # terminal


async def test_pipeline_handles_qc_failure_with_rework(fresh_db, monkeypatch):
    monkeypatch.setattr("src.tools.factory_tools.random.random", lambda: 0.0)
    # First QC call: fail; second: pass
    rolls = iter([0.99, 0.0, 0.0, 0.0, 0.0, 0.0])
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: next(rolls, 0.0))

    monkeypatch.setattr(orchestrator, "run_factory_agent", _stub_factory)
    monkeypatch.setattr(orchestrator, "run_subassembly_agent", _stub_subassembly)
    monkeypatch.setattr(orchestrator, "run_dispatch_agent", _stub_dispatch)

    order = await orchestrator.submit_demand({
        "model_code": "NEXON-XZP-D", "color": "Atlas Black",
        "dealer_id": "BLR-042", "customer_name": "Rework Test",
    })
    result = await orchestrator.run_pipeline(order["order_id"])

    # Still reaches terminal state, with rework loop having fired (logged)
    assert result["final_state"]["stage"] == VehicleStage.DEALER_RECEIVED.value
    assert any("re-running quality gate" in line.lower() for line in result["logs"])
