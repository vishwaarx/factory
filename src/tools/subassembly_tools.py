"""Subassembly tools: Trim → Chassis → Final → QC."""

from __future__ import annotations

import random
import uuid
from datetime import datetime

from claude_agent_sdk import tool

from src.db import repositories
from src.tools.dealer_tools import _envelope

_DEFECT_POOL = [
    ("PAINT-FINISH-MINOR",   "minor paint blemish on tailgate",      "minor",    "paint booth dust deposit"),
    ("PAINT-DRIP-MINOR",     "paint run on left rear quarter",        "minor",    "spray gun nozzle pressure"),
    ("ELEC-WIRING-MAJOR",    "wiring harness short on RH side",       "major",    "wiring harness installation"),
    ("HVAC-LEAK-MAJOR",      "HVAC coolant leak at evaporator",       "major",    "HVAC line crimping"),
    ("BRAKE-PEDAL-MINOR",    "brake pedal travel out of spec",        "minor",    "master cylinder bleed"),
    ("ALIGN-CAMBER-MINOR",   "front camber 0.4° beyond tolerance",    "minor",    "suspension torque sequence"),
    ("INTERIOR-TRIM-MINOR",  "dashboard trim panel gap",              "minor",    "trim line clip torque"),
]

_MODEL_DISPLAY = {
    "NEXON-XZP-D": "Nexon XZ+ Diesel",  "NEXON-EV-MLR": "Nexon EV Max LR",
    "HARRIER-XZAP-DK": "Harrier XZA+ Dark", "PUNCH-CRP-AMT": "Punch Creative+ AMT",
    "TIAGO-XZP-CNG": "Tiago XZ+ CNG",
}


def _display(model_code: str) -> str:
    return _MODEL_DISPLAY.get(model_code, model_code)


@tool(
    "run_trim_line",
    "Run the trim station: install interior trim, dashboards, harness. Verifies component readiness before starting.",
    {"vin": str},
)
async def run_trim_line(args: dict) -> dict:
    vin = args["vin"]
    await repositories.update_vehicle_stage(vin, "subassembly_trim")
    await repositories.insert_log(vin, "subassembly_trim", "subassembly", "Trim line complete")
    return _envelope(
        data={"vin": vin, "station": "trim", "components_ready": True},
        state_update={"stage": "subassembly_trim"},
        logs=[f"Trim line complete for {vin}"],
    )


@tool(
    "run_chassis_line",
    "Run the chassis station: marry engine, transmission, suspension to body.",
    {"vin": str},
)
async def run_chassis_line(args: dict) -> dict:
    vin = args["vin"]
    await repositories.update_vehicle_stage(vin, "subassembly_chassis")
    await repositories.insert_log(vin, "subassembly_chassis", "subassembly", "Chassis line complete")
    return _envelope(
        data={"vin": vin, "station": "chassis", "components_ready": True},
        state_update={"stage": "subassembly_chassis"},
        logs=[f"Chassis line complete for {vin}"],
    )


@tool(
    "run_final_line",
    "Run the final station: fluids, wheels, calibration, final inspection prep.",
    {"vin": str},
)
async def run_final_line(args: dict) -> dict:
    vin = args["vin"]
    await repositories.update_vehicle_stage(vin, "subassembly_final")
    await repositories.insert_log(vin, "subassembly_final", "subassembly", "Final line complete")
    return _envelope(
        data={"vin": vin, "station": "final", "components_ready": True},
        state_update={"stage": "subassembly_final"},
        logs=[f"Final line complete for {vin}"],
    )


@tool(
    "run_quality_gate",
    "Run the testing / quality gate. Returns pass / fail / rework. On fail, root cause is logged and dealer notified of potential ETA slip.",
    {"vin": str},
)
async def run_quality_gate(args: dict) -> dict:
    vin = args["vin"]
    vehicle = await repositories.get_vehicle(vin)
    dealer_id = (vehicle or {}).get("dealer_id", "UNKNOWN")

    # 92% pass, 6% rework, 2% fail — and when not pass, pick a varied defect from the pool
    roll = random.random()
    if roll < 0.92:
        status, defects, root_cause = "pass", [], None
    else:
        minor_pool = [d for d in _DEFECT_POOL if d[2] == "minor"]
        major_pool = [d for d in _DEFECT_POOL if d[2] == "major"]
        if roll < 0.98:
            status = "rework"
            code, desc, sev, cause = random.choice(minor_pool)
        else:
            status = "fail"
            code, desc, sev, cause = random.choice(major_pool)
        defects = [{"code": code, "description": desc, "severity": sev}]
        root_cause = cause

    await repositories.update_vehicle_stage(vin, "subassembly_testing", quality_status=status)
    await repositories.insert_log(
        vin, "subassembly_testing", "subassembly",
        f"Quality gate {status}" + (f": {root_cause}" if root_cause else "")
    )

    dealer_messages: list[dict] = []
    model_label = _display((vehicle or {}).get("model_code", ""))
    if status != "pass":
        defect_desc = defects[0]["description"] if defects else "QC anomaly"
        msg = {
            "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
            "dealer_id": dealer_id,
            "vin": vin,
            "stage": "subassembly_testing",
            "message": (
                f"{model_label} VIN {vin} held at QC — {status} ({defect_desc}). "
                f"Root cause: {root_cause}. Rework in progress; ETA may slip by 1–2 days."
            ),
            "direction": "to_dealer",
            "timestamp": datetime.utcnow().isoformat(),
        }
        await repositories.insert_dealer_message(msg)
        dealer_messages.append(msg)

    return _envelope(
        data={"vin": vin, "status": status, "defects": defects, "root_cause": root_cause},
        state_update={"stage": "subassembly_testing", "quality_status": status},
        logs=[f"QC result for {vin}: {status}" + (f" ({root_cause})" if root_cause else "")],
        dealer_messages=dealer_messages,
    )
