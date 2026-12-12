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
from scout.tools import boards, market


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


def gather_market(state: ScoutState) -> dict:
    """Public data around the job ads. Never fails the run: a source that errors is listed as failed."""
    req = state["request"]
    sources = _board_sources(state)
    if settings().use_offline_jobs:  # sample mode never touches the network
        return {"market": MarketContext(sources=sources + [SourceUse(name=n, label=l, kind="market data", status="off with sample data", url=u, what=w) for n, l, u, w in [
            ("hiringlab", "Indeed Hiring Lab", market.HL_HOME, "Trend of job ads since 2020"),
            ("bls", "US Bureau of Labor Statistics", market.BLS_HOME, "Official yearly pay for the occupation"),
            ("onet", "O*NET", market.ONET_HOME, "Software and tools ads for this job ask for"),
            ("github", "GitHub", market.GH_HOME, "Developers who list this city on GitHub")]])}
    ids = set(state.get("relevant_ids", []))
    top = [k for k, _ in Counter(sk for f in state.get("facts", []) if f.posting_id in ids for sk in f.skills).most_common(8)]
    where = req.location or state["plan"].where
    ctx, errors = market.gather((req.country or "us").lower(), req.role or state["plan"].title_variants[0], where or "", top)
    ctx.sources = sources + ctx.sources
    out: dict = {"market": ctx}
    if errors:
        out["errors"] = [f"market data: {e}" for e in errors]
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
    )
    return {"stats": stats}
