"""Unit tests for dispatch tools — including the terminal confirm_receipt."""

from __future__ import annotations

from datetime import datetime

from src.db import repositories
from src.models.vehicle import VehicleStage
from src.tools import dispatch_tools
from tests._tool_helpers import call_tool


async def _seed(vin: str = "MATDIS000001") -> None:
    await repositories.insert_order({
        "order_id": "ORD-D1", "dealer_id": "BLR-042", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "priority": "P2", "order_type": "confirmed",
        "created_at": datetime.utcnow(),
    })
    await repositories.upsert_vehicle({
        "vin": vin, "order_id": "ORD-D1", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "stage": "subassembly_testing", "dealer_id": "BLR-042",
        "plant": "Sanand", "created_at": datetime.utcnow(),
    })


async def test_allocate_uses_order_priority(fresh_db):
    await _seed()
    env = await call_tool(dispatch_tools.allocate_vehicle, {"vin": "MATDIS000001"})
    assert env["data"]["dealer_id"] == "BLR-042"
    assert env["data"]["priority"] == "P2"
    assert env["state_update"]["stage"] == "dispatch_allocate"


async def test_plan_logistics_emits_transporter_and_dealer_msg(fresh_db):
    await _seed()
    env = await call_tool(dispatch_tools.plan_logistics, {"vin": "MATDIS000001"})
    assert env["data"]["transporter"]
    assert env["data"]["truck_id"].startswith("TRK-")
    assert len(env["dealer_messages"]) == 1


async def test_confirm_receipt_is_terminal(fresh_db):
    await _seed()
    env = await call_tool(dispatch_tools.confirm_receipt, {"vin": "MATDIS000001", "condition": "ok"})
    assert env["data"]["terminal"] is True
    assert env["data"]["agent2_complete"] is True
    v = await repositories.get_vehicle("MATDIS000001")
    assert v["stage"] == VehicleStage.DEALER_RECEIVED.value
    assert v["receipt_date"] is not None
