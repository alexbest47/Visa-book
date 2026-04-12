import os
from dotenv import load_dotenv

load_dotenv()


def _required(key: str) -> str:
    val = os.getenv(key)
    if not val:
        raise RuntimeError(f"Missing required env variable: {key}")
    return val


# Telegram
TELEGRAM_BOT_TOKEN: str = _required("TELEGRAM_BOT_TOKEN")

# Claude API (for passport OCR)
ANTHROPIC_API_KEY: str = _required("ANTHROPIC_API_KEY")

# Check interval (seconds)
CHECK_INTERVAL_MIN: int = int(os.getenv("CHECK_INTERVAL_MIN", "90"))
CHECK_INTERVAL_MAX: int = int(os.getenv("CHECK_INTERVAL_MAX", "150"))

if CHECK_INTERVAL_MIN > CHECK_INTERVAL_MAX:
    CHECK_INTERVAL_MIN, CHECK_INTERVAL_MAX = CHECK_INTERVAL_MAX, CHECK_INTERVAL_MIN

# Logging
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")

# Data file path
DATA_FILE: str = os.getenv("DATA_FILE", "/tmp/user_data.json")
