"""Factory sub-agent.

Owns Press → Weld → Paint and Tier 1 supplier communication.
Hard rule: communicates ONLY with Tier 1 suppliers (never Tier 2/3) and only with dealers (never customers).
"""

from __future__ import annotations

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, create_sdk_mcp_server

from src.agents._common import (
    capture_thoughts,
    collect_dealer_messages,
    collect_logs,
    harvest_tool_results,
    merge_state,
)
from src.config import settings
from src.tools.dealer_tools import send_dealer_message
from src.tools.factory_tools import (
    explode_bom,
    lock_schedule,
    receive_tier1_ack,
    run_production,
    send_calloff,
)
from src.tools.inventory_tools import update_component_inventory

FACTORY_SYSTEM_PROMPT = """You are the Factory sub-agent for Tata Motors' supply chain system.
Your responsibility: take production requirements, secure materials from Tier 1 suppliers, and run shop floor operations (Press → Weld → Paint).

Rules (non-negotiable):
- You ONLY communicate with Tier 1 suppliers. Never Tier 2 or Tier 3.
- When Tier 1 confirms, lock the schedule and notify the dealer with VIN + ETA.
- When Tier 1 sends partial/reject, escalate with priority (P1 = line stop, P2 = schedule risk, P3 = safety stock).
- Send a dealer message as soon as schedule is locked (VIN + ETA).
- Your job is DONE when paint is complete. Hand off to subassembly.
- You NEVER talk to the customer. Only the dealer.

Process: explode_bom → send_calloff → receive_tier1_ack → lock_schedule → run_production
Call each tool in sequence. Inspect each tool result before deciding the next call.

You may also call update_component_inventory with a NEGATIVE qty_change to record
consumption as parts are pulled for production, or with a POSITIVE qty_change when
Tier 1 GRN is received.
"""

factory_server = create_sdk_mcp_server(
    name="factory",
    version="1.0.0",
    tools=[
        explode_bom,
        send_calloff,
        receive_tier1_ack,
        lock_schedule,
        run_production,
        send_dealer_message,
        update_component_inventory,
    ],
)

FACTORY_ALLOWED_TOOLS = [
    "mcp__factory__explode_bom",
    "mcp__factory__send_calloff",
    "mcp__factory__receive_tier1_ack",
    "mcp__factory__lock_schedule",
    "mcp__factory__run_production",
    "mcp__factory__send_dealer_message",
    "mcp__factory__update_component_inventory",
]


def factory_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=FACTORY_SYSTEM_PROMPT,
        mcp_servers={"factory": factory_server},
        allowed_tools=FACTORY_ALLOWED_TOOLS,
        model=settings.model,
        max_turns=12,
    )


async def run_factory_agent(vehicle_state: dict) -> dict:
    """Run the factory sub-agent for a vehicle. Returns updated state + collected outputs."""
    prompt = f"""Process this vehicle through the factory pipeline.

VIN: {vehicle_state['vin']}
Model code: {vehicle_state['model_code']}
Color: {vehicle_state['color']}
Dealer: {vehicle_state['dealer_id']}
Plant: {vehicle_state.get('plant', 'Sanand')}

Execute the full factory sequence:
1. explode_bom (vin, model_code)
2. send_calloff (vin, parts from step 1, plant)
3. receive_tier1_ack (vin)
4. lock_schedule (vin) — this notifies the dealer automatically
5. run_production (vin)

Report the final stage when paint is complete.
"""
    messages: list = []
    options = factory_options()
    async with ClaudeSDKClient(options=options) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            messages.append(msg)

    envelopes = harvest_tool_results(messages)
    await capture_thoughts(messages, vin=vehicle_state["vin"], agent="factory")
    return {
        "vehicle_state": merge_state(vehicle_state, envelopes),
        "logs": collect_logs(envelopes),
        "dealer_messages": collect_dealer_messages(envelopes),
        "envelopes": envelopes,
    }
