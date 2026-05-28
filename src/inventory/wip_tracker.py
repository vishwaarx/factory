"""CRUD for wip_vehicles — vehicles currently in production that can absorb a late order."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from src.db.database import get_db


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


async def add(vehicle: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO wip_vehicles (vin, model_code, color, current_stage, attached_order_id, eta, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(vin) DO UPDATE SET current_stage=excluded.current_stage,
           attached_order_id=excluded.attached_order_id, eta=excluded.eta""",
        (
            vehicle["vin"], vehicle["model_code"], vehicle["color"],
            vehicle["current_stage"],
            vehicle.get("attached_order_id"),
            _iso(vehicle.get("eta")),
            _iso(vehicle.get("created_at") or datetime.utcnow()),
        ),
    )
    await db.commit()


async def find_unattached(model_code: str, color: str) -> list[dict]:
    """Return WIP vehicles matching model+color that have no order attached yet."""
    db = await get_db()
    cur = await db.execute(
        """SELECT * FROM wip_vehicles
           WHERE model_code = ? AND color = ? AND attached_order_id IS NULL
           ORDER BY created_at ASC""",
        (model_code, color),
    )
    return [dict(r) for r in await cur.fetchall()]


async def attach_order(vin: str, order_id: str) -> bool:
    """Atomically attach an order to a WIP vehicle. Returns True if attach succeeded."""
    db = await get_db()
    cur = await db.execute(
        """UPDATE wip_vehicles SET attached_order_id = ?
           WHERE vin = ? AND attached_order_id IS NULL""",
        (order_id, vin),
    )
    await db.commit()
    return (cur.rowcount or 0) > 0


async def update_stage(vin: str, stage: str) -> None:
    db = await get_db()
    await db.execute("UPDATE wip_vehicles SET current_stage = ? WHERE vin = ?", (stage, vin))
    await db.commit()


async def get(vin: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM wip_vehicles WHERE vin = ?", (vin,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def list_all() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT * FROM wip_vehicles ORDER BY created_at ASC")
    return [dict(r) for r in await cur.fetchall()]


async def stage_summary() -> dict[str, int]:
    rows = await list_all()
    out: dict[str, int] = {}
    for r in rows:
        out[r["current_stage"]] = out.get(r["current_stage"], 0) + 1
    return out
