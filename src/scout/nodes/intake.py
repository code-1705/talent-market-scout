"""Nodes for understanding the request: load preferences, parse, assess clarity, pause to ask."""

from __future__ import annotations

import json

from langgraph.config import get_config
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from scout import llm, offline, prompts
from scout.analysis import countries
from scout.config import settings
from scout.schemas import QA, AmbiguityReport, ClarifyQuestion
from scout.state import ScoutState

PREFS_NS = "prefs"


def _user_id() -> str:
    return get_config().get("configurable", {}).get("user_id", "default")


def load_prefs(state: ScoutState, runtime: Runtime) -> dict:
    """Long-term memory: read saved preferences (currency, country) for this user from the Store."""
    prefs = {}
    if runtime.store is not None:
        item = runtime.store.get((PREFS_NS, _user_id()), "defaults")
        prefs = dict(item.value) if item else {}
    return {"prefs": prefs, "clarify_rounds": 0, "scout_steps": 0, "brief_attempts": 0}


def assess_clarity(state: ScoutState) -> dict:
    """Parse the request (with any answers so far) and decide whether a question is needed.

    Runs again after every clarification round, so a vague answer gets re-assessed instead of trusted."""
    raw = state["raw_request"]
    qa = state.get("qa_log", [])
    rounds = state.get("clarify_rounds", 0)
    prefs = state.get("prefs", {})
    user = json.dumps(
        {
            "request": raw,
            "answers_so_far": [q.model_dump() for q in qa],
            "saved_preferences": prefs,
            "round": rounds,
            "round_limit": settings().max_clarify_rounds,
        },
        ensure_ascii=False,
    )
    errors = []
    try:
        report = llm.structured(AmbiguityReport, prompts.ASSESS, user, offline=lambda: offline.assess(raw, qa, prefs), effort="low")
    except llm.LLMError as e:
        errors.append(f"assess_clarity fell back to rules: {e}")
        report = offline.assess(raw, qa, prefs)

    req = report.request
    req.country = (req.country or "").strip().lower() or None
    if report.is_clear and (not req.country or not req.role):
        # The model said "clear" but we cannot search without a role and a supported country: ask instead.
        report.is_clear = False
        if not req.role:
            report.questions = [ClarifyQuestion(id="role", question="Which role are you hiring for?", options=[])]
        else:
            report.questions = [ClarifyQuestion(id="location", question="Which city or country is the role in?", options=[])]
    if req.country and not countries.get(req.country):
        report.is_clear = False
        report.questions = report.questions[:2]
        if not any(q.id == "location" for q in report.questions):
            report.questions.append(ClarifyQuestion(id="location", question=f"Job data for '{req.location}' is not available. Which supported country or city should we use?", options=["Bangalore", "London", "New York"]))
        req.country = None

    new_assumptions = []
    if not report.is_clear and rounds >= settings().max_clarify_rounds:
        # Stop asking. Proceed with the best reading and say so.
        report.is_clear = True
        new_assumptions.append("Proceeded after 2 rounds of questions without a clear answer to: " + "; ".join(report.issues or ["(unspecified)"]))
        if not req.country:
            req.country = prefs.get("country") or "us"
            new_assumptions.append(f"Country defaulted to '{req.country}'")
        if not req.role:
            req.role = "Analyst"
            new_assumptions.append("Role defaulted to 'Analyst'")
    if req.country and not req.currency:
        req.currency = countries.get(req.country).currency

    out = {"ambiguity": report, "request": req}
    if report.is_clear:
        seen = set(state.get("assumptions", []))
        out["assumptions"] = [a for a in report.assumptions + new_assumptions if a not in seen]
    if errors:
        out["errors"] = errors
    return out


def clarify(state: ScoutState) -> dict:
    """Human-in-the-loop pause #1. The graph stops here; the UI/CLI shows the questions and resumes with
    Command(resume=answers). `answers` may be {question_id: answer} or one string for a single question."""
    report = state["ambiguity"]
    qs = report.questions[:3]
    answers = interrupt(
        {
            "type": "clarify",
            "round": state.get("clarify_rounds", 0) + 1,
            "issues": report.issues,
            "questions": [q.model_dump() for q in qs],
        }
    )
    if isinstance(answers, str):
        answers = {qs[0].id: answers} if len(qs) == 1 else {q.id: answers for q in qs}
    answers = answers or {}
    qa = [QA(id=q.id, question=q.question, answer=str(answers.get(q.id, "")).strip() or "(no answer)") for q in qs]
    return {"qa_log": qa, "clarify_rounds": state.get("clarify_rounds", 0) + 1}


def route_after_assess(state: ScoutState) -> str:
    return "plan_search" if state["ambiguity"].is_clear else "clarify"
