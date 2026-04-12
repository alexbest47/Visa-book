# Centers
CENTER_MOSCOW = "1"  # Moscow Tolmachevskiy

# Visa types
VISA_TYPES = {
    "tourism": "13",
    "business": "1",
    "invite": "4",
    "study_c": "16",
    "study_d": "12",
}

# Document types
DOCTYPE_ORDINARY = "0"

# Citizenship codes
CITIZENSHIP_RUSSIA = "70"

# Base URL
BASE_URL = "https://italyvms.com/autoform/"

# IMPORTANT: These field names contain CYRILLIC "с" (U+0441), not Latin "c" (U+0063).
# The site uses this in form field names — a known quirk.
# fmt: off
FIELD_CITIZENSHIP      = "\u0441itizenship"        # сitizenship
FIELD_HOME_CITIZENSHIP = "home\u0441itizenship"    # homeсitizenship
FIELD_OTHER_CITIZENSHIP = "other_\u0441itizenship" # other_сitizenship
# fmt: on

# Default values for additional form steps (minimally required fields)
ADDITIONAL_DEFAULTS = {
    "profession": "0",       # Not specified / Other
    "employer": "-",
    "empladdr": "-",
    "emplphone": "-",
    "purpose": "tourism",
    "destination": "Italy",
    "entry": "1",            # Single entry
    "duration": "14",
    "prevvisa": "0",         # No previous visa (safe default)
    "hotel": "Hotel",
    "hoteladdr": "Rome",
    "hotelphone": "-",
    "sponsor": "1",          # Self-sponsored
    "means": "1",            # Cash
}
