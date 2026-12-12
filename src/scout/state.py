"""The graph state. Each field is written by one node (or by the search tool) and read by the nodes after it."""

from __future__ import annotations

from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from scout.schemas import (
    QA,
    AmbiguityReport,
    BriefDraft,
    BroadenStep,
    HiringRequest,
    MarketBrief,
    MarketContext,
    MarketStats,
    Posting,
    PostingFacts,
    SearchLog,
    SearchPlan,
)


def merge_postings(old: dict[str, Posting] | None, new: dict[str, Posting] | None) -> dict[str, Posting]:
    """Postings are keyed by Adzuna id, so the same posting found by two searches is stored once."""
    return {**(old or {}), **(new or {})}


class ScoutState(TypedDict, total=False):
    # ---- input
    raw_request: str  # what the user typed or said
    auto_approve: bool  # skip the plan-review pause (CLI batch runs, samples)
    prefs: dict  # saved preferences loaded from the long-term Store (currency, country)
    ask_level: bool  # ask which level the recruiter is hiring for (the dashboard does; batch runs do not)

    # ---- understanding the request
    request: HiringRequest  # structured request, refined after each clarification round
    ambiguity: AmbiguityReport  # latest verdict from assess_clarity, including questions to ask
    qa_log: Annotated[list[QA], add]  # every question asked and the answer given
    clarify_rounds: int  # how many times we have paused to ask (max 2)
    assumptions: Annotated[list[str], add]  # defaults taken instead of asking; shown in run notes

    # ---- search
    plan: SearchPlan  # titles, place, radius, date window; may be edited by the user
    messages: Annotated[list[AnyMessage], add_messages]  # the scout model's tool-calling conversation only
    scout_steps: int  # model turns in the current search round (bounded)
    postings: Annotated[dict[str, Posting], merge_postings]  # everything fetched, de-duplicated by id
    searches: Annotated[list[SearchLog], add]  # one line per tool search, for run notes
    relevant_ids: list[str]  # postings that passed de-duplication and relevance screening
    fetched_count: int  # unique postings after near-duplicate removal
    repost_counts: dict[str, int]  # kept posting id -> how many copies of it were found (only jobs posted 2+ times)
    broaden_steps: Annotated[list[BroadenStep], add]  # how the search was widened, if it was
    pay_extra_ids: list[str]  # ads from the extra search for ads with pay: used for pay figures only
    pay_window_days: int  # date window that extra search used (30, or 90 when 30 gave too few salaries)
    board_counts: dict[int, int]  # big markets only: job board's own ad counts for the last N days, for the weekly trend
    board_query: str  # the search those counts are for
    errors: Annotated[list[str], add]  # handled failures (API, LLM), reported in run notes

    # ---- analysis
    facts: Annotated[list[PostingFacts], add]  # per-posting facts from the parallel extraction batches
    market: MarketContext  # public data around the job ads: trend, official pay, tools in demand, developer pool, sources used
    stats: MarketStats  # every number the brief may use, computed in Python

    # ---- brief
    draft: BriefDraft  # latest LLM draft
    brief_attempts: int  # drafts written so far (max 2, then template)
    verify_issues: list[str]  # what the verifier rejected in the latest draft
    brief: MarketBrief  # final structured brief
    markdown: str  # final brief as Markdown
