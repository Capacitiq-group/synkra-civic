"""Worker process model: runs until stopped, ticks periodically."""

import asyncio
import time

from synkra_civic.worker import run_worker


async def test_worker_stops_immediately_when_signalled() -> None:
    stop = asyncio.Event()
    stop.set()
    started = time.monotonic()
    await run_worker(stop)
    assert time.monotonic() - started < 1.0


async def test_worker_ticks_until_stopped() -> None:
    stop = asyncio.Event()
    ticks = 0

    async def on_tick() -> None:
        nonlocal ticks
        ticks += 1
        if ticks >= 3:
            stop.set()

    # Very short ticks via monkeypatched constant for a fast test.
    import synkra_civic.worker as worker_module

    original = worker_module.TICK_SECONDS
    worker_module.TICK_SECONDS = 0.01
    try:
        await run_worker(stop, on_tick)
    finally:
        worker_module.TICK_SECONDS = original
    assert ticks == 3
