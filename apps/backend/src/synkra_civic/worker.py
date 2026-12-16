"""Background worker entrypoint.

Stage 0 placeholder: no jobs are configured yet. The loop exists so the
process model (start-up, signal-driven shutdown, periodic tick) is in
place before jobs arrive in later stages.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
from collections.abc import Awaitable, Callable

from synkra_civic.shared.config import get_settings
from synkra_civic.shared.logging import configure_logging, get_logger

logger = get_logger(__name__)

TICK_SECONDS = 5.0


async def run_worker(
    stop: asyncio.Event,
    on_tick: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Run until `stop` is set. Ticks at TICK_SECONDS; no jobs yet."""
    logger.info("worker started (no jobs configured yet)")
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=TICK_SECONDS)
        if on_tick is not None:
            await on_tick()
    logger.info("worker stopped")


def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    loop = asyncio.new_event_loop()
    stop = asyncio.Event()

    def _handle_signal(signum: int) -> None:
        logger.info("signal received", signal=signal.Signals(signum).name)
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # non-POSIX
            loop.add_signal_handler(sig, _handle_signal, sig)

    try:
        loop.run_until_complete(run_worker(stop))
    finally:
        loop.close()


if __name__ == "__main__":
    main()
