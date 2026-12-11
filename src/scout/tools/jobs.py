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
from scout.tools import adzuna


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
    try:
        total, _ = adzuna.search(_country(state), title, where, max_days_old=max_days_old, per_page=1)
    except adzuna.JobsAPIError as e:
        return f"count failed: {e}"
    return f"'{title}' in '{where or 'whole country'}': {total} postings in the last {max_days_old} days"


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
    while len(fetched) < want:
        try:
            total, results = adzuna.search(country, title, where, distance_km=distance_km, max_days_old=max_days_old, page=page, per_page=50)
        except adzuna.JobsAPIError as e:
            error = str(e)
            break
        for p in results:
            if p.id not in have and len(fetched) < want:
                fetched[p.id] = p
        if len(results) < 50:
            break
        page += 1

    new = len(fetched)
    log = SearchLog(query=title, where=where or "(whole country)", returned=new, new=new, total_available=total, error=error)
    disclosed = sum(1 for p in fetched.values() if (p.salary_min or p.salary_max) and not p.salary_is_predicted)
    if error and not fetched:
        msg = f"Search for '{title}' in '{where or 'whole country'}' failed after retries ({error}). Try another query or stop."
    else:
        msg = (
            f"'{title}' in '{where or 'whole country'}': API reports {total} matches; added {new} new postings "
            f"({disclosed} state pay). Unique postings so far: {len(have) + new}."
            + (f" Partial result, an error stopped paging: {error}." if error else "")
            + (" Posting cap reached." if room <= new else "")
        )
    update = {
        "postings": fetched,
        "searches": [log],
        "messages": [ToolMessage(msg, tool_call_id=tool_call_id, status="error" if (error and not fetched) else "success")],
    }
    if error:
        update["errors"] = [f"jobs API: '{title}' / '{where}': {error}"]
    return Command(update=update)


TOOLS = [count_postings, search_jobs]
