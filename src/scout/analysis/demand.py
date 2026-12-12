"""Demand and volume: how many postings, how fresh, who is hiring."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime

from scout.schemas import Posting

_NOISE_EMPLOYERS = {"", "unknown", "confidential", "n/a", "not specified", "company confidential"}


def posting_age_days(p: Posting, today: date) -> int | None:
    if not p.created:
        return None
    try:
        d = datetime.fromisoformat(p.created.replace("Z", "+00:00")).date()
    except ValueError:
        return None
    return max(0, (today - d).days)


def recency(postings: list[Posting], today: date) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {"7d": [], "30d": [], "older": [], "unknown": []}
    for p in postings:
        age = posting_age_days(p, today)
        if age is None:
            buckets["unknown"].append(p.id)
        elif age <= 7:
            buckets["7d"].append(p.id)
        elif age <= 30:
            buckets["30d"].append(p.id)
        else:
            buckets["older"].append(p.id)
    return buckets


def normalise_employer(name: str | None) -> str | None:
    if not name:
        return None
    n = re.sub(r"\s+", " ", name).strip()
    if n.lower() in _NOISE_EMPLOYERS:
        return None
    return n


def employers(postings: list[Posting]) -> dict[str, list[str]]:
    """employer -> posting ids, merging case and legal-form variants ('Oracle' == 'Oracle Corporation' == 'ORACLE Inc.')."""
    by_key: dict[str, list[str]] = defaultdict(list)
    display: dict[str, str] = {}
    for p in postings:
        e = normalise_employer(p.company)
        if not e:
            continue
        base = re.sub(r"[\s,.]+(corporation|corp|incorporated|inc|llc|l\.l\.c|ltd|limited|plc|gmbh|co)\.?$", "", e.strip(), flags=re.I)
        k = re.sub(r"[^a-z0-9]", "", base.lower()) or re.sub(r"[^a-z0-9]", "", e.lower())
        by_key[k].append(p.id)
        if e == e.lower() and re.fullmatch(r"[a-z0-9-]+", e):  # a slug such as "base-power" -> "Base Power"
            e = e.replace("-", " ").title()
        if k not in display or len(e) < len(display[k]):  # show the shortest form, e.g. "Oracle"
            display[k] = e
    return {display[k]: ids for k, ids in by_key.items()}


def dedupe_key(p: Posting) -> str:
    """Near-duplicate key: same title, employer and place = same job re-posted on another board."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())  # noqa: E731
    return f"{norm(p.title)}|{norm(p.company)}|{norm(p.location)}"
