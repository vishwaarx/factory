"""Dispatch tools: allocation, logistics, transit tracking, dealer receipt (terminal).

Each tool produces context-aware output:
- plan_logistics picks transporter + transit days from a real plant->city route table.
- track_transit emits a varied waypoint along that route.
- confirm_receipt is the TERMINAL TOOL — after this, the Factory pipeline is done.
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta

from claude_agent_sdk import tool

from src.db import repositories
from src.tools.dealer_tools import _envelope


# Real distances + lead times between plants and dealer cities (approximate, road).
# Each route also picks a preferred transporter with a strong tendency.
_ROUTES: dict[tuple[str, str], dict] = {
    ("Sanand",   "Bangalore"): {"distance_km": 1610, "transit_days": 3, "preferred": "TCI Express",
                                "waypoints": ["Ahmedabad", "Mumbai", "Pune", "Belgaum", "Tumkur", "Bangalore"]},
    ("Sanand",   "Hyderabad"): {"distance_km": 1300, "transit_days": 2, "preferred": "Gati Logistics",
                                "waypoints": ["Ahmedabad", "Indore", "Nagpur", "Hyderabad"]},
    ("Sanand",   "Mumbai"):    {"distance_km": 530,  "transit_days": 1, "preferred": "VRL Logistics",
                                "waypoints": ["Ahmedabad", "Vadodara", "Surat", "Mumbai"]},
    ("Sanand",   "Delhi"):     {"distance_km": 950,  "transit_days": 2, "preferred": "TCI Express",
                                "waypoints": ["Ahmedabad", "Udaipur", "Jaipur", "Delhi"]},
    ("Sanand",   "Chennai"):   {"distance_km": 2050, "transit_days": 4, "preferred": "Mahindra Logistics",
                                "waypoints": ["Ahmedabad", "Mumbai", "Pune", "Hyderabad", "Bangalore", "Chennai"]},
    ("Sanand",   "Pune"):      {"distance_km": 660,  "transit_days": 1, "preferred": "VRL Logistics",
                                "waypoints": ["Ahmedabad", "Surat", "Nashik", "Pune"]},

    ("Pune",     "Bangalore"): {"distance_km": 840,  "transit_days": 2, "preferred": "VRL Logistics",
                                "waypoints": ["Pune", "Kolhapur", "Belgaum", "Tumkur", "Bangalore"]},
    ("Pune",     "Hyderabad"): {"distance_km": 560,  "transit_days": 1, "preferred": "Gati Logistics",
                                "waypoints": ["Pune", "Solapur", "Hyderabad"]},
    ("Pune",     "Mumbai"):    {"distance_km": 150,  "transit_days": 1, "preferred": "Mahindra Logistics",
                                "waypoints": ["Pune", "Lonavla", "Mumbai"]},
    ("Pune",     "Delhi"):     {"distance_km": 1420, "transit_days": 3, "preferred": "TCI Express",
                                "waypoints": ["Pune", "Mumbai", "Vadodara", "Udaipur", "Jaipur", "Delhi"]},
    ("Pune",     "Chennai"):   {"distance_km": 1200, "transit_days": 2, "preferred": "Mahindra Logistics",
                                "waypoints": ["Pune", "Hyderabad", "Bangalore", "Chennai"]},
    ("Pune",     "Pune"):      {"distance_km": 12,   "transit_days": 1, "preferred": "Mahindra Logistics",
                                "waypoints": ["Pune plant", "Pune stockyard"]},
}

_FALLBACK_ROUTE = {"distance_km": 1000, "transit_days": 2, "preferred": "TCI Express",
                   "waypoints": ["origin hub", "transit hub", "destination"]}

_ALTERNATIVE_TRANSPORTERS = ["TCI Express", "Gati Logistics", "VRL Logistics", "Mahindra Logistics", "Safexpress"]

_MODEL_DISPLAY = {
    "NEXON-XZP-D":     "Nexon XZ+ Diesel",
    "NEXON-EV-MLR":    "Nexon EV Max LR",
    "HARRIER-XZAP-DK": "Harrier XZA+ Dark",
    "PUNCH-CRP-AMT":   "Punch Creative+ AMT",
    "TIAGO-XZP-CNG":   "Tiago XZ+ CNG",
}


def _display(model_code: str) -> str:
    return _MODEL_DISPLAY.get(model_code, model_code)


def _route_for(plant: str, dealer_city: str) -> dict:
    return _ROUTES.get((plant, dealer_city), _FALLBACK_ROUTE)


def _pick_transporter(route: dict) -> str:
    # Strongly prefer the route's preferred carrier (85%), otherwise pick another.
    if random.random() < 0.85:
        return route["preferred"]
    alternatives = [t for t in _ALTERNATIVE_TRANSPORTERS if t != route["preferred"]]
    return random.choice(alternatives) if alternatives else route["preferred"]


@tool(
    "allocate_vehicle",
    "Allocate a completed, QC-cleared vehicle to its destination dealer. Priority: confirmed orders > forecast orders > safety stock.",
    {"vin": str},
)
async def allocate_vehicle(args: dict) -> dict:
    vin = args["vin"]
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        return _envelope(data={"vin": vin, "error": "vehicle_not_found"},
                         logs=[f"Vehicle {vin} not found for allocation"])

    order = await repositories.get_order(vehicle["order_id"])
    priority = (order or {}).get("priority", "P2")
    order_type = (order or {}).get("order_type", "confirmed")
    model_label = _display(vehicle["model_code"])

    await repositories.update_vehicle_stage(vin, "dispatch_allocate")
    await repositories.insert_log(
        vin, "dispatch_allocate", "dispatch",
        f"Allocated {model_label} to dealer {vehicle['dealer_id']} (priority={priority}, order_type={order_type})"
    )
    return _envelope(
        data={"vin": vin, "dealer_id": vehicle["dealer_id"], "priority": priority,
              "rationale": f"{order_type} order — {model_label}"},
        state_update={"stage": "dispatch_allocate"},
        logs=[f"{vin} ({model_label}) allocated to {vehicle['dealer_id']} ({priority}, {order_type})"],
    )


@tool(
    "plan_logistics",
    "Plan logistics: pick a transporter on the actual plant->city route, compute distance + transit days, and send transporter + ETA to the dealer.",
    {"vin": str},
)
async def plan_logistics(args: dict) -> dict:
    vin = args["vin"]
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        return _envelope(data={"vin": vin, "error": "vehicle_not_found"})

    dealer = await repositories.get_dealer(vehicle["dealer_id"])
    dealer_city = (dealer or {}).get("city", "destination")
    plant = vehicle.get("plant") or "Sanand"
    model_label = _display(vehicle["model_code"])

    route = _route_for(plant, dealer_city)
    transporter = _pick_transporter(route)
    truck_id = f"TRK-{uuid.uuid4().hex[:6].upper()}"
    batch_id = f"BATCH-{uuid.uuid4().hex[:6].upper()}"
    dispatch_date = datetime.utcnow() + timedelta(hours=random.randint(2, 8))
    eta = dispatch_date + timedelta(days=route["transit_days"])

    await repositories.update_vehicle_stage(
        vin, "dispatch_logistics",
        transporter=transporter, truck_id=truck_id,
        dispatch_date=dispatch_date, eta=eta,
    )
    await repositories.insert_log(
        vin, "dispatch_logistics", "dispatch",
        f"Logistics: {transporter} {truck_id}, {plant}→{dealer_city} ({route['distance_km']} km, {route['transit_days']}d)"
    )

    dealer_msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": vehicle["dealer_id"],
        "vin": vin,
        "stage": "dispatch_logistics",
        "message": (
            f"{model_label} ({vehicle['color']}) departing {plant} on {dispatch_date.strftime('%a %d %b')} "
            f"via {transporter} truck {truck_id}. "
            f"{route['distance_km']} km haul to {dealer_city}, {route['transit_days']}-day transit. "
            f"ETA {eta.strftime('%a %d %b')}."
        ),
        "direction": "to_dealer",
        "timestamp": datetime.utcnow().isoformat(),
    }
    await repositories.insert_dealer_message(dealer_msg)

    return _envelope(
        data={"vin": vin, "transporter": transporter, "truck_id": truck_id, "batch_id": batch_id,
              "route": [plant] + route["waypoints"], "distance_km": route["distance_km"],
              "transit_days": route["transit_days"],
              "dispatch_date": dispatch_date.isoformat(), "eta": eta.isoformat()},
        state_update={"stage": "dispatch_logistics", "transporter": transporter,
                      "truck_id": truck_id, "eta": eta.isoformat()},
        logs=[f"Logistics planned for {vin}: {transporter} {truck_id} via {plant}→{dealer_city} ({route['distance_km']}km)"],
        dealer_messages=[dealer_msg],
    )


@tool(
    "track_transit",
    "Track in-transit vehicle: emit a varied waypoint along the route plant->dealer and notify the dealer.",
    {"vin": str},
)
async def track_transit(args: dict) -> dict:
    vin = args["vin"]
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        return _envelope(data={"vin": vin, "error": "vehicle_not_found"})

    dealer = await repositories.get_dealer(vehicle["dealer_id"])
    dealer_city = (dealer or {}).get("city", "destination")
    plant = vehicle.get("plant") or "Sanand"
    model_label = _display(vehicle["model_code"])

    route = _route_for(plant, dealer_city)
    waypoints = route["waypoints"]
    # Pick a waypoint roughly in the middle of the route (skip origin/destination)
    mid = waypoints[1:-1] if len(waypoints) > 2 else waypoints
    location = random.choice(mid) if mid else waypoints[-1]
    transporter = vehicle.get("transporter") or route["preferred"]

    # Occasional small delay color
    if random.random() < 0.12:
        note = "minor delay at toll plaza — back on schedule"
    else:
        note = "running on schedule"

    update = {
        "vin": vin,
        "location": location,
        "status": "in_transit",
        "timestamp": datetime.utcnow().isoformat(),
        "note": note,
    }
    await repositories.update_vehicle_stage(vin, "dispatch_transit")
    await repositories.insert_log(vin, "dispatch_transit", "dispatch",
                                  f"Transit update: {location} ({note})")

    dealer_msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": vehicle["dealer_id"],
        "vin": vin,
        "stage": "dispatch_transit",
        "message": (
            f"{model_label} in transit near {location} with {transporter}. {note.capitalize()}. "
            f"Final leg to {dealer_city}."
        ),
        "direction": "to_dealer",
        "timestamp": datetime.utcnow().isoformat(),
    }
    await repositories.insert_dealer_message(dealer_msg)

    return _envelope(
        data=update,
        state_update={"stage": "dispatch_transit"},
        logs=[f"Transit update sent for {vin}: near {location}"],
        dealer_messages=[dealer_msg],
    )


@tool(
    "confirm_receipt",
    "TERMINAL TOOL: dealer confirms receipt of the vehicle at their stockyard. After this, the Factory's job ends. PDI, customer handover, RTO etc. belong to the Dealer agent.",
    {"vin": str, "condition": str},
)
async def confirm_receipt(args: dict) -> dict:
    vin = args["vin"]
    condition = args.get("condition", "ok")
    vehicle = await repositories.get_vehicle(vin)
    if not vehicle:
        return _envelope(data={"vin": vin, "error": "vehicle_not_found"})

    received_at = datetime.utcnow()
    model_label = _display(vehicle["model_code"])
    dealer = await repositories.get_dealer(vehicle["dealer_id"])
    dealer_name = (dealer or {}).get("name", vehicle["dealer_id"])

    await repositories.update_vehicle_stage(vin, "dealer_received", receipt_date=received_at)
    await repositories.insert_log(
        vin, "dealer_received", "dispatch",
        f"{dealer_name} confirmed receipt of {model_label} (condition={condition}). Factory pipeline done."
    )

    dealer_msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": vehicle["dealer_id"],
        "vin": vin,
        "stage": "dealer_received",
        "message": (
            f"Receipt confirmed for {model_label} ({vehicle['color']}), VIN {vin}, condition {condition}. "
            f"Handing off to the Dealer agent for PDI, finance and customer delivery — our job is done."
        ),
        "direction": "to_dealer",
        "timestamp": received_at.isoformat(),
    }
    await repositories.insert_dealer_message(dealer_msg)

    return _envelope(
        data={"vin": vin, "received_at": received_at.isoformat(), "condition": condition,
              "terminal": True, "agent2_complete": True},
        state_update={"stage": "dealer_received", "receipt_date": received_at.isoformat()},
        logs=[f"TERMINAL: {model_label} {vin} received by {dealer_name}. Factory pipeline complete."],
        dealer_messages=[dealer_msg],
    )
