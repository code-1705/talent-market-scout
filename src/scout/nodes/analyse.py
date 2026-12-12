"""Nodes for analysis: parallel per-batch fact extraction (LLM reads), then stats (Python counts)."""

from __future__ import annotations

import json
from datetime import date

from collections import Counter

from scout import llm, offline, prompts
from scout.analysis.stats import compute_stats as _compute
from scout.config import settings
from scout.schemas import BatchFacts, MarketContext, SourceUse
from scout.state import ScoutState
from scout.tools import adzuna, boards, market


def extract_batch(payload: dict) -> dict:
    """Runs once per batch, in parallel (fan-out with Send). Returns per-posting facts; merging is just a list
    concatenation because counting happens later in Python."""
    batch = payload["batch"]
    ids = {p.id for p in batch}
    user = json.dumps(
        {"role": payload["request"].role, "postings": [{"id": p.id, "title": p.title, "text": p.description[:1500]} for p in batch]},
        ensure_ascii=False,
    )
    errors = []
    try:
        res = llm.structured(BatchFacts, prompts.EXTRACT, user, offline=lambda: offline.facts_for(batch), kind="extract", effort="low")
    except llm.LLMError as e:
        errors.append(f"extraction batch of {len(batch)} fell back to keyword rules: {e}")
        res = offline.facts_for(batch)
    facts = [f for f in res.facts if f.posting_id in ids]
    seen = {f.posting_id for f in facts}
    missing = [p for p in batch if p.id not in seen]
    if missing:  # the model skipped some postings: cover them by rule instead of losing them
        facts += offline.facts_for(missing).facts
    # one entry per posting, even if the model repeated an id
    facts = list({f.posting_id: f for f in facts}.values())
    out = {"facts": facts}
    if errors:
        out["errors"] = errors
    return out


def _board_sources(state: ScoutState) -> list[SourceUse]:
    """One line per job board: used (and how many ads it gave), or why not."""
    s = settings()
    country = (state["request"].country or "us").lower()
    postings = state.get("postings", {})
    used = Counter(postings[i].source for i in state.get("relevant_ids", []) if i in postings)
    failed = {x.source: x.error for x in state.get("searches", []) if x.error and not x.new}
    rows = []
    if s.use_offline_jobs:
        rows.append(SourceUse(name="adzuna", label="Adzuna (sample data)", kind="job ads", status="used", count=used.get("adzuna", 0), url="https://developer.adzuna.com", what="made-up job ads for testing"))
        rows += [SourceUse(name=b.name, label=b.label, kind="job ads", status="off with sample data", url=b.home, what=b.covers) for b in boards.BOARDS]
        return rows
    def row(name, label, url, what, status):
        if status == "ready":
            status = f"failed: {failed[name][:80]}" if name in failed else ("used" if used.get(name) else "no results")
        return SourceUse(name=name, label=label, kind="job ads", status=status, count=used.get(name) or None, url=url, what=what)
    rows.append(row("adzuna", "Adzuna", "https://developer.adzuna.com", "job ads from many sites, 19 countries", "ready" if s.adzuna_ready else "needs ADZUNA_APP_ID and ADZUNA_APP_KEY"))
    rows += [row(b.name, b.label, b.home, b.covers, b.status(country)) for b in boards.BOARDS]
    return rows


def _partial_searches(state: ScoutState) -> list:
    """Main Adzuna searches where the board had more ads than we read (not the extra pay search)."""
    return [x for x in state.get("searches", []) if x.covered_since and x.source == "adzuna" and "(ads with pay" not in x.query]


def covered_since(state: ScoutState) -> str | None:
    """Big markets: we read only the newest ads, so our ads reach back only to this date. None = we read them all."""
    cut = [x.covered_since for x in _partial_searches(state)]
    return max(cut) if cut else None


MAX_BOARD_WEEKS = 8


def board_counts(state: ScoutState) -> dict:
    """When we read only the newest ads, our own ads cannot show how many go up each week. Ask the job board how many
    ads it has for the last 7, 14, 21... days instead (cheap count-only calls), for the biggest search."""
    logs = _partial_searches(state)
    plan = state["plan"]
    window = plan.max_days_old
    cut = covered_since(state)
    if not logs or not cut or (date.today() - date.fromisoformat(cut)).days >= window:
        return {}
    top = max(logs, key=lambda x: x.total_available or 0)
    where = "" if top.where == "(whole country)" else top.where
    country = (state["request"].country or plan.country or "us").lower()
    days = sorted({7 * k for k in range(1, min(window // 7, MAX_BOARD_WEEKS) + 1)} | {window})
    counts: dict[int, int] = {}
    try:
        for d in days:
            total, _ = adzuna.search(country, top.query, where, distance_km=plan.distance_km, max_days_old=d, per_page=1)
            counts[d] = int(total or 0)
    except adzuna.JobsAPIError as e:
        return {"errors": [f"jobs API: weekly counts for '{top.query}': {e}"]}
    return {"board_counts": counts, "board_query": top.query}


def gather_market(state: ScoutState) -> dict:
    """Public data around the job ads. Never fails the run: a source that errors is listed as failed."""
    req = state["request"]
    sources = _board_sources(state)
    counts = board_counts(state)
    if settings().use_offline_jobs:  # sample mode never touches the network
        return counts | {"market": MarketContext(sources=sources + [SourceUse(name=n, label=l, kind="market data", status="off with sample data", url=u, what=w) for n, l, u, w in [
            ("hiringlab", "Indeed Hiring Lab", market.HL_HOME, "Trend of job ads since 2020"),
            ("bls", "US Bureau of Labor Statistics", market.BLS_HOME, "Official yearly pay for the occupation"),
            ("onet", "O*NET", market.ONET_HOME, "Software and tools ads for this job ask for"),
            ("github", "GitHub", market.GH_HOME, "Developers who list this city on GitHub")]])}
    ids = set(state.get("relevant_ids", []))
    top = [k for k, _ in Counter(sk for f in state.get("facts", []) if f.posting_id in ids for sk in f.skills).most_common(8)]
    where = req.location or state["plan"].where
    ctx, errors = market.gather((req.country or "us").lower(), req.role or state["plan"].title_variants[0], where or "", top)
    ctx.sources = sources + ctx.sources
    out: dict = counts | {"market": ctx}
    if errors:
        out["errors"] = out.get("errors", []) + [f"market data: {e}" for e in errors]
    return out


def compute_stats(state: ScoutState) -> dict:
    postings = state.get("postings", {})
    relevant = [postings[i] for i in state.get("relevant_ids", [])]
    stats = _compute(
        relevant=relevant,
        fetched=state.get("fetched_count", len(postings)),
        facts=state.get("facts", []),
        country=state["request"].country,
        window_days=state["plan"].max_days_old,
        today=date.today(),
        reposts=state.get("repost_counts", {}),
        market=state.get("market"),
        pay_extra=[postings[i] for i in state.get("pay_extra_ids", []) if i in postings],
        pay_window_days=state.get("pay_window_days"),
        target_level=state["request"].seniority if state["request"].seniority != "unspecified" else None,
        company_cap=settings().pay_company_cap,
        covered_since=covered_since(state),
        ads_available=max((x.total_available or 0 for x in _partial_searches(state)), default=None),
        board_counts=state.get("board_counts") or None,
        board_query=state.get("board_query"),
    )
    return {"stats": stats}
