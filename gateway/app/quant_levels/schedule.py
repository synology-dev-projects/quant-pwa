from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo


def get_expected_quant_levels_date(ref_dt: Optional[datetime] = None) -> date:
    """
    Determines the expected quant levels date based on US/Eastern time:
    - Weekends (Saturday=5, Sunday=6): returns Friday.
    - Weekday (Monday=0 to Friday=4):
      - If before 6:30 AM Eastern Time: returns previous market day.
      - If >= 6:30 AM Eastern Time: returns today's date.
    """
    try:
        eastern = ZoneInfo("America/New_York")
        if ref_dt is None:
            now = datetime.now(eastern)
        elif ref_dt.tzinfo is None:
            now = ref_dt.replace(tzinfo=eastern)
        else:
            now = ref_dt.astimezone(eastern)
    except Exception:
        edt_tz = timezone(timedelta(hours=-4))
        if ref_dt is None:
            now = datetime.now(edt_tz)
        elif ref_dt.tzinfo is None:
            now = ref_dt.replace(tzinfo=edt_tz)
        else:
            now = ref_dt.astimezone(edt_tz)

    weekday = now.weekday()  # 0=Monday, ..., 6=Sunday
    is_after_cutoff = now.time() >= time(6, 30)

    if weekday == 5:
        return (now - timedelta(days=1)).date()
    if weekday == 6:
        return (now - timedelta(days=2)).date()
    if weekday == 0:
        return now.date() if is_after_cutoff else (now - timedelta(days=3)).date()
    return now.date() if is_after_cutoff else (now - timedelta(days=1)).date()


def pd_not_na(val: Any) -> bool:
    if val is None:
        return False
    return str(val).strip().lower() not in ("none", "nan", "nat", "null", "")
