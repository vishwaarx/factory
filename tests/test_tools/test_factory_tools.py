"""Unit tests for factory tools, called directly (no LLM)."""

from __future__ import annotations

import random
from datetime import datetime

import pytest

from src.db import repositories
from src.models.vehicle import VehicleStage
from src.tools import factory_tools
from tests._tool_helpers import call_tool


async def _seed_vehicle(vin: str = "MATTEST000001") -> dict:
    await repositories.insert_order({
        "order_id": "ORD-T1", "dealer_id": "BLR-042", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "customer_name": "Test", "priority": "P2",
        "order_type": "confirmed", "created_at": datetime.utcnow(),
    })
    v = {
        "vin": vin, "order_id": "ORD-T1", "model_code": "NEXON-XZP-D",
        "color": "Daytona Grey", "stage": "demand_intake", "dealer_id": "BLR-042",
        "plant": "Sanand", "created_at": datetime.utcnow(),
    }
    await repositories.upsert_vehicle(v)
    return v


async def test_explode_bom_returns_parts_and_shortages(fresh_db):
    await _seed_vehicle()
    env = await call_tool(factory_tools.explode_bom, {"vin": "MATTEST000001", "model_code": "NEXON-XZP-D"})
    assert env["data"]["vin"] == "MATTEST000001"
    assert len(env["data"]["parts"]) == 2  # ENG + TRX seeded in conftest
    assert env["data"]["shortages"] == 2  # inventory is empty by default
    assert env["state_update"]["stage"] == "factory_bom"


async def test_send_calloff_creates_one_per_supplier(fresh_db):
    await _seed_vehicle()
    env = await call_tool(factory_tools.send_calloff, {
        "vin": "MATTEST000001",
        "plant": "Sanand",
        "parts": [
            {"supplier_id": "TAC-001", "supplier_name": "Tata AutoComp", "blanket_po": "BPO-ENG",
             "part_number": "ENG-001", "part_name": "Engine", "net_qty": 1, "sla_hours": 4},
            {"supplier_id": "SUP-B",   "supplier_name": "Supplier B",    "blanket_po": "BPO-TRX",
             "part_number": "TRX-001", "part_name": "Transmission", "net_qty": 1, "sla_hours": 24},
            # zero-net should be skipped
            {"supplier_id": "TAC-001", "supplier_name": "Tata AutoComp", "blanket_po": "BPO-ENG",
             "part_number": "ENG-002", "part_name": "Filler", "net_qty": 0, "sla_hours": 4},
        ],
    })
    assert env["data"]["count"] == 2
    assert env["state_update"]["stage"] == "factory_calloff"
    persisted = await repositories.list_calloffs(vin="MATTEST000001")
    assert len(persisted) == 2


async def test_receive_tier1_ack_when_all_confirmed(fresh_db, monkeypatch):
    await _seed_vehicle()
    # send a call-off first
    await call_tool(factory_tools.send_calloff, {
        "vin": "MATTEST000001", "plant": "Sanand",
        "parts": [{"supplier_id": "TAC-001", "supplier_name": "Tata AutoComp", "blanket_po": "BPO-ENG",
                   "part_number": "ENG-001", "part_name": "Engine", "net_qty": 1, "sla_hours": 4}],
    })
    # Force the random ACK roll to always confirm
    monkeypatch.setattr("src.tools.factory_tools.random.random", lambda: 0.0)
    env = await call_tool(factory_tools.receive_tier1_ack, {"vin": "MATTEST000001"})
    assert env["data"]["all_confirmed"] is True
    assert all(a["status"] == "confirmed" for a in env["data"]["acks"])


async def test_lock_schedule_emits_dealer_message_with_eta(fresh_db):
    await _seed_vehicle()
    env = await call_tool(factory_tools.lock_schedule, {"vin": "MATTEST000001"})
    assert env["data"]["locked"] is True
    assert env["data"]["eta"]
    assert len(env["dealer_messages"]) == 1
    msg = env["dealer_messages"][0]
    assert msg["dealer_id"] == "BLR-042"
    assert "ETA" in msg["message"]


async def test_run_production_advances_to_factory_production(fresh_db):
    await _seed_vehicle()
    env = await call_tool(factory_tools.run_production, {"vin": "MATTEST000001"})
    assert env["data"]["ready_for_subassembly"] is True
    v = await repositories.get_vehicle("MATTEST000001")
    assert v["stage"] == VehicleStage.FACTORY_PRODUCTION.value
