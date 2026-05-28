"""Forecasting engine.

Approach (intentionally simple — production would use ARIMA / Prophet / ML):
- Pull the last 90 days of orders.
- Group by (model, color, dealer_region) and compute a weekly run rate.
- Project forward `horizon_days` proportionally, with a confidence score that
  decays the further out we go and based on how much history backed each row.
- Compare projected demand against current finished-vehicle inventory + WIP
  to produce build-to-stock recommendations.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from src.db import repositories
from src.db.database import get_db
from src.inventory import finished_vehicles, wip_tracker


async def _orders_in_window(days: int) -> list[dict]:
    db = await get_db()
    cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
    cur = await db.execute(
        """SELECT o.*, d.region AS region FROM orders o
           JOIN dealers d ON d.dealer_id = o.dealer_id
           WHERE o.created_at >= ?
           ORDER BY o.created_at""",
        (cutoff,),
    )
    return [dict(r) for r in await cur.fetchall()]


def _confidence(n_samples: int, periods_out: int) -> float:
    """More samples → higher confidence; further out → lower confidence."""
    base = min(1.0, n_samples / 30.0)  # caps at 1.0 after 30 samples
    decay = max(0.4, 1.0 - 0.15 * periods_out)
    return round(base * decay, 2)


async def compute_and_save_forecast(history_days: int = 90, horizon_days: int = 90) -> list[dict]:
    """Compute and persist forecasts. Returns the rows that were saved."""
    history = await _orders_in_window(history_days)

    grouped: dict[tuple[str, str, str], int] = defaultdict(int)
    for o in history:
        key = (o["model_code"], o["color"], o.get("region") or "Unknown")
        grouped[key] += 1

    # Convert horizon to N monthly periods so the forecast is calendar-aligned.
    months_ahead = max(1, horizon_days // 30)
    today = date.today()

    rows: list[dict] = []
    db = await get_db()
    # Clear today's forecast to avoid duplicates if re-run
    await db.execute("DELETE FROM demand_forecasts WHERE generated_at = ?", (today.isoformat(),))

    for (model_code, color, region), count in grouped.items():
        # Monthly run-rate from the history window
        monthly_rate = (count / max(1, history_days)) * 30.0
        for i in range(1, months_ahead + 1):
            target_month = (today.replace(day=1) + timedelta(days=31 * i)).strftime("%Y-%m")
            qty = max(0, round(monthly_rate))
            conf = _confidence(count, periods_out=i)
            row = {
                "model_code": model_code,
                "color": color,
                "region": region,
                "period": target_month,
                "forecasted_qty": qty,
                "confidence": conf,
                "generated_at": today.isoformat(),
            }
            await db.execute(
                """INSERT INTO demand_forecasts
                   (model_code, color, region, period, forecasted_qty, confidence, generated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (row["model_code"], row["color"], row["region"], row["period"],
                 row["forecasted_qty"], row["confidence"], row["generated_at"]),
            )
            rows.append(row)
    await db.commit()
    return rows


async def get_latest_forecast() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT MAX(generated_at) AS gen FROM demand_forecasts")
    row = await cur.fetchone()
    gen = (dict(row) if row else {}).get("gen")
    if not gen:
        return []
    cur = await db.execute(
        "SELECT * FROM demand_forecasts WHERE generated_at = ? ORDER BY period, model_code, color",
        (gen,),
    )
    return [dict(r) for r in await cur.fetchall()]


def _priority_for(gap: int, confidence: float) -> str:
    if gap >= 10 and confidence >= 0.6:
        return "high"
    if gap >= 4:
        return "medium"
    return "low"


async def generate_recommendations(period: str | None = None) -> list[dict]:
    """Take the latest forecast, subtract finished stock + WIP, return build-to-stock recs.

    If `period` is None, uses the earliest period in the latest forecast.
    """
    forecasts = await get_latest_forecast()
    if not forecasts:
        return []

    if period:
        forecasts = [f for f in forecasts if f["period"] == period]
    else:
        period = min(f["period"] for f in forecasts)
        forecasts = [f for f in forecasts if f["period"] == period]

    finished = await finished_vehicles.list_all(available_only=True)
    wip = await wip_tracker.list_all()

    inv_count: dict[tuple[str, str], int] = defaultdict(int)
    for v in finished:
        inv_count[(v["model_code"], v["color"])] += 1
    for v in wip:
        if not v.get("attached_order_id"):
            inv_count[(v["model_code"], v["color"])] += 1

    db = await get_db()
    await db.execute("DELETE FROM production_recommendations WHERE for_period = ?", (period,))

    rolled: dict[tuple[str, str], dict] = {}
    for f in forecasts:
        key = (f["model_code"], f["color"])
        cur = rolled.setdefault(key, {"qty": 0, "conf": 0.0, "rows": 0})
        cur["qty"] += f["forecasted_qty"]
        cur["conf"] += f["confidence"]
        cur["rows"] += 1

    recs: list[dict] = []
    for (model_code, color), agg in rolled.items():
        demand = agg["qty"]
        avg_conf = agg["conf"] / max(1, agg["rows"])
        on_hand = inv_count.get((model_code, color), 0)
        gap = max(0, demand - on_hand)
        if gap <= 0:
            continue
        priority = _priority_for(gap, avg_conf)
        reason = f"Demand {demand} vs available {on_hand} (conf {avg_conf:.2f})"
        rec = {
            "model_code": model_code,
            "color": color,
            "recommended_qty": gap,
            "priority": priority,
            "reason": reason,
            "for_period": period,
        }
        await db.execute(
            """INSERT INTO production_recommendations
               (model_code, color, recommended_qty, priority, reason, for_period, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (rec["model_code"], rec["color"], rec["recommended_qty"],
             rec["priority"], rec["reason"], rec["for_period"], datetime.utcnow().isoformat()),
        )
        recs.append(rec)
    await db.commit()
    return recs


async def list_recommendations(period: str | None = None) -> list[dict]:
    db = await get_db()
    if period:
        cur = await db.execute(
            "SELECT * FROM production_recommendations WHERE for_period = ? ORDER BY priority DESC, recommended_qty DESC",
            (period,),
        )
    else:
        cur = await db.execute(
            "SELECT * FROM production_recommendations ORDER BY created_at DESC LIMIT 200"
        )
    return [dict(r) for r in await cur.fetchall()]


async def share_with_tier1(payload: list[dict] | None = None) -> dict:
    """Aggregate forecast to part level and 'share' with Tier 1 suppliers.

    In production this would call Agent 1 / Tier 1 EDI. Here we log + count.
    """
    if payload is None or not payload:
        payload = await get_latest_forecast()

    # Aggregate model-level forecast into part-level demand using BOM
    part_demand: dict[tuple[str, str], int] = defaultdict(int)  # (supplier_id, part_no) -> qty
    for row in payload:
        bom = await repositories.get_bom(row["model_code"])
        for b in bom:
            part_demand[(b["supplier_id"], b["part_number"])] += b["qty_per_vehicle"] * row["forecasted_qty"]

    return {
        "rows_shared": len(payload),
        "part_rollup_count": len(part_demand),
        "suppliers": sorted({sid for (sid, _) in part_demand.keys()}),
        "shared_at": datetime.utcnow().isoformat(),
    }


async def run_forecast_cycle(horizon_days: int = 90) -> dict[str, Any]:
    """Run the full daily cycle: forecast → recommendations → share with Tier 1."""
    forecasts = await compute_and_save_forecast(history_days=90, horizon_days=horizon_days)
    recs = await generate_recommendations()
    tier1 = await share_with_tier1(forecasts)
    return {
        "forecast_rows": len(forecasts),
        "recommendation_rows": len(recs),
        "tier1_share": tier1,
        "ran_at": datetime.utcnow().isoformat(),
    }
