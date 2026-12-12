"""Nodes for gathering evidence: plan, plan review pause, the tool-calling scout, screening, broadening."""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.types import Send, interrupt

from scout import llm, offline, prompts
from scout.analysis.demand import dedupe_key
from scout.config import settings
from scout.schemas import BroadenStep, Posting, SearchLog, SearchPlan, TitleVerdicts
from scout.state import ScoutState
from scout.tools import adzuna
from scout.tools.jobs import TOOLS


def plan_search(state: ScoutState) -> dict:
    req = state["request"]
    user = json.dumps({"request": req.model_dump()}, ensure_ascii=False)
    errors = []
    try:
        plan = llm.structured(SearchPlan, prompts.PLAN, user, offline=lambda: offline.plan(req), effort="low")
    except llm.LLMError as e:
        errors.append(f"plan_search fell back to rules: {e}")
        plan = offline.plan(req)
    plan.country = req.country or plan.country
    out = {"plan": plan}
    if errors:
        out["errors"] = errors
    return out


def review_plan(state: ScoutState) -> dict:
    """Human-in-the-loop pause #2: approve or edit the search plan before any API calls are made."""
    plan = state["plan"]
    if state.get("auto_approve"):
        return {"messages": [HumanMessage(_plan_msg(plan))]}
    decision = interrupt({"type": "review_plan", "plan": plan.model_dump()})
    errors = []
    if isinstance(decision, dict) and decision.get("action") == "edit":
        try:
            plan = SearchPlan.model_validate({**plan.model_dump(), **(decision.get("plan") or {})})
        except Exception as e:  # bad edit: keep the original plan, say so
            errors.append(f"plan edit rejected ({e.__class__.__name__}); original plan used")
    out = {"plan": plan, "messages": [HumanMessage(_plan_msg(plan))]}
    if errors:
        out["errors"] = errors
    return out


def _plan_msg(plan: SearchPlan) -> str:
    return "Search plan:\n" + json.dumps(plan.model_dump(exclude={"broader_where", "broader_titles"}), indent=1)


def _stub_scout(state: ScoutState) -> AIMessage:
    """Offline stand-in for the model: search each planned title once per round, then stop."""
    plan = state["plan"]
    msgs = state.get("messages", [])
    last_human = max((i for i, m in enumerate(msgs) if isinstance(m, HumanMessage)), default=0)
    if any(isinstance(m, AIMessage) and m.tool_calls for m in msgs[last_human:]):
        return AIMessage("Searched all planned titles.")
    calls = [
        {"name": "search_jobs", "args": {"title": t, "where": plan.where, "max_days_old": plan.max_days_old, "distance_km": plan.distance_km, "max_results": 100}, "id": f"stub_{len(msgs)}_{i}", "type": "tool_call"}
        for i, t in enumerate(plan.title_variants)
    ]
    return AIMessage("", tool_calls=calls)


def scout(state: ScoutState) -> dict:
    """The one open-ended agent loop: the model decides which tool calls to make for the plan."""
    if llm.is_stub():
        ai = _stub_scout(state)
    else:
        model = llm.chat("main", effort="low", max_tokens=4000).bind_tools(TOOLS)
        try:
            ai = model.invoke([SystemMessage(prompts.SCOUT), *state.get("messages", [])])
        except Exception as e:
            return {"messages": [AIMessage(f"Search stopped: model error {type(e).__name__}")], "errors": [f"scout model error: {str(e)[:200]}"], "scout_steps": state.get("scout_steps", 0) + 1}
    return {"messages": [ai], "scout_steps": state.get("scout_steps", 0) + 1}


def route_after_scout(state: ScoutState) -> str:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else "screen"


def route_after_tools(state: ScoutState) -> str:
    # Tool calls are always executed before leaving the loop, so the conversation never has dangling calls.
    return "scout" if state.get("scout_steps", 0) < settings().max_scout_steps else "screen"


def _judge_titles(role: str, plan: SearchPlan, titles: list[str]) -> tuple[dict[str, bool], list[str]]:
    """Is each job title the requested role? One LLM call per 80 titles, rules as the fallback."""
    verdicts: dict[str, bool] = {}
    errors: list[str] = []
    for i in range(0, len(titles), 80):
        chunk = titles[i : i + 80]
        user = json.dumps({"requested_role": role, "searched_titles": plan.title_variants, "titles": chunk}, ensure_ascii=False)
        fallback = lambda c=chunk: offline.title_relevance(role, plan.title_variants, c)  # noqa: E731
        try:
            res = llm.structured(TitleVerdicts, prompts.SCREEN, user, offline=fallback, kind="extract", effort="low")
        except llm.LLMError as e:
            errors.append(f"title screening fell back to rules: {e}")
            res = fallback()
        got = {v.title: v.relevant for v in res.verdicts}
        missing = [t for t in chunk if t not in got]
        if missing:  # model skipped some titles: judge those by rule rather than drop them
            got.update({v.title: v.relevant for v in offline.title_relevance(role, plan.title_variants, missing).verdicts})
        verdicts.update(got)
    return verdicts, errors


def screen(state: ScoutState) -> dict:
    """De-duplicate re-posts, then judge relevance on unique titles (one LLM call per 80 titles, not per posting)."""
    postings = state.get("postings", {})
    plan = state["plan"]
    role = state["request"].role or plan.title_variants[0]

    # near-duplicates: same title + employer + place -> keep one (the one showing a salary, else the newest).
    # The same ad on two different boards is one job; the same ad twice on ONE board is a re-post.
    best: dict[str, str] = {}
    copies: dict[str, dict[str, int]] = {}
    rank = lambda p: (bool(p.salary_min or p.salary_max) and not p.salary_is_predicted, p.created or "")  # noqa: E731
    for pid, p in postings.items():
        k = dedupe_key(p)
        per = copies.setdefault(k, {})
        per[p.source] = per.get(p.source, 0) + 1
        if k not in best or rank(p) > rank(postings[best[k]]):
            best[k] = pid
    unique = [postings[i] for i in best.values()]

    verdicts, errors = _judge_titles(role, plan, sorted({p.title for p in unique}))

    relevant = [p for p in unique if verdicts.get(p.title)]
    relevant.sort(key=lambda p: p.created or "", reverse=True)
    relevant = relevant[: settings().max_postings]
    out = {"relevant_ids": [p.id for p in relevant], "fetched_count": len(unique), "repost_counts": {pid: max(copies[k].values()) for k, pid in best.items() if max(copies[k].values()) > 1}}
    if errors:
        out["errors"] = errors
    return out


def _enough(state: ScoutState) -> bool:
    return len(state.get("relevant_ids", [])) >= min(settings().enough_relevant, state["plan"].target_postings)


def route_after_screen(state: ScoutState):
    if not _enough(state) and len(state.get("broaden_steps", [])) < settings().max_broaden:
        return "broaden"
    return "pay_search" if state.get("relevant_ids") else "gather_market"


def pay_search(state: ScoutState) -> dict:
    """Most job ads hide pay, so the main search alone often gives a thin pay sample (13 salaries in 274 Indian
    software engineer ads). This asks the jobs API for ads that DO show a salary, for the same titles and place.
    Those ads feed the pay figures only: counts, competitors, skills and the share of ads showing pay still come
    from the main search, so none of them is skewed toward ads with a salary. If the planned window gives too few
    salaries, it looks back 90 days, and says so."""
    s = settings()
    plan = state["plan"]
    postings = state.get("postings", {})
    if not (s.use_offline_jobs or s.adzuna_ready) or s.source_off("adzuna"):
        return {"pay_extra_ids": [], "pay_window_days": plan.max_days_old}
    country = (state["request"].country or plan.country or "us").lower()
    role = state["request"].role or plan.title_variants[0]
    relevant = [postings[i] for i in state.get("relevant_ids", []) if i in postings]
    taken = {dedupe_key(p) for p in relevant}
    have_pay = sum(1 for p in relevant if _paid(p))
    cap = s.max_pay_extra
    errors: list[str] = []
    logs: list[SearchLog] = []
    found: dict[str, Posting] = {}
    window = plan.max_days_old
    windows = [window] + ([90] if window < 90 else [])
    for days in windows:
        found.clear()
        keys = set(taken)
        for title in plan.title_variants:
            page, got, total, err = 1, 0, None, None
            while len(found) < cap and page <= 8:
                try:
                    total, res = adzuna.search(country, title, plan.where, distance_km=plan.distance_km, max_days_old=days, page=page, per_page=50, salary_only=True)
                except adzuna.JobsAPIError as e:
                    err = str(e)
                    errors.append(f"pay search: '{title}' / '{plan.where}': {e}")
                    break
                for p in res:
                    k = dedupe_key(p)
                    if _paid(p) and p.id not in postings and k not in keys and len(found) < cap:
                        keys.add(k)
                        found[p.id] = p.model_copy(update={"found_by": f"pay search: {title}"})
                        got += 1
                if len(res) < 50:
                    break
                page += 1
            logs.append(SearchLog(query=f"{title} (ads with pay, {days} days)", where=plan.where or "(whole country)", returned=got, new=got, total_available=total, error=err))
            if len(found) >= cap:
                break
        # keep only ads whose title is the requested role
        verdicts, errs = _judge_titles(role, plan, sorted({p.title for p in found.values()}))
        errors += errs
        found = {i: p for i, p in found.items() if verdicts.get(p.title)}
        if have_pay + len(found) >= s.enough_pay or days == windows[-1]:
            break
    out: dict = {"postings": dict(found), "pay_extra_ids": list(found), "pay_window_days": days, "searches": logs}
    if errors:
        out["errors"] = errors
    return out


def _paid(p: Posting) -> bool:
    return bool(p.salary_min or p.salary_max) and not p.salary_is_predicted


def route_after_pay(state: ScoutState):
    """Fan out fact extraction in parallel: the main ads plus the extra ads with pay (their level and pay period
    are needed for pay by level)."""
    ids = list(state.get("relevant_ids", [])) + [i for i in state.get("pay_extra_ids", []) if i not in set(state.get("relevant_ids", []))]
    if not ids:
        return "gather_market"
    postings = state["postings"]
    req = state["request"]
    size = settings().batch_size
    return [Send("extract_batch", {"batch": [postings[i] for i in ids[j : j + size]], "request": req}) for j in range(0, len(ids), size)]


def broaden(state: ScoutState) -> dict:
    """Widen the search one rung at a time: (1) longer date window and radius, (2) wider titles and area."""
    plan = state["plan"].model_copy(deep=True)
    rung = len(state.get("broaden_steps", [])) + 1
    before = len(state.get("relevant_ids", []))
    if rung == 1:
        plan.max_days_old = min(90, max(60, plan.max_days_old * 2))
        plan.distance_km = min(200, max(50, plan.distance_km * 2)) if plan.where else 0
        action = f"widened date window to {plan.max_days_old} days and radius to {plan.distance_km} km"
    else:
        extra = [t for t in plan.broader_titles if t not in plan.title_variants]
        plan.title_variants = (plan.title_variants + extra)[:5]
        old_where = plan.where
        plan.where = plan.broader_where
        plan.distance_km = 0 if not plan.where else plan.distance_km
        action = f"added titles {extra or '(none)'} and widened area from '{old_where or 'country'}' to '{plan.where or 'whole country'}'"
    msg = HumanMessage(f"Only {before} relevant postings so far. Broadened plan (step {rung}): {action}. Search again with this plan; postings already found are kept.\n" + _plan_msg(plan))
    return {"plan": plan, "broaden_steps": [BroadenStep(rung=rung, action=action, relevant_before=before)], "messages": [msg], "scout_steps": 0}
