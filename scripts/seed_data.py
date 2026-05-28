"""Seed reference data: dealers, suppliers, models, BOM, inventory.

Run:
    python scripts/seed_data.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datetime import datetime, timedelta  # noqa: E402

from src.db.database import init_db, close_db  # noqa: E402
from src.db import repositories  # noqa: E402
from src.inventory import (  # noqa: E402
    component_stock,
    finished_vehicles,
    supply_chain,
    wip_tracker,
)


DEALERS = [
    {"dealer_id": "BLR-042", "name": "Concorde Motors Bangalore",  "city": "Bangalore", "region": "South"},
    {"dealer_id": "HYD-018", "name": "Tata Hyderabad",             "city": "Hyderabad", "region": "South"},
    {"dealer_id": "MUM-091", "name": "Wasan Tata Mumbai",          "city": "Mumbai",    "region": "West"},
    {"dealer_id": "DEL-055", "name": "Autovikas Delhi",            "city": "Delhi",     "region": "North"},
    {"dealer_id": "CHN-033", "name": "Khivraj Tata Chennai",       "city": "Chennai",   "region": "South"},
    {"dealer_id": "PUN-027", "name": "Pandit Auto Pune",           "city": "Pune",      "region": "West"},
]

SUPPLIERS = [
    {"supplier_id": "TAC-001", "name": "Tata AutoComp",  "part_category": "Engine Assembly",    "sla_hours": 4,  "blanket_po": "BPO-ENG-2026"},
    {"supplier_id": "SUP-B",   "name": "Supplier B",     "part_category": "Transmission Unit",  "sla_hours": 24, "blanket_po": "BPO-TRX-2026"},
    {"supplier_id": "SUP-C",   "name": "Supplier C",     "part_category": "Wiring Harness",     "sla_hours": 2,  "blanket_po": "BPO-WIR-2026"},
    {"supplier_id": "SUP-D",   "name": "Supplier D",     "part_category": "HVAC Module",        "sla_hours": 8,  "blanket_po": "BPO-HVA-2026"},
    {"supplier_id": "SUP-E",   "name": "Supplier E",     "part_category": "Seat Assembly",      "sla_hours": 8,  "blanket_po": "BPO-SEA-2026"},
]

MODELS = [
    {"model_code": "NEXON-XZP-D",   "display_name": "Nexon XZ+ Diesel",       "plant": "Sanand"},
    {"model_code": "NEXON-EV-MLR",  "display_name": "Nexon EV Max LR",        "plant": "Sanand"},
    {"model_code": "HARRIER-XZAP-DK","display_name": "Harrier XZA+ Dark",     "plant": "Pune"},
    {"model_code": "PUNCH-CRP-AMT", "display_name": "Punch Creative+ AMT",    "plant": "Sanand"},
    {"model_code": "TIAGO-XZP-CNG", "display_name": "Tiago XZ+ CNG",          "plant": "Sanand"},
]


def _bom_for(model_code: str) -> list[dict]:
    base = [
        {"model_code": model_code, "part_number": "ENG-001", "part_name": "Engine Assembly",    "supplier_id": "TAC-001", "qty_per_vehicle": 1, "sla_hours": 4},
        {"model_code": model_code, "part_number": "TRX-001", "part_name": "Transmission Unit",  "supplier_id": "SUP-B",   "qty_per_vehicle": 1, "sla_hours": 24},
        {"model_code": model_code, "part_number": "WIR-001", "part_name": "Wiring Harness",     "supplier_id": "SUP-C",   "qty_per_vehicle": 1, "sla_hours": 2},
        {"model_code": model_code, "part_number": "HVA-001", "part_name": "HVAC Module",        "supplier_id": "SUP-D",   "qty_per_vehicle": 1, "sla_hours": 8},
        {"model_code": model_code, "part_number": "SEA-001", "part_name": "Seat Assembly",      "supplier_id": "SUP-E",   "qty_per_vehicle": 4, "sla_hours": 8},
    ]
    # Tiago CNG has a unique CNG valve part — used to trigger the blocked path
    if model_code == "TIAGO-XZP-CNG":
        base.append({
            "model_code": model_code, "part_number": "CNG-VALVE-ASSY",
            "part_name": "CNG Valve Assembly", "supplier_id": "TAC-001",
            "qty_per_vehicle": 1, "sla_hours": 12,
        })
    return base


SEED_FINISHED = [
    {"vin": "MAT2026S001", "model_code": "NEXON-XZP-D",     "color": "Daytona Grey",   "plant": "Sanand", "stockyard": "sanand_factory", "produced_at": "2026-05-20"},
    {"vin": "MAT2026S002", "model_code": "NEXON-XZP-D",     "color": "Pristine White", "plant": "Sanand", "stockyard": "sanand_factory", "produced_at": "2026-05-18"},
    {"vin": "MAT2026S003", "model_code": "HARRIER-XZAP-DK", "color": "Atlas Black",    "plant": "Pune",   "stockyard": "pune_factory",   "produced_at": "2026-05-22"},
]

SEED_WIP = [
    {"vin": "MAT2026W001", "model_code": "NEXON-XZP-D",     "color": "Flame Red",     "current_stage": "subassembly_chassis", "eta": "2026-06-05"},
    {"vin": "MAT2026W002", "model_code": "HARRIER-XZAP-DK", "color": "Daytona Grey",  "current_stage": "factory_production",  "eta": "2026-06-08"},
]

SEED_COMPONENTS = [
    {"part_no": "ENG-15D-ASSY", "supplier_id": "TAC-001", "qty_on_hand": 80,  "qty_in_transit": 50},
    {"part_no": "TRANS-6MT",    "supplier_id": "SUP-B",   "qty_on_hand": 120, "qty_in_transit": 200},
    {"part_no": "HARNESS-NXN",  "supplier_id": "SUP-C",   "qty_on_hand": 30,  "qty_in_transit": 0},
    {"part_no": "HVAC-STD",     "supplier_id": "SUP-D",   "qty_on_hand": 200, "qty_in_transit": 150},
    {"part_no": "SEAT-XZP",     "supplier_id": "SUP-E",   "qty_on_hand": 90,  "qty_in_transit": 60},
]

# Healthy supply for the standard parts; brass shortage blocks the CNG valve.
SEED_SUPPLY_DEPTH = [
    {"part_no": "ENG-001", "tier1_ready_qty": 60, "tier1_lead_days": 1, "tier2_in_pipeline_qty": 200, "tier2_lead_days": 7, "tier3_raw_material_qty": 1000, "tier3_lead_days": 21, "can_fulfill": True},
    {"part_no": "TRX-001", "tier1_ready_qty": 80, "tier1_lead_days": 2, "tier2_in_pipeline_qty": 250, "tier2_lead_days": 7, "tier3_raw_material_qty": 1500, "tier3_lead_days": 21, "can_fulfill": True},
    {"part_no": "WIR-001", "tier1_ready_qty": 90, "tier1_lead_days": 1, "tier2_in_pipeline_qty": 300, "tier2_lead_days": 5, "tier3_raw_material_qty": 2000, "tier3_lead_days": 15, "can_fulfill": True},
    {"part_no": "HVA-001", "tier1_ready_qty": 70, "tier1_lead_days": 1, "tier2_in_pipeline_qty": 200, "tier2_lead_days": 7, "tier3_raw_material_qty": 1200, "tier3_lead_days": 21, "can_fulfill": True},
    {"part_no": "SEA-001", "tier1_ready_qty": 200,"tier1_lead_days": 1, "tier2_in_pipeline_qty": 500, "tier2_lead_days": 5, "tier3_raw_material_qty": 2000, "tier3_lead_days": 14, "can_fulfill": True},
    {"part_no": "CNG-VALVE-ASSY", "tier1_ready_qty": 0, "tier1_lead_days": 0,
     "tier2_in_pipeline_qty": 0, "tier2_lead_days": 0,
     "tier3_raw_material_qty": 0, "tier3_lead_days": 60,
     "can_fulfill": False,
     "bottleneck_note": "Tier 3 brass shortage — global commodity squeeze"},
]


async def seed() -> None:
    await init_db()
    for d in DEALERS:
        await repositories.upsert_dealer(d)
    for s in SUPPLIERS:
        await repositories.upsert_supplier(s)
    for m in MODELS:
        await repositories.upsert_model(m)
        for line in _bom_for(m["model_code"]):
            await repositories.upsert_bom_line(line)

    # Seed inventory — intentionally sparse so call-offs trigger
    for plant in ("Sanand", "Pune"):
        for part in ("ENG-001", "TRX-001", "WIR-001", "HVA-001", "SEA-001"):
            await repositories.upsert_inventory(part, plant, on_hand=0, in_transit=0)

    # Finished vehicle stock — for the fast path
    for f in SEED_FINISHED:
        produced = datetime.fromisoformat(f["produced_at"])
        await finished_vehicles.add({**f, "produced_at": produced, "available": True})

    # WIP vehicles — for the wip path
    for w in SEED_WIP:
        eta = datetime.fromisoformat(w["eta"]) if w.get("eta") else None
        await wip_tracker.add({**w, "eta": eta})

    # System-wide component stock (alongside the per-plant inventory table)
    for c in SEED_COMPONENTS:
        await component_stock.upsert({**c, "last_grn_date": datetime.utcnow() - timedelta(days=3)})

    # Supply chain depth — including a known T3 brass shortage for CNG valves
    for d in SEED_SUPPLY_DEPTH:
        await supply_chain.upsert_depth(d)

    print(
        f"Seeded: {len(DEALERS)} dealers, {len(SUPPLIERS)} suppliers, {len(MODELS)} models, "
        f"{len(SEED_FINISHED)} finished vehicles, {len(SEED_WIP)} WIP vehicles, "
        f"{len(SEED_COMPONENTS)} components, {len(SEED_SUPPLY_DEPTH)} supply-depth rows."
    )
    await close_db()


if __name__ == "__main__":
    asyncio.run(seed())
