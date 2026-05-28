"""Inventory + supply chain depth models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.models.vehicle import VehicleStage


class FinishedVehicleStock(BaseModel):
    """A completed, QC-cleared vehicle sitting in a stockyard waiting to be allocated."""

    vin: str
    model_code: str
    color: str
    plant: str
    stockyard: str  # e.g. "sanand_factory", "pune_factory", "regional_guwahati"
    quality_status: Literal["cleared"] = "cleared"
    available: bool = True
    order_id: Optional[str] = None
    produced_at: datetime
    age_days: int = 0


class WIPVehicle(BaseModel):
    """A vehicle currently in production with no order attached yet."""

    vin: str
    model_code: str
    color: str
    current_stage: VehicleStage
    attached_order_id: Optional[str] = None
    eta: Optional[datetime] = None


class ComponentStock(BaseModel):
    """System-wide component stock for supply-chain visibility (T1 receipts)."""

    part_no: str
    supplier_id: str
    qty_on_hand: int = 0
    qty_in_transit: int = 0
    qty_reserved: int = 0
    qty_available: int = 0
    last_grn_date: Optional[datetime] = None


class SupplyChainDepth(BaseModel):
    """READ-ONLY view of Tier 1/2/3 availability for a part (sourced from Agent 1).

    The Factory NEVER orders from Tier 2 or Tier 3 — only inspects this for can_fulfill.
    """

    part_no: str
    tier1_ready_qty: int = 0
    tier1_lead_days: int = 0
    tier2_in_pipeline_qty: int = 0
    tier2_lead_days: int = 0
    tier3_raw_material_qty: int = 0
    tier3_lead_days: int = 0
    can_fulfill: bool = True
    earliest_available: Optional[datetime] = None
    bottleneck_note: Optional[str] = None
