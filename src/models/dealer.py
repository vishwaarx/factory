"""Dealer-facing models. The Factory talks ONLY to dealers (never customers)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.models.vehicle import VehicleStage


class Dealer(BaseModel):
    dealer_id: str
    name: str
    city: str
    region: str
    stockyard_capacity: int = 100


class DealerDemand(BaseModel):
    """A demand signal from a dealer — the only way orders enter the Factory."""

    demand_id: str
    dealer_id: str
    model_code: str
    color: str
    qty: int = 1
    customer_name: Optional[str] = None  # informational only — the Factory never contacts them
    priority: Literal["P1", "P2", "P3"] = "P2"
    requested_eta: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DealerMessage(BaseModel):
    """A message sent to / from a dealer at any stage in the pipeline."""

    message_id: str
    dealer_id: str
    vin: Optional[str] = None  # may be None for pre-VIN messages
    stage: VehicleStage
    message: str
    direction: Literal["to_dealer", "from_dealer"] = "to_dealer"
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ReceiptConfirmation(BaseModel):
    """Terminal event for the Factory pipeline: dealer confirms receipt at their stockyard."""

    vin: str
    dealer_id: str
    received_at: datetime = Field(default_factory=datetime.utcnow)
    condition: Literal["ok", "damaged", "missing_parts"] = "ok"
    note: Optional[str] = None
