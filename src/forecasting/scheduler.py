"""Background scheduler that runs the forecast cycle on a fixed interval.

In a real deployment this would be a cron job or APScheduler. For the demo we run
it on an asyncio task started by FastAPI's lifespan.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from src.forecasting.engine import run_forecast_cycle

logger = logging.getLogger(__name__)

_task: Optional[asyncio.Task] = None
_default_interval = 24 * 3600  # daily


async def _loop(interval_seconds: int) -> None:
    while True:
        try:
            result = await run_forecast_cycle()
            logger.info("Forecast cycle complete: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Forecast cycle failed")
        await asyncio.sleep(interval_seconds)


def start(interval_seconds: int = _default_interval) -> asyncio.Task:
    global _task
    if _task and not _task.done():
        return _task
    _task = asyncio.create_task(_loop(interval_seconds), name="forecast-scheduler")
    return _task


async def stop() -> None:
    global _task
    if _task and not _task.done():
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    _task = None
