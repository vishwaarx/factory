"""CRUD repositories for the SQLite layer.

These functions are intentionally thin — they accept dicts / primitives and write rows.
Higher-level code converts between Pydantic models and dict payloads.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from src.db.database import get_db


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


# ---------- Dealers ----------
async def upsert_dealer(d: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO dealers (dealer_id, name, city, region, stockyard_capacity)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(dealer_id) DO UPDATE SET name=excluded.name, city=excluded.city,
           region=excluded.region, stockyard_capacity=excluded.stockyard_capacity""",
        (d["dealer_id"], d["name"], d["city"], d["region"], d.get("stockyard_capacity", 100)),
    )
    await db.commit()


async def get_dealer(dealer_id: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM dealers WHERE dealer_id = ?", (dealer_id,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def list_dealers() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT * FROM dealers ORDER BY dealer_id")
    return [dict(r) for r in await cur.fetchall()]


# ---------- Suppliers ----------
async def upsert_supplier(s: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO suppliers (supplier_id, name, part_category, sla_hours, blanket_po)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(supplier_id) DO UPDATE SET name=excluded.name, part_category=excluded.part_category,
           sla_hours=excluded.sla_hours, blanket_po=excluded.blanket_po""",
        (s["supplier_id"], s["name"], s["part_category"], s["sla_hours"], s["blanket_po"]),
    )
    await db.commit()


async def get_supplier(supplier_id: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM suppliers WHERE supplier_id = ?", (supplier_id,))
    row = await cur.fetchone()
    return dict(row) if row else None


# ---------- Models + BOM ----------
async def upsert_model(m: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO models (model_code, display_name, plant) VALUES (?, ?, ?)
           ON CONFLICT(model_code) DO UPDATE SET display_name=excluded.display_name, plant=excluded.plant""",
        (m["model_code"], m["display_name"], m["plant"]),
    )
    await db.commit()


async def get_model(model_code: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM models WHERE model_code = ?", (model_code,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def upsert_bom_line(line: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO bom (model_code, part_number, part_name, supplier_id, qty_per_vehicle, sla_hours)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(model_code, part_number) DO UPDATE SET part_name=excluded.part_name,
           supplier_id=excluded.supplier_id, qty_per_vehicle=excluded.qty_per_vehicle, sla_hours=excluded.sla_hours""",
        (line["model_code"], line["part_number"], line["part_name"],
         line["supplier_id"], line["qty_per_vehicle"], line["sla_hours"]),
    )
    await db.commit()


async def get_bom(model_code: str) -> list[dict]:
    db = await get_db()
    cur = await db.execute(
        """SELECT b.*, s.name AS supplier_name, s.blanket_po
           FROM bom b JOIN suppliers s ON s.supplier_id = b.supplier_id
           WHERE b.model_code = ?""",
        (model_code,),
    )
    return [dict(r) for r in await cur.fetchall()]


# ---------- Inventory ----------
async def upsert_inventory(part_number: str, plant: str, on_hand: int, in_transit: int = 0) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO inventory (part_number, plant, on_hand_qty, in_transit_qty)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(part_number, plant) DO UPDATE SET on_hand_qty=excluded.on_hand_qty,
           in_transit_qty=excluded.in_transit_qty""",
        (part_number, plant, on_hand, in_transit),
    )
    await db.commit()


async def get_inventory(part_number: str, plant: str) -> dict:
    db = await get_db()
    cur = await db.execute(
        "SELECT * FROM inventory WHERE part_number = ? AND plant = ?",
        (part_number, plant),
    )
    row = await cur.fetchone()
    if row:
        return dict(row)
    return {"part_number": part_number, "plant": plant, "on_hand_qty": 0, "in_transit_qty": 0}


# ---------- Orders ----------
async def insert_order(o: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO orders (order_id, dealer_id, model_code, color, customer_name,
            order_type, priority, requested_eta, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (o["order_id"], o["dealer_id"], o["model_code"], o["color"],
         o.get("customer_name"), o.get("order_type", "confirmed"),
         o.get("priority", "P2"), _iso(o.get("requested_eta")),
         _iso(o.get("created_at") or datetime.utcnow())),
    )
    await db.commit()


async def get_order(order_id: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def list_orders() -> list[dict]:
    db = await get_db()
    cur = await db.execute("SELECT * FROM orders ORDER BY created_at DESC")
    return [dict(r) for r in await cur.fetchall()]


# ---------- Vehicles ----------
async def upsert_vehicle(v: dict) -> None:
    db = await get_db()
    now = datetime.utcnow().isoformat()
    await db.execute(
        """INSERT INTO vehicles (vin, order_id, model_code, color, stage, dealer_id, plant,
            eta, production_date, dispatch_date, receipt_date, quality_status, transporter, truck_id,
            path, source, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(vin) DO UPDATE SET
            stage=excluded.stage, plant=excluded.plant, eta=excluded.eta,
            production_date=excluded.production_date, dispatch_date=excluded.dispatch_date,
            receipt_date=excluded.receipt_date, quality_status=excluded.quality_status,
            transporter=excluded.transporter, truck_id=excluded.truck_id,
            path=COALESCE(excluded.path, vehicles.path),
            source=COALESCE(excluded.source, vehicles.source),
            updated_at=excluded.updated_at""",
        (v["vin"], v["order_id"], v["model_code"], v["color"], v.get("stage", "idle"),
         v["dealer_id"], v.get("plant"),
         _iso(v.get("eta")), _iso(v.get("production_date")), _iso(v.get("dispatch_date")),
         _iso(v.get("receipt_date")), v.get("quality_status"),
         v.get("transporter"), v.get("truck_id"),
         v.get("path"), v.get("source"),
         _iso(v.get("created_at") or now), now),
    )
    await db.commit()


async def update_vehicle_stage(vin: str, stage: str, **extra) -> None:
    db = await get_db()
    sets = ["stage = ?", "updated_at = ?"]
    vals: list[Any] = [stage, datetime.utcnow().isoformat()]
    for k, v in extra.items():
        sets.append(f"{k} = ?")
        vals.append(_iso(v) if isinstance(v, datetime) else v)
    vals.append(vin)
    await db.execute(f"UPDATE vehicles SET {', '.join(sets)} WHERE vin = ?", vals)
    await db.commit()


async def get_vehicle(vin: str) -> dict | None:
    db = await get_db()
    cur = await db.execute("SELECT * FROM vehicles WHERE vin = ?", (vin,))
    row = await cur.fetchone()
    return dict(row) if row else None


async def list_vehicles(stage: str | None = None, dealer_id: str | None = None) -> list[dict]:
    db = await get_db()
    q = "SELECT * FROM vehicles"
    where, params = [], []
    if stage:
        where.append("stage = ?")
        params.append(stage)
    if dealer_id:
        where.append("dealer_id = ?")
        params.append(dealer_id)
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY updated_at DESC"
    cur = await db.execute(q, params)
    return [dict(r) for r in await cur.fetchall()]


# ---------- Call-offs ----------
async def insert_calloff(c: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO calloffs (calloff_id, blanket_po, supplier_id, supplier_name, vin,
            items_json, required_by, delivery_dock, plant, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (c["calloff_id"], c["blanket_po"], c["supplier_id"], c["supplier_name"], c["vin"],
         json.dumps(c["items"]), _iso(c["required_by"]), c["delivery_dock"], c["plant"],
         c.get("status", "sent"), _iso(c.get("created_at") or datetime.utcnow())),
    )
    await db.commit()


async def update_calloff_status(calloff_id: str, status: str) -> None:
    db = await get_db()
    await db.execute("UPDATE calloffs SET status = ? WHERE calloff_id = ?", (status, calloff_id))
    await db.commit()


async def list_calloffs(vin: str | None = None) -> list[dict]:
    db = await get_db()
    if vin:
        cur = await db.execute("SELECT * FROM calloffs WHERE vin = ? ORDER BY created_at", (vin,))
    else:
        cur = await db.execute("SELECT * FROM calloffs ORDER BY created_at DESC LIMIT 200")
    rows = []
    for r in await cur.fetchall():
        row = dict(r)
        row["items"] = json.loads(row.pop("items_json"))
        rows.append(row)
    return rows


# ---------- Dealer messages ----------
async def insert_dealer_message(m: dict) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO dealer_messages (message_id, dealer_id, vin, stage, message, direction, timestamp)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (m["message_id"], m["dealer_id"], m.get("vin"), m["stage"], m["message"],
         m.get("direction", "to_dealer"),
         _iso(m.get("timestamp") or datetime.utcnow())),
    )
    await db.commit()


async def list_dealer_messages(dealer_id: str | None = None, vin: str | None = None) -> list[dict]:
    db = await get_db()
    q = "SELECT * FROM dealer_messages"
    where, params = [], []
    if dealer_id:
        where.append("dealer_id = ?")
        params.append(dealer_id)
    if vin:
        where.append("vin = ?")
        params.append(vin)
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY timestamp DESC LIMIT 500"
    cur = await db.execute(q, params)
    return [dict(r) for r in await cur.fetchall()]


# ---------- Pipeline logs ----------
async def insert_log(vin: str, stage: str, agent: str, text: str) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO pipeline_logs (vin, stage, agent, log_text, timestamp)
           VALUES (?, ?, ?, ?, ?)""",
        (vin, stage, agent, text, datetime.utcnow().isoformat()),
    )
    await db.commit()


async def list_logs(vin: str) -> list[dict]:
    db = await get_db()
    cur = await db.execute(
        "SELECT * FROM pipeline_logs WHERE vin = ? ORDER BY log_id", (vin,)
    )
    return [dict(r) for r in await cur.fetchall()]


# ---------- Agent thoughts ----------
async def insert_thought(vin: str, agent: str, kind: str, content: str,
                         tool_name: str | None = None) -> None:
    db = await get_db()
    await db.execute(
        """INSERT INTO agent_thoughts (vin, agent, kind, tool_name, content, timestamp)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (vin, agent, kind, tool_name, content, datetime.utcnow().isoformat()),
    )
    await db.commit()


async def list_thoughts(vin: str | None = None, limit: int = 200) -> list[dict]:
    db = await get_db()
    if vin:
        cur = await db.execute(
            "SELECT * FROM agent_thoughts WHERE vin = ? ORDER BY thought_id DESC LIMIT ?",
            (vin, limit),
        )
    else:
        cur = await db.execute(
            "SELECT * FROM agent_thoughts ORDER BY thought_id DESC LIMIT ?", (limit,)
        )
    return [dict(r) for r in await cur.fetchall()]
