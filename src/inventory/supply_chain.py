"""READ-ONLY supply chain depth visibility (Tier 1 / 2 / 3).

This module simulates Agent 1 (tier management) — in production, these calls
would hit Agent 1's API. Here they read a local table that mirrors what Agent 1
would return.

Hard rule: The Factory NEVER places orders with Tier 2 or Tier 3. This is visibility
only — used to decide whether to commit to a build or park the order.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from src.db.database import get_db


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


async def upsert_depth(row: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO supply_chain_depth
           (part_no, tier1_ready_qty, tier1_lead_days,
            tier2_in_pipeline_qty, tier2_lead_days,
            tier3_raw_material_qty, tier3_lead_days,
            can_fulfill, bottleneck_note)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(part_no) DO UPDATE SET
            tier1_ready_qty=excluded.tier1_ready_qty, tier1_lead_days=excluded.tier1_lead_days,
            tier2_in_pipeline_qty=excluded.tier2_in_pipeline_qty, tier2_lead_days=excluded.tier2_lead_days,
            tier3_raw_material_qty=excluded.tier3_raw_material_qty, tier3_lead_days=excluded.tier3_lead_days,
            can_fulfill=excluded.can_fulfill, bottleneck_note=excluded.bottleneck_note""",
        (
            row["part_no"],
            row.get("tier1_ready_qty", 0), row.get("tier1_lead_days", 0),
            row.get("tier2_in_pipeline_qty", 0), row.get("tier2_lead_days", 0),
            row.get("tier3_raw_material_qty", 0), row.get("tier3_lead_days", 0),
            1 if row.get("can_fulfill", True) else 0,
            row.get("bottleneck_note"),
        ),
    )
    await db.commit()


async def get_depth(part_no: str) -> dict:
    """Return depth for a part. If no row exists, default to fully-available."""
    db = await get_db()
    cur = await db.execute("SELECT * FROM supply_chain_depth WHERE part_no = ?", (part_no,))
    row = await cur.fetchone()
    if not row:
        return {
            "part_no": part_no,
            "tier1_ready_qty": 1000, "tier1_lead_days": 1,
            "tier2_in_pipeline_qty": 1000, "tier2_lead_days": 7,
            "tier3_raw_material_qty": 1000, "tier3_lead_days": 21,
            "can_fulfill": True,
            "bottleneck_note": None,
        }
    out = dict(row)
    out["can_fulfill"] = bool(out["can_fulfill"])
    return out


async def evaluate(parts: list[dict]) -> dict:
    """Given a list of {part_no, qty_needed} dicts, return aggregate fulfilment view."""
    rows: list[dict] = []
    bottlenecks: list[str] = []
    all_ok = True
    longest_lead = 0
    for p in parts:
        part_no = p["part_no"]
        qty_needed = p.get("qty_needed", 1)
        depth = await get_depth(part_no)
        # Available depth across tiers — but only T1 is actionable today.
        # We use the across-tier total for visibility, but if T1 < need AND
        # downstream can_fulfill is False, mark as blocked.
        total_available = (
            depth["tier1_ready_qty"]
            + depth["tier2_in_pipeline_qty"]
            + depth["tier3_raw_material_qty"]
        )
        sufficient = total_available >= qty_needed and depth["can_fulfill"]
        if not sufficient:
            all_ok = False
            note = depth.get("bottleneck_note") or f"Insufficient depth for {part_no}"
            bottlenecks.append(note)

        # Earliest-available estimate: pick the tier that satisfies the qty
        if depth["tier1_ready_qty"] >= qty_needed:
            lead = depth["tier1_lead_days"]
        elif depth["tier1_ready_qty"] + depth["tier2_in_pipeline_qty"] >= qty_needed:
            lead = max(depth["tier1_lead_days"], depth["tier2_lead_days"])
        else:
            lead = max(depth["tier1_lead_days"], depth["tier2_lead_days"], depth["tier3_lead_days"])
        longest_lead = max(longest_lead, lead)
        rows.append({**depth, "qty_needed": qty_needed, "sufficient": sufficient,
                     "earliest_available": (datetime.utcnow() + timedelta(days=lead)).isoformat()})

    return {
        "parts": rows,
        "all_parts_available": all_ok,
        "bottleneck": "; ".join(bottlenecks) if bottlenecks else None,
        "longest_lead_days": longest_lead,
        "earliest_full_availability": (datetime.utcnow() + timedelta(days=longest_lead)).isoformat() if rows else None,
    }


async def list_all() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT * FROM supply_chain_depth ORDER BY part_no")
    out = []
    for r in await cur.fetchall():
        row = dict(r)
        row["can_fulfill"] = bool(row["can_fulfill"])
        out.append(row)
    return out
