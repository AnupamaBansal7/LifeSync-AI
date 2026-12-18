from datetime import datetime, timedelta, timezone, tzinfo
import re
from typing import Optional, Tuple
from zoneinfo import ZoneInfo


COMMON_TZ_ABBREVS: dict[str, str] = {
    "GMT": "GMT",
    "UTC": "UTC",
    "IST": "Asia/Kolkata",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "CST": "America/Chicago",
    "MST": "America/Denver",
    "BST": "Europe/London",
    "CET": "Europe/Berlin",
    "JST": "Asia/Tokyo",
    "AEST": "Australia/Sydney",
}

OFFSET_TZ_PATTERN = re.compile(r"^(?:GMT|UTC)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)


def resolve_user_timezone(tz_str: Optional[str]) -> Tuple[tzinfo, str]:
    """
    Resolve an IANA timezone, common abbreviation, or offset string into (tzinfo, display_label).
    Preserves the user's configured label rather than silently reverting to 'UTC'.
    """
    raw = (tz_str or "").strip()
    if not raw:
        return timezone.utc, "UTC"

    upper = raw.upper()
    if upper == "UTC":
        return timezone.utc, "UTC"
    if upper == "GMT":
        try:
            return ZoneInfo("GMT"), "GMT"
        except Exception:
            return timezone.utc, "GMT"

    mapped_iana = COMMON_TZ_ABBREVS.get(upper)
    candidate = mapped_iana or raw
    try:
        return ZoneInfo(candidate), raw
    except Exception:
        pass

    m = OFFSET_TZ_PATTERN.match(raw)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = min(14, int(m.group(2)))
        minutes = min(59, int(m.group(3) or 0))
        offset = timedelta(hours=hours, minutes=minutes) * sign
        return timezone(offset, name=raw), raw

    return timezone.utc, "UTC"


def user_local_now(tz_str: Optional[str]) -> Tuple[datetime, tzinfo, str]:
    tz_obj, label = resolve_user_timezone(tz_str)
    return datetime.now(tz_obj), tz_obj, label
