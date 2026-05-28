"""Pipeline path router.

Given a dealer demand (model + color), decide which of the four pipeline paths to take:

  fast    → finished inventory match exists, dispatch from stockyard
  wip     → an in-progress vehicle matches, attach order and resume
  build   → no stock, no WIP, supply chain depth OK → full factory build
  blocked → no stock, no WIP, supply chain depth says cannot fulfil → park the order

These checks read directly from the inventory module (no LLM). The orchestrator
then drives the chosen path via the sub-agents.
"""

from __future__ import annotations

from typing import Any

from src.db import repositories
from src.inventory import finished_vehicles, supply_chain, wip_tracker


async def _bom_part_requirements(model_code: str) -> list[dict]:
    bom = await repositories.get_bom(model_code)
    return [{"part_no": b["part_number"], "qty_needed": b["qty_per_vehicle"]} for b in bom]


async def determine_path(model_code: str, color: str) -> dict[str, Any]:
    """Return one of:
        {"path": "fast",    "match": {...finished vehicle...}}
        {"path": "wip",     "match": {...wip vehicle...}}
        {"path": "build",   "supply_view": {...}}
        {"path": "blocked", "bottleneck": "...", "supply_view": {...}}
    """
    # Step 1: finished inventory
    finished = await finished_vehicles.find_available(model_code, color)
    if finished:
        return {"path": "fast", "match": finished[0], "candidates": finished}

    # Step 2: WIP
    wip = await wip_tracker.find_unattached(model_code, color)
    if wip:
        return {"path": "wip", "match": wip[0], "candidates": wip}

    # Step 3: supply chain depth (READ-ONLY)
    parts = await _bom_part_requirements(model_code)
    supply = await supply_chain.evaluate(parts)
    if not supply["all_parts_available"]:
        return {
            "path": "blocked",
            "bottleneck": supply["bottleneck"],
            "supply_view": supply,
        }
    return {"path": "build", "supply_view": supply}
