"""The verifier: every number the LLM writes must match a number in the stats table.

This is what makes "every number traces back to real postings" true instead of hoped for.
"""

from __future__ import annotations

import re
from datetime import date

from scout.schemas import BriefDraft, MarketStats

_MULT = {"k": 1e3, "K": 1e3, "L": 1e5, "lakh": 1e5, "lakhs": 1e5, "LPA": 1e5, "Cr": 1e7, "crore": 1e7, "crores": 1e7, "M": 1e6, "million": 1e6}

_NUM = re.compile(
    r"(?<![\w.])(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(?P<suf>%|k|K|LPA|L|lakhs?|Cr|crores?|M|million)?(?![\w])"
)

FREE_MAX = 10  # small integers ("top 3 skills", "2-3 sentences") are allowed without a stat


def extract_numbers(text: str) -> list[tuple[str, float, bool]]:
    """Returns (raw text, value, is_percent) for each number in the text."""
    out = []
    for m in _NUM.finditer(text or ""):
        raw = m.group(0)
        val = float(m.group("num").replace(",", ""))
        suf = m.group("suf")
        is_pct = suf == "%"
        if suf and not is_pct:
            val *= _MULT[suf]
        out.append((raw.strip(), val, is_pct))
    return out


def allowed_numbers(stats: MarketStats) -> list[float]:
    vals: list[float] = []
    for s in stats.stats.values():
        if s.value is not None:
            vals.append(float(s.value))
        vals.extend(float(a) for a in s.alt_values)
    for sk in stats.skills:
        vals.append(float(sk.count))
    for sig in stats.outlook_signals:  # the difficulty signals the writer explains ("77% of ads that state a level ...")
        vals.extend(v for _, v, _ in extract_numbers(sig.value))
    return vals


def _matches(v: float, allowed: list[float]) -> bool:
    return any(abs(v - a) <= max(0.51, 0.02 * abs(a)) for a in allowed)


def check_text(text: str, allowed: list[float], where: str) -> list[str]:
    issues = []
    this_year = date.today().year
    for raw, v, _ in extract_numbers(text):
        if v <= FREE_MAX and float(v).is_integer():
            continue
        if v in (this_year, this_year - 1, this_year + 1):
            continue
        if 2000 <= v <= this_year and float(v).is_integer() and re.search(
            r"\b(?:since|in|from|before|after|of|early|late|mid|jan\w*|feb\w*|mar\w*|apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*)[\s-]+" + re.escape(raw) + r"\b", text, re.I):
            continue  # a calendar year such as "since 2020" (the Hiring Lab trend starts there), not a market figure
        if re.search(re.escape(raw) + r"[\s-]*(?:months?|weeks?|days?|years? ago)\b", text) and v <= 24:
            continue  # a time span such as "12 months" or "3 months", not a market figure
        if not _matches(v, allowed):
            issues.append(f"{where}: the number '{raw}' does not match any stat in the table")
    return issues


def verify_draft(draft: BriefDraft, stats: MarketStats) -> list[str]:
    issues: list[str] = []
    allowed = allowed_numbers(stats)
    known_ids = set(stats.stats)

    issues += check_text(draft.summary, allowed, "summary")
    issues += check_text(draft.jd_opener, allowed, "jd_opener")
    issues += check_text(draft.outlook_reason, allowed, "outlook_reason")
    for i, ins in enumerate(draft.insights, 1):
        bad = [s for s in ins.stat_ids if s not in known_ids]
        if bad:
            issues.append(f"insight {i}: unknown stat ids {bad}")
        for part in (ins.headline, ins.claim, ins.so_what):
            issues += check_text(part, allowed, f"insight {i}")

    zero = re.compile(r"(?<![\d.])0\s?%|\bonly 0\b|(?<![\d.,])0 (?:matching |current )?(?:job )?ads\b", re.I)
    parts = [("summary", draft.summary), ("outlook_reason", draft.outlook_reason)] + [(f"insight {i}", f"{x.headline} {x.claim} {x.so_what}") for i, x in enumerate(draft.insights, 1)]
    for where, text in parts:
        if zero.search(text or ""):
            issues.append(f"{where}: write 'no ads' or 'no ads show a salary' instead of '{zero.search(text).group(0)}'")

    if stats.skills:
        observed = {s.skill.lower() for s in stats.skills}
        from scout.brief import NO_SKILLS

        for sk in draft.lead_skills:
            if sk != NO_SKILLS and sk.lower() not in observed:
                issues.append(f"lead_skills: '{sk}' is not among the skills found in the postings")
    return issues
