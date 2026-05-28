"""Inventory routes — finished stock, WIP, component stock."""

from __future__ import annotations

from fastapi import APIRouter

from src.inventory import (
    component_stock,
    finished_vehicles,
    supply_chain,
    wip_tracker,
)

router = APIRouter(prefix="/api/inventory", tags=["inventory"])


@router.get("/finished")
async def list_finished() -> dict:
    items = await finished_vehicles.list_all(available_only=False)
    summary = await finished_vehicles.get_summary()
    return {"summary": summary, "vehicles": items}


@router.get("/finished/{model_code}")
async def finished_for_model(model_code: str) -> dict:
    items = [v for v in await finished_vehicles.list_all(available_only=False)
             if v["model_code"] == model_code]
    return {"model_code": model_code, "count": len(items), "vehicles": items}


@router.get("/wip")
async def list_wip() -> dict:
    items = await wip_tracker.list_all()
    return {
        "count": len(items),
        "by_stage": await wip_tracker.stage_summary(),
        "vehicles": items,
    }


@router.get("/components")
async def list_components() -> dict:
    items = await component_stock.list_all()
    return {"count": len(items), "components": items}


@router.get("/supply-chain")
async def list_supply_chain_depth() -> dict:
    items = await supply_chain.list_all()
    return {"count": len(items), "depth": items}
