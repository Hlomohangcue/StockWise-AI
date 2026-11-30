"""Session lifetime constants and UTC conversion helpers."""

from datetime import datetime, timedelta, timezone


ABSOLUTE_SESSION_LIFETIME = timedelta(hours=12)
IDLE_SESSION_TIMEOUT = timedelta(minutes=30)
SESSION_COOKIE_MAX_AGE = int(ABSOLUTE_SESSION_LIFETIME.total_seconds())


def utc_now_naive() -> datetime:
    """Return UTC now in the project's SQLite naive-UTC storage convention."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_naive_utc(value: datetime) -> datetime:
    """Normalize aware or naive (already UTC) datetimes to naive UTC."""
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def as_aware_utc(value: datetime) -> datetime:
    """Interpret stored naive timestamps as UTC and return an aware UTC value."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
