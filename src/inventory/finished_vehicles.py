"""CRUD for finished_vehicle_stock — completed, QC-cleared vehicles available for fast-path allocation."""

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


def _age_days(produced_at: str | None) -> int:
    if not produced_at:
        return 0
    try:
        dt = datetime.fromisoformat(produced_at)
    except Exception:
        return 0
    return max(0, (datetime.utcnow() - dt).days)


async def add(vehicle: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO finished_vehicle_stock
           (vin, model_code, color, plant, stockyard, quality_status, available, order_id, produced_at, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(vin) DO UPDATE SET available=excluded.available, order_id=excluded.order_id""",
        (
            vehicle["vin"], vehicle["model_code"], vehicle["color"],
            vehicle["plant"], vehicle["stockyard"],
            vehicle.get("quality_status", "cleared"),
            1 if vehicle.get("available", True) else 0,
            vehicle.get("order_id"),
            _iso(vehicle["produced_at"]),
            _iso(vehicle.get("created_at") or datetime.utcnow()),
        ),
    )
    await db.commit()


async def find_available(model_code: str, color: str) -> list[dict]:
    """Return all unreserved finished vehicles matching (model, color), oldest first."""
    db = await get_db()
    cur = await db.execute(
        """SELECT * FROM finished_vehicle_stock
           WHERE model_code = ? AND color = ? AND available = 1
           ORDER BY produced_at ASC""",
        (model_code, color),
    )
    rows = []
    for r in await cur.fetchall():
        row = dict(r)
        row["available"] = bool(row["available"])
        row["age_days"] = _age_days(row.get("produced_at"))
        rows.append(row)
    return rows


async def reserve(vin: str, order_id: str) -> bool:
    """Atomically reserve a finished vehicle. Returns True if reservation succeeded."""
    db = await get_db()
    cur = await db.execute(
        """UPDATE finished_vehicle_stock SET available = 0, order_id = ?
           WHERE vin = ? AND available = 1""",
        (order_id, vin),
    )
    await db.commit()
    return (cur.rowcount or 0) > 0


async def list_all(available_only: bool = False) -> list[dict]:
    db = await get_db()
    q = "SELECT * FROM finished_vehicle_stock"
    if available_only:
        q += " WHERE available = 1"
    q += " ORDER BY produced_at ASC"
    cur = await db.execute(q)
    out = []
    for r in await cur.fetchall():
        row = dict(r)
        row["available"] = bool(row["available"])
        row["age_days"] = _age_days(row.get("produced_at"))
        out.append(row)
    return out


async def get_summary() -> dict:
    """Counts + age-bucket distribution + per-model breakdown."""
    rows = await list_all(available_only=True)
    buckets = {"0-7": 0, "7-14": 0, "14-30": 0, "30+": 0}
    by_model: dict[str, int] = {}
    by_stockyard: dict[str, int] = {}
    for r in rows:
        age = r["age_days"]
        if age < 7:
            buckets["0-7"] += 1
        elif age < 14:
            buckets["7-14"] += 1
        elif age < 30:
            buckets["14-30"] += 1
        else:
            buckets["30+"] += 1
        by_model[r["model_code"]] = by_model.get(r["model_code"], 0) + 1
        by_stockyard[r["stockyard"]] = by_stockyard.get(r["stockyard"], 0) + 1
    return {
        "total_available": len(rows),
        "age_buckets_days": buckets,
        "by_model": by_model,
        "by_stockyard": by_stockyard,
    }
