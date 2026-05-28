"""Factory-side models: capacity checks, production schedule, shop floor stages."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ShopFloorStage(str, Enum):
    PRESS = "press"
    WELD = "weld"
    PAINT = "paint"


class CapacityCheck(BaseModel):
    plant: str
    requested_qty: int
    available_capacity: int
    can_fulfill: bool
    constraint: Optional[str] = None  # e.g., "paint line oversubscribed"


class ProductionSchedule(BaseModel):
    vin: str
    plant: str
    model_code: str
    color: str
    scheduled_start: datetime
    scheduled_paint_complete: datetime
    locked: bool = False
    locked_at: Optional[datetime] = None


class ShopFloorEvent(BaseModel):
    vin: str
    stage: ShopFloorStage
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    note: Optional[str] = None
