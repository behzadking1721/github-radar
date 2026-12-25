from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

TEHRAN = ZoneInfo("Asia/Tehran")


def tehran_time_to_utc_hour_minute(local_hour: int, local_minute: int, on_date: date) -> tuple[int, int]:
    local = datetime.combine(on_date, time(local_hour, local_minute), tzinfo=TEHRAN)
    utc = local.astimezone(timezone.utc)
    return utc.hour, utc.minute
