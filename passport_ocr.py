"""Extract passport data from photos using Claude Vision API."""

import base64
import json
import logging

import anthropic

import config

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

_PROMPT = """Analyze this passport photo and extract the following fields.
Return ONLY valid JSON with these exact keys (no markdown, no explanation):

{
  "lname": "Last name (Latin letters, as in passport)",
  "fname": "First name (Latin letters, as in passport)",
  "rulname": "Surname in Cyrillic (if visible, otherwise empty string)",
  "rufname": "First name in Cyrillic (if visible, otherwise empty string)",
  "birthdate": "Date of birth in dd.mm.yyyy format",
  "gender": "1 for male, 2 for female",
  "passnum": "Passport number (digits only, no spaces)",
  "passdate": "Date of issue in dd.mm.yyyy format",
  "passtill": "Date of expiry in dd.mm.yyyy format",
  "citizenship": "Country code — for Russia return 70"
}

If a field is not visible or unreadable, set it to an empty string "".
For gender: 1 = male (М/M), 2 = female (Ж/F).
Dates must be in dd.mm.yyyy format.
Passport number: remove all spaces and special characters, digits only.
"""


def extract_passport_data(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """Send passport image to Claude Vision and return extracted data.

    Args:
        image_bytes: Raw image bytes (JPEG/PNG).
        media_type: MIME type of the image.

    Returns:
        Dict with passport fields, or empty dict on failure.
    """
    b64 = base64.standard_b64encode(image_bytes).decode("utf-8")

    try:
        response = _client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=1024,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": b64,
                            },
                        },
                        {
                            "type": "text",
                            "text": _PROMPT,
                        },
                    ],
                }
            ],
        )

        text = response.content[0].text.strip()
        # Strip markdown code fences if present
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            text = text.rsplit("```", 1)[0]
            text = text.strip()

        data = json.loads(text)
        logger.info("Passport OCR extracted: %s %s", data.get("fname"), data.get("lname"))
        return data

    except json.JSONDecodeError as exc:
        logger.error("Failed to parse Claude response as JSON: %s", exc)
        return {}
    except anthropic.APIError as exc:
        logger.error("Claude API error: %s", exc)
        return {}
    except Exception as exc:
        logger.error("Unexpected error in passport OCR: %s", exc)
        return {}
