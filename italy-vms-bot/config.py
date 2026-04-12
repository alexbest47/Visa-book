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
TELEGRAM_CHAT_ID: str = _required("TELEGRAM_CHAT_ID")

# Monitoring
VISA_TYPE: str = os.getenv("VISA_TYPE", "tourism")
NUM_PERSONS: str = os.getenv("NUM_PERSONS", "1")
TRIP_START: str = _required("TRIP_START")
TRIP_END: str = _required("TRIP_END")

# Applicant data
APPLICANT_RULNAME: str = _required("APPLICANT_RULNAME")
APPLICANT_RUFNAME: str = _required("APPLICANT_RUFNAME")
APPLICANT_BIRTHDATE: str = _required("APPLICANT_BIRTHDATE")
APPLICANT_GENDER: str = _required("APPLICANT_GENDER")
APPLICANT_PASSNUM: str = _required("APPLICANT_PASSNUM")
APPLICANT_LNAME: str = _required("APPLICANT_LNAME")
APPLICANT_FNAME: str = _required("APPLICANT_FNAME")
APPLICANT_PASSDATE: str = _required("APPLICANT_PASSDATE")
APPLICANT_PASSTILL: str = _required("APPLICANT_PASSTILL")
APPLICANT_CITY: str = os.getenv("APPLICANT_CITY", "Moscow")
APPLICANT_ADDRESS: str = _required("APPLICANT_ADDRESS")
APPLICANT_POSTAL: str = _required("APPLICANT_POSTAL")
APPLICANT_EMAIL: str = _required("APPLICANT_EMAIL")
APPLICANT_PHONE: str = _required("APPLICANT_PHONE")

# Check interval (seconds)
CHECK_INTERVAL_MIN: int = int(os.getenv("CHECK_INTERVAL_MIN", "90"))
CHECK_INTERVAL_MAX: int = int(os.getenv("CHECK_INTERVAL_MAX", "150"))

if CHECK_INTERVAL_MIN > CHECK_INTERVAL_MAX:
    CHECK_INTERVAL_MIN, CHECK_INTERVAL_MAX = CHECK_INTERVAL_MAX, CHECK_INTERVAL_MIN

# Logging
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
