"""Persist user session data to a JSON file."""

import json
import logging
from pathlib import Path
from typing import Any

import config

logger = logging.getLogger(__name__)

_path = Path(config.DATA_FILE)


def load() -> dict[str, Any]:
    """Load stored data. Returns empty dict if no file exists."""
    if not _path.exists():
        return {}
    try:
        return json.loads(_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("Failed to load data file: %s", exc)
        return {}


def save(data: dict[str, Any]) -> None:
    """Save data to the JSON file."""
    try:
        _path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.error("Failed to save data file: %s", exc)
