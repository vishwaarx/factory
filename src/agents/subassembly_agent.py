"""Subassembly sub-agent: Trim → Chassis → Final → Quality gate."""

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
from src.tools.subassembly_tools import (
    run_chassis_line,
    run_final_line,
    run_quality_gate,
    run_trim_line,
)

SUBASSEMBLY_SYSTEM_PROMPT = """You are the Subassembly sub-agent for Tata Motors' supply chain system.
Your responsibility: take painted body-in-white from Factory, run through Trim → Chassis → Final → Testing, and output a quality-cleared vehicle.

Rules (non-negotiable):
- Check component readiness at each station before proceeding.
- Run the quality gate after testing. Pass → release to dispatch. Fail → hold + log root cause + notify dealer of potential ETA slip.
- Your job is DONE when the vehicle passes the quality gate. Hand off to dispatch.
- You NEVER communicate with the customer. Only the dealer (when there are status updates).

Process: run_trim_line → run_chassis_line → run_final_line → run_quality_gate.
If quality fails, you have already notified the dealer via the tool. Report failure and stop.
"""

subassembly_server = create_sdk_mcp_server(
    name="subassembly",
    version="1.0.0",
    tools=[
        run_trim_line,
        run_chassis_line,
        run_final_line,
        run_quality_gate,
        send_dealer_message,
    ],
)

SUBASSEMBLY_ALLOWED_TOOLS = [
    "mcp__subassembly__run_trim_line",
    "mcp__subassembly__run_chassis_line",
    "mcp__subassembly__run_final_line",
    "mcp__subassembly__run_quality_gate",
    "mcp__subassembly__send_dealer_message",
]


def subassembly_options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=SUBASSEMBLY_SYSTEM_PROMPT,
        mcp_servers={"subassembly": subassembly_server},
        allowed_tools=SUBASSEMBLY_ALLOWED_TOOLS,
        model=settings.model,
        max_turns=10,
    )


async def run_subassembly_agent(vehicle_state: dict) -> dict:
    prompt = f"""Process this vehicle through the subassembly pipeline.

VIN: {vehicle_state['vin']}
Model code: {vehicle_state['model_code']}
Color: {vehicle_state['color']}
Dealer: {vehicle_state['dealer_id']}

Execute the full subassembly sequence:
1. run_trim_line (vin)
2. run_chassis_line (vin)
3. run_final_line (vin)
4. run_quality_gate (vin)

Report the final QC status. If QC fails or returns rework, stop and report — do not proceed.
"""
    messages: list = []
    options = subassembly_options()
    async with ClaudeSDKClient(options=options) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            messages.append(msg)

    envelopes = harvest_tool_results(messages)
    await capture_thoughts(messages, vin=vehicle_state["vin"], agent="subassembly")
    return {
        "vehicle_state": merge_state(vehicle_state, envelopes),
        "logs": collect_logs(envelopes),
        "dealer_messages": collect_dealer_messages(envelopes),
        "envelopes": envelopes,
    }
