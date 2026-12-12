"""Builds the stats table: every number the brief may use, each with an id and the postings behind it."""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta

from scout.analysis import countries, demand, outlook, salary, skills
from scout.schemas import Bucket, EmployerCount, LevelPay, MarketStats, Posting, PostingFacts, SkillCount, Stat, TitleCount

SENIOR = {"senior", "lead"}
LEVELS = ["intern", "junior", "mid", "senior", "lead"]


def _nice_step(span: float, bins: int = 12) -> float:
    raw = span / bins if span > 0 else 1
    exp = 10 ** math.floor(math.log10(raw))
    for f in (1, 2, 2.5, 5, 10):
        if raw <= f * exp:
            return f * exp
    return 10 * exp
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
    add(Stat(id="relevant_postings", label="Matching job ads", value=n, display=str(n), n=n, posting_ids=ids))
    add(Stat(id="fetched_postings", label="Job ads found before filtering", value=fetched, display=str(fetched), n=fetched))
    add(Stat(id="window_days", label="Time period searched", value=window_days, display=f"{window_days} days", n=n))

    rec = demand.recency(relevant, today)
    dated = n - len(rec["unknown"])
    fresh7 = len(rec["7d"]) / dated if dated else 0.0
    fresh30 = (len(rec["7d"]) + len(rec["30d"])) / dated if dated else 0.0
    add(Stat(id="fresh_7d_share", label="Job ads posted in the last 7 days", value=_pct(fresh7), display=f"{fresh7:.0%}", n=dated, posting_ids=rec["7d"], alt_values=[len(rec["7d"])]))
    add(Stat(id="fresh_30d_share", label="Job ads posted in the last 30 days", value=_pct(fresh30), display=f"{fresh30:.0%}", n=dated, posting_ids=rec["7d"] + rec["30d"], alt_values=[len(rec["7d"]) + len(rec["30d"])]))

    emp = demand.employers(relevant)
    ranked = sorted(emp.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    top5_ids = [pid for _, pids in ranked[:5] for pid in pids]
    top5_share = len(top5_ids) / n if n else 0.0
    add(Stat(id="distinct_employers", label="Companies hiring", value=len(emp), display=str(len(emp)), n=n, posting_ids=ids))
    add(Stat(id="top5_employer_share", label="Share of ads from the 5 busiest companies", value=_pct(top5_share), display=f"{top5_share:.0%}", n=n, posting_ids=top5_ids, alt_values=[len(top5_ids)]))
    employer_counts = []
    for name, pids in ranked[:8]:
        sid = f"employer:{slug(name)}"
        add(Stat(id=sid, label=f"Job ads from {name}", value=len(pids), display=str(len(pids)), n=n, posting_ids=pids, alt_values=[_pct(len(pids) / n) if n else 0]))
        employer_counts.append(EmployerCount(company=name, count=len(pids), stat_id=sid))

    # ---- compensation
    hints = {pid: f.pay_period for pid, f in fact_by_id.items() if f.pay_period != "unknown"}
    pay_res = salary.normalise(relevant, country, hints)
    pay = salary.pay_stats(pay_res, n, currency)
    pay_ids = [p.posting_id for p in pay_res.points]
    spread = ((pay.p75 - pay.p25) / pay.median) if pay.median else None
    consistent_pay = spread is not None and spread <= 0.5
    add(Stat(id="pay_disclosed_share", label="Job ads that show a salary", value=_pct(pay.share_disclosed), display=f"{pay.share_disclosed:.0%}", n=n, posting_ids=pay_ids, alt_values=[pay.n_disclosed]))
    for key, val, label in [
        ("pay_median", pay.median, "Typical yearly pay (middle value)"),
        ("pay_p25", pay.p25, "Lower end of the usual pay range"),
        ("pay_p75", pay.p75, "Upper end of the usual pay range"),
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
        add(Stat(id=sid, label=f"Job ads asking for {name}", value=_pct(share), display=f"{share:.0%}", n=analysed, posting_ids=sorted(pids), alt_values=[len(pids)], consistent=share >= 0.25))
        r = round(share * 100)  # tier by the rounded % people see, so "25%" never lands in "under 25%"
        tier = "must-have" if r >= 50 else ("common" if r >= 25 else "differentiator")
        skill_counts.append(SkillCount(skill=name, count=len(pids), share=share, stat_id=sid, tier=tier))

    # ---- seniority & work mode
    sen = Counter(f.seniority for f in fact_by_id.values())
    mode = Counter(f.work_mode for f in fact_by_id.values())
    for level, cnt in sen.items():
        pids = [pid for pid, f in fact_by_id.items() if f.seniority == level]
        add(Stat(id=f"seniority:{level}", label=f"Job ads at {level} level", value=_pct(cnt / analysed), display=f"{cnt / analysed:.0%}", n=analysed, posting_ids=pids, alt_values=[cnt]))
    for m, cnt in mode.items():
        pids = [pid for pid, f in fact_by_id.items() if f.work_mode == m]
        add(Stat(id=f"work_mode:{m}", label=f"Job ads that are {m}", value=_pct(cnt / analysed), display=f"{cnt / analysed:.0%}", n=analysed, posting_ids=pids, alt_values=[cnt]))

    # ---- pay distribution (histogram) and pay by seniority
    hist: list[Bucket] = []
    if len(pay_res.points) >= 3:
        lo_v, hi_v = min(p.annual for p in pay_res.points), max(p.annual for p in pay_res.points)
        step = _nice_step(hi_v - lo_v)
        start = math.floor(lo_v / step) * step
        nb = min(16, max(1, math.ceil((hi_v - start) / step + 1e-9)))
        for b in range(nb):
            lo, hi = start + b * step, start + (b + 1) * step
            pids = [p.posting_id for p in pay_res.points if lo <= p.annual < hi or (b == nb - 1 and p.annual == hi)]
            hist.append(Bucket(label=f"{countries.format_money(lo, country)}–{countries.format_money(hi, country)}", count=len(pids), posting_ids=pids, lo=lo, hi=hi))
    by_level: list[LevelPay] = []
    level_of = {pid: f.seniority for pid, f in fact_by_id.items()}
    grouped: dict[str, list] = defaultdict(list)
    for pt in pay_res.points:
        grouped[level_of.get(pt.posting_id, "unspecified")].append(pt)
    for level in LEVELS:
        pts = grouped.get(level, [])
        if len(pts) >= 3:
            med = statistics.median(p.annual for p in pts)
            sid = f"pay_median:{level}"
            add(Stat(id=sid, label=f"Typical yearly pay at {level} level ({currency})", value=round(med), display=countries.format_money(med, country), n=len(pts), posting_ids=[p.posting_id for p in pts], consistent=len(pts) >= 10))
            by_level.append(LevelPay(level=level, median=med, n=len(pts), stat_id=sid))

    # ---- postings per week (newest week last)
    weeks = max(1, window_days // 7)  # full weeks only, so the oldest bar is not a misleading partial week
    ages = {p.id: demand.posting_age_days(p, today) for p in relevant}
    weekly: list[Bucket] = []
    for w in reversed(range(weeks)):
        pids = [pid for pid, a in ages.items() if a is not None and 7 * w <= a < 7 * (w + 1)]
        start_d = today - timedelta(days=7 * w + 6)
        weekly.append(Bucket(label=start_d.strftime("%d %b").lstrip("0"), count=len(pids), posting_ids=pids))

    # ---- most used job titles (evidence for the suggested title)
    # Group by core title: seniority words and bracketed/after-dash extras removed, so "Senior Data Analyst" and
    # "Data Analyst - Marketing" both count as "Data Analyst". Display uses the most common original casing.
    title_ids: dict[str, list[str]] = defaultdict(list)
    shown: dict[str, Counter] = defaultdict(Counter)
    for p in relevant:
        core = re.split(r"\s[-–|(/,]\s?|\s*\(", p.title)[0]
        core = re.sub(r"\b(senior|sr\.?|junior|jr\.?|lead|principal|staff|head of|associate|entry[- ]level|graduate|trainee|intern|i{1,3}|[1-3])\b", " ", core, flags=re.I)
        core = re.sub(r"\s+", " ", core).strip() or p.title.strip()
        title_ids[core.lower()].append(p.id)
        shown[core.lower()][core] += 1
    titles = []
    for key, pids in sorted(title_ids.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]:
        t = shown[key].most_common(1)[0][0]
        sid = f"title:{slug(t)}"
        add(Stat(id=sid, label=f"Job ads titled '{t}' (any level)", value=len(pids), display=str(len(pids)), n=n, posting_ids=pids, alt_values=[_pct(len(pids) / n)]))
        titles.append(TitleCount(title=t, count=len(pids), stat_id=sid))

    # ---- where the jobs are (area = first part of the location, e.g. "Whitefield, Bangalore" -> "Whitefield")
    area_ids: dict[str, list[str]] = defaultdict(list)
    for p in relevant:
        a = (p.location or "").split(",")[0].strip() or "Not stated"
        area_ids[a].append(p.id)
    areas = []
    if len(area_ids) > 1:
        for a, pids in sorted(area_ids.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:6]:
            sid = f"area:{slug(a)}"
            add(Stat(id=sid, label=f"Job ads in {a}", value=len(pids), display=str(len(pids)), n=n, posting_ids=pids, alt_values=[_pct(len(pids) / n)]))
            areas.append(TitleCount(title=a, count=len(pids), stat_id=sid))

    # ---- type of job
    kinds: dict[str, list[str]] = defaultdict(list)
    for p in relevant:
        if p.contract_time == "part_time":
            kinds["Part-time"].append(p.id)
        elif p.contract_type == "contract":
            kinds["Contract"].append(p.id)
        elif p.contract_type == "permanent" or p.contract_time == "full_time":
            kinds["Permanent"].append(p.id)
        else:
            kinds["Not stated"].append(p.id)
    for k, pids in kinds.items():
        add(Stat(id=f"job_type:{slug(k)}", label=f"Job ads that are {k.lower()}", value=_pct(len(pids) / n), display=f"{len(pids) / n:.0%}", n=n, posting_ids=pids, alt_values=[len(pids)]))

    # ---- how long ads have been up
    known_ages = sorted(a for a in ages.values() if a is not None)
    med_age = statistics.median(known_ages) if known_ages else None
    if med_age is not None:
        add(Stat(id="median_age_days", label="Typical age of a job ad (days)", value=round(med_age), display=f"{round(med_age)} days", n=len(known_ages), posting_ids=[pid for pid, a in ages.items() if a is not None]))

    flex = [pid for pid, f in fact_by_id.items() if f.work_mode in ("remote", "hybrid")]
    if analysed:
        add(Stat(id="flexible_share", label="Job ads offering remote or hybrid work", value=_pct(len(flex) / analysed), display=f"{len(flex) / analysed:.0%}", n=analysed, posting_ids=flex, alt_values=[len(flex)]))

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
        pay_histogram=hist,
        pay_by_level=by_level,
        weekly=weekly,
        titles=titles,
        areas=areas,
        contract_mix={k: len(v) for k, v in kinds.items()},
        median_age_days=med_age,
        n_not_stated=len(pay_res.undisclosed),
        outlook_signals=signals,
        outlook_score=total,
        outlook=rating,
    )
