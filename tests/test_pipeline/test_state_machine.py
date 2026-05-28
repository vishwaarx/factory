"""Tests for the VehicleStage state machine."""

from __future__ import annotations

import pytest

from src.models.vehicle import VehicleStage
from src.pipeline.state_machine import (
    TRANSITIONS,
    advance_stage,
    agent_for,
    is_terminal,
    next_stage,
)


def test_terminal_is_dealer_received():
    assert is_terminal(VehicleStage.DEALER_RECEIVED) is True
    assert is_terminal(VehicleStage.FACTORY_BOM) is False


def test_no_transition_past_terminal():
    with pytest.raises(ValueError):
        advance_stage(VehicleStage.DEALER_RECEIVED)


def test_full_chain_reaches_terminal():
    stage = VehicleStage.IDLE
    visited = [stage]
    while not is_terminal(stage):
        stage = advance_stage(stage)
        visited.append(stage)
        assert len(visited) < 25, "state machine looped"
    assert visited[-1] == VehicleStage.DEALER_RECEIVED
    # Confirms we never accidentally introduce a 'delivered' stage
    assert all(s != "delivered" for s in visited)


def test_agent_ownership():
    assert agent_for(VehicleStage.FACTORY_BOM) == "factory"
    assert agent_for(VehicleStage.SUBASSEMBLY_TRIM) == "subassembly"
    assert agent_for(VehicleStage.DISPATCH_TRANSIT) == "dispatch"


def test_every_non_terminal_stage_has_transition():
    from src.pipeline.state_machine import is_terminal
    for stage in VehicleStage:
        if is_terminal(stage):
            continue
        assert next_stage(stage) is not None, f"{stage} has no transition"


def test_blocked_supply_shortage_is_terminal():
    assert is_terminal(VehicleStage.BLOCKED_SUPPLY_SHORTAGE) is True
    with pytest.raises(ValueError):
        advance_stage(VehicleStage.BLOCKED_SUPPLY_SHORTAGE)


def test_transitions_form_a_dag_to_terminal():
    # No stage should ever step backwards
    order = list(VehicleStage)
    for src, t in TRANSITIONS.items():
        assert order.index(t["next"]) > order.index(src), f"{src} -> {t['next']} goes backwards"
