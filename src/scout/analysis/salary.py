"""Salary normalisation. Pure Python: every pay number in the brief comes from here.

Rules (each one is tested in tests/test_salary.py):
1. Adzuna's *predicted* salaries are excluded. Adzuna estimates a salary for postings that don't state one
   (`salary_is_predicted = 1`); counting those would inflate the disclosure share and skew the median.
2. A posting's pay is the midpoint of min and max (or whichever one exists).
3. The period comes from the posting text if it says one (per hour, per month...), otherwise from the size of
   the number using per-currency thresholds (a USD figure of 45 is hourly, 45,000 is yearly).
4. Everything is annualised: hour x 2080, day x 260, week x 52, month x 12.
5. Annual values outside a per-country plausible band are dropped and counted, not silently kept.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from scout.analysis.countries import get
from scout.schemas import PayStats, Posting

ANNUALISE = {"hour": 2080, "day": 260, "week": 52, "month": 12, "year": 1}


@dataclass
class PayPoint:
    posting_id: str
    annual: float
    period: str


@dataclass
class PayResult:
    points: list[PayPoint]
    predicted_excluded: list[str]
    dropped: list[str]
    undisclosed: list[str]


def infer_period(value: float, country: str | None, hint: str | None = None) -> str:
    if hint and hint in ANNUALISE:
        return hint
    c = get(country)
    if c is None:
        return "year"
    b = c.bands
    if value <= b.hour_max:
        return "hour"
    if value <= b.day_max:
        return "day"
    if value <= b.month_max:
        return "month"
    return "year"


def normalise(postings: list[Posting], country: str | None, period_hints: dict[str, str] | None = None) -> PayResult:
    period_hints = period_hints or {}
    c = get(country)
    res = PayResult([], [], [], [])
    for p in postings:
        if p.salary_is_predicted:
            res.predicted_excluded.append(p.id)
            continue
        vals = [v for v in (p.salary_min, p.salary_max) if v is not None and v > 0]
        if not vals:
            res.undisclosed.append(p.id)
            continue
        mid = sum(vals) / len(vals)
        period = infer_period(mid, country, period_hints.get(p.id))
        annual = mid * ANNUALISE[period]
        if c and not (c.bands.year_min <= annual <= c.bands.year_max):
            res.dropped.append(p.id)
            continue
        res.points.append(PayPoint(p.id, annual, period))
    return res


def percentile(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolation percentile, q in [0, 1]."""
    if not sorted_vals:
        raise ValueError("empty")
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def pay_stats(res: PayResult, total: int, currency: str) -> PayStats:
    vals = sorted(p.annual for p in res.points)
    n = len(vals)
    return PayStats(
        currency=currency,
        n_disclosed=n,
        n_predicted_excluded=len(res.predicted_excluded),
        n_dropped_outliers=len(res.dropped),
        share_disclosed=(n / total) if total else 0.0,
        median=statistics.median(vals) if n else None,
        p25=percentile(vals, 0.25) if n else None,
        p75=percentile(vals, 0.75) if n else None,
        min=vals[0] if n else None,
        max=vals[-1] if n else None,
        hourly_converted=sum(1 for p in res.points if p.period == "hour"),
        monthly_converted=sum(1 for p in res.points if p.period == "month"),
    )
