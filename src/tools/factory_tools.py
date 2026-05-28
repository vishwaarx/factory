"""Factory tools: BOM explosion, Tier 1 call-offs, ACK handling, schedule lock, shop floor run.

Hard rule: these tools only ever interact with Tier 1 suppliers. Tier 2 / Tier 3 are
managed internally by Tier 1 and are not visible to the Factory.
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta

from claude_agent_sdk import tool

from src.db import repositories
from src.integrations import t1_client
from src.tools.dealer_tools import _envelope

# Each model has its own production time (days from schedule lock → paint complete)
# and a display name we use in dealer-facing messages.
_MODEL_PROFILE = {
    "NEXON-XZP-D":     {"display": "Nexon XZ+ Diesel",     "build_days": 8,  "complexity": "standard",              "category": "SUV"},
    "NEXON-EV-MLR":    {"display": "Nexon EV Max LR",      "build_days": 12, "complexity": "EV battery integration", "category": "EV SUV"},
    "HARRIER-XZAP-DK": {"display": "Harrier XZA+ Dark",    "build_days": 14, "complexity": "premium trim",          "category": "Premium SUV"},
    "PUNCH-CRP-AMT":   {"display": "Punch Creative+ AMT",  "build_days": 7,  "complexity": "standard",              "category": "Compact SUV"},
    "TIAGO-XZP-CNG":   {"display": "Tiago XZ+ CNG",        "build_days": 9,  "complexity": "CNG kit",               "category": "Hatchback"},
}


def _profile(model_code: str) -> dict:
    return _MODEL_PROFILE.get(model_code, {"display": model_code, "build_days": 10, "complexity": "standard"})


@tool(
    "explode_bom",
    "Explode the Bill of Materials for a vehicle and net against on-hand + in-transit inventory. Returns the Tier 1 parts that still need to be ordered.",
    {"vin": str, "model_code": str},
)
async def explode_bom(args: dict) -> dict:
    vin = args["vin"]
    model_code = args["model_code"]
    bom = await repositories.get_bom(model_code)
    if not bom:
        return _envelope(
            data={"vin": vin, "model_code": model_code, "parts": [], "error": "BOM not found"},
            logs=[f"BOM not found for {model_code}"],
        )

    vehicle = await repositories.get_vehicle(vin)
    plant = (vehicle or {}).get("plant") or "Sanand"

    parts_needed: list[dict] = []
    for line in bom:
        inv = await repositories.get_inventory(line["part_number"], plant)
        available = inv["on_hand_qty"] + inv["in_transit_qty"]
        gross = line["qty_per_vehicle"]
        net = max(0, gross - available)
        parts_needed.append({
            "part_number": line["part_number"],
            "part_name": line["part_name"],
            "supplier_id": line["supplier_id"],
            "supplier_name": line["supplier_name"],
            "blanket_po": line["blanket_po"],
            "qty_per_vehicle": gross,
            "available_qty": available,
            "net_qty": net,
            "sla_hours": line["sla_hours"],
        })

    shortages = sum(1 for p in parts_needed if p["net_qty"] > 0)
    await repositories.insert_log(vin, "factory_bom", "factory",
                                  f"BOM exploded: {len(parts_needed)} parts, {shortages} shortages")
    return _envelope(
        data={"vin": vin, "plant": plant, "parts": parts_needed, "shortages": shortages},
        state_update={"stage": "factory_bom"},
        logs=[f"BOM exploded for {vin} ({model_code}): {len(parts_needed)} lines, {shortages} require call-offs"],
    )


@tool(
    "send_calloff",
    "Send call-offs to Tier 1 suppliers for the listed parts. parts is a list of {supplier_id, supplier_name, blanket_po, part_number, part_name, net_qty, sla_hours}.",
    {"vin": str, "parts": list, "plant": str},
)
async def send_calloff(args: dict) -> dict:
    """Send call-offs to Tier 1.

    Tries the real T1 agent service first (http://localhost:9001). If T1 is
    reachable, the returned SubAssemblyReport drives the call-off rows. If T1
    is down or errors out, we fall back to the simulated path so the demo
    continues without interruption.
    """
    vin = args["vin"]
    plant = args.get("plant", "Sanand")
    parts: list[dict] = args["parts"]

    # ── Try the real T1 agent first ─────────────────────────────────────────
    vehicle = await repositories.get_vehicle(vin)
    model_code = (vehicle or {}).get("model_code", "")
    profile = _profile(model_code) if "_profile" in globals() else _MODEL_PROFILE.get(model_code, {})
    vehicle_type = (profile.get("category") if profile else None) or model_code or "Vehicle"
    deadline = (datetime.utcnow() + timedelta(days=profile.get("build_days", 10) if profile else 10)).strftime("%Y-%m-%d")
    t1_report = await t1_client.build(
        order_id=(vehicle or {}).get("order_id", vin),
        vehicle_type=vehicle_type,
        quantity=1,
        deadline=deadline,
    )

    if t1_report and isinstance(t1_report.get("callofs"), list) and t1_report["callofs"]:
        return await _send_calloff_from_t1(vin, plant, t1_report)

    # ── Fallback: simulated per-supplier call-off based on local BOM ─────────
    return await _send_calloff_simulated(vin, plant, parts)


async def _send_calloff_from_t1(vin: str, plant: str, report: dict) -> dict:
    """Persist call-offs derived from a real T1 SubAssemblyReport."""
    calloffs: list[dict] = []
    for co in report["callofs"]:
        # Mark T1-driven call-offs as already confirmed since T1 ran them through
        # its own T3 → T2 → T1 graph and produced a valid report.
        calloff = {
            "calloff_id": f"CO-{uuid.uuid4().hex[:8].upper()}",
            "blanket_po": f"BPO-T1-{co.get('tier', '1')}",
            "supplier_id": co["supplier_id"],
            "supplier_name": co["supplier_name"],
            "vin": vin,
            "items": co.get("items") or [],
            "required_by": (datetime.utcnow() + timedelta(hours=24)).isoformat(),
            "delivery_dock": f"DOCK-{plant[:3].upper()}-01",
            "plant": plant,
            "status": "confirmed",
        }
        await repositories.insert_calloff(calloff)
        calloffs.append(calloff)

    summary = report.get("agent2_summary", {})
    await repositories.insert_log(
        vin, "factory_calloff", "factory",
        f"T1 service confirmed {len(calloffs)} supplier call-offs — total ₹{summary.get('total_cost_inr', 0):,.0f}"
    )
    return _envelope(
        data={
            "vin": vin,
            "calloffs": calloffs,
            "count": len(calloffs),
            "source": "t1_agent",
            "t1_report": {
                "total_cost_inr": report.get("total_cost_inr"),
                "total_time_hours": report.get("total_time_hours"),
                "t1_modules": (report.get("t1_result") or {}).get("modules"),
                "t1_reasoning": (report.get("t1_result") or {}).get("reasoning"),
            },
        },
        state_update={"stage": "factory_calloff"},
        logs=[
            f"T1 agent built modules for {vin} — {len(calloffs)} supplier call-offs returned",
            f"T1 reasoning: {(report.get('t1_result') or {}).get('reasoning', '')[:160]}",
        ],
    )


async def _send_calloff_simulated(vin: str, plant: str, parts: list[dict]) -> dict:
    """Fallback: group local BOM parts by supplier and persist simulated call-offs.

    Used when the T1 service is unreachable. Behaviour matches the original
    pre-integration code so the pipeline keeps working in isolation.
    """
    by_supplier: dict[str, list[dict]] = {}
    for p in parts:
        if p.get("net_qty", 0) <= 0:
            continue
        by_supplier.setdefault(p["supplier_id"], []).append(p)

    calloffs: list[dict] = []
    for supplier_id, group in by_supplier.items():
        sla = max(g.get("sla_hours", 24) for g in group)
        calloff = {
            "calloff_id": f"CO-{uuid.uuid4().hex[:8].upper()}",
            "blanket_po": group[0].get("blanket_po", "BPO-DEFAULT"),
            "supplier_id": supplier_id,
            "supplier_name": group[0].get("supplier_name", supplier_id),
            "vin": vin,
            "items": [
                {"part_number": p["part_number"], "part_name": p["part_name"], "qty": p["net_qty"]}
                for p in group
            ],
            "required_by": (datetime.utcnow() + timedelta(hours=sla)).isoformat(),
            "delivery_dock": f"DOCK-{plant[:3].upper()}-01",
            "plant": plant,
            "status": "sent",
        }
        await repositories.insert_calloff(calloff)
        calloffs.append(calloff)

    await repositories.insert_log(
        vin, "factory_calloff", "factory",
        f"{len(calloffs)} call-off(s) sent to Tier 1 suppliers (T1 service unreachable — local sim)"
    )
    return _envelope(
        data={"vin": vin, "calloffs": calloffs, "count": len(calloffs), "source": "simulated"},
        state_update={"stage": "factory_calloff"},
        logs=[f"Sent {len(calloffs)} call-off(s) to Tier 1 for {vin} (simulated — T1 offline)"],
    )


@tool(
    "receive_tier1_ack",
    "Receive and process Tier 1 supplier acknowledgements for all open call-offs of a VIN. Decides whether to proceed (all confirmed) or escalate (any partial/reject).",
    {"vin": str},
)
async def receive_tier1_ack(args: dict) -> dict:
    vin = args["vin"]
    calloffs = await repositories.list_calloffs(vin=vin)
    if not calloffs:
        return _envelope(
            data={"vin": vin, "all_confirmed": False, "acks": [], "reason": "no_calloffs"},
            logs=[f"No call-offs found for {vin}"],
        )

    acks: list[dict] = []
    all_confirmed = True
    escalations: list[str] = []
    for c in calloffs:
        # Simulate Tier 1 response: 85% confirm, 10% partial, 5% reject.
        roll = random.random()
        if roll < 0.85:
            status = "confirmed"
            committed = sum(item["qty"] for item in c["items"])
            reason = None
        elif roll < 0.95:
            status = "partial"
            committed = max(1, sum(item["qty"] for item in c["items"]) // 2)
            reason = "capacity_constrained"
            all_confirmed = False
            escalations.append(f"P2:{c['supplier_id']} partial fulfilment")
        else:
            status = "cannot_fulfill"
            committed = 0
            reason = "raw_material_shortage"
            all_confirmed = False
            escalations.append(f"P1:{c['supplier_id']} cannot fulfil (line stop risk)")
        await repositories.update_calloff_status(c["calloff_id"], status)
        acks.append({
            "calloff_id": c["calloff_id"],
            "supplier_id": c["supplier_id"],
            "status": status,
            "committed_qty": committed,
            "reason": reason,
        })

    await repositories.insert_log(
        vin, "factory_tier1_ack", "factory",
        f"Tier 1 ACK: {sum(1 for a in acks if a['status'] == 'confirmed')}/{len(acks)} confirmed"
    )
    return _envelope(
        data={"vin": vin, "acks": acks, "all_confirmed": all_confirmed, "escalations": escalations},
        state_update={"stage": "factory_tier1_ack"},
        logs=[f"Tier 1 ACK for {vin}: {len(acks)} responses, all_confirmed={all_confirmed}"]
              + [f"Escalation: {e}" for e in escalations],
    )


@tool(
    "lock_schedule",
    "Lock the production schedule for a VIN, compute a model-aware ETA, and notify the dealer with VIN + ETA.",
    {"vin": str},
)
async def lock_schedule(args: dict) -> dict:
    vin = args["vin"]
    vehicle = await repositories.get_vehicle(vin)
    dealer_id = (vehicle or {}).get("dealer_id", "UNKNOWN")
    model_code = (vehicle or {}).get("model_code", "")
    color = (vehicle or {}).get("color", "")
    plant = (vehicle or {}).get("plant") or "Sanand"
    profile = _profile(model_code)

    # ETA based on model build days + a little jitter
    build_days = profile["build_days"] + random.choice([-1, 0, 0, 1, 1])
    eta = datetime.utcnow() + timedelta(days=build_days)
    production_date = datetime.utcnow() + timedelta(hours=random.randint(2, 6))

    await repositories.update_vehicle_stage(
        vin, "factory_schedule", eta=eta, production_date=production_date
    )
    await repositories.insert_log(
        vin, "factory_schedule", "factory",
        f"Schedule locked. {profile['display']} at {plant}, build {build_days}d, ETA {eta.isoformat()}"
    )

    dealer_msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": dealer_id,
        "vin": vin,
        "stage": "factory_schedule",
        "message": (
            f"VIN {vin} allocated for your {profile['display']} ({color}). "
            f"Schedule locked at {plant} — {build_days}-day build ({profile['complexity']}). "
            f"ETA {eta.strftime('%a %d %b')}."
        ),
        "direction": "to_dealer",
        "timestamp": datetime.utcnow().isoformat(),
    }
    await repositories.insert_dealer_message(dealer_msg)

    return _envelope(
        data={"vin": vin, "eta": eta.isoformat(), "production_date": production_date.isoformat(),
              "build_days": build_days, "plant": plant, "locked": True},
        state_update={"stage": "factory_schedule", "eta": eta.isoformat()},
        logs=[f"Schedule locked for {vin} ({profile['display']}) at {plant}; ETA in {build_days}d; dealer {dealer_id} notified"],
        dealer_messages=[dealer_msg],
    )


@tool(
    "run_production",
    "Run shop floor: Press → Weld → Paint. Returns when paint is complete and the body-in-white is ready for subassembly.",
    {"vin": str},
)
async def run_production(args: dict) -> dict:
    vin = args["vin"]
    stages = [("press", "stamped"), ("weld", "body welded"), ("paint", "paint complete")]
    events = []
    for stage, note in stages:
        events.append({
            "stage": stage,
            "completed_at": datetime.utcnow().isoformat(),
            "note": note,
        })
        await repositories.insert_log(vin, f"factory_production:{stage}", "factory", note)

    await repositories.update_vehicle_stage(vin, "factory_production")
    return _envelope(
        data={"vin": vin, "stages": events, "ready_for_subassembly": True},
        state_update={"stage": "factory_production"},
        logs=[f"Production complete for {vin}: press → weld → paint OK"],
    )
