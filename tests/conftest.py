"""Shared pytest fixtures. Each test gets a fresh in-memory-like DB on disk in a tmp dir."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
async def fresh_db(tmp_path, monkeypatch):
    """Force a fresh SQLite file per test and reset the singleton connection."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("AGENT2_DB_PATH", str(db_path))

    # Reset the cached settings + db singleton between tests
    from src import config
    config.get_settings.cache_clear()
    config.settings = config.get_settings()

    from src.db import database
    if database._db is not None:
        await database.close_db()

    await database.init_db(str(db_path))

    # Seed minimal data
    from src.db import repositories
    from src.inventory import supply_chain
    await repositories.upsert_dealer({"dealer_id": "BLR-042", "name": "Concorde", "city": "Bangalore", "region": "South"})
    await repositories.upsert_dealer({"dealer_id": "HYD-018", "name": "Tata Hyderabad", "city": "Hyderabad", "region": "South"})
    await repositories.upsert_supplier({"supplier_id": "TAC-001", "name": "Tata AutoComp", "part_category": "Engine", "sla_hours": 4, "blanket_po": "BPO-ENG"})
    await repositories.upsert_supplier({"supplier_id": "SUP-B",   "name": "Supplier B",    "part_category": "TRX",    "sla_hours": 24, "blanket_po": "BPO-TRX"})
    await repositories.upsert_model({"model_code": "NEXON-XZP-D", "display_name": "Nexon XZ+ Diesel", "plant": "Sanand"})
    await repositories.upsert_model({"model_code": "TIAGO-XZP-CNG", "display_name": "Tiago XZ+ CNG", "plant": "Sanand"})
    await repositories.upsert_bom_line({"model_code": "NEXON-XZP-D", "part_number": "ENG-001", "part_name": "Engine", "supplier_id": "TAC-001", "qty_per_vehicle": 1, "sla_hours": 4})
    await repositories.upsert_bom_line({"model_code": "NEXON-XZP-D", "part_number": "TRX-001", "part_name": "Transmission", "supplier_id": "SUP-B", "qty_per_vehicle": 1, "sla_hours": 24})
    await repositories.upsert_bom_line({"model_code": "TIAGO-XZP-CNG", "part_number": "ENG-001", "part_name": "Engine", "supplier_id": "TAC-001", "qty_per_vehicle": 1, "sla_hours": 4})
    await repositories.upsert_bom_line({"model_code": "TIAGO-XZP-CNG", "part_number": "CNG-VALVE-ASSY", "part_name": "CNG Valve", "supplier_id": "TAC-001", "qty_per_vehicle": 1, "sla_hours": 12})

    # Standard parts are healthy; CNG valve is blocked at T3
    for part in ("ENG-001", "TRX-001"):
        await supply_chain.upsert_depth({
            "part_no": part, "tier1_ready_qty": 100, "tier1_lead_days": 1,
            "tier2_in_pipeline_qty": 200, "tier2_lead_days": 7,
            "tier3_raw_material_qty": 1000, "tier3_lead_days": 21,
            "can_fulfill": True,
        })
    await supply_chain.upsert_depth({
        "part_no": "CNG-VALVE-ASSY",
        "tier1_ready_qty": 0, "tier1_lead_days": 0,
        "tier2_in_pipeline_qty": 0, "tier2_lead_days": 0,
        "tier3_raw_material_qty": 0, "tier3_lead_days": 60,
        "can_fulfill": False,
        "bottleneck_note": "Tier 3 brass shortage",
    })

    yield db_path
    await database.close_db()
