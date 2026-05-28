"""Vehicle state machine.

Maps each VehicleStage to the next stage, the tool that produces the transition,
and the sub-agent that owns it. DEALER_RECEIVED is terminal.
"""

from __future__ import annotations

from typing import TypedDict

from src.models.vehicle import VehicleStage


class Transition(TypedDict):
    next: VehicleStage
    tool: str
    agent: str


TRANSITIONS: dict[VehicleStage, Transition] = {
    VehicleStage.IDLE:                 {"next": VehicleStage.INVENTORY_CHECK,     "tool": "check_finished_inventory", "agent": "orchestrator"},
    VehicleStage.INVENTORY_CHECK:      {"next": VehicleStage.WIP_CHECK,           "tool": "check_wip_inventory",      "agent": "orchestrator"},
    VehicleStage.WIP_CHECK:            {"next": VehicleStage.SUPPLY_CHAIN_CHECK,  "tool": "check_supply_chain_depth", "agent": "orchestrator"},
    VehicleStage.SUPPLY_CHAIN_CHECK:   {"next": VehicleStage.DEMAND_INTAKE,       "tool": "classify_demand",          "agent": "orchestrator"},
    VehicleStage.DEMAND_INTAKE:        {"next": VehicleStage.FACTORY_BOM,         "tool": "explode_bom",       "agent": "factory"},
    VehicleStage.FACTORY_BOM:          {"next": VehicleStage.FACTORY_CALLOFF,     "tool": "send_calloff",      "agent": "factory"},
    VehicleStage.FACTORY_CALLOFF:      {"next": VehicleStage.FACTORY_TIER1_ACK,   "tool": "receive_tier1_ack", "agent": "factory"},
    VehicleStage.FACTORY_TIER1_ACK:    {"next": VehicleStage.FACTORY_SCHEDULE,    "tool": "lock_schedule",     "agent": "factory"},
    VehicleStage.FACTORY_SCHEDULE:     {"next": VehicleStage.FACTORY_PRODUCTION,  "tool": "run_production",    "agent": "factory"},
    VehicleStage.FACTORY_PRODUCTION:   {"next": VehicleStage.SUBASSEMBLY_TRIM,    "tool": "run_trim_line",     "agent": "subassembly"},
    VehicleStage.SUBASSEMBLY_TRIM:     {"next": VehicleStage.SUBASSEMBLY_CHASSIS, "tool": "run_chassis_line",  "agent": "subassembly"},
    VehicleStage.SUBASSEMBLY_CHASSIS:  {"next": VehicleStage.SUBASSEMBLY_FINAL,   "tool": "run_final_line",    "agent": "subassembly"},
    VehicleStage.SUBASSEMBLY_FINAL:    {"next": VehicleStage.SUBASSEMBLY_TESTING, "tool": "run_quality_gate",  "agent": "subassembly"},
    VehicleStage.SUBASSEMBLY_TESTING:  {"next": VehicleStage.DISPATCH_ALLOCATE,   "tool": "allocate_vehicle",  "agent": "dispatch"},
    VehicleStage.DISPATCH_ALLOCATE:    {"next": VehicleStage.DISPATCH_LOGISTICS,  "tool": "plan_logistics",    "agent": "dispatch"},
    VehicleStage.DISPATCH_LOGISTICS:   {"next": VehicleStage.DISPATCH_TRANSIT,    "tool": "track_transit",     "agent": "dispatch"},
    VehicleStage.DISPATCH_TRANSIT:     {"next": VehicleStage.DEALER_RECEIVED,     "tool": "confirm_receipt",   "agent": "dispatch"},
    # DEALER_RECEIVED is terminal — the Factory ends here. No transition out.
}

TERMINAL_STAGE = VehicleStage.DEALER_RECEIVED
TERMINAL_STAGES = {VehicleStage.DEALER_RECEIVED, VehicleStage.BLOCKED_SUPPLY_SHORTAGE}


def is_terminal(stage: VehicleStage) -> bool:
    return stage in TERMINAL_STAGES


def next_stage(stage: VehicleStage) -> VehicleStage | None:
    """Return the next stage in the pipeline, or None if terminal."""
    t = TRANSITIONS.get(stage)
    return t["next"] if t else None


def advance_stage(stage: VehicleStage) -> VehicleStage:
    """Return the next stage. Raises if already terminal."""
    if is_terminal(stage):
        raise ValueError(f"Cannot advance past terminal stage {stage}")
    nxt = next_stage(stage)
    if nxt is None:
        raise ValueError(f"No transition from {stage}")
    return nxt


def agent_for(stage: VehicleStage) -> str | None:
    t = TRANSITIONS.get(stage)
    return t["agent"] if t else None


def tool_for(stage: VehicleStage) -> str | None:
    t = TRANSITIONS.get(stage)
    return t["tool"] if t else None
