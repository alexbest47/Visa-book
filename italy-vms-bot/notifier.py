# -*- coding: utf-8 -*-
"""Telegram notification module for visa slot alerts."""

import logging
from datetime import datetime

from telegram import Bot

import config
import form_data

logger = logging.getLogger(__name__)

_MONTHS_RU = {
    1: "\u044f\u043d\u0432\u0430\u0440\u044f",
    2: "\u0444\u0435\u0432\u0440\u0430\u043b\u044f",
    3: "\u043c\u0430\u0440\u0442\u0430",
    4: "\u0430\u043f\u0440\u0435\u043b\u044f",
    5: "\u043c\u0430\u044f",
    6: "\u0438\u044e\u043d\u044f",
    7: "\u0438\u044e\u043b\u044f",
    8: "\u0430\u0432\u0433\u0443\u0441\u0442\u0430",
    9: "\u0441\u0435\u043d\u0442\u044f\u0431\u0440\u044f",
    10: "\u043e\u043a\u0442\u044f\u0431\u0440\u044f",
    11: "\u043d\u043e\u044f\u0431\u0440\u044f",
    12: "\u0434\u0435\u043a\u0430\u0431\u0440\u044f",
}


def _format_date_ru(date_str: str) -> str:
    """Convert 'dd.mm.yyyy' to human-readable Russian date like '15 мая 2026'."""
    try:
        dt = datetime.strptime(date_str, "%d.%m.%Y")
        return f"{dt.day} {_MONTHS_RU[dt.month]} {dt.year}"
    except (ValueError, KeyError):
        return date_str


class SlotNotifier:
    """Manages Telegram notifications with dedup and error throttling."""

    # Re-alert every N consecutive errors (not just on the 3rd one)
    _REALERT_EVERY = 30

    def __init__(self):
        self._bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
        self._chat_id = config.TELEGRAM_CHAT_ID
        self._notified_dates: set[str] = set()
        self._consecutive_errors = 0
        self._error_notified = False

    async def notify_slots(self, dates: list[str]) -> None:
        """Send a notification about newly available dates.
        Skips dates that were already notified."""
        new_dates = [d for d in dates if d not in self._notified_dates]
        if not new_dates:
            logger.info("No new dates to notify about (all already sent)")
            return

        now = datetime.now().strftime("%H:%M")
        date_lines = "\n".join(
            f"  \u2022 {_format_date_ru(d)}" for d in new_dates
        )

        message = (
            "\U0001f1ee\U0001f1f9 "
            "\u0421\u041b\u041e\u0422 \u041d\u0410 "
            "\u0418\u0422\u0410\u041b\u042c\u042f\u041d\u0421\u041a\u0423\u042e "
            "\u0412\u0418\u0417\u0423 "
            "(\u041c\u043e\u0441\u043a\u0432\u0430)!\n\n"
            "\U0001f4c5 \u0414\u043e\u0441\u0442\u0443\u043f\u043d\u044b\u0435 "
            "\u0434\u0430\u0442\u044b:\n"
            f"{date_lines}\n\n"
            "\U0001f517 \u0411\u0440\u043e\u043d\u0438\u0440\u043e\u0432\u0430\u0442\u044c: "
            f"{form_data.BASE_URL}?lang=en\n"
            "\u23f0 \u041d\u0430\u0439\u0434\u0435\u043d\u043e: "
            f"{now} \u041c\u0421\u041a\n\n"
            "\u26a1\ufe0f "
            "\u0414\u0435\u0439\u0441\u0442\u0432\u0443\u0439 "
            "\u0431\u044b\u0441\u0442\u0440\u043e!"
        )

        await self._send(message)
        self._notified_dates.update(new_dates)
        logger.info("Notified about %d new date(s)", len(new_dates))

    async def notify_error(self, error: Exception) -> None:
        """Track consecutive errors. After 3 in a row, alert the user."""
        self._consecutive_errors += 1
        logger.warning(
            "Error #%d: %s: %s",
            self._consecutive_errors,
            type(error).__name__,
            error,
        )

        should_alert = (
            self._consecutive_errors == 3
            or (
                self._consecutive_errors > 3
                and self._consecutive_errors % self._REALERT_EVERY == 0
            )
        )
        if should_alert:
            message = (
                "\u26a0\ufe0f "
                "\u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 "
                "\u0441\u0431\u043e\u0438\u0442!\n\n"
                "\u041e\u0448\u0438\u0431\u043a\u0430: "
                f"{type(error).__name__}: {error}\n"
                "\u041f\u043e\u0434\u0440\u044f\u0434 "
                "\u043e\u0448\u0438\u0431\u043e\u043a: "
                f"{self._consecutive_errors}\n\n"
                "\u0418\u043d\u0442\u0435\u0440\u0432\u0430\u043b "
                "\u0443\u0434\u0432\u043e\u0435\u043d."
            )
            await self._send(message)
            self._error_notified = True

    async def notify_recovery(self) -> None:
        """Notify that monitoring has recovered after errors."""
        if self._consecutive_errors > 0:
            logger.info(
                "Recovered after %d consecutive error(s)",
                self._consecutive_errors,
            )
            if self._error_notified:
                await self._send(
                    "\u2705 "
                    "\u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 "
                    "\u0432\u043e\u0441\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d"
                )
            self._consecutive_errors = 0
            self._error_notified = False

    async def notify_start(self) -> None:
        """Notify that the bot has started."""
        visa_label = config.VISA_TYPE
        message = (
            "\U0001f680 "
            "\u0411\u043e\u0442 "
            "\u043c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433\u0430 "
            "\u0437\u0430\u043f\u0443\u0449\u0435\u043d\n\n"
            "\U0001f3e2 \u0426\u0435\u043d\u0442\u0440: "
            "\u041c\u043e\u0441\u043a\u0432\u0430\n"
            "\U0001f4cb \u0422\u0438\u043f "
            "\u0432\u0438\u0437\u044b: "
            f"{visa_label}\n"
            "\U0001f4c5 \u041f\u043e\u0435\u0437\u0434\u043a\u0430: "
            f"{config.TRIP_START} \u2013 {config.TRIP_END}\n"
            "\u23f1 \u0418\u043d\u0442\u0435\u0440\u0432\u0430\u043b: "
            f"{config.CHECK_INTERVAL_MIN}\u2013"
            f"{config.CHECK_INTERVAL_MAX} "
            "\u0441\u0435\u043a"
        )
        await self._send(message)

    @property
    def consecutive_errors(self) -> int:
        return self._consecutive_errors

    def clear_notified_dates(self) -> None:
        """Reset the set of notified dates (e.g. on a new day)."""
        self._notified_dates.clear()

    async def _send(self, text: str) -> None:
        """Send a message via Telegram."""
        try:
            await self._bot.send_message(
                chat_id=self._chat_id,
                text=text,
            )
        except Exception as exc:
            logger.error("Failed to send Telegram message: %s", exc)
