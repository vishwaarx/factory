"""Vehicle, VehicleStage, BOM."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class VehicleStage(str, Enum):
    """The Factory's state machine. DEALER_RECEIVED is terminal — no `delivered` exists here."""

    IDLE = "idle"
    INVENTORY_CHECK = "inventory_check"
    WIP_CHECK = "wip_check"
    SUPPLY_CHAIN_CHECK = "supply_chain_check"
    DEMAND_INTAKE = "demand_intake"
    FACTORY_BOM = "factory_bom"
    FACTORY_CALLOFF = "factory_calloff"
    FACTORY_TIER1_ACK = "factory_tier1_ack"
    FACTORY_SCHEDULE = "factory_schedule"
    FACTORY_PRODUCTION = "factory_production"
    SUBASSEMBLY_TRIM = "subassembly_trim"
    SUBASSEMBLY_CHASSIS = "subassembly_chassis"
    SUBASSEMBLY_FINAL = "subassembly_final"
    SUBASSEMBLY_TESTING = "subassembly_testing"
    DISPATCH_ALLOCATE = "dispatch_allocate"
    DISPATCH_LOGISTICS = "dispatch_logistics"
    DISPATCH_TRANSIT = "dispatch_transit"
    DEALER_RECEIVED = "dealer_received"
    BLOCKED_SUPPLY_SHORTAGE = "blocked_supply_shortage"  # terminal off-path


QualityStatus = Literal["pending", "pass", "fail", "rework"]


class Vehicle(BaseModel):
    vin: str
    order_id: str
    model_code: str
    color: str
    stage: VehicleStage = VehicleStage.IDLE
    dealer_id: str
    plant: Optional[str] = None
    eta: Optional[datetime] = None
    production_date: Optional[datetime] = None
    dispatch_date: Optional[datetime] = None
    receipt_date: Optional[datetime] = None
    quality_status: Optional[QualityStatus] = None
    transporter: Optional[str] = None
    truck_id: Optional[str] = None
    path: Optional[Literal["fast", "wip", "build", "blocked"]] = None
    source: Optional[Literal["inventory", "wip", "new_build"]] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class BOMLine(BaseModel):
    """A single line item in a Bill of Materials."""

    part_number: str
    part_name: str
    tier: Literal[1] = 1  # the Factory only deals with Tier 1
    supplier_id: str
    qty_per_vehicle: int
    sla_hours: int


class BillOfMaterials(BaseModel):
    model_code: str
    lines: list[BOMLine]
