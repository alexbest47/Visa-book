"""Interactive Telegram bot: onboarding flow + monitoring control."""

import asyncio
import logging
import random
from io import BytesIO

from telegram import BotCommand, Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import (
    Application,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

import config
import form_data
import storage
from passport_ocr import extract_passport_data
from monitor import check_slots
from notifier import SlotNotifier

logger = logging.getLogger(__name__)

# Conversation states
(
    VISA_TYPE,
    NUM_PERSONS,
    PASSPORT_PHOTO,
    CONFIRM_DATA,
    TRIP_START,
    TRIP_END,
    EMAIL,
    PHONE,
    ADDRESS,
    POSTAL,
) = range(10)

# Active monitoring tasks: chat_id -> asyncio.Task
_monitor_tasks: dict[int, asyncio.Task] = {}


# ---------------------------------------------------------------------------
# /start
# ---------------------------------------------------------------------------

async def cmd_start(update: Update, context) -> int:
    """Entry point: greet and ask for visa type."""
    keyboard = [
        ["tourism", "business"],
        ["invite", "study_c", "study_d"],
    ]
    await update.message.reply_text(
        "\U0001f1ee\U0001f1f9 \u041f\u0440\u0438\u0432\u0435\u0442! "
        "\u042f \u0431\u043e\u0442 \u043c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433\u0430 "
        "\u0441\u043b\u043e\u0442\u043e\u0432 \u043d\u0430 \u0438\u0442\u0430\u043b\u044c\u044f\u043d\u0441\u043a\u0443\u044e "
        "\u0432\u0438\u0437\u0443.\n\n"
        "\u0412\u044b\u0431\u0435\u0440\u0438 \u0442\u0438\u043f \u0432\u0438\u0437\u044b:",
        reply_markup=ReplyKeyboardMarkup(keyboard, one_time_keyboard=True, resize_keyboard=True),
    )
    # Initialize session data
    context.user_data["session"] = {
        "applicants": [],
        "current_applicant": 0,
    }
    return VISA_TYPE


async def on_visa_type(update: Update, context) -> int:
    """Handle visa type selection."""
    vtype = update.message.text.strip().lower()
    if vtype not in form_data.VISA_TYPES:
        await update.message.reply_text(
            "\u041d\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u043d\u044b\u0439 "
            "\u0442\u0438\u043f. \u0412\u044b\u0431\u0435\u0440\u0438 \u0438\u0437 "
            "\u043a\u043d\u043e\u043f\u043e\u043a."
        )
        return VISA_TYPE

    context.user_data["session"]["visa_type"] = vtype
    await update.message.reply_text(
        "\u0421\u043a\u043e\u043b\u044c\u043a\u043e \u0447\u0435\u043b\u043e\u0432\u0435\u043a "
        "\u043d\u0443\u0436\u043d\u043e \u0437\u0430\u043f\u0438\u0441\u0430\u0442\u044c? "
        "(1\u20135)",
        reply_markup=ReplyKeyboardMarkup(
            [["1", "2", "3"], ["4", "5"]],
            one_time_keyboard=True, resize_keyboard=True,
        ),
    )
    return NUM_PERSONS


async def on_num_persons(update: Update, context) -> int:
    """Handle number of persons."""
    try:
        n = int(update.message.text.strip())
        if not 1 <= n <= 5:
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "\u0412\u0432\u0435\u0434\u0438 \u0447\u0438\u0441\u043b\u043e "
            "\u043e\u0442 1 \u0434\u043e 5."
        )
        return NUM_PERSONS

    context.user_data["session"]["num_persons"] = n
    context.user_data["session"]["current_applicant"] = 0

    label = _person_label(1, n)
    await update.message.reply_text(
        f"\U0001f4f7 \u041e\u0442\u043f\u0440\u0430\u0432\u044c \u0444\u043e\u0442\u043e "
        f"\u0437\u0430\u0433\u0440\u0430\u043d\u043f\u0430\u0441\u043f\u043e\u0440\u0442\u0430 "
        f"({label}).\n\n"
        "\u0421\u0442\u0440\u0430\u043d\u0438\u0446\u0430 \u0441 \u0444\u043e\u0442\u043e "
        "\u0438 \u0434\u0430\u043d\u043d\u044b\u043c\u0438.",
        reply_markup=ReplyKeyboardRemove(),
    )
    return PASSPORT_PHOTO


async def on_passport_photo(update: Update, context) -> int:
    """Receive passport photo, run OCR, ask for confirmation."""
    photo = update.message.photo[-1] if update.message.photo else None
    doc = update.message.document if not photo else None

    if not photo and not doc:
        await update.message.reply_text(
            "\u041e\u0442\u043f\u0440\u0430\u0432\u044c \u0444\u043e\u0442\u043e "
            "\u043f\u0430\u0441\u043f\u043e\u0440\u0442\u0430 \u043a\u0430\u043a "
            "\u0438\u0437\u043e\u0431\u0440\u0430\u0436\u0435\u043d\u0438\u0435."
        )
        return PASSPORT_PHOTO

    await update.message.reply_text(
        "\u23f3 \u0420\u0430\u0441\u043f\u043e\u0437\u043d\u0430\u044e \u043f\u0430\u0441\u043f\u043e\u0440\u0442..."
    )

    # Download photo
    if photo:
        file = await photo.get_file()
        media_type = "image/jpeg"
    else:
        file = await doc.get_file()
        mime = doc.mime_type or "image/jpeg"
        media_type = mime

    buf = BytesIO()
    await file.download_to_memory(buf)
    image_bytes = buf.getvalue()

    # OCR via Claude Vision
    data = extract_passport_data(image_bytes, media_type)
    if not data or not data.get("lname"):
        await update.message.reply_text(
            "\u274c \u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c "
            "\u0440\u0430\u0441\u043f\u043e\u0437\u043d\u0430\u0442\u044c \u043f\u0430\u0441\u043f\u043e\u0440\u0442. "
            "\u041f\u043e\u043f\u0440\u043e\u0431\u0443\u0439 \u0434\u0440\u0443\u0433\u043e\u0435 "
            "\u0444\u043e\u0442\u043e (\u0447\u0451\u0442\u043a\u043e\u0435, "
            "\u0431\u0435\u0437 \u0431\u043b\u0438\u043a\u043e\u0432)."
        )
        return PASSPORT_PHOTO

    # Store and show results
    context.user_data["session"]["_pending_ocr"] = data
    session = context.user_data["session"]
    idx = session["current_applicant"] + 1
    n = session["num_persons"]
    label = _person_label(idx, n)

    summary = (
        f"\U0001f4cb \u0420\u0430\u0441\u043f\u043e\u0437\u043d\u0430\u043d\u043e ({label}):\n\n"
        f"\u0424\u0418\u041e (Latin): {data.get('fname', '?')} {data.get('lname', '?')}\n"
        f"\u0424\u0418\u041e (\u043a\u0438\u0440.): {data.get('rufname', '?')} {data.get('rulname', '?')}\n"
        f"\u0414\u0430\u0442\u0430 \u0440\u043e\u0436\u0434\u0435\u043d\u0438\u044f: {data.get('birthdate', '?')}\n"
        "\u041f\u043e\u043b: " + ("M" if data.get("gender") == "1" else "\u0416") + "\n"
        f"\u2116 \u043f\u0430\u0441\u043f\u043e\u0440\u0442\u0430: {data.get('passnum', '?')}\n"
        f"\u0412\u044b\u0434\u0430\u043d: {data.get('passdate', '?')}\n"
        f"\u0414\u0435\u0439\u0441\u0442\u0432\u0438\u0442\u0435\u043b\u0435\u043d \u0434\u043e: {data.get('passtill', '?')}\n\n"
        "\u0412\u0441\u0451 \u0432\u0435\u0440\u043d\u043e?"
    )
    await update.message.reply_text(
        summary,
        reply_markup=ReplyKeyboardMarkup(
            [["\u2705 \u0414\u0430", "\u274c \u041f\u0435\u0440\u0435\u0441\u043d\u044f\u0442\u044c"]],
            one_time_keyboard=True, resize_keyboard=True,
        ),
    )
    return CONFIRM_DATA


async def on_confirm_data(update: Update, context) -> int:
    """User confirms or re-takes passport photo."""
    text = update.message.text.strip()
    session = context.user_data["session"]

    if "\u0414\u0430" not in text:
        # Re-take
        idx = session["current_applicant"] + 1
        n = session["num_persons"]
        label = _person_label(idx, n)
        await update.message.reply_text(
            f"\U0001f4f7 \u041e\u0442\u043f\u0440\u0430\u0432\u044c \u043d\u043e\u0432\u043e\u0435 "
            f"\u0444\u043e\u0442\u043e \u043f\u0430\u0441\u043f\u043e\u0440\u0442\u0430 ({label}).",
            reply_markup=ReplyKeyboardRemove(),
        )
        return PASSPORT_PHOTO

    # Save applicant data
    ocr_data = session.pop("_pending_ocr", {})
    session["applicants"].append(ocr_data)
    session["current_applicant"] += 1

    # Check if more persons needed
    if session["current_applicant"] < session["num_persons"]:
        idx = session["current_applicant"] + 1
        n = session["num_persons"]
        label = _person_label(idx, n)
        await update.message.reply_text(
            f"\U0001f4f7 \u0422\u0435\u043f\u0435\u0440\u044c \u043f\u0430\u0441\u043f\u043e\u0440\u0442 "
            f"({label}).",
            reply_markup=ReplyKeyboardRemove(),
        )
        return PASSPORT_PHOTO

    # All passports collected — ask for trip dates
    await update.message.reply_text(
        "\U0001f4c5 \u0414\u0430\u0442\u0430 \u043d\u0430\u0447\u0430\u043b\u0430 "
        "\u043f\u043e\u0435\u0437\u0434\u043a\u0438 (dd.mm.yyyy):",
        reply_markup=ReplyKeyboardRemove(),
    )
    return TRIP_START


async def on_trip_start(update: Update, context) -> int:
    """Handle trip start date."""
    text = update.message.text.strip()
    if not _validate_date(text):
        await update.message.reply_text(
            "\u0424\u043e\u0440\u043c\u0430\u0442: dd.mm.yyyy "
            "(\u043d\u0430\u043f\u0440\u0438\u043c\u0435\u0440 01.09.2026)"
        )
        return TRIP_START

    context.user_data["session"]["trip_start"] = text
    await update.message.reply_text(
        "\U0001f4c5 \u0414\u0430\u0442\u0430 \u043e\u043a\u043e\u043d\u0447\u0430\u043d\u0438\u044f "
        "\u043f\u043e\u0435\u0437\u0434\u043a\u0438 (dd.mm.yyyy):"
    )
    return TRIP_END


async def on_trip_end(update: Update, context) -> int:
    """Handle trip end date."""
    text = update.message.text.strip()
    if not _validate_date(text):
        await update.message.reply_text(
            "\u0424\u043e\u0440\u043c\u0430\u0442: dd.mm.yyyy"
        )
        return TRIP_END

    context.user_data["session"]["trip_end"] = text
    await update.message.reply_text(
        "\U0001f4e7 Email \u0434\u043b\u044f \u0437\u0430\u044f\u0432\u043a\u0438:"
    )
    return EMAIL


async def on_email(update: Update, context) -> int:
    """Handle email."""
    context.user_data["session"]["email"] = update.message.text.strip()
    await update.message.reply_text(
        "\U0001f4f1 \u041d\u043e\u043c\u0435\u0440 \u0442\u0435\u043b\u0435\u0444\u043e\u043d\u0430 "
        "(\u043d\u0430\u043f\u0440\u0438\u043c\u0435\u0440 79001234567):"
    )
    return PHONE


async def on_phone(update: Update, context) -> int:
    """Handle phone number."""
    context.user_data["session"]["phone"] = update.message.text.strip()
    await update.message.reply_text(
        "\U0001f3e0 \u0410\u0434\u0440\u0435\u0441 \u043f\u0440\u043e\u0436\u0438\u0432\u0430\u043d\u0438\u044f "
        "(\u043b\u0430\u0442\u0438\u043d\u0438\u0446\u0435\u0439):"
    )
    return ADDRESS


async def on_address(update: Update, context) -> int:
    """Handle home address."""
    context.user_data["session"]["address"] = update.message.text.strip()
    await update.message.reply_text(
        "\U0001f4ee \u041f\u043e\u0447\u0442\u043e\u0432\u044b\u0439 \u0438\u043d\u0434\u0435\u043a\u0441:"
    )
    return POSTAL


async def on_postal(update: Update, context) -> int:
    """Handle postal code — finalize and start monitoring."""
    context.user_data["session"]["postal"] = update.message.text.strip()
    session = context.user_data["session"]
    chat_id = update.effective_chat.id

    # Save to persistent storage
    data = storage.load()
    data[str(chat_id)] = session
    storage.save(data)

    # Summary
    n = session["num_persons"]
    names = ", ".join(
        f"{a.get('fname', '?')} {a.get('lname', '?')}"
        for a in session["applicants"]
    )
    summary = (
        "\u2705 \u0412\u0441\u0435 \u0434\u0430\u043d\u043d\u044b\u0435 \u0441\u043e\u0431\u0440\u0430\u043d\u044b!\n\n"
        f"\U0001f464 \u0417\u0430\u044f\u0432\u0438\u0442\u0435\u043b\u0438: {names}\n"
        f"\U0001f4cb \u0412\u0438\u0437\u0430: {session['visa_type']}\n"
        f"\U0001f4c5 \u041f\u043e\u0435\u0437\u0434\u043a\u0430: {session['trip_start']} \u2013 {session['trip_end']}\n\n"
        "\U0001f680 \u0417\u0430\u043f\u0443\u0441\u043a\u0430\u044e \u043c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433!\n\n"
        "/stop \u2014 \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c\n"
        "/restart \u2014 \u043d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e\n"
        "/status \u2014 \u0441\u0442\u0430\u0442\u0443\u0441"
    )
    await update.message.reply_text(summary, reply_markup=ReplyKeyboardRemove())

    # Start monitoring
    _start_monitoring(chat_id, session, context.application)
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# /stop, /status
# ---------------------------------------------------------------------------

async def cmd_stop(update: Update, context) -> None:
    """Stop monitoring for this chat."""
    chat_id = update.effective_chat.id
    task = _monitor_tasks.pop(chat_id, None)
    if task:
        task.cancel()
        await update.message.reply_text(
            "\u23f9 \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 "
            "\u043e\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d.",
            reply_markup=ReplyKeyboardMarkup(
                [["\U0001f504 \u041d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e"]],
                one_time_keyboard=True, resize_keyboard=True,
            ),
        )
    else:
        await update.message.reply_text(
            "\u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 \u043d\u0435 \u0437\u0430\u043f\u0443\u0449\u0435\u043d.",
            reply_markup=ReplyKeyboardMarkup(
                [["\U0001f504 \u041d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e"]],
                one_time_keyboard=True, resize_keyboard=True,
            ),
        )


async def cmd_restart(update: Update, context) -> int:
    """Restart monitoring with saved data, or start fresh if no data."""
    chat_id = update.effective_chat.id

    # Stop existing monitoring
    task = _monitor_tasks.pop(chat_id, None)
    if task:
        task.cancel()

    # Try to load saved session
    data = storage.load()
    session = data.get(str(chat_id))

    if session and session.get("applicants"):
        # Reuse saved data — start monitoring immediately
        context.user_data["session"] = session
        names = ", ".join(
            f"{a.get('fname', '?')} {a.get('lname', '?')}"
            for a in session["applicants"]
        )
        await update.message.reply_text(
            "\U0001f504 \u041f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u043a\u0430\u044e "
            "\u0441 \u0441\u043e\u0445\u0440\u0430\u043d\u0451\u043d\u043d\u044b\u043c\u0438 "
            "\u0434\u0430\u043d\u043d\u044b\u043c\u0438:\n\n"
            f"\U0001f464 {names}\n"
            f"\U0001f4cb {session.get('visa_type', '?')}\n"
            f"\U0001f4c5 {session.get('trip_start', '?')} \u2013 "
            f"{session.get('trip_end', '?')}\n\n"
            "\U0001f680 \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 \u0437\u0430\u043f\u0443\u0449\u0435\u043d!\n\n"
            "/stop \u2014 \u043e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c\n"
            "/start \u2014 \u0437\u0430\u043f\u043e\u043b\u043d\u0438\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e",
            reply_markup=ReplyKeyboardRemove(),
        )
        _start_monitoring(chat_id, session, context.application)
        return ConversationHandler.END

    # No saved data — go through onboarding
    return await cmd_start(update, context)


async def cmd_status(update: Update, context) -> None:
    """Show monitoring status."""
    chat_id = update.effective_chat.id
    if chat_id in _monitor_tasks and not _monitor_tasks[chat_id].done():
        await update.message.reply_text(
            "\u2705 \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 \u0430\u043a\u0442\u0438\u0432\u0435\u043d"
        )
    else:
        await update.message.reply_text(
            "\u274c \u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 \u043d\u0435 \u0437\u0430\u043f\u0443\u0449\u0435\u043d.\n"
            "/start \u2014 \u043d\u0430\u0441\u0442\u0440\u043e\u0438\u0442\u044c"
        )


async def cmd_cancel(update: Update, context) -> int:
    """Cancel the onboarding conversation."""
    await update.message.reply_text(
        "\u041e\u0442\u043c\u0435\u043d\u0435\u043d\u043e. /start \u2014 "
        "\u043d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e",
        reply_markup=ReplyKeyboardRemove(),
    )
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# Monitoring loop
# ---------------------------------------------------------------------------

def _start_monitoring(chat_id: int, session: dict, app: Application) -> None:
    """Launch an async monitoring task for this chat."""
    # Cancel existing task if any
    old = _monitor_tasks.pop(chat_id, None)
    if old:
        old.cancel()

    task = asyncio.create_task(_monitor_loop(chat_id, session, app))
    _monitor_tasks[chat_id] = task


async def _monitor_loop(chat_id: int, session: dict, app: Application) -> None:
    """Continuously check for slots and notify the user."""
    notifier = SlotNotifier(app.bot, str(chat_id))
    base_min = config.CHECK_INTERVAL_MIN
    base_max = config.CHECK_INTERVAL_MAX
    current_min, current_max = base_min, base_max

    while True:
        try:
            logger.info("Checking slots for chat %s...", chat_id)
            dates = await check_slots(session)

            await notifier.notify_recovery()
            current_min, current_max = base_min, base_max

            if dates:
                logger.info("Found %d slot(s) for chat %s", len(dates), chat_id)
                await notifier.notify_slots(dates)
            else:
                logger.info("No slots for chat %s", chat_id)

        except asyncio.CancelledError:
            logger.info("Monitoring cancelled for chat %s", chat_id)
            return

        except (ConnectionError, TimeoutError) as exc:
            logger.error("Connection issue for chat %s: %s", chat_id, exc)
            await notifier.notify_error(exc)
            if notifier.consecutive_errors >= 3:
                current_min = min(current_min * 2, 600)
                current_max = min(current_max * 2, 900)

        except Exception as exc:
            logger.error("Error for chat %s: %s", chat_id, exc, exc_info=True)
            await notifier.notify_error(exc)
            if notifier.consecutive_errors >= 3:
                current_min = min(current_min * 2, 600)
                current_max = min(current_max * 2, 900)

        delay = random.randint(current_min, current_max)
        logger.info("Chat %s: sleeping %ds", chat_id, delay)
        await asyncio.sleep(delay)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _person_label(idx: int, total: int) -> str:
    if total == 1:
        return "\u0437\u0430\u044f\u0432\u0438\u0442\u0435\u043b\u044c"
    return f"\u0437\u0430\u044f\u0432\u0438\u0442\u0435\u043b\u044c {idx} \u0438\u0437 {total}"


def _validate_date(text: str) -> bool:
    """Check dd.mm.yyyy format."""
    import re
    return bool(re.match(r"^\d{2}\.\d{2}\.\d{4}$", text))


# ---------------------------------------------------------------------------
# Build the Application
# ---------------------------------------------------------------------------

def build_app() -> Application:
    """Create and configure the Telegram bot application."""
    app = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", cmd_start),
            CommandHandler("restart", cmd_restart),
        ],
        states={
            VISA_TYPE: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_visa_type)],
            NUM_PERSONS: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_num_persons)],
            PASSPORT_PHOTO: [
                MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_passport_photo),
            ],
            CONFIRM_DATA: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_confirm_data)],
            TRIP_START: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_trip_start)],
            TRIP_END: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_trip_end)],
            EMAIL: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_email)],
            PHONE: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_phone)],
            ADDRESS: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_address)],
            POSTAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, on_postal)],
        },
        fallbacks=[
            CommandHandler("cancel", cmd_cancel),
            CommandHandler("restart", cmd_restart),
        ],
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("restart", cmd_restart))

    # Handle "Начать заново" button press (outside conversation)
    async def on_restart_button(update: Update, context) -> None:
        if "\u041d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e" in update.message.text:
            await cmd_restart(update, context)

    app.add_handler(MessageHandler(
        filters.Regex("\u041d\u0430\u0447\u0430\u0442\u044c \u0437\u0430\u043d\u043e\u0432\u043e"),
        on_restart_button,
    ))

    # Set bot menu commands + auto-resume monitoring after restart
    app.post_init = _post_init

    return app


async def _post_init(app: Application) -> None:
    """Set bot commands and auto-resume monitoring from saved data."""
    await app.bot.set_my_commands([
        BotCommand("start", "\u041d\u0430\u0447\u0430\u0442\u044c"),
        BotCommand("restart", "\u041f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c \u043c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433"),
        BotCommand("stop", "\u041e\u0441\u0442\u0430\u043d\u043e\u0432\u0438\u0442\u044c"),
        BotCommand("status", "\u0421\u0442\u0430\u0442\u0443\u0441"),
        BotCommand("cancel", "\u041e\u0442\u043c\u0435\u043d\u0438\u0442\u044c \u0432\u0432\u043e\u0434"),
    ])

    # Auto-resume: restart monitoring for all saved sessions
    data = storage.load()
    for chat_id_str, session in data.items():
        if session.get("applicants"):
            chat_id = int(chat_id_str)
            logger.info("Auto-resuming monitoring for chat %s", chat_id)
            _start_monitoring(chat_id, session, app)
            try:
                await app.bot.send_message(
                    chat_id=chat_id,
                    text="\U0001f504 \u0411\u043e\u0442 \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0443\u0441\u0442\u0438\u043b\u0441\u044f. "
                         "\u041c\u043e\u043d\u0438\u0442\u043e\u0440\u0438\u043d\u0433 \u0432\u043e\u0437\u043e\u0431\u043d\u043e\u0432\u043b\u0451\u043d \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u0435\u0441\u043a\u0438.",
                )
            except Exception:
                pass
