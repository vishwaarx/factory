"""Run a single dealer demand end-to-end through the Factory pipeline.

Prereq: ANTHROPIC_API_KEY set, `python scripts/seed_data.py` already run.

    python scripts/run_example.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db.database import close_db, init_db  # noqa: E402
from src.pipeline.runner import submit_and_run  # noqa: E402


DEMAND = {
    "model_code": "NEXON-XZP-D",
    "color": "Daytona Grey",
    "dealer_id": "BLR-042",
    "customer_name": "Rahul Sharma",
    "priority": "P2",
    "order_type": "confirmed",
}


async def main() -> None:
    await init_db()
    print(f"Submitting demand: {DEMAND}")
    result = await submit_and_run(DEMAND)

    print("\n=== Pipeline complete ===")
    print(f"VIN:         {result['vin']}")
    print(f"Order:       {result['order_id']}")
    print(f"Final stage: {result['final_state'].get('stage')}")
    print(f"Quality:     {result['final_state'].get('quality_status')}")
    print(f"Transporter: {result['final_state'].get('transporter')}")
    print(f"ETA:         {result['final_state'].get('eta')}")

    print(f"\nDealer messages ({len(result['dealer_messages'])}):")
    for m in result["dealer_messages"]:
        print(f"  [{m['stage']}] -> {m['dealer_id']}: {m['message']}")

    print(f"\nLog entries ({len(result['logs'])}):")
    for line in result["logs"]:
        print(f"  - {line}")

    await close_db()


if __name__ == "__main__":
    asyncio.run(main())
