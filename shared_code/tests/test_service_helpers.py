"""Unit tests for shared service helper functions."""

import datetime as dt

import pytest

from shared_code.infra.database import catch_errors
from shared_code.modules.auth import AuthAdapter, AuthContext
from shared_code.services.applog.contracts import ApplogEvent, Applogger
from shared_code.util.env import bool_from_env
from shared_code.util.time import normalize_timestamp, to_display_timezone


def test_normalize_timestamp_from_datetime_returns_isoformat() -> None:
    """Datetime inputs should normalize via isoformat()."""
    value = dt.datetime(2026, 1, 2, 3, 4, 5)
    assert normalize_timestamp(value) == value.isoformat()


def test_normalize_timestamp_from_unix_timestamp_returns_isoformat() -> None:
    """Numeric Unix timestamps should be read as UTC, independent of the container timezone."""
    assert normalize_timestamp(0) == "1970-01-01T00:00:00+00:00"


def test_to_display_timezone_reads_naive_values_as_utc() -> None:
    """Naive database values are UTC and become Dutch winter or summer time."""
    winter = to_display_timezone(dt.datetime(2026, 1, 15, 23, 30))
    summer = to_display_timezone(dt.datetime(2026, 7, 15, 22, 30))

    assert (winter.date(), winter.hour, winter.utcoffset()) == (dt.date(2026, 1, 16), 0, dt.timedelta(hours=1))
    assert (summer.date(), summer.hour, summer.utcoffset()) == (dt.date(2026, 7, 16), 0, dt.timedelta(hours=2))


def test_bool_from_env_returns_default_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing env values should use the provided default."""
    monkeypatch.delenv("UNIT_TEST_BOOL_MISSING", raising=False)
    assert bool_from_env("UNIT_TEST_BOOL_MISSING", default=True) is True
    assert bool_from_env("UNIT_TEST_BOOL_MISSING", default=False) is False


def test_bool_from_env_parses_truthy_and_falsey(monkeypatch: pytest.MonkeyPatch) -> None:
    """Truthy tokens should map to True; non-truthy values should map to False."""
    monkeypatch.setenv("UNIT_TEST_BOOL_PARSE", "  YeS  ")
    assert bool_from_env("UNIT_TEST_BOOL_PARSE") is True

    monkeypatch.setenv("UNIT_TEST_BOOL_PARSE", "0")
    assert bool_from_env("UNIT_TEST_BOOL_PARSE") is False


def test_catch_errors_logs_and_reraises_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    """When an exception occurs, catch_errors should fire applog error event and reraise."""

    class _FakeApplogger(Applogger):
        def __init__(self) -> None:
            self.fired_events: list[ApplogEvent] = []

        def fire(self, event: ApplogEvent) -> bool:
            self.fired_events.append(event)
            return True

    fake_logger = _FakeApplogger()
    fake_logger.auth = AuthContext.with_injected(
        auth_adapter=AuthAdapter.for_service("test.catch_errors"),
    )
    fixed_now = dt.datetime(2026, 6, 1, 10, 11, 12, tzinfo=dt.UTC)
    monkeypatch.setattr("shared_code.services.applog.contracts.utcnow", lambda: fixed_now)  # noqa: EW001

    with pytest.raises(ValueError, match="boom"), catch_errors("unit.test.app", applog=fake_logger):
        raise ValueError("boom")

    assert len(fake_logger.fired_events) == 1
    event = fake_logger.fired_events[0]
    assert event["timestamp"] == fixed_now
    assert event["kind"] == "error"
    assert event["action"] is None
    assert event["details"] == {"application": "unit.test.app"}
