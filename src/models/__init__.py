"""Pydantic data models for the Factory pipeline."""

from src.models.order import CustomerOrder, DemandClassification, OrderType
from src.models.vehicle import Vehicle, VehicleStage, BillOfMaterials, BOMLine
from src.models.tier1 import (
    CallOff,
    CallOffItem,
    Tier1Acknowledgement,
    AdvanceShipmentNotice,
    GoodsReceiptNote,
)
from src.models.factory import CapacityCheck, ProductionSchedule, ShopFloorStage
from src.models.subassembly import StationTask, QualityGateResult, QualityDefect
from src.models.dispatch import Allocation, LogisticsPlan, TransitUpdate
from src.models.dealer import (
    Dealer,
    DealerDemand,
    DealerMessage,
    ReceiptConfirmation,
)
from src.models.inventory import (
    ComponentStock,
    FinishedVehicleStock,
    SupplyChainDepth,
    WIPVehicle,
)
from src.models.forecast import DemandForecast, ProductionRecommendation

__all__ = [
    "CustomerOrder",
    "DemandClassification",
    "OrderType",
    "Vehicle",
    "VehicleStage",
    "BillOfMaterials",
    "BOMLine",
    "CallOff",
    "CallOffItem",
    "Tier1Acknowledgement",
    "AdvanceShipmentNotice",
    "GoodsReceiptNote",
    "CapacityCheck",
    "ProductionSchedule",
    "ShopFloorStage",
    "StationTask",
    "QualityGateResult",
    "QualityDefect",
    "Allocation",
    "LogisticsPlan",
    "TransitUpdate",
    "Dealer",
    "DealerDemand",
    "DealerMessage",
    "ReceiptConfirmation",
    "ComponentStock",
    "FinishedVehicleStock",
    "SupplyChainDepth",
    "WIPVehicle",
    "DemandForecast",
    "ProductionRecommendation",
]
