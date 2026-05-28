"""Shared helpers for sub-agents: SDK response harvesting + state merge."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Iterable

from src.db import repositories

logger = logging.getLogger(__name__)


def harvest_tool_results(messages: Iterable[Any]) -> list[dict]:
    """Extract structured tool envelopes from the SDK's message stream.

    Each tool returns JSON inside content[0].text — this finds all of them.
    """
    envelopes: list[dict] = []
    for msg in messages:
        # ToolResultBlock: msg.content -> list[ContentBlock] OR raw dict
        content = getattr(msg, "content", None)
        if content is None and isinstance(msg, dict):
            content = msg.get("content")
        if not content:
            continue
        # content can be a string, a list of blocks, or a list of dicts
        if isinstance(content, str):
            _try_parse_envelope(content, envelopes)
            continue
        if isinstance(content, list):
            for block in content:
                text = None
                if isinstance(block, dict):
                    text = block.get("text") if block.get("type") == "text" else None
                else:
                    if getattr(block, "type", None) == "text":
                        text = getattr(block, "text", None)
                if text:
                    _try_parse_envelope(text, envelopes)
    return envelopes


def _try_parse_envelope(text: str, sink: list[dict]) -> None:
    try:
        obj = json.loads(text)
    except Exception:
        return
    # Our envelope shape: {data, state_update, logs, dealer_messages}
    if isinstance(obj, dict) and ("state_update" in obj or "logs" in obj or "data" in obj):
        sink.append(obj)


def merge_state(vehicle_state: dict, envelopes: list[dict]) -> dict:
    """Apply each envelope's state_update to vehicle_state, in order."""
    merged = dict(vehicle_state)
    for env in envelopes:
        for k, v in (env.get("state_update") or {}).items():
            merged[k] = v
    return merged


def collect_logs(envelopes: list[dict]) -> list[str]:
    out: list[str] = []
    for env in envelopes:
        out.extend(env.get("logs") or [])
    return out


def collect_dealer_messages(envelopes: list[dict]) -> list[dict]:
    out: list[dict] = []
    for env in envelopes:
        out.extend(env.get("dealer_messages") or [])
    return out


async def capture_thoughts(messages: Iterable[Any], *, vin: str, agent: str) -> None:
    """Persist assistant text + tool_use events from the SDK message stream.

    These are surfaced in the UI's 'Agent thoughts' panel so users can see
    Claude's reasoning step-by-step — the visible difference between Agentic
    and Simulation modes.
    """
    for msg in messages:
        # The SDK yields a mix of objects depending on version. We accept dicts
        # OR python objects and extract content blocks defensively.
        content = getattr(msg, "content", None)
        if content is None and isinstance(msg, dict):
            content = msg.get("content")
        if not content or isinstance(content, str):
            continue
        if not isinstance(content, list):
            continue
        for block in content:
            block_type = None
            if isinstance(block, dict):
                block_type = block.get("type")
            else:
                block_type = getattr(block, "type", None)
            try:
                if block_type == "text":
                    text = (block.get("text") if isinstance(block, dict) else getattr(block, "text", "")) or ""
                    text = text.strip()
                    if not text:
                        continue
                    # Truncate to avoid bloating the DB with very long thoughts
                    if len(text) > 1200:
                        text = text[:1200] + "…"
                    await repositories.insert_thought(vin, agent, "text", text)
                elif block_type == "tool_use":
                    name = (block.get("name") if isinstance(block, dict) else getattr(block, "name", "")) or ""
                    # The MCP-prefixed names look like mcp__factory__send_calloff — trim for clarity
                    short = name.split("__")[-1] if "__" in name else name
                    inp = (block.get("input") if isinstance(block, dict) else getattr(block, "input", None)) or {}
                    # Keep input small
                    summary = ", ".join(f"{k}={v if not isinstance(v, (dict, list)) else '…'}"
                                        for k, v in list(inp.items())[:3])
                    content_text = f"calling {short}({summary})"
                    await repositories.insert_thought(vin, agent, "tool_use", content_text, tool_name=short)
            except Exception:
                logger.exception("Failed to persist agent thought")
