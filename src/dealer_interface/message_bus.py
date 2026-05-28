"""Simple in-memory pub/sub for dealer messages.

Subscribers receive messages in real time. We also persist every message
to the DB via repositories.insert_dealer_message — the bus is purely for
push-notification semantics.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

_subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)
_history: list[dict[str, Any]] = []


async def publish(message: dict[str, Any]) -> None:
    """Publish a dealer message to all subscribers of that dealer + the wildcard channel."""
    _history.append(message)
    if len(_history) > 1000:
        del _history[: len(_history) - 1000]
    dealer_id = message.get("dealer_id", "*")
    for q in list(_subscribers.get(dealer_id, [])) + list(_subscribers.get("*", [])):
        await q.put(message)


def subscribe(dealer_id: str = "*") -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    _subscribers[dealer_id].append(q)
    return q


def unsubscribe(dealer_id: str, q: asyncio.Queue) -> None:
    if q in _subscribers.get(dealer_id, []):
        _subscribers[dealer_id].remove(q)


def recent(limit: int = 100) -> list[dict[str, Any]]:
    return list(_history[-limit:])
