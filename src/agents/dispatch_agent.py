"""Dispatch sub-agent: allocation → logistics → transit → dealer receipt (terminal)."""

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
from src.tools.dispatch_tools import (
    allocate_vehicle,
    confirm_receipt,
    plan_logistics,
    track_transit,
)

DISPATCH_SYSTEM_PROMPT = """You are the Dispatch sub-agent for Tata Motors' supply chain system.
Your responsibility: take completed vehicles, allocate to dealers, plan logistics, track transit, and confirm dealer receipt.

Rules (non-negotiable):
- Allocation priority: confirmed orders > forecast orders > safety stock.
- Group vehicles into batches by destination region when possible.
- Share transporter details + live ETA with the dealer the moment the vehicle is dispatched.
- This is the HEAVIEST dealer communication point — be proactive.
- Your job — and the entire Factory pipeline's job — is DONE when the dealer confirms receipt (`confirm_receipt`).
- After `confirm_receipt`, do not continue. Do not mention PDI, finance, RTO, or customer handover — those belong to the Dealer agent.
- You NEVER talk to the customer. Only the dealer.

Process: allocate_vehicle → plan_logistics → track_transit → confirm_receipt.
"""

dispatch_server = create_sdk_mcp_server(
    name="dispatch",
    version="1.0.0",
    tools=[
        allocate_vehicle,
        plan_logistics,
        track_transit,
        confirm_receipt,
        send_dealer_message,
    ],
)

DISPATCH_ALLOWED_TOOLS = [
    "mcp__dispatch__allocate_vehicle",
    "mcp__dispatch__plan_logistics",
    "mcp__dispatch__track_transit",
    "mcp__dispatch__confirm_receipt",
    "mcp__dispatch__send_dealer_message",
]


def dispatch_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=DISPATCH_SYSTEM_PROMPT,
        mcp_servers={"dispatch": dispatch_server},
        allowed_tools=DISPATCH_ALLOWED_TOOLS,
        model=settings.model,
        max_turns=10,
    )


async def run_dispatch_agent(vehicle_state: dict) -> dict:
    prompt = f"""Process this vehicle through dispatch to terminal state.

VIN: {vehicle_state['vin']}
Model code: {vehicle_state['model_code']}
Dealer: {vehicle_state['dealer_id']}

Execute the full dispatch sequence:
1. allocate_vehicle (vin)
2. plan_logistics (vin) — sends transporter + ETA to dealer automatically
3. track_transit (vin)
4. confirm_receipt (vin, condition="ok")

Stop after confirm_receipt. The Factory pipeline is done.
"""
    messages: list = []
    options = dispatch_options()
    async with ClaudeSDKClient(options=options) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            messages.append(msg)

    envelopes = harvest_tool_results(messages)
    await capture_thoughts(messages, vin=vehicle_state["vin"], agent="dispatch")
    return {
        "vehicle_state": merge_state(vehicle_state, envelopes),
        "logs": collect_logs(envelopes),
        "dealer_messages": collect_dealer_messages(envelopes),
        "envelopes": envelopes,
    }
