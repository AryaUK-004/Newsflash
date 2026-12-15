from datetime import datetime, timedelta
import re
from typing import Tuple
import dateparser


def extract_publication_and_event_dates(text: str, published_at: datetime) -> Tuple[datetime, datetime, bool]:
    """
    Distinguishes publication date from event date.
    Returns (published_at, event_date, is_retrospective).
    """
    lower = (text or "").lower()
    event_dt = published_at

    if re.search(r"\b(last month|month ago)\b", lower):
        event_dt = published_at - timedelta(days=30)
    elif re.search(r"\b(last week|week ago)\b", lower):
        event_dt = published_at - timedelta(days=7)
    elif re.search(r"\byesterday\b", lower):
        event_dt = published_at - timedelta(days=1)
    else:
        m = re.search(
            r"\b(?:on|in)\s+((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:,\s*\d{4})?|\d{4}-\d{2}-\d{2}|\d{4})\b",
            text or "",
            flags=re.I,
        )
        if m:
            parsed = dateparser.parse(m.group(1), settings={"RELATIVE_BASE": published_at})
            if parsed:
                event_dt = parsed.replace(tzinfo=None)

    is_retro = (published_at - event_dt).days >= 7
    return published_at, event_dt, is_retro
