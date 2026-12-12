"""Salary normalisation. Pure Python: every pay number in the brief comes from here.

Rules (each one is tested in tests/test_salary.py):
1. Adzuna's *predicted* salaries are excluded. Adzuna estimates a salary for postings that don't state one
   (`salary_is_predicted = 1`); counting those would inflate the disclosure share and skew the median.
2. A posting's pay is the midpoint of min and max (or whichever one exists).
3. The period comes from the posting text if it says one (per hour, per month...), otherwise from the size of
   the number using per-currency thresholds (a USD figure of 45 is hourly, 45,000 is yearly).
4. Everything is annualised: hour x 2080, day x 260, week x 52, month x 12.
5. Annual values outside a per-country plausible band are dropped and counted, not silently kept.
   So are values under a third or over three times the median of the rest of the sample (8+ salaries): a
   senior engineer ad saying "10" is a typo or a parsing slip, not a $20,800 job.
6. One company counts for at most `cap` salaries (its newest ads), so one busy employer or agency posting the same
   job 25 times cannot set the market rate on its own.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from scout.analysis.countries import get
from scout.analysis.demand import employers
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
    return drop_relative_outliers(res)


OUTLIER_FACTOR = 3.0


def drop_relative_outliers(res: PayResult, factor: float = OUTLIER_FACTOR, min_n: int = 8) -> PayResult:
    """Drop pay far from the sample's own median (rule 5, second part). Needs min_n salaries to judge."""
    if len(res.points) < min_n:
        return res
    med = statistics.median(p.annual for p in res.points)
    keep = [p for p in res.points if med / factor <= p.annual <= med * factor]
    gone = [p.posting_id for p in res.points if not (med / factor <= p.annual <= med * factor)]
    return PayResult(keep, res.predicted_excluded, res.dropped + gone, res.undisclosed)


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


def cap_per_company(res: PayResult, postings: list[Posting], cap: int) -> tuple[PayResult, list[str]]:
    """Keep at most `cap` salaries per company (the newest). Ads with no company name are never capped.
    Returns the capped result and the ids left out."""
    if cap <= 0:
        return res, []
    by_id = {p.id: p for p in postings}
    co_of = {pid: name for name, pids in employers(postings).items() for pid in pids}
    kept: list[PayPoint] = []
    out: list[str] = []
    per: dict[str, int] = {}
    for pt in sorted(res.points, key=lambda x: ((by_id[x.posting_id].created or "") if x.posting_id in by_id else ""), reverse=True):
        co = co_of.get(pt.posting_id)
        if co is not None:
            per[co] = per.get(co, 0) + 1
            if per[co] > cap:
                out.append(pt.posting_id)
                continue
        kept.append(pt)
    keep_order = {pt.posting_id: i for i, pt in enumerate(res.points)}
    kept.sort(key=lambda x: keep_order[x.posting_id])
    return PayResult(kept, res.predicted_excluded, res.dropped, res.undisclosed), out
