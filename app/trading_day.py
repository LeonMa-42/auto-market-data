from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import chinese_calendar

logger = logging.getLogger(__name__)


def today_in_timezone(tz_name: str = "Asia/Shanghai") -> date:
    """Return today's date in the configured timezone."""
    return datetime.now(ZoneInfo(tz_name)).date()


def is_trading_day(target_date: date) -> bool:
    """Return True if target_date is a Chinese A-share/fund trading day.

    Note: Chinese financial markets are closed on all weekends, including
    weekend makeup workdays, so weekday < 5 is checked explicitly.
    """
    if target_date.weekday() >= 5:
        return False

    try:
        return not chinese_calendar.is_holiday(target_date)
    except NotImplementedError:
        logger.warning(
            "chinese_calendar has no holiday data for %s; falling back to weekday check",
            target_date.year,
        )
        return True


def previous_trading_day(target_date: date, steps: int = 1) -> date:
    """Return the trading day `steps` trading days before target_date.

    If steps <= 0, returns target_date unchanged.
    """
    if steps <= 0:
        return target_date

    current = target_date
    remaining = steps
    while remaining > 0:
        current -= timedelta(days=1)
        if is_trading_day(current):
            remaining -= 1
    return current
