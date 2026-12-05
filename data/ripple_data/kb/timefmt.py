from datetime import date, datetime


def dt_text(value: datetime) -> str:
    return value.isoformat()


def dt_parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def opt_dt_text(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def opt_dt_parse(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def opt_date_text(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def opt_date_parse(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)
