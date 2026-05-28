"""SQLite connection + schema migrations."""

from __future__ import annotations

import aiosqlite

from src.config import settings

_db: aiosqlite.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS dealers (
    dealer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    region TEXT NOT NULL,
    stockyard_capacity INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    part_category TEXT NOT NULL,
    sla_hours INTEGER NOT NULL,
    blanket_po TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS models (
    model_code TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    plant TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bom (
    model_code TEXT NOT NULL,
    part_number TEXT NOT NULL,
    part_name TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    qty_per_vehicle INTEGER NOT NULL,
    sla_hours INTEGER NOT NULL,
    PRIMARY KEY (model_code, part_number),
    FOREIGN KEY (model_code) REFERENCES models(model_code),
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
);

CREATE TABLE IF NOT EXISTS inventory (
    part_number TEXT NOT NULL,
    plant TEXT NOT NULL,
    on_hand_qty INTEGER NOT NULL DEFAULT 0,
    in_transit_qty INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (part_number, plant)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    dealer_id TEXT NOT NULL,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    customer_name TEXT,
    order_type TEXT NOT NULL DEFAULT 'confirmed',
    priority TEXT NOT NULL DEFAULT 'P2',
    requested_eta TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (dealer_id) REFERENCES dealers(dealer_id),
    FOREIGN KEY (model_code) REFERENCES models(model_code)
);

CREATE TABLE IF NOT EXISTS vehicles (
    vin TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'idle',
    dealer_id TEXT NOT NULL,
    plant TEXT,
    eta TEXT,
    production_date TEXT,
    dispatch_date TEXT,
    receipt_date TEXT,
    quality_status TEXT,
    transporter TEXT,
    truck_id TEXT,
    path TEXT,
    source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (dealer_id) REFERENCES dealers(dealer_id)
);

CREATE TABLE IF NOT EXISTS calloffs (
    calloff_id TEXT PRIMARY KEY,
    blanket_po TEXT NOT NULL,
    supplier_id TEXT NOT NULL,
    supplier_name TEXT NOT NULL,
    vin TEXT NOT NULL,
    items_json TEXT NOT NULL,
    required_by TEXT NOT NULL,
    delivery_dock TEXT NOT NULL,
    plant TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sent',
    created_at TEXT NOT NULL,
    FOREIGN KEY (vin) REFERENCES vehicles(vin),
    FOREIGN KEY (supplier_id) REFERENCES suppliers(supplier_id)
);

CREATE TABLE IF NOT EXISTS dealer_messages (
    message_id TEXT PRIMARY KEY,
    dealer_id TEXT NOT NULL,
    vin TEXT,
    stage TEXT NOT NULL,
    message TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'to_dealer',
    timestamp TEXT NOT NULL,
    FOREIGN KEY (dealer_id) REFERENCES dealers(dealer_id)
);

CREATE TABLE IF NOT EXISTS pipeline_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    vin TEXT NOT NULL,
    stage TEXT NOT NULL,
    agent TEXT NOT NULL,
    log_text TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    FOREIGN KEY (vin) REFERENCES vehicles(vin)
);

CREATE TABLE IF NOT EXISTS agent_thoughts (
    thought_id INTEGER PRIMARY KEY AUTOINCREMENT,
    vin TEXT NOT NULL,
    agent TEXT NOT NULL,            -- 'factory' | 'subassembly' | 'dispatch'
    kind TEXT NOT NULL,             -- 'text' | 'tool_use' | 'tool_result'
    tool_name TEXT,                 -- when kind=tool_use
    content TEXT NOT NULL,          -- assistant text or short tool description
    timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_thoughts_vin ON agent_thoughts(vin);
CREATE INDEX IF NOT EXISTS idx_agent_thoughts_ts ON agent_thoughts(timestamp);

CREATE TABLE IF NOT EXISTS finished_vehicle_stock (
    vin TEXT PRIMARY KEY,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    plant TEXT NOT NULL,
    stockyard TEXT NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'cleared',
    available INTEGER NOT NULL DEFAULT 1,
    order_id TEXT,
    produced_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS wip_vehicles (
    vin TEXT PRIMARY KEY,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    current_stage TEXT NOT NULL,
    attached_order_id TEXT,
    eta TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS component_stock (
    part_no TEXT PRIMARY KEY,
    supplier_id TEXT NOT NULL,
    qty_on_hand INTEGER NOT NULL DEFAULT 0,
    qty_in_transit INTEGER NOT NULL DEFAULT 0,
    qty_reserved INTEGER NOT NULL DEFAULT 0,
    last_grn_date TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS supply_chain_depth (
    part_no TEXT PRIMARY KEY,
    tier1_ready_qty INTEGER NOT NULL DEFAULT 0,
    tier1_lead_days INTEGER NOT NULL DEFAULT 0,
    tier2_in_pipeline_qty INTEGER NOT NULL DEFAULT 0,
    tier2_lead_days INTEGER NOT NULL DEFAULT 0,
    tier3_raw_material_qty INTEGER NOT NULL DEFAULT 0,
    tier3_lead_days INTEGER NOT NULL DEFAULT 0,
    can_fulfill INTEGER NOT NULL DEFAULT 1,
    bottleneck_note TEXT
);

CREATE TABLE IF NOT EXISTS demand_forecasts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    region TEXT NOT NULL,
    period TEXT NOT NULL,
    forecasted_qty INTEGER NOT NULL,
    confidence REAL NOT NULL,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS production_recommendations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_code TEXT NOT NULL,
    color TEXT NOT NULL,
    recommended_qty INTEGER NOT NULL,
    priority TEXT NOT NULL,
    reason TEXT,
    for_period TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_vehicles_dealer ON vehicles(dealer_id);
CREATE INDEX IF NOT EXISTS idx_vehicles_stage ON vehicles(stage);
CREATE INDEX IF NOT EXISTS idx_dealer_messages_dealer ON dealer_messages(dealer_id);
CREATE INDEX IF NOT EXISTS idx_dealer_messages_vin ON dealer_messages(vin);
CREATE INDEX IF NOT EXISTS idx_pipeline_logs_vin ON pipeline_logs(vin);
CREATE INDEX IF NOT EXISTS idx_finished_stock_match ON finished_vehicle_stock(model_code, color, available);
CREATE INDEX IF NOT EXISTS idx_wip_match ON wip_vehicles(model_code, color, attached_order_id);
CREATE INDEX IF NOT EXISTS idx_forecasts_generated ON demand_forecasts(generated_at);
CREATE INDEX IF NOT EXISTS idx_recs_period ON production_recommendations(for_period);
"""


async def _ensure_column(db: aiosqlite.Connection, table: str, column: str, decl: str) -> None:
    """Idempotently add a column if it's missing (SQLite has no IF NOT EXISTS for ALTER)."""
    cur = await db.execute(f"PRAGMA table_info({table})")
    cols = {row[1] for row in await cur.fetchall()}
    if column not in cols:
        await db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


async def init_db(db_path: str | None = None) -> aiosqlite.Connection:
    """Open the connection (singleton) and run migrations."""
    global _db
    if _db is not None:
        return _db
    path = db_path or settings.db_path
    _db = await aiosqlite.connect(path)
    _db.row_factory = aiosqlite.Row
    await _db.executescript(SCHEMA)
    # Forward-compatible column additions
    await _ensure_column(_db, "vehicles", "path", "TEXT")
    await _ensure_column(_db, "vehicles", "source", "TEXT")
    await _db.commit()
    return _db


async def get_db() -> aiosqlite.Connection:
    if _db is None:
        return await init_db()
    return _db


async def close_db() -> None:
    global _db
    if _db is not None:
        await _db.close()
        _db = None
