"""App-wide settings. Override the database location with FI_DATABASE_URL in .env."""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

IST = ZoneInfo("Asia/Kolkata")

# A manual value whose as-of date is more than this many days old is flagged stale.
STALE_AFTER_DAYS = 90

DEFAULT_DB_PATH = ROOT / "data" / "private" / "fi.db"


def database_url() -> str:
    url = os.environ.get("FI_DATABASE_URL")
    if url:
        return url
    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_DB_PATH}"


def today_ist() -> date:
    return datetime.now(IST).date()
