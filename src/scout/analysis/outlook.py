"""Hiring outlook scorecard. Each signal adds difficulty points (+1 harder, -1 easier, 0 neutral).

Score >= 2 -> Hard to fill, 0..1 -> Competitive, <= -1 -> Favourable.

Postings show *demand*, not supply, so every signal here is a proxy. The scorecard is written into the run notes
so a CSM can see exactly why the agent said what it said, and disagree.
"""

from __future__ import annotations

from scout.schemas import OutlookRating, OutlookSignal


def score(
    relevant: int,
    fresh_7d_share: float,
    distinct_employers: int,
    top5_share: float,
    senior_share: float,
    junior_share: float,
    pay_spread: float | None,
) -> tuple[list[OutlookSignal], int, OutlookRating]:
    s: list[OutlookSignal] = []

    if fresh_7d_share >= 0.40:
        s.append(OutlookSignal(name="Posting freshness", value=f"{fresh_7d_share:.0%} posted in the last 7 days", points=1, why="Many new ads: employers are hiring now"))
    elif fresh_7d_share <= 0.15:
        s.append(OutlookSignal(name="Posting freshness", value=f"{fresh_7d_share:.0%} posted in the last 7 days", points=-1, why="Few new ads: hiring pace is slow"))
    else:
        s.append(OutlookSignal(name="Posting freshness", value=f"{fresh_7d_share:.0%} posted in the last 7 days", points=0, why="Normal hiring pace"))

    breadth = distinct_employers / relevant if relevant else 0
    if relevant >= 10 and breadth >= 0.6 and top5_share < 0.35:
        s.append(OutlookSignal(name="Employer competition", value=f"{distinct_employers} employers, top 5 hold {top5_share:.0%}", points=1, why="Many different employers chase the same profile"))
    elif top5_share >= 0.6:
        s.append(OutlookSignal(name="Employer competition", value=f"{distinct_employers} employers, top 5 hold {top5_share:.0%}", points=-1, why="Demand is concentrated in a few employers"))
    else:
        s.append(OutlookSignal(name="Employer competition", value=f"{distinct_employers} employers, top 5 hold {top5_share:.0%}", points=0, why="Mixed employer base"))

    if senior_share >= 0.5:
        s.append(OutlookSignal(name="Seniority asked", value=f"{senior_share:.0%} senior or lead", points=1, why="Experienced talent is scarcer"))
    elif junior_share >= 0.5:
        s.append(OutlookSignal(name="Seniority asked", value=f"{junior_share:.0%} intern or junior", points=-1, why="Entry-level talent pools are larger"))
    else:
        s.append(OutlookSignal(name="Seniority asked", value="Mostly mid-level or mixed", points=0, why="Neutral"))

    if relevant >= 150:
        s.append(OutlookSignal(name="Demand volume", value=f"{relevant} relevant postings", points=1, why="High volume of open roles"))
    elif relevant < 15:
        s.append(OutlookSignal(name="Demand volume", value=f"{relevant} relevant postings", points=0, why="Thin data: low demand or a niche role; treat with care"))
    else:
        s.append(OutlookSignal(name="Demand volume", value=f"{relevant} relevant postings", points=0, why="Moderate volume"))

    if pay_spread is not None and pay_spread >= 0.6:
        s.append(OutlookSignal(name="Pay spread", value=f"Middle half of pay spans {pay_spread:.0%} of the median", points=1, why="Wide pay range: some employers pay a premium to win talent"))

    total = sum(x.points for x in s)
    rating: OutlookRating = "Hard to fill" if total >= 2 else ("Competitive" if total >= 0 else "Favourable")
    return s, total, rating
