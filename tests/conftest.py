import pytest


@pytest.fixture(autouse=True)
def offline_env(tmp_path, monkeypatch):
    """Every test runs offline: synthetic jobs data, no LLM, a fresh data dir, no chaos unless asked."""
    monkeypatch.setenv("SCOUT_LLM", "stub")
    monkeypatch.setenv("SCOUT_JOBS", "offline")
    monkeypatch.setenv("SCOUT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SCOUT_CHAOS", "0")
    from scout.tools import adzuna

    for k in adzuna.stats:
        adzuna.stats[k] = 0
    yield
