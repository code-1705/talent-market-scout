"""Hiring outlook scorecard. Each signal adds difficulty points (+1 harder, -1 easier, 0 neutral).

Score >= 2 -> Hard to fill, 0..1 -> Competitive, <= -1 -> Favourable.

Postings show *demand*, not supply, so every signal here is a proxy. The scorecard is written into the run notes
so a CSM can see exactly why the agent said what it said, and disagree.
"""

from __future__ import annotations

from scout.schemas import OutlookRating, OutlookSignal


def score(
    relevant: int,
    fresh_7d_share: float | None,
    distinct_employers: int,
    top5_share: float,
    senior_share: float,
    junior_share: float,
    pay_spread: float | None,
    repost_share: float | None = None,
    applicants_median: float | None = None,
    trend_12m: float | None = None,
) -> tuple[list[OutlookSignal], int, OutlookRating]:
    s: list[OutlookSignal] = []

    if relevant < 10:  # a share of a handful of ads says nothing about hiring speed
        s.append(OutlookSignal(name="New job ads", value=f"{relevant} matching ads", points=0, why="Too few ads to judge how fast companies are hiring"))
    elif fresh_7d_share is None:  # big market, newest ads only, and the job board's own counts were not available
        s.append(OutlookSignal(name="New job ads", value="not measured", points=0, why="We read only the newest ads, so we cannot tell how many went up this week"))
    elif fresh_7d_share >= 0.40:
        s.append(OutlookSignal(name="New job ads", value=f"{fresh_7d_share:.0%} went up this week", points=1, why="Lots of new ads, so companies are hiring right now"))
    elif fresh_7d_share <= 0.15:
        s.append(OutlookSignal(name="New job ads", value=f"{fresh_7d_share:.0%} went up this week", points=-1, why="Few new ads, so hiring has slowed down"))
    else:
        s.append(OutlookSignal(name="New job ads", value=f"{fresh_7d_share:.0%} went up this week", points=0, why="Normal number of new ads"))

    breadth = distinct_employers / relevant if relevant else 0
    if relevant >= 10 and breadth >= 0.6 and top5_share < 0.35:
        s.append(OutlookSignal(name="Companies competing", value=f"{distinct_employers} hiring", points=1, why="Many different companies want the same people"))
    elif top5_share >= 0.6:
        s.append(OutlookSignal(name="Companies competing", value=f"{distinct_employers} hiring", points=-1, why="A few companies post most of the ads"))
    else:
        s.append(OutlookSignal(name="Companies competing", value=f"{distinct_employers} hiring", points=0, why="A normal mix of companies"))

    if senior_share >= 0.5:
        s.append(OutlookSignal(name="Experience asked for", value=f"{senior_share:.0%} of ads that state a level want senior people", points=1, why="Experienced people are harder to find"))
    elif junior_share >= 0.5:
        s.append(OutlookSignal(name="Experience asked for", value=f"{junior_share:.0%} of ads that state a level want junior people", points=-1, why="There are many more junior candidates"))
    else:
        s.append(OutlookSignal(name="Experience asked for", value="Mostly mid-level", points=0, why="No strong effect either way"))

    if relevant >= 150:
        s.append(OutlookSignal(name="Number of open jobs", value=f"{relevant} job ads", points=1, why="A lot of open jobs to compete with"))
    elif relevant < 15:
        s.append(OutlookSignal(name="Number of open jobs", value=f"{relevant} job ads", points=0, why="Very few ads, so this is a rare role; treat the numbers with care"))
    else:
        s.append(OutlookSignal(name="Number of open jobs", value=f"{relevant} job ads", points=0, why="A normal number of open jobs"))

    if pay_spread is not None and pay_spread >= 0.6:
        s.append(OutlookSignal(name="Pay differences", value="Pay varies a lot", points=1, why="Some companies pay much more to win people"))

    if repost_share is not None:
        if repost_share >= 0.10:
            s.append(OutlookSignal(name="Ads posted again", value=f"{repost_share:.0%} posted more than once", points=1, why="Companies keep re-posting, so these jobs stay open"))
        else:
            s.append(OutlookSignal(name="Ads posted again", value=f"{repost_share:.0%} posted more than once", points=0, why="Few jobs are re-posted"))

    if applicants_median is not None:  # shown, not scored: Reed counts only people who applied through Reed
        s.append(OutlookSignal(name="People applying", value=f"typically {applicants_median:g} per ad on Reed", points=0,
                               why="Reed applications only, so not scored: the real number is higher"))

    if trend_12m is not None:  # Indeed Hiring Lab: job ads for this kind of job across the country, vs a year ago
        if trend_12m >= 10:
            s.append(OutlookSignal(name="Market trend", value=f"job ads up {trend_12m:g}% in a year", points=1, why="Nationally, more companies advertise this kind of job than a year ago"))
        elif trend_12m <= -10:
            s.append(OutlookSignal(name="Market trend", value=f"job ads down {abs(trend_12m):g}% in a year", points=-1, why="Nationally, fewer companies advertise this kind of job than a year ago"))
        else:
            s.append(OutlookSignal(name="Market trend", value=f"job ads {'up' if trend_12m >= 0 else 'down'} {abs(trend_12m):g}% in a year", points=0, why="Nationally, demand is about the same as a year ago"))

    total = sum(x.points for x in s)
    rating: OutlookRating = "Hard to fill" if total >= 2 else ("Competitive" if total >= 0 else "Favourable")
    return s, total, rating
