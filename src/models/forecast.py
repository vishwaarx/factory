"""Demand forecast + production recommendation models."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel


class DemandForecast(BaseModel):
    model_code: str
    color: str
    region: str
    period: str  # e.g. "2026-06", "2026-07"
    forecasted_qty: int
    confidence: float
    generated_at: date


class ProductionRecommendation(BaseModel):
    model_code: str
    color: str
    recommended_qty: int
    priority: Literal["high", "medium", "low"]
    reason: str
    for_period: str
