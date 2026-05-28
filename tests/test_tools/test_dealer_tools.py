"""Unit tests for shared dealer tools."""

from __future__ import annotations

from datetime import datetime

from src.db import repositories
from src.tools import dealer_tools
from tests._tool_helpers import call_tool


async def test_send_dealer_message_persists_and_returns_envelope(fresh_db):
    env = await call_tool(dealer_tools.send_dealer_message, {
        "dealer_id": "BLR-042", "vin": "MATXXX001",
        "stage": "factory_schedule", "message": "VIN allocated, ETA 2026-06-12",
    })
    assert env["data"]["sent_to"] == "BLR-042"
    messages = await repositories.list_dealer_messages(dealer_id="BLR-042")
    assert any("VIN allocated" in m["message"] for m in messages)


async def test_get_dealer_demand_returns_order(fresh_db):
    await repositories.insert_order({
        "order_id": "ORD-GET-1", "dealer_id": "BLR-042", "model_code": "NEXON-XZP-D",
        "color": "Flame Red", "customer_name": "Test", "priority": "P1",
        "order_type": "confirmed", "created_at": datetime.utcnow(),
    })
    env = await call_tool(dealer_tools.get_dealer_demand, {"order_id": "ORD-GET-1"})
    assert env["data"]["found"] is True
    assert env["data"]["order"]["dealer_id"] == "BLR-042"
