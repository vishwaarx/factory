"""Subassembly models — station tasks, quality gate, defects."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SubassemblyStation(str, Enum):
    TRIM = "trim"
    CHASSIS = "chassis"
    FINAL = "final"
    TESTING = "testing"


class StationTask(BaseModel):
    vin: str
    station: SubassemblyStation
    started_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    components_ready: bool = True
    note: Optional[str] = None


class QualityDefect(BaseModel):
    code: str
    description: str
    severity: Literal["minor", "major", "critical"]


class QualityGateResult(BaseModel):
    vin: str
    status: Literal["pass", "fail", "rework"]
    defects: list[QualityDefect] = Field(default_factory=list)
    inspector: str = "auto-qc"
    inspected_at: datetime = Field(default_factory=datetime.utcnow)
    root_cause: Optional[str] = None
