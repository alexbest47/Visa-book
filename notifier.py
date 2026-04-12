# -*- coding: utf-8 -*-
"""Telegram notification module for visa slot alerts."""

import logging
from datetime import datetime

from telegram import Bot

import form_data

logger = logging.getLogger(__name__)

_MONTHS_RU = {
    1: "\u044f\u043d\u0432\u0430\u0440\u044f", 2: "\u0444\u0435\u0432\u0440\u0430\u043b\u044f",
    3: "\u043c\u0430\u0440\u0442\u0430", 4: "\u0430\u043f\u0440\u0435\u043b\u044f",
    5: "\u043c\u0430\u044f", 6: "\u0438\u044e\u043d\u044f",
    7: "\u0438\u044e\u043b\u044f", 8: "\u0430\u0432\u0433\u0443\u0441\u0442\u0430",
    9: "\u0441\u0435\u043d\u0442\u044f\u0431\u0440\u044f", 10: "\u043e\u043a\u0442\u044f\u0431\u0440\u044f",
    11: "\u043d\u043e\u044f\u0431\u0440\u044f", 12: "\u0434\u0435\u043a\u0430\u0431\u0440\u044f",
}


def _format_date_ru(date_str: str) -> str:
    try:
        dt = datetime.strptime(date_str, "%d.%m.%Y")
        return f"{dt.day} {_MONTHS_RU[dt.month]} {dt.year}"
    except (ValueError, KeyError):
        return date_str


class SlotNotifier:
    """Manages Telegram notifications with dedup and error throttling."""

    _REALERT_EVERY = 30

    def __init__(self, bot: Bot, chat_id: str):
        self._bot = bot
        self._chat_id = chat_id
        self._notified_dates: set[str] = set()
        self._consecutive_errors = 0
        self._error_notified = False

    async def notify_slots(self, dates: list[str]) -> None:
        new_dates = [d for d in dates if d not in self._notified_dates]
        if not new_dates:
            return

        now = datetime.now().strftime("%H:%M")
        date_lines = "\n".join(f"  \u2022 {_format_date_ru(d)}" for d in new_dates)

        message = (
            "\U0001f1ee\U0001f1f9 \u0421\u041b\u041e\u0422 \u041d\u0410 "
            "\u0418\u0422\u0410\u041b\u042c\u042f\u041d\u0421\u041a\u0423\u042e "
            "\u0412\u0418\u0417\u0423 (\u041c\u043e\u0441\u043a\u0432\u0430)!\n\n"
            f"\U0001f4c5 \u0414\u043e\u0441\u0442\u0443\u043f\u043d\u044b\u0435 \u0434\u0430\u0442\u044b:\n"
            f"{date_lines}\n\n"
            f"\U0001f517 \u0411\u0440\u043e\u043d\u0438\u0440\u043e\u0432\u0430\u0442\u044c: {form_data.BASE_URL}?lang=en\n"
            f"\u23f0 \u041d\u0430\u0439\u0434\u0435\u043d\u043e: {now} \u041c\u0421\u041a\n\n"
            "\u26a1\ufe0f \u0414\u0435\u0439\u0441\u0442\u0432\u0443\u0439 \u0431\u044b\u0441\u0442\u0440\u043e!"
        )
        await self._send(message)
        self._notified_dates.update(new_dates)

    async def notify_error(self, error: Exception) -> None:
        self._consecutive_errors += 1
        logger.warning("Error #%d: %s", self._consecutive_errors, error)

        should_alert = (
            self._consecutive_errors == 3
            or (self._consecutive_errors > 3 and self._consecutive_errors % self._REALERT_EVERY == 0)
        )
        if should_alert:
            await self._send(
                f"\u26a0\ufe0f \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 "
                f"\u0441\u0431\u043e\u0438\u0442!\n\n"
                f"\u041e\u0448\u0438\u0431\u043a\u0430: {type(error).__name__}: {error}\n"
                f"\u041f\u043e\u0434\u0440\u044f\u0434: {self._consecutive_errors}\n\n"
                f"\u0418\u043d\u0442\u0435\u0440\u0432\u0430\u043b \u0443\u0434\u0432\u043e\u0435\u043d."
            )
            self._error_notified = True

    async def notify_recovery(self) -> None:
        if self._consecutive_errors > 0:
            if self._error_notified:
                await self._send(
                    "\u2705 \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 "
                    "\u0432\u043e\u0441\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d"
                )
            self._consecutive_errors = 0
            self._error_notified = False

    @property
    def consecutive_errors(self) -> int:
        return self._consecutive_errors

    async def _send(self, text: str) -> None:
        try:
            await self._bot.send_message(chat_id=self._chat_id, text=text)
        except Exception as exc:
            logger.error("Failed to send Telegram message: %s", exc)
