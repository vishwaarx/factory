"""Tier 1 supplier dashboard routes.

Aggregates open + completed call-offs per supplier and computes simple SLA
compliance so the management view can spot at-risk suppliers at a glance.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter

from src.db import repositories
from src.db.database import get_db

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


@router.get("/dashboard")
async def supplier_dashboard() -> dict[str, Any]:
    """Per-supplier counters + the 5 most recent call-offs."""
    db = await get_db()
    cur = await db.execute("SELECT * FROM suppliers ORDER BY supplier_id")
    suppliers = [dict(r) for r in await cur.fetchall()]

    cur = await db.execute(
        "SELECT * FROM calloffs ORDER BY created_at DESC LIMIT 500"
    )
    rows = [dict(r) for r in await cur.fetchall()]
    # Decode items JSON
    import json
    for r in rows:
        try:
            r["items"] = json.loads(r["items_json"])
        except Exception:
            r["items"] = []

    by_supplier: dict[str, list[dict]] = {}
    for r in rows:
        by_supplier.setdefault(r["supplier_id"], []).append(r)

    out: list[dict[str, Any]] = []
    totals = {"open": 0, "confirmed": 0, "partial": 0, "cannot_fulfill": 0, "total": 0}
    for s in suppliers:
        sid = s["supplier_id"]
        cos = by_supplier.get(sid, [])
        open_co = sum(1 for c in cos if c["status"] == "sent")
        confirmed = sum(1 for c in cos if c["status"] == "confirmed")
        partial = sum(1 for c in cos if c["status"] == "partial")
        cannot = sum(1 for c in cos if c["status"] == "cannot_fulfill")
        total = len(cos)
        otp_pct = round(100 * confirmed / total, 1) if total else None

        # Health: green if otp >= 90, yellow if 70-90, red < 70 (or any cannot_fulfill)
        if cannot > 0:
            health = "err"
        elif otp_pct is None:
            health = "ok"
        elif otp_pct >= 90:
            health = "ok"
        elif otp_pct >= 70:
            health = "warn"
        else:
            health = "err"

        # 5 most recent
        recent = cos[:5]
        recent_view = [{
            "calloff_id": c["calloff_id"],
            "vin": c["vin"],
            "status": c["status"],
            "items_summary": ", ".join(f"{it['part_number']}×{it['qty']}" for it in c["items"]),
            "required_by": c["required_by"],
            "created_at": c["created_at"],
        } for c in recent]

        out.append({
            "supplier_id": sid,
            "name": s["name"],
            "part_category": s["part_category"],
            "sla_hours": s["sla_hours"],
            "blanket_po": s["blanket_po"],
            "stats": {
                "total": total,
                "open": open_co,
                "confirmed": confirmed,
                "partial": partial,
                "cannot_fulfill": cannot,
                "otp_pct": otp_pct,
            },
            "health": health,
            "recent": recent_view,
        })

        for k, v in [("open", open_co), ("confirmed", confirmed),
                     ("partial", partial), ("cannot_fulfill", cannot),
                     ("total", total)]:
            totals[k] += v

    return {
        "suppliers": out,
        "totals": totals,
        "as_of": datetime.utcnow().isoformat(),
    }
