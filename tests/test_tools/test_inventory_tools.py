"""Unit tests for inventory + supply chain tools."""

from __future__ import annotations

from datetime import datetime

from src.inventory import component_stock, finished_vehicles, wip_tracker
from src.tools import inventory_tools
from tests._tool_helpers import call_tool


async def test_check_finished_inventory_no_match(fresh_db):
    env = await call_tool(inventory_tools.check_finished_inventory, {
        "model_code": "NEXON-XZP-D", "color": "Daytona Grey",
    })
    assert env["data"]["match_found"] is False
    assert env["data"]["count"] == 0


async def test_check_finished_inventory_match(fresh_db):
    await finished_vehicles.add({
        "vin": "MATFIN001", "model_code": "NEXON-XZP-D", "color": "Daytona Grey",
        "plant": "Sanand", "stockyard": "sanand_factory", "produced_at": datetime(2026, 5, 10),
    })
    env = await call_tool(inventory_tools.check_finished_inventory, {
        "model_code": "NEXON-XZP-D", "color": "Daytona Grey",
    })
    assert env["data"]["match_found"] is True
    assert env["data"]["vehicles"][0]["vin"] == "MATFIN001"


async def test_reserve_finished_vehicle_is_atomic(fresh_db):
    await finished_vehicles.add({
        "vin": "MATRSV001", "model_code": "NEXON-XZP-D", "color": "Atlas Black",
        "plant": "Sanand", "stockyard": "sanand_factory", "produced_at": datetime(2026, 5, 10),
    })
    env1 = await call_tool(inventory_tools.reserve_finished_vehicle, {"vin": "MATRSV001", "order_id": "ORD-A"})
    env2 = await call_tool(inventory_tools.reserve_finished_vehicle, {"vin": "MATRSV001", "order_id": "ORD-B"})
    assert env1["data"]["reserved"] is True
    assert env2["data"]["reserved"] is False  # already taken


async def test_check_wip_inventory_only_returns_unattached(fresh_db):
    await wip_tracker.add({"vin": "MATW1", "model_code": "NEXON-XZP-D", "color": "Flame Red", "current_stage": "subassembly_trim"})
    await wip_tracker.add({"vin": "MATW2", "model_code": "NEXON-XZP-D", "color": "Flame Red", "current_stage": "subassembly_trim", "attached_order_id": "ORD-X"})
    env = await call_tool(inventory_tools.check_wip_inventory, {"model_code": "NEXON-XZP-D", "color": "Flame Red"})
    vins = {v["vin"] for v in env["data"]["vehicles"]}
    assert vins == {"MATW1"}


async def test_attach_order_to_wip(fresh_db):
    await wip_tracker.add({"vin": "MATW3", "model_code": "NEXON-XZP-D", "color": "Daytona Grey", "current_stage": "factory_production"})
    env1 = await call_tool(inventory_tools.attach_order_to_wip, {"vin": "MATW3", "order_id": "ORD-1"})
    env2 = await call_tool(inventory_tools.attach_order_to_wip, {"vin": "MATW3", "order_id": "ORD-2"})
    assert env1["data"]["attached"] is True
    assert env2["data"]["attached"] is False  # already attached


async def test_supply_chain_depth_blocked_for_cng_valve(fresh_db):
    env = await call_tool(inventory_tools.check_supply_chain_depth, {
        "parts_needed": [{"part_no": "CNG-VALVE-ASSY", "qty_needed": 1}],
    })
    assert env["data"]["all_parts_available"] is False
    assert "brass" in (env["data"]["bottleneck"] or "").lower()


async def test_supply_chain_depth_ok_for_standard_parts(fresh_db):
    env = await call_tool(inventory_tools.check_supply_chain_depth, {
        "parts_needed": [
            {"part_no": "ENG-001", "qty_needed": 1},
            {"part_no": "TRX-001", "qty_needed": 1},
        ],
    })
    assert env["data"]["all_parts_available"] is True


async def test_update_component_inventory_grn_and_consume(fresh_db):
    await component_stock.upsert({
        "part_no": "PN-TEST", "supplier_id": "TAC-001",
        "qty_on_hand": 0, "qty_in_transit": 100, "qty_reserved": 0,
    })
    # GRN: +30
    env = await call_tool(inventory_tools.update_component_inventory, {
        "part_no": "PN-TEST", "qty_change": 30, "reason": "GRN", "plant": "Sanand",
    })
    assert env["data"]["global_stock"]["qty_on_hand"] == 30
    # Consume: -10
    env = await call_tool(inventory_tools.update_component_inventory, {
        "part_no": "PN-TEST", "qty_change": -10, "reason": "consumed", "plant": "Sanand",
    })
    assert env["data"]["global_stock"]["qty_on_hand"] == 20
