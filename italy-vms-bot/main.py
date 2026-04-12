"""Entry point for the Italy VMS slot monitoring bot."""

import asyncio
import logging
import random
import signal
import sys

import config
from monitor import check_slots
from notifier import SlotNotifier

logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("main")

_shutdown_event = asyncio.Event()


def _handle_signal(sig: int, _frame) -> None:
    logger.info("Received signal %s, shutting down...", signal.Signals(sig).name)
    _shutdown_event.set()


async def main() -> None:
    # Register signal handlers for graceful shutdown
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, _handle_signal)

    notifier = SlotNotifier()

    logger.info(
        "Starting Italy VMS monitor (visa=%s, interval=%d-%ds)",
        config.VISA_TYPE,
        config.CHECK_INTERVAL_MIN,
        config.CHECK_INTERVAL_MAX,
    )
    await notifier.notify_start()

    base_min = config.CHECK_INTERVAL_MIN
    base_max = config.CHECK_INTERVAL_MAX
    current_min = base_min
    current_max = base_max

    while not _shutdown_event.is_set():
        try:
            logger.info("Checking for available slots...")
            dates = await check_slots()

            # Successful check — handle recovery from prior errors
            await notifier.notify_recovery()
            current_min = base_min
            current_max = base_max

            if dates:
                logger.info("Found %d available date(s): %s", len(dates), dates)
                await notifier.notify_slots(dates)
            else:
                logger.info("No available slots found")

        except (ConnectionError, TimeoutError) as exc:
            logger.error("Connection/timeout issue: %s", exc)
            await notifier.notify_error(exc)
            if notifier.consecutive_errors >= 3:
                current_min = min(current_min * 2, 600)
                current_max = min(current_max * 2, 900)

        except Exception as exc:
            logger.error("Unexpected error: %s", exc, exc_info=True)
            await notifier.notify_error(exc)
            if notifier.consecutive_errors >= 3:
                current_min = min(current_min * 2, 600)
                current_max = min(current_max * 2, 900)

        delay = random.randint(current_min, current_max)
        logger.info("Sleeping %d seconds before next check...", delay)

        # Use event wait so SIGTERM can interrupt the sleep
        try:
            await asyncio.wait_for(
                _shutdown_event.wait(), timeout=delay
            )
        except asyncio.TimeoutError:
            pass  # normal: sleep expired, continue loop

    logger.info("Shutdown complete")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    sys.exit(0)
