"""Builds the stats table: every number the brief may use, each with an id and the postings behind it."""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from scout.analysis import countries, demand, outlook, salary, skills
from scout.schemas import EmployerCount, MarketStats, Posting, PostingFacts, SkillCount, Stat

SENIOR = {"senior", "lead"}
JUNIOR = {"intern", "junior"}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


def _pct(x: float) -> float:
    return round(x * 100, 1)


def compute_stats(
    relevant: list[Posting],
    fetched: int,
    facts: list[PostingFacts],
    country: str | None,
    window_days: int,
    today: date | None = None,
) -> MarketStats:
    today = today or date.today()
    c = countries.get(country)
    currency = c.currency if c else "USD"
    n = len(relevant)
    ids = [p.id for p in relevant]
    fact_by_id = {f.posting_id: f for f in facts if f.posting_id in set(ids)}
    st: dict[str, Stat] = {}

    def add(stat: Stat) -> None:
        st[stat.id] = stat

    # ---- demand & volume
    add(Stat(id="relevant_postings", label="Relevant postings analysed", value=n, display=str(n), n=n, posting_ids=ids))
    add(Stat(id="fetched_postings", label="Postings fetched (after de-duplication)", value=fetched, display=str(fetched), n=fetched))
    add(Stat(id="window_days", label="Search window (days)", value=window_days, display=f"{window_days} days", n=n))

    rec = demand.recency(relevant, today)
    dated = n - len(rec["unknown"])
    fresh7 = len(rec["7d"]) / dated if dated else 0.0
    fresh30 = (len(rec["7d"]) + len(rec["30d"])) / dated if dated else 0.0
    add(Stat(id="fresh_7d_share", label="Share posted in the last 7 days", value=_pct(fresh7), display=f"{fresh7:.0%}", n=dated, posting_ids=rec["7d"], alt_values=[len(rec["7d"])]))
    add(Stat(id="fresh_30d_share", label="Share posted in the last 30 days", value=_pct(fresh30), display=f"{fresh30:.0%}", n=dated, posting_ids=rec["7d"] + rec["30d"], alt_values=[len(rec["7d"]) + len(rec["30d"])]))

    emp = demand.employers(relevant)
    ranked = sorted(emp.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    top5_ids = [pid for _, pids in ranked[:5] for pid in pids]
    top5_share = len(top5_ids) / n if n else 0.0
    add(Stat(id="distinct_employers", label="Distinct hiring employers", value=len(emp), display=str(len(emp)), n=n, posting_ids=ids))
    add(Stat(id="top5_employer_share", label="Share of postings from the top 5 employers", value=_pct(top5_share), display=f"{top5_share:.0%}", n=n, posting_ids=top5_ids, alt_values=[len(top5_ids)]))
    employer_counts = []
    for name, pids in ranked[:8]:
        sid = f"employer:{slug(name)}"
        add(Stat(id=sid, label=f"Postings from {name}", value=len(pids), display=str(len(pids)), n=n, posting_ids=pids, alt_values=[_pct(len(pids) / n) if n else 0]))
        employer_counts.append(EmployerCount(company=name, count=len(pids), stat_id=sid))

    # ---- compensation
    hints = {pid: f.pay_period for pid, f in fact_by_id.items() if f.pay_period != "unknown"}
    pay_res = salary.normalise(relevant, country, hints)
    pay = salary.pay_stats(pay_res, n, currency)
    pay_ids = [p.posting_id for p in pay_res.points]
    spread = ((pay.p75 - pay.p25) / pay.median) if pay.median else None
    consistent_pay = spread is not None and spread <= 0.5
    add(Stat(id="pay_disclosed_share", label="Share of postings that state pay (Adzuna estimates excluded)", value=_pct(pay.share_disclosed), display=f"{pay.share_disclosed:.0%}", n=n, posting_ids=pay_ids, alt_values=[pay.n_disclosed]))
    for key, val, label in [
        ("pay_median", pay.median, "Median annual pay"),
        ("pay_p25", pay.p25, "25th percentile annual pay"),
        ("pay_p75", pay.p75, "75th percentile annual pay"),
    ]:
        add(Stat(id=key, label=f"{label} ({currency})", value=round(val) if val is not None else None, display=countries.format_money(val, country), n=pay.n_disclosed, posting_ids=pay_ids, consistent=consistent_pay))

    # ---- skills
    skills_by_posting = {pid: f.skills for pid, f in fact_by_id.items()}
    counted = skills.count_skills(skills_by_posting)
    analysed = len(fact_by_id) or n
    skill_counts = []
    for name, pids in sorted(counted.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:15]:
        share = len(pids) / analysed if analysed else 0
        sid = f"skill:{slug(name)}"
        add(Stat(id=sid, label=f"Postings asking for {name}", value=_pct(share), display=f"{share:.0%}", n=analysed, posting_ids=sorted(pids), alt_values=[len(pids)], consistent=share >= 0.25))
        skill_counts.append(SkillCount(skill=name, count=len(pids), share=share, stat_id=sid))

    # ---- seniority & work mode
    sen = Counter(f.seniority for f in fact_by_id.values())
    mode = Counter(f.work_mode for f in fact_by_id.values())
    for level, cnt in sen.items():
        pids = [pid for pid, f in fact_by_id.items() if f.seniority == level]
        add(Stat(id=f"seniority:{level}", label=f"Share at {level} level", value=_pct(cnt / analysed), display=f"{cnt / analysed:.0%}", n=analysed, posting_ids=pids, alt_values=[cnt]))
    for m, cnt in mode.items():
        pids = [pid for pid, f in fact_by_id.items() if f.work_mode == m]
        add(Stat(id=f"work_mode:{m}", label=f"Share {m}", value=_pct(cnt / analysed), display=f"{cnt / analysed:.0%}", n=analysed, posting_ids=pids, alt_values=[cnt]))

    known = sum(v for k, v in sen.items() if k != "unspecified")
    senior_share = sum(sen[k] for k in SENIOR) / known if known else 0.0
    junior_share = sum(sen[k] for k in JUNIOR) / known if known else 0.0

    signals, total, rating = outlook.score(n, fresh7, len(emp), top5_share, senior_share, junior_share, spread)

    return MarketStats(
        relevant=n,
        fetched=fetched,
        stats=st,
        skills=skill_counts,
        employers=employer_counts,
        pay=pay,
        seniority_mix=dict(sen),
        work_mode_mix=dict(mode),
        outlook_signals=signals,
        outlook_score=total,
        outlook=rating,
    )
