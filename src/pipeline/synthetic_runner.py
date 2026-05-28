"""Synthetic sub-agent runners.

Calls each sub-agent's tools directly (no Claude API), with a small delay between
stages so dealer messages appear progressively in the UI's polling feed.

Use this when:
- You don't have / don't want to spend on an API key
- You want fast, deterministic pipeline runs for a demo
- You want progressive UI updates instead of one blocking call

Each runner returns the SAME envelope shape as the LLM-driven runners so the
orchestrator can swap between them transparently:
    {
      "vehicle_state":   dict,
      "logs":            list[str],
      "dealer_messages": list[dict],
      "envelopes":       list[dict],
    }
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from src.db import repositories
from src.tools import dispatch_tools, factory_tools, subassembly_tools


def _stage_delay_seconds() -> float:
    ms = int(os.getenv("AGENT2_STAGE_DELAY_MS", "900"))
    return max(0.0, ms / 1000.0)


async def _pause() -> None:
    delay = _stage_delay_seconds()
    if delay > 0:
        await asyncio.sleep(delay)


async def _invoke(tool_obj: Any, args: dict, *, vin: str, agent: str, tool_label: str) -> dict:
    """Call a @tool-decorated function (or its handler) and parse the envelope.

    Also persists a synthetic 'thought' so the UI's Agent thoughts panel shows
    activity in simulation mode too (clearly labeled as scripted, not AI).
    """
    # Pre-call thought
    await repositories.insert_thought(
        vin, agent, "tool_use",
        f"[scripted] calling {tool_label}",
        tool_name=tool_label,
    )
    if hasattr(tool_obj, "handler") and callable(tool_obj.handler):
        raw = await tool_obj.handler(args)
    elif callable(tool_obj):
        raw = await tool_obj(args)
    else:
        raise TypeError(f"Cannot invoke tool object: {tool_obj!r}")
    return json.loads(raw["content"][0]["text"])


def _aggregate(state: dict, envelopes: list[dict]) -> dict:
    merged = dict(state)
    for e in envelopes:
        for k, v in (e.get("state_update") or {}).items():
            merged[k] = v
    return {
        "vehicle_state": merged,
        "logs": [l for e in envelopes for l in (e.get("logs") or [])],
        "dealer_messages": [m for e in envelopes for m in (e.get("dealer_messages") or [])],
        "envelopes": envelopes,
    }


# ------------ Factory ----------------------------------------------------------
async def synthetic_factory(state: dict) -> dict:
    vin = state["vin"]
    envs: list[dict] = []

    bom = await _invoke(factory_tools.explode_bom, {"vin": vin, "model_code": state["model_code"]},
                        vin=vin, agent="factory", tool_label="explode_bom")
    envs.append(bom); await _pause()

    co = await _invoke(factory_tools.send_calloff, {
        "vin": vin, "plant": state.get("plant", "Sanand"),
        "parts": bom["data"].get("parts", []),
    }, vin=vin, agent="factory", tool_label="send_calloff")
    envs.append(co); await _pause()

    ack = await _invoke(factory_tools.receive_tier1_ack, {"vin": vin},
                        vin=vin, agent="factory", tool_label="receive_tier1_ack")
    envs.append(ack); await _pause()

    lock = await _invoke(factory_tools.lock_schedule, {"vin": vin},
                         vin=vin, agent="factory", tool_label="lock_schedule")
    envs.append(lock); await _pause()

    prod = await _invoke(factory_tools.run_production, {"vin": vin},
                         vin=vin, agent="factory", tool_label="run_production")
    envs.append(prod)

    return _aggregate(state, envs)


# ------------ Subassembly -----------------------------------------------------
async def synthetic_subassembly(state: dict) -> dict:
    vin = state["vin"]
    envs: list[dict] = []
    for tool, label in (
        (subassembly_tools.run_trim_line,       "run_trim_line"),
        (subassembly_tools.run_chassis_line,    "run_chassis_line"),
        (subassembly_tools.run_final_line,      "run_final_line"),
        (subassembly_tools.run_quality_gate,    "run_quality_gate"),
    ):
        env = await _invoke(tool, {"vin": vin}, vin=vin, agent="subassembly", tool_label=label)
        envs.append(env)
        await _pause()
    return _aggregate(state, envs)


# ------------ Dispatch --------------------------------------------------------
async def synthetic_dispatch(state: dict) -> dict:
    vin = state["vin"]
    envs: list[dict] = []
    for tool, args, label in (
        (dispatch_tools.allocate_vehicle, {"vin": vin},                    "allocate_vehicle"),
        (dispatch_tools.plan_logistics,   {"vin": vin},                    "plan_logistics"),
        (dispatch_tools.track_transit,    {"vin": vin},                    "track_transit"),
        (dispatch_tools.confirm_receipt,  {"vin": vin, "condition": "ok"}, "confirm_receipt"),
    ):
        env = await _invoke(tool, args, vin=vin, agent="dispatch", tool_label=label)
        envs.append(env)
        await _pause()
    return _aggregate(state, envs)
