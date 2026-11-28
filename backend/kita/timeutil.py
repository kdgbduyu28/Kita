"""Business dates are Manila dates. Timestamps are stored in UTC."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

MANILA = ZoneInfo("Asia/Manila")


def manila_date(ts: datetime) -> date:
    """The calendar date in Manila for an aware timestamp."""
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("manila_date needs a timezone-aware datetime")
    return ts.astimezone(MANILA).date()


def manila_today() -> date:
    return datetime.now(MANILA).date()
