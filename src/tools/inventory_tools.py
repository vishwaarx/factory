"""Inventory + supply chain depth tools used during path routing.

These wrap the inventory/ module's CRUD helpers in the universal tool envelope so the
orchestrator's sub-agent (and the path router) can invoke them through the SDK.
"""

from __future__ import annotations

from datetime import datetime

from claude_agent_sdk import tool

from src.db import repositories
from src.inventory import (
    component_stock as comp_stock,
)
from src.inventory import (
    finished_vehicles,
    supply_chain,
    wip_tracker,
)
from src.tools.dealer_tools import _envelope


@tool(
    "check_finished_inventory",
    "Check if a finished QC-cleared vehicle matching model+color is in any stockyard. Returns oldest match first.",
    {"model_code": str, "color": str},
)
async def check_finished_inventory(args: dict) -> dict:
    matches = await finished_vehicles.find_available(args["model_code"], args["color"])
    return _envelope(
        data={
            "model_code": args["model_code"],
            "color": args["color"],
            "match_found": len(matches) > 0,
            "vehicles": matches,
            "count": len(matches),
        },
        state_update={"stage": "inventory_check"},
        logs=[f"Finished-inventory check {args['model_code']}/{args['color']}: {len(matches)} match(es)"],
    )


@tool(
    "check_wip_inventory",
    "Check if a matching vehicle is in production with no order attached. Returns oldest unattached WIP first.",
    {"model_code": str, "color": str},
)
async def check_wip_inventory(args: dict) -> dict:
    matches = await wip_tracker.find_unattached(args["model_code"], args["color"])
    return _envelope(
        data={
            "model_code": args["model_code"],
            "color": args["color"],
            "match_found": len(matches) > 0,
            "vehicles": matches,
            "count": len(matches),
        },
        state_update={"stage": "wip_check"},
        logs=[f"WIP check {args['model_code']}/{args['color']}: {len(matches)} unattached match(es)"],
    )


@tool(
    "check_supply_chain_depth",
    ("READ-ONLY check of Tier 1/2/3 part availability via Agent 1. Used to decide whether to commit to a build. "
     "The Factory NEVER orders from Tier 2 or Tier 3 — this is visibility only. "
     "parts_needed is a list of {part_no, qty_needed}."),
    {"parts_needed": list},
)
async def check_supply_chain_depth(args: dict) -> dict:
    result = await supply_chain.evaluate(args["parts_needed"])
    return _envelope(
        data=result,
        state_update={"stage": "supply_chain_check"},
        logs=[
            f"Supply chain depth: {len(result['parts'])} parts, "
            f"all_available={result['all_parts_available']}, "
            f"earliest={result.get('earliest_full_availability')}"
        ],
    )


@tool(
    "reserve_finished_vehicle",
    "Reserve a finished vehicle for a specific order. Atomic — prevents double-allocation.",
    {"vin": str, "order_id": str},
)
async def reserve_finished_vehicle(args: dict) -> dict:
    ok = await finished_vehicles.reserve(args["vin"], args["order_id"])
    return _envelope(
        data={"vin": args["vin"], "order_id": args["order_id"], "reserved": ok},
        state_update={"stage": "inventory_check", "path": "fast", "source": "inventory"} if ok else {},
        logs=[f"Reserve {args['vin']} for {args['order_id']}: {'OK' if ok else 'CONFLICT'}"],
    )


@tool(
    "attach_order_to_wip",
    "Attach an order to a WIP vehicle so it ships to that dealer when production finishes.",
    {"vin": str, "order_id": str},
)
async def attach_order_to_wip(args: dict) -> dict:
    ok = await wip_tracker.attach_order(args["vin"], args["order_id"])
    return _envelope(
        data={"vin": args["vin"], "order_id": args["order_id"], "attached": ok},
        state_update={"stage": "wip_check", "path": "wip", "source": "wip"} if ok else {},
        logs=[f"Attach {args['order_id']} to WIP {args['vin']}: {'OK' if ok else 'CONFLICT'}"],
    )


@tool(
    "update_component_inventory",
    ("Update component stock. Positive qty_change = GRN receipt from Tier 1. "
     "Negative = parts consumed during production. Updates both the global component_stock "
     "and the per-plant inventory used during BOM netting."),
    {"part_no": str, "qty_change": int, "reason": str, "plant": str},
)
async def update_component_inventory(args: dict) -> dict:
    part_no = args["part_no"]
    qty_change = int(args["qty_change"])
    plant = args.get("plant") or "Sanand"
    result = await comp_stock.apply_change(part_no, qty_change, args.get("reason", ""))

    # Mirror into per-plant inventory so factory BOM netting picks it up
    plant_row = await repositories.get_inventory(part_no, plant)
    new_on_hand = max(0, plant_row["on_hand_qty"] + qty_change)
    await repositories.upsert_inventory(part_no, plant, on_hand=new_on_hand, in_transit=plant_row["in_transit_qty"])

    return _envelope(
        data={"part_no": part_no, "qty_change": qty_change, "reason": args.get("reason"),
              "global_stock": result, "plant": plant, "plant_on_hand": new_on_hand},
        logs=[f"Component {part_no} {'received' if qty_change > 0 else 'consumed'} {abs(qty_change)} ({args.get('reason', '-')})"],
    )
