"""Unit tests for subassembly tools."""

from __future__ import annotations

from datetime import datetime

from src.db import repositories
from src.models.vehicle import VehicleStage
from src.tools import subassembly_tools
from tests._tool_helpers import call_tool


async def _seed(vin: str = "MATSUB000001") -> None:
    await repositories.insert_order({
        "order_id": "ORD-S1", "dealer_id": "BLR-042", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "priority": "P2", "order_type": "confirmed",
        "created_at": datetime.utcnow(),
    })
    await repositories.upsert_vehicle({
        "vin": vin, "order_id": "ORD-S1", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "stage": "factory_production", "dealer_id": "BLR-042",
        "plant": "Sanand", "created_at": datetime.utcnow(),
    })


async def test_trim_advances_stage(fresh_db):
    await _seed()
    env = await call_tool(subassembly_tools.run_trim_line, {"vin": "MATSUB000001"})
    assert env["state_update"]["stage"] == "subassembly_trim"
    v = await repositories.get_vehicle("MATSUB000001")
    assert v["stage"] == VehicleStage.SUBASSEMBLY_TRIM.value


async def test_quality_gate_pass(fresh_db, monkeypatch):
    await _seed()
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: 0.0)  # always pass
    env = await call_tool(subassembly_tools.run_quality_gate, {"vin": "MATSUB000001"})
    assert env["data"]["status"] == "pass"
    assert env["dealer_messages"] == []  # no dealer notification on pass


async def test_quality_gate_fail_notifies_dealer(fresh_db, monkeypatch):
    await _seed()
    monkeypatch.setattr("src.tools.subassembly_tools.random.random", lambda: 0.99)  # always fail
    env = await call_tool(subassembly_tools.run_quality_gate, {"vin": "MATSUB000001"})
    assert env["data"]["status"] == "fail"
    assert len(env["dealer_messages"]) == 1
    assert env["dealer_messages"][0]["dealer_id"] == "BLR-042"
