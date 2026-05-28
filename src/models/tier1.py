"""Tier 1 supplier messaging — call-offs, ACKs, ASNs, GRNs.

The Factory ONLY communicates with Tier 1. Never Tier 2 or 3.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class CallOffItem(BaseModel):
    part_number: str
    part_name: str
    qty: int


class CallOff(BaseModel):
    calloff_id: str
    blanket_po: str
    supplier_id: str
    supplier_name: str
    vin: str
    items: list[CallOffItem]
    required_by: datetime
    delivery_dock: str
    plant: str
    status: Literal["sent", "confirmed", "partial", "rejected"] = "sent"
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Tier1Acknowledgement(BaseModel):
    calloff_id: str
    supplier_id: str
    status: Literal["confirmed", "partial", "cannot_fulfill"]
    committed_qty: int
    eta: Optional[datetime] = None
    reason: Optional[str] = None
    received_at: datetime = Field(default_factory=datetime.utcnow)


class AdvanceShipmentNotice(BaseModel):
    asn_id: str
    calloff_id: str
    supplier_id: str
    items: list[CallOffItem]
    truck_id: str
    expected_arrival: datetime


class GoodsReceiptNote(BaseModel):
    grn_id: str
    asn_id: str
    received_qty: int
    short_qty: int = 0
    damaged_qty: int = 0
    received_at: datetime = Field(default_factory=datetime.utcnow)
