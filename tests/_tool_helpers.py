"""Helpers for unit tests that call @tool-decorated functions directly (no LLM)."""

from __future__ import annotations

import json
from typing import Any


async def call_tool(tool_obj: Any, args: dict) -> dict:
    """Invoke a @tool-decorated function and return the parsed envelope dict.

    Supports the various shapes the claude-agent-sdk @tool decorator might wrap a
    function in (callable, .handler attribute, or .__call__ on an object).
    """
    raw = None
    if hasattr(tool_obj, "handler") and callable(tool_obj.handler):
        raw = await tool_obj.handler(args)
    elif callable(tool_obj):
        raw = await tool_obj(args)
    else:
        raise TypeError(f"Don't know how to invoke {tool_obj!r}")
    # raw is the SDK content envelope: {"content": [{"type": "text", "text": "...json..."}]}
    text = raw["content"][0]["text"]
    return json.loads(text)
