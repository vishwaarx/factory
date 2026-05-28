"""FastAPI routes for dealer interaction."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.agents.orchestrator import start_pipeline_async, submit_demand
from src.db import repositories
from src.dealer_interface import message_bus
from src.models.vehicle import VehicleStage
from src.pipeline.runner import get_status, submit_and_run

router = APIRouter(prefix="/api/dealer", tags=["dealer"])


class DealerDemandIn(BaseModel):
    model_code: str
    color: str
    dealer_id: str
    customer_name: Optional[str] = None
    priority: str = "P2"
    order_type: str = "confirmed"


class DealerDemandAck(BaseModel):
    order_id: str
    accepted: bool
    message: str


@router.post("/demand", response_model=DealerDemandAck)
async def submit_demand_endpoint(demand: DealerDemandIn) -> DealerDemandAck:
    """Dealer submits a new demand. Returns an order_id immediately;
    use POST /api/pipeline/start to actually run it (or POST /demand/run for synchronous)."""
    dealer = await repositories.get_dealer(demand.dealer_id)
    if not dealer:
        raise HTTPException(status_code=404, detail=f"Unknown dealer {demand.dealer_id}")
    model = await repositories.get_model(demand.model_code)
    if not model:
        raise HTTPException(status_code=404, detail=f"Unknown model {demand.model_code}")

    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"
    await repositories.insert_order({
        "order_id": order_id,
        "dealer_id": demand.dealer_id,
        "model_code": demand.model_code,
        "color": demand.color,
        "customer_name": demand.customer_name,
        "priority": demand.priority,
        "order_type": demand.order_type,
        "created_at": datetime.utcnow(),
    })
    return DealerDemandAck(
        order_id=order_id,
        accepted=True,
        message=f"Demand received for {demand.model_code} ({demand.color}). Use /api/pipeline/start with order_id={order_id}.",
    )


@router.post("/demand/run")
async def submit_demand_and_run(demand: DealerDemandIn) -> dict:
    """Submit a demand, determine the path, then kick off the rest in the background.

    Returns IMMEDIATELY after the path is decided + initial dealer message is sent —
    the rest of the pipeline runs asynchronously and emits dealer messages as it
    progresses. The UI's polling loop picks them up live.
    """
    dealer = await repositories.get_dealer(demand.dealer_id)
    if not dealer:
        raise HTTPException(status_code=404, detail=f"Unknown dealer {demand.dealer_id}")
    order = await submit_demand(demand.model_dump())
    return await start_pipeline_async(order["order_id"])


@router.post("/demand/run-sync")
async def submit_demand_and_run_sync(demand: DealerDemandIn) -> dict:
    """Legacy synchronous endpoint — blocks until the pipeline completes."""
    dealer = await repositories.get_dealer(demand.dealer_id)
    if not dealer:
        raise HTTPException(status_code=404, detail=f"Unknown dealer {demand.dealer_id}")
    return await submit_and_run(demand.model_dump())


class BurstIn(BaseModel):
    count: int = 5


@router.post("/demand/burst")
async def submit_burst(payload: BurstIn) -> dict:
    """Submit N random demands at once. Each one routes independently and runs
    in the background. Use this to load-test the pipeline / see many concurrent VINs."""
    import random
    MODELS = ["NEXON-XZP-D", "NEXON-EV-MLR", "HARRIER-XZAP-DK", "PUNCH-CRP-AMT", "TIAGO-XZP-CNG"]
    COLORS = ["Daytona Grey", "Pristine White", "Flame Red", "Atlas Black", "Tropical Mist", "Fearless Purple"]
    DEALERS = ["BLR-042", "HYD-018", "MUM-091", "DEL-055", "CHN-033", "PUN-027"]
    CUSTOMERS = ["Rahul Sharma", "Priya Iyer", "Amit Patel", "Neha Singh", "Vikram Reddy",
                 "Ananya Joshi", "Karthik Rao", "Meera Kapoor", "Arjun Nair", "Divya Menon"]

    count = max(1, min(20, int(payload.count)))
    started: list[dict] = []
    for _ in range(count):
        d = {
            "model_code": random.choice(MODELS),
            "color": random.choice(COLORS),
            "dealer_id": random.choice(DEALERS),
            "customer_name": random.choice(CUSTOMERS),
        }
        try:
            order = await submit_demand(d)
            result = await start_pipeline_async(order["order_id"])
            started.append({
                "order_id": result["order_id"],
                "vin": result.get("vin"),
                "path": result.get("path"),
                "demand": d,
            })
        except Exception as e:
            started.append({"error": str(e), "demand": d})

    return {"requested": count, "started": started}


@router.get("/status/{vin}")
async def dealer_status(vin: str) -> dict:
    status = await get_status(vin)
    if not status:
        raise HTTPException(status_code=404, detail=f"VIN {vin} not found")
    return status


@router.get("/messages/{dealer_id}")
async def dealer_messages(dealer_id: str, vin: Optional[str] = None) -> dict:
    messages = await repositories.list_dealer_messages(dealer_id=dealer_id, vin=vin)
    return {"dealer_id": dealer_id, "count": len(messages), "messages": messages}


class ReceiptIn(BaseModel):
    dealer_id: str
    condition: str = "ok"
    note: Optional[str] = None


@router.post("/receipt/{vin}")
async def dealer_confirm_receipt(vin: str, payload: ReceiptIn) -> dict:
    """Dealer confirms receipt at their stockyard. TERMINAL — the Factory's job ends here."""
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        raise HTTPException(status_code=404, detail=f"VIN {vin} not found")
    if vehicle["dealer_id"] != payload.dealer_id:
        raise HTTPException(status_code=400, detail="Dealer mismatch on receipt confirmation")

    received_at = datetime.utcnow()
    await repositories.update_vehicle_stage(
        vin, VehicleStage.DEALER_RECEIVED.value, receipt_date=received_at
    )
    msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": payload.dealer_id,
        "vin": vin,
        "stage": VehicleStage.DEALER_RECEIVED.value,
        "message": f"Receipt confirmed by dealer ({payload.condition}). Factory pipeline complete.",
        "direction": "from_dealer",
        "timestamp": received_at.isoformat(),
    }
    await repositories.insert_dealer_message(msg)
    await message_bus.publish(msg)
    return {
        "vin": vin,
        "agent2_complete": True,
        "received_at": received_at.isoformat(),
        "condition": payload.condition,
        "message": "Vehicle handed off to the Dealer agent (PDI, finance, RTO, customer delivery).",
    }
