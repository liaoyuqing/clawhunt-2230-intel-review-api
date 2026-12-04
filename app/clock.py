from datetime import datetime, timezone


def db_now() -> datetime:
    """Naive UTC timestamp used for every stored column.

    Storing naive UTC keeps comparisons portable across PostgreSQL 16 and the
    SQLite fallback used by the test suite, and makes the injected clock
    (freezegun) behave identically in both backends.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso_z(value: datetime | None) -> str | None:
    moment = as_utc(value)
    if moment is None:
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_date(value) -> str | None:
    if value is None:
        return None
    return value.isoformat()
