from datetime import date, datetime, time, timedelta

from ripple_contracts.sessions import NEW_YORK

LATE_SETTLE = time(17, 30)


def late_close(symbol: str) -> bool:
    return symbol.endswith("=F") or symbol == "DX-Y.NYB"


def last_late_day(now: datetime) -> date:
    local = now.astimezone(NEW_YORK)
    settled = datetime.combine(local.date(), LATE_SETTLE, NEW_YORK)
    return local.date() if local >= settled else local.date() - timedelta(days=1)
