"""FPL notices dated within a July-to-June season, in league local time."""

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

DATED_SUSPENSION_RULE = "dated_suspension_v1"
LONDON = ZoneInfo("Europe/London")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def notice_date(status: str, news: str | None, year: int) -> date | None:
    if not isinstance(news, str):
        return None
    if status == "s":
        match = re.fullmatch(r"Suspended until ([0-9]{1,2}) ([A-Z][a-z]{2})", news)
    elif status == "n":
        match = re.fullmatch(
            r"Ineligible to face parent club - Expected back ([0-9]{1,2}) ([A-Z][a-z]{2})", news
        )
    elif status in {"i", "d"}:
        match = re.fullmatch(
            r"(?:[A-Za-z /'-]+ - )?Expected back ([0-9]{1,2}) ([A-Z][a-z]{2})", news
        )
        if "Suspended" in news or "parent club" in news:
            return None
    else:
        return None
    if match:
        try:
            month = _MONTHS.index(match[2]) + 1
            return date(year + (month < 7), month, int(match[1]))
        except ValueError:
            return None
    return None


def ban_end(status: str, chance: float | None, news: str | None, year: int) -> date | None:
    """Injury dates are descriptive only. Require explicit zero next-round chance."""
    if status not in {"s", "n"} or chance != 0:
        return None
    return notice_date(status, news, year)


def cleared(kickoff: datetime, end: date) -> bool:
    if kickoff.utcoffset() is None:
        raise ValueError("availability requires a timezone-aware kickoff")
    return kickoff.astimezone(LONDON).date() >= end
