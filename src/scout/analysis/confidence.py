"""Confidence tags. Rule-based so the same evidence always gets the same tag.

| Tag    | Rule                                                                   |
|--------|------------------------------------------------------------------------|
| High   | base sample n >= 30 AND the evidence is consistent                     |
| Medium | n >= 10, or n >= 30 but inconsistent                                   |
| Low    | n < 10                                                                 |

"Consistent" means: pay spread (IQR / median) <= 0.5; a skill share >= 25%; volume and recency are always
consistent because they are plain counts. Thresholds: 30 is the usual rule-of-thumb for a stable median and a
share estimate within about +/-15 points; under 10 postings a single employer can swing the result.

An insight that cites several stats takes the *weakest* tag among them.
"""

from __future__ import annotations

from scout.schemas import Confidence, Stat

HIGH_N = 30
MEDIUM_N = 10
_ORDER = {"Low": 0, "Medium": 1, "High": 2}


def tag(n: int, consistent: bool = True) -> Confidence:
    if n >= HIGH_N and consistent:
        return "High"
    if n >= MEDIUM_N:
        return "Medium"
    return "Low"


def stat_confidence(stat: Stat) -> Confidence:
    return tag(stat.n, stat.consistent)


def weakest(tags: list[Confidence]) -> Confidence:
    return min(tags, key=lambda t: _ORDER[t]) if tags else "Low"
