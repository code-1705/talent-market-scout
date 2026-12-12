"""The public-server caps on new runs."""

import pytest
from fastapi import HTTPException

from scout import api, config


@pytest.fixture
def caps(monkeypatch):
    def set_caps(day: int, ip_hour: int):
        monkeypatch.setenv("SCOUT_RUNS_PER_DAY", str(day))
        monkeypatch.setenv("SCOUT_RUNS_PER_IP_HOUR", str(ip_hour))
        config.settings.cache_clear() if hasattr(config.settings, "cache_clear") else None
        monkeypatch.setattr(api, "settings", lambda: config.Settings())
        api._starts.clear()

    yield set_caps
    api._starts.clear()


def test_no_caps_by_default(caps):
    caps(0, 0)
    for _ in range(50):
        api.check_run_limits("1.1.1.1", now=1000.0)


def test_per_ip_hour_cap(caps):
    caps(0, 2)
    api.check_run_limits("1.1.1.1", now=1000.0)
    api.check_run_limits("1.1.1.1", now=1001.0)
    with pytest.raises(HTTPException) as e:
        api.check_run_limits("1.1.1.1", now=1002.0)
    assert e.value.status_code == 429
    api.check_run_limits("2.2.2.2", now=1003.0)  # another visitor is fine
    api.check_run_limits("1.1.1.1", now=1000.0 + 3601)  # an hour later is fine


def test_daily_cap(caps):
    caps(3, 0)
    for i in range(3):
        api.check_run_limits(f"10.0.0.{i}", now=5000.0 + i)
    with pytest.raises(HTTPException):
        api.check_run_limits("10.0.0.9", now=5010.0)
    api.check_run_limits("10.0.0.9", now=5000.0 + 86401)  # next day the oldest drop off
