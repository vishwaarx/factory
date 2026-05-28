"""Dealer-facing tools available to every sub-agent.

These tools are how sub-agents communicate with the Dealer agent.
They are NEVER used to communicate with customers.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime

from claude_agent_sdk import tool

from src.db import repositories
from src.dealer_interface import message_bus


def _envelope(data: dict, *, state_update: dict | None = None,
              logs: list[str] | None = None,
              dealer_messages: list[dict] | None = None) -> dict:
    """Universal tool envelope — every tool returns this structure as JSON text."""
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps({
                    "data": data,
                    "state_update": state_update or {},
                    "logs": logs or [],
                    "dealer_messages": dealer_messages or [],
                }, default=str),
            }
        ]
    }


@tool(
    "send_dealer_message",
    "Send a status message to the Dealer agent. NEVER use this for customer communication — the Factory communicates only with dealers.",
    {"dealer_id": str, "vin": str, "stage": str, "message": str},
)
async def send_dealer_message(args: dict) -> dict:
    msg = {
        "message_id": f"MSG-{uuid.uuid4().hex[:10].upper()}",
        "dealer_id": args["dealer_id"],
        "vin": args.get("vin"),
        "stage": args["stage"],
        "message": args["message"],
        "direction": "to_dealer",
        "timestamp": datetime.utcnow().isoformat(),
    }
    await repositories.insert_dealer_message(msg)
    await message_bus.publish(msg)
    return _envelope(
        data={"message_id": msg["message_id"], "sent_to": args["dealer_id"]},
        logs=[f"Dealer message sent to {args['dealer_id']} (VIN {args.get('vin') or '-'}): {args['message']}"],
        dealer_messages=[msg],
    )


@tool(
    "get_dealer_demand",
    "Retrieve dealer demand details for an order, used to fetch context such as dealer_id, model, color, requested ETA.",
    {"order_id": str},
)
async def get_dealer_demand(args: dict) -> dict:
    order = await repositories.get_order(args["order_id"])
    if not order:
        return _envelope(data={"found": False}, logs=[f"Order {args['order_id']} not found"])
    return _envelope(
        data={"found": True, "order": order},
        logs=[f"Loaded demand for order {args['order_id']}"],
    )
