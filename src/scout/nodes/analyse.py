"""Nodes for analysis: parallel per-batch fact extraction (LLM reads), then stats (Python counts)."""

from __future__ import annotations

import json
from datetime import date

from scout import llm, offline, prompts
from scout.analysis.stats import compute_stats as _compute
from scout.schemas import BatchFacts
from scout.state import ScoutState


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
    )
    return {"stats": stats}
