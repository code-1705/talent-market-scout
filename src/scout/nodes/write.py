"""Nodes for the brief: the LLM writes, Python verifies, then the final brief is assembled and saved."""

from __future__ import annotations

import json

from langgraph.runtime import Runtime

from scout import llm, prompts
from scout.brief import assemble, template_draft, to_markdown
from scout.config import settings
from scout.nodes.intake import PREFS_NS, _user_id
from scout.schemas import BriefDraft, MeaningReport, RunNotes
from scout.state import ScoutState
from scout.tools import adzuna
from scout.verify import verify_draft


def _stats_table(state: ScoutState) -> str:
    st = state["stats"]
    table = [{"id": s.id, "label": s.label, "display": s.display, "value": s.value, "alt_values": s.alt_values, "sample_n": s.n} for s in st.stats.values()]
    return json.dumps(
        {
            "request": state["request"].model_dump(),
            "titles_searched": state["plan"].title_variants,
            "outlook_rating": st.outlook,
            "outlook_signals": [x.model_dump() for x in st.outlook_signals],
            "stats": table,
        },
        ensure_ascii=False,
    )


def write_brief(state: ScoutState) -> dict:
    attempts = state.get("brief_attempts", 0) + 1
    req, stats = state["request"], state["stats"]
    if stats.relevant == 0:  # no matching ads: nothing for the model to read, and the rules say it plainly
        return {"draft": template_draft(stats, req), "brief_attempts": attempts}
    user = _stats_table(state)
    issues = state.get("verify_issues") or []
    if issues:
        user += "\n\nYour previous draft was rejected by the checker. Fix these and keep everything else:\n- " + "\n- ".join(issues[:12])
    try:
        draft = llm.structured(BriefDraft, prompts.WRITE, user, offline=lambda: template_draft(stats, req), effort="medium")
    except llm.LLMError as e:
        return {"draft": template_draft(stats, req), "brief_attempts": attempts, "errors": [f"brief writer failed, template used: {e}"]}
    return {"draft": draft, "brief_attempts": attempts}


def _meaning_issues(state: ScoutState) -> list[str]:
    """Second check, after the numbers pass: does each sentence mean what its numbers say? One small LLM call."""
    d, stats = state["draft"], state["stats"]
    cited = lambda ids: [{"label": stats.stats[i].label, "display": stats.stats[i].display} for i in ids if i in stats.stats]
    doc = {
        "summary": d.summary,
        "outlook_reason": d.outlook_reason,
        "insights": [{"n": k, "headline": x.headline, "claim": x.claim, "so_what": x.so_what, "cited_stats": cited(x.stat_ids)} for k, x in enumerate(d.insights, 1)],
        "all_stats": [{"id": s.id, "label": s.label, "display": s.display} for s in stats.stats.values()],
    }
    try:
        rep = llm.structured(MeaningReport, prompts.CHECK_MEANING, json.dumps(doc, ensure_ascii=False), offline=lambda: MeaningReport(), effort="low")
    except llm.LLMError:
        return []  # the check is a safety net: if it fails, the number check still stands
    return [f"{i.where}: words do not match the numbers: {i.problem}" for i in rep.issues]


def verify_brief(state: ScoutState) -> dict:
    issues = verify_draft(state["draft"], state["stats"])
    if not issues and not llm.is_stub():
        issues = _meaning_issues(state)
    return {"verify_issues": issues}


def route_after_verify(state: ScoutState) -> str:
    if state.get("verify_issues") and state.get("brief_attempts", 0) < settings().max_brief_attempts:
        return "write_brief"
    return "finalize"


_LABELS = {"adzuna": "Adzuna", "jooble": "Jooble", "reed": "Reed", "usajobs": "USAJOBS", "arbeitnow": "Arbeitnow", "remotive": "Remotive"}


def _sources_line(stats) -> str:
    used = sorted(stats.by_source.items(), key=lambda kv: -kv[1])
    return "live job ads from " + (", ".join(f"{_LABELS.get(k, k)} ({v})" for k, v in used) if used else "no job board (none returned matching ads)")


def finalize(state: ScoutState) -> dict:
    req, stats = state["request"], state["stats"]
    issues = state.get("verify_issues") or []
    draft = state["draft"]
    verifier = "passed: every number matches the stats table"
    if issues:
        draft = template_draft(stats, req)
        leftover = verify_draft(draft, stats)
        verifier = f"LLM draft failed {state.get('brief_attempts', 0)} times ({len(issues)} issues: {'; '.join(issues[:3])}); deterministic template used" + (f"; template issues: {leftover}" if leftover else "")
    elif llm.is_stub():
        verifier = "passed (offline template brief)"
    elif stats.relevant == 0:
        verifier = "passed: no matching ads, so the brief was written by rules (nothing for the model to read)"
    notes = RunNotes(
        questions_asked=state.get("qa_log", []),
        assumptions=state.get("assumptions", []),
        search_plan=state.get("plan"),
        searches=state.get("searches", []),
        broaden_steps=state.get("broaden_steps", []),
        postings_fetched=state.get("fetched_count", 0),
        postings_relevant=len(state.get("relevant_ids", [])),
        postings_analysed=len({f.posting_id for f in state.get("facts", [])}),
        data_source="SAMPLE data made up for testing, not real job ads" if settings().use_offline_jobs else _sources_line(stats),
        llm=llm.describe(),
        errors=state.get("errors", []) + ([f"jobs API stats: {adzuna.stats}"] if adzuna.stats.get("retries") else []),
        brief_attempts=state.get("brief_attempts", 0),
        verifier=verifier,
    )
    brief = assemble(draft, stats, req, notes)
    return {"brief": brief, "markdown": to_markdown(brief)}


def save_prefs(state: ScoutState, runtime: Runtime) -> dict:
    """Long-term memory: remember this user's country and currency for the next run."""
    req = state["request"]
    if runtime.store is not None and req.country:
        runtime.store.put((PREFS_NS, _user_id()), "defaults", {"country": req.country, "currency": req.currency})
    return {}
