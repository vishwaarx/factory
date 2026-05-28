"""CustomerOrder / DemandClassification — the demand entering the Factory."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class OrderType(str, Enum):
    CONFIRMED = "confirmed"
    FORECAST = "forecast"
    SAFETY_STOCK = "safety_stock"


class CustomerOrder(BaseModel):
    """Incoming demand signal from a dealer.

    NOTE: The Factory does NOT communicate with the customer directly — the customer
    field exists only as metadata about why the dealer placed the demand.
    """

    order_id: str
    dealer_id: str
    model_code: str
    color: str
    customer_name: Optional[str] = None  # informational only; the Factory never contacts them
    order_type: OrderType = OrderType.CONFIRMED
    priority: Literal["P1", "P2", "P3"] = "P2"
    requested_eta: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DemandClassification(BaseModel):
    """Output of the orchestrator's classification step."""

    order_id: str
    classification: OrderType
    plant_assignment: str
    rationale: str
