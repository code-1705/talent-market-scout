"""Adzuna jobs API client with retries, a SQLite response cache, chaos injection and an offline mode.

- Live mode: real Adzuna API (https://developer.adzuna.com). Needs ADZUNA_APP_ID / ADZUNA_APP_KEY.
- Offline mode: a deterministic *synthetic* generator (scout.tools.synthetic). Company names and URLs make it
  obvious the data is fake. Used for tests and for trying the agent without keys.
- Chaos: SCOUT_CHAOS=0.3 makes 30% of calls fail with a 429 or a timeout before they are sent, to prove the
  retry and fallback paths work.
"""

from __future__ import annotations

import hashlib
import json
import random
import sqlite3
import threading
import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from scout.config import settings
from scout.schemas import Posting
from scout.tools import synthetic

BASE = "https://api.adzuna.com/v1/api/jobs"


class RetryableError(Exception):
    """429, 5xx, timeouts: worth retrying."""


class JobsAPIError(Exception):
    """A failure after retries, or a non-retryable error (bad key, bad country)."""


class _Cache:
    def __init__(self) -> None:
        s = settings()
        self.path = s.data_dir
        self.ttl = s.cache_ttl_hours * 3600
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(s.data_dir / "adzuna_cache.sqlite", check_same_thread=False)
        self.conn.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, t REAL, v TEXT)")

    def get(self, k: str, ttl: float | None = None) -> dict | None:
        with self._lock:
            row = self.conn.execute("SELECT t, v FROM cache WHERE k=?", (k,)).fetchone()
        if row and time.time() - row[0] < (self.ttl if ttl is None else ttl):
            return json.loads(row[1])
        return None

    def put(self, k: str, v: dict) -> None:
        with self._lock:
            self.conn.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (k, time.time(), json.dumps(v)))
            self.conn.commit()


_cache: _Cache | None = None
stats = {"calls": 0, "cache_hits": 0, "retries": 0, "chaos_injected": 0}


def _get_cache() -> _Cache:
    global _cache
    if _cache is None or _cache.path != settings().data_dir:
        _cache = _Cache()
    return _cache


def cached(parts: list, fetch, ttl_hours: float | None = None):
    """Shared response cache for every data source: same SQLite file, key = hash of the request parts."""
    key = hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()
    c = _get_cache()
    hit = c.get(key, None if ttl_hours is None else ttl_hours * 3600)
    if hit is not None:
        return hit
    data = fetch()
    c.put(key, data)
    return data


def _maybe_chaos() -> None:
    p = settings().chaos
    if p > 0 and random.random() < p:
        stats["chaos_injected"] += 1
        raise RetryableError(random.choice(["chaos: HTTP 429 rate limited", "chaos: read timeout", "chaos: HTTP 503"]))


@retry(
    retry=retry_if_exception_type(RetryableError),
    stop=stop_after_attempt(4),
    wait=wait_exponential_jitter(multiplier=0.5, max=6),
    reraise=True,
    before_sleep=lambda _: stats.__setitem__("retries", stats["retries"] + 1),
)
def _fetch_live(country: str, page: int, params: dict[str, Any]) -> dict:
    _maybe_chaos()
    s = settings()
    q = {"app_id": s.adzuna_app_id, "app_key": s.adzuna_app_key, "content-type": "application/json", **params}
    try:
        r = httpx.get(f"{BASE}/{country}/search/{page}", params=q, timeout=20)
    except (httpx.TimeoutException, httpx.TransportError) as e:
        raise RetryableError(f"network: {type(e).__name__}") from e
    if r.status_code == 429 or r.status_code >= 500:
        raise RetryableError(f"HTTP {r.status_code}")
    if r.status_code >= 400:
        raise JobsAPIError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r.json()


@retry(retry=retry_if_exception_type(RetryableError), stop=stop_after_attempt(4), wait=wait_exponential_jitter(multiplier=0.05, max=0.3), reraise=True,
       before_sleep=lambda _: stats.__setitem__("retries", stats["retries"] + 1))
def _fetch_offline(country: str, page: int, params: dict[str, Any]) -> dict:
    _maybe_chaos()
    from scout.tools import synthetic

    return synthetic.search(country, page, params)


def _to_posting(r: dict, found_by: str) -> Posting:
    loc = r.get("location") or {}
    return Posting(
        id=str(r.get("id")),
        title=(r.get("title") or "").replace("<strong>", "").replace("</strong>", "").strip(),
        company=(r.get("company") or {}).get("display_name"),
        location=loc.get("display_name"),
        created=r.get("created"),
        salary_min=r.get("salary_min"),
        salary_max=r.get("salary_max"),
        salary_is_predicted=str(r.get("salary_is_predicted", "0")) == "1",
        contract_time=r.get("contract_time"),
        contract_type=r.get("contract_type"),
        category=(r.get("category") or {}).get("label"),
        description=(r.get("description") or "").replace("<strong>", "").replace("</strong>", ""),
        url=r.get("redirect_url"),
        found_by=found_by,
    )


def search(country: str, title: str, where: str = "", distance_km: int = 25, max_days_old: int = 30, page: int = 1, per_page: int = 50, salary_only: bool = False) -> tuple[int, list[Posting]]:
    """One page of results. Returns (total count Adzuna reports, postings). Raises JobsAPIError after retries.
    salary_only=True asks Adzuna for ads with a salary only (it may still include its own salary guesses: callers
    drop those)."""
    params: dict[str, Any] = {"title_only": title, "results_per_page": per_page, "max_days_old": max_days_old, "sort_by": "date"}
    if salary_only:
        params["salary_min"] = 1
    if where:
        params["where"] = where
        params["distance"] = distance_km
    offline = settings().use_offline_jobs
    key = hashlib.sha1(json.dumps([offline and synthetic.VERSION, country, page, params], sort_keys=True).encode()).hexdigest()
    cache = _get_cache()
    hit = cache.get(key)
    if hit is not None:
        stats["cache_hits"] += 1
        data = hit
    else:
        stats["calls"] += 1
        try:
            data = (_fetch_offline if offline else _fetch_live)(country, page, params)
        except RetryableError as e:
            raise JobsAPIError(f"gave up after retries: {e}") from e
        cache.put(key, data)
    results = [_to_posting(r, title) for r in data.get("results", [])]
    return int(data.get("count", len(results))), results
