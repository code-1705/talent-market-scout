"""The jobs API as LangChain tools, bound to the scout model.

Design: `search_jobs` writes postings straight into graph state with a `Command`, and the model only sees a short
summary in the ToolMessage. Hundreds of postings never enter the model's context during the search loop.
"""

from __future__ import annotations

from typing import Annotated

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.prebuilt import InjectedState
from langgraph.types import Command

from scout.config import settings
from scout.schemas import SearchLog
from scout.tools import adzuna, boards


def _country(state: dict) -> str:
    req = state.get("request")
    return (getattr(req, "country", None) or "us").lower()


@tool
def count_postings(
    title: str,
    where: str,
    state: Annotated[dict, InjectedState],
    max_days_old: int = 30,
) -> str:
    """Cheap probe: how many postings the jobs API has for a job title in a place, without fetching them.
    Use it to skip title variants with no results. `where` may be empty for the whole country."""
    s = settings()
    if s.use_offline_jobs or s.adzuna_ready:
        try:
            total, _ = adzuna.search(_country(state), title, where, max_days_old=max_days_old, per_page=1)
        except adzuna.JobsAPIError as e:
            return f"count failed: {e}"
        return f"'{title}' in '{where or 'whole country'}': {total} postings in the last {max_days_old} days"
    parts = []  # no Adzuna key: count on the other boards
    for b in boards.ready(_country(state)):
        try:
            n, _ = boards.search(b, _country(state), title, where, max_days_old)
            parts.append(f"{b.label} {n if n is not None else '?'}")
        except boards.BoardError as e:
            parts.append(f"{b.label} failed ({e})")
    return f"'{title}' in '{where or 'whole country'}': " + (", ".join(parts) or "no job board is available for this country")


@tool
def search_jobs(
    title: str,
    where: str,
    state: Annotated[dict, InjectedState],
    tool_call_id: Annotated[str, InjectedToolCallId],
    max_days_old: int = 30,
    distance_km: int = 25,
    max_results: int = 100,
) -> Command:
    """Fetch job postings for one job title in one place and add them to the evidence set.
    `where` may be empty for the whole country. max_results is capped at 200 per call.
    Returns a short summary; the postings themselves are stored for analysis."""
    s = settings()
    country = _country(state)
    have = state.get("postings") or {}
    room = max(0, s.max_postings - len(have))
    want = min(max_results, 200, room)
    fetched: dict = {}
    total = None
    error = None
    page = 1
    walked, oldest = 0, None  # every result read (new or not) and the oldest date among them
    use_adzuna = s.use_offline_jobs or s.adzuna_ready  # live without an Adzuna key: only the other boards
    while use_adzuna and len(fetched) < want:
        try:
            total, results = adzuna.search(country, title, where, distance_km=distance_km, max_days_old=max_days_old, page=page, per_page=50)
        except adzuna.JobsAPIError as e:
            error = str(e)
            break
        walked += len(results)
        for p in results:
            if p.created and (oldest is None or p.created[:10] < oldest):
                oldest = p.created[:10]
            if p.id not in have and len(fetched) < want:
                fetched[p.id] = p
        if len(results) < 50:
            break
        page += 1

    logs: list[SearchLog] = []
    errors: list[str] = []
    if use_adzuna:
        # Adzuna sorts newest first: if it has more ads than we read, older ones were left out.
        partial = not error and total is not None and total > walked and oldest is not None
        logs.append(SearchLog(query=title, where=where or "(whole country)", returned=len(fetched), new=len(fetched), total_available=total, error=error, covered_since=oldest if partial else None))
    else:
        error = None
    # the other free boards: one call each, merged into the same evidence set
    extra = 0
    for b in boards.ready(country):
        room_b = min(100, room - len(fetched))  # each board gets its own share, not what Adzuna left
        if room_b <= 0:
            break
        try:
            n_b, res_b = boards.search(b, country, title, where, max_days_old)
            err_b = None
        except boards.BoardError as e:
            n_b, res_b, err_b = None, [], str(e)
            errors.append(f"{b.label}: '{title}' / '{where}': {e}")
        got = [p for p in res_b if p.id not in have and p.id not in fetched][:room_b]
        fetched.update({p.id: p for p in got})
        extra += len(got)
        logs.append(SearchLog(query=title, where=where or "(whole country)", returned=len(res_b), new=len(got), total_available=n_b, error=err_b, source=b.name))
    if total is None and extra:
        total = sum(x.total_available or 0 for x in logs)

    new = len(fetched)
    disclosed = sum(1 for p in fetched.values() if (p.salary_min or p.salary_max) and not p.salary_is_predicted)
    if error and not fetched:
        msg = f"Search for '{title}' in '{where or 'whole country'}' failed after retries ({error}). Try another query or stop."
    else:
        msg = (
            f"'{title}' in '{where or 'whole country'}': job boards report {total} matches; added {new} new postings "
            f"({disclosed} state pay). Unique postings so far: {len(have) + new}."
            + (f" Partial result, an error stopped paging: {error}." if error else "")
            + (f" From: {', '.join(f'{x.source} {x.new}' for x in logs)}." if len(logs) > 1 else "")
            + (" Posting cap reached." if room <= new else "")
        )
    update = {
        "postings": fetched,
        "searches": logs,
        "messages": [ToolMessage(msg, tool_call_id=tool_call_id, status="error" if (error and not fetched) else "success")],
    }
    if error:
        errors.insert(0, f"jobs API: '{title}' / '{where}': {error}")
    if errors:
        update["errors"] = errors
    return Command(update=update)


TOOLS = [count_postings, search_jobs]
