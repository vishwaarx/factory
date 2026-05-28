"""Dispatch models — allocation, logistics, transit."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Allocation(BaseModel):
    vin: str
    dealer_id: str
    priority: Literal["P1", "P2", "P3"]
    rationale: str
    allocated_at: datetime = Field(default_factory=datetime.utcnow)


class LogisticsPlan(BaseModel):
    vin: str
    transporter: str
    truck_id: str
    batch_id: str
    route: list[str]  # ordered list of stops
    dispatch_date: datetime
    eta: datetime


class TransitUpdate(BaseModel):
    vin: str
    location: str
    status: Literal["loaded", "in_transit", "delayed", "delivered"]
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    note: Optional[str] = None
