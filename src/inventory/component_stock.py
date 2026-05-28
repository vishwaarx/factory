"""CRUD for component_stock — Tier 1 component inventory at the system level.

This sits alongside the per-plant `inventory` table from the original build:
- `inventory` (db.repositories) tracks per-plant qty for BOM netting.
- `component_stock` (this module) tracks global component health (T1 receipts,
  reservations) for supply chain visibility and dashboards.
"""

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


def _qty_available(row: dict) -> int:
    return max(0, row.get("qty_on_hand", 0) - row.get("qty_reserved", 0))


async def upsert(part: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO component_stock (part_no, supplier_id, qty_on_hand, qty_in_transit, qty_reserved, last_grn_date, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(part_no) DO UPDATE SET supplier_id=excluded.supplier_id,
            qty_on_hand=excluded.qty_on_hand, qty_in_transit=excluded.qty_in_transit,
            qty_reserved=excluded.qty_reserved, last_grn_date=excluded.last_grn_date,
            updated_at=excluded.updated_at""",
        (
            part["part_no"], part["supplier_id"],
            part.get("qty_on_hand", 0), part.get("qty_in_transit", 0), part.get("qty_reserved", 0),
            _iso(part.get("last_grn_date")),
            datetime.utcnow().isoformat(),
        ),
    )
    await db.commit()


async def get_available(part_no: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM component_stock WHERE part_no = ?", (part_no,))
    row = await cur.fetchone()
    if not row:
        return None
    out = dict(row)
    out["qty_available"] = _qty_available(out)
    return out


async def list_all() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT * FROM component_stock ORDER BY part_no")
    out = []
    for r in await cur.fetchall():
        row = dict(r)
        row["qty_available"] = _qty_available(row)
        out.append(row)
    return out


async def consume(part_no: str, qty: int) -> dict:
    """Decrement on-hand stock — used by factory when parts are pulled for production."""
    db = await get_db()
    await db.execute(
        """UPDATE component_stock SET qty_on_hand = MAX(0, qty_on_hand - ?),
           updated_at = ? WHERE part_no = ?""",
        (qty, datetime.utcnow().isoformat(), part_no),
    )
    await db.commit()
    return await get_available(part_no) or {"part_no": part_no, "qty_on_hand": 0}


async def receive_grn(part_no: str, qty: int) -> dict:
    """GRN: parts received from Tier 1. Adds to on-hand, reduces in-transit by min."""
    db = await get_db()
    now = datetime.utcnow().isoformat()
    await db.execute(
        """UPDATE component_stock
           SET qty_on_hand = qty_on_hand + ?,
               qty_in_transit = MAX(0, qty_in_transit - ?),
               last_grn_date = ?, updated_at = ?
           WHERE part_no = ?""",
        (qty, qty, now, now, part_no),
    )
    await db.commit()
    return await get_available(part_no) or {"part_no": part_no, "qty_on_hand": qty}


async def apply_change(part_no: str, qty_change: int, reason: str) -> dict:
    """Positive = receive GRN. Negative = consume."""
    if qty_change >= 0:
        return await receive_grn(part_no, qty_change)
    return await consume(part_no, -qty_change)
