from datetime import datetime, timezone

from scraping.saltaGob.runtime import parse_retry_after


def test_parse_retry_after_accepts_delta_seconds():
    assert parse_retry_after("120") == 120


def test_parse_retry_after_accepts_http_date():
    now = datetime(2026, 5, 28, 12, 0, tzinfo=timezone.utc)
    value = "Thu, 28 May 2026 12:02:00 GMT"

    assert parse_retry_after(value, now=now) == 120


def test_parse_retry_after_returns_none_for_invalid_value():
    assert parse_retry_after("not-a-date") is None
