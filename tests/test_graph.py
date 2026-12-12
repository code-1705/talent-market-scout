"""End-to-end graph tests, offline (synthetic data, stub LLM). These cover the routing decisions, both pauses,
resume on the same thread, long-term memory, and the edge cases from the brief."""

import pytest
from langchain_core.messages import AIMessage
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from scout.graph import make_app
from scout.nodes.intake import route_after_assess
from scout.nodes.search import route_after_scout, route_after_screen
from scout.schemas import AmbiguityReport, HiringRequest, SearchPlan


def run(app, inp, thread="t", user="u"):
    cfg = {"configurable": {"thread_id": thread, "user_id": user}, "recursion_limit": 80}
    interrupts, nodes = [], []
    for chunk in app.stream(inp, cfg, stream_mode="updates"):
        for k, v in chunk.items():
            if k == "__interrupt__":
                interrupts.append(v[0].value)
            else:
                nodes.append(k)
    return interrupts, nodes, app.get_state(cfg).values


def test_clear_request_goes_straight_through():
    app = make_app(persistent=False)
    ints, nodes, st = run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True})
    assert ints == []
    assert "clarify" not in nodes
    b = st["brief"]
    assert b.run_notes.questions_asked == []
    assert b.run_notes.verifier.startswith("passed")
    assert b.recommendations.salary_band and "₹" in b.recommendations.salary_band
    assert nodes.count("extract_batch") >= 2  # parallel fan-out
    assert st["markdown"].startswith("# Hiring market brief")


def test_ambiguous_request_pauses_and_resumes_on_same_thread():
    app = make_app(persistent=False)
    ints, nodes, _ = run(app, {"raw_request": "Engineer, Texas", "auto_approve": True}, thread="amb")
    assert len(ints) == 1 and ints[0]["type"] == "clarify"
    ids = [q["id"] for q in ints[0]["questions"]]
    assert ids == ["role_type", "location_scope"]
    assert "plan_search" not in nodes  # stopped before searching
    ints2, nodes2, st = run(app, Command(resume={"role_type": "Software Engineer", "location_scope": "Austin"}), thread="amb")
    assert ints2 == []
    assert st["request"].role == "Software Engineer" and st["request"].location == "Austin"
    qa = st["brief"].run_notes.questions_asked
    assert [q.answer for q in qa] == ["Software Engineer", "Austin"]


def test_vague_answers_stop_after_two_rounds_with_assumption():
    app = make_app(persistent=False)
    ints, _, _ = run(app, {"raw_request": "Engineer, Texas", "auto_approve": True}, thread="v")
    ints, _, _ = run(app, Command(resume="not sure"), thread="v")
    assert ints and ints[0]["round"] == 2  # asked again, once
    ints, _, st = run(app, Command(resume="whatever"), thread="v")
    assert ints == []
    assert any("without a clear answer" in a for a in st["brief"].run_notes.assumptions)


def test_plan_review_pause_accepts_edits():
    app = make_app(persistent=False)
    ints, _, _ = run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": False}, thread="p")
    assert ints[0]["type"] == "review_plan"
    _, _, st = run(app, Command(resume={"action": "edit", "plan": {"title_variants": ["Data Analyst"], "max_days_old": 14}}), thread="p")
    assert st["plan"].title_variants == ["Data Analyst"]
    assert st["brief"].run_notes.search_plan.max_days_old == 14


def test_bad_plan_edit_keeps_original_plan():
    app = make_app(persistent=False)
    run(app, {"raw_request": "Data Analyst, Bangalore"}, thread="bad")
    _, _, st = run(app, Command(resume={"action": "edit", "plan": {"max_days_old": 9999}}), thread="bad")
    assert st["plan"].max_days_old == 30
    assert any("plan edit rejected" in e for e in st["brief"].run_notes.errors)


def test_niche_role_broadens_twice_then_reports_thin_evidence():
    app = make_app(persistent=False)
    _, nodes, st = run(app, {"raw_request": "Underwater Welder, Aberdeen", "auto_approve": True}, thread="n")
    assert nodes.count("broaden") == 2
    b = st["brief"]
    assert len(b.run_notes.broaden_steps) == 2
    assert "Limited data" in st["markdown"]
    assert all(i.confidence in ("Low", "Medium") for i in b.insights)


def test_large_result_set_is_batched(monkeypatch):
    monkeypatch.setenv("SCOUT_MAX_POSTINGS", "400")
    app = make_app(persistent=False)
    _, nodes, st = run(app, {"raw_request": "Software Engineer, United States", "auto_approve": True}, thread="big")
    assert st["brief"].run_notes.postings_fetched > 200
    assert nodes.count("extract_batch") >= 8


def test_api_chaos_does_not_crash(monkeypatch):
    monkeypatch.setenv("SCOUT_CHAOS", "0.6")
    app = make_app(persistent=False)
    _, _, st = run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True}, thread="chaos")
    assert st["brief"] is not None  # a brief is always produced, even if every call failed


def test_preferences_are_remembered_across_runs():
    store = InMemoryStore()
    app = make_app(persistent=False, store=store)
    run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True}, thread="m1", user="alice")
    assert store.get(("prefs", "alice"), "defaults").value == {"country": "in", "currency": "INR"}
    _, _, st = run(app, {"raw_request": "Data Analyst", "auto_approve": True}, thread="m2", user="alice")
    assert st["prefs"]["currency"] == "INR"


def test_persistent_checkpointer_resumes_across_app_instances():
    a1 = make_app(persistent=True)
    ints, _, _ = run(a1, {"raw_request": "Engineer, Texas", "auto_approve": True}, thread="disk")
    assert ints
    a2 = make_app(persistent=True)  # e.g. server restarted, browser refreshed
    ints, _, st = run(a2, Command(resume={"role_type": "Civil Engineer", "location_scope": "Houston"}), thread="disk")
    assert not ints and st["brief"].role == "Civil Engineer"


# ---------------------------------------------------------------- routing functions are pure


def test_route_after_assess():
    r = AmbiguityReport(is_clear=False, request=HiringRequest())
    assert route_after_assess({"ambiguity": r}) == "clarify"
    r.is_clear = True
    assert route_after_assess({"ambiguity": r}) == "plan_search"


def test_route_after_scout():
    assert route_after_scout({"messages": [AIMessage("", tool_calls=[{"name": "search_jobs", "args": {}, "id": "1"}])]}) == "tools"
    assert route_after_scout({"messages": [AIMessage("done")]}) == "screen"


@pytest.mark.parametrize("relevant,steps,want", [(5, 0, "broaden"), (5, 2, "pay_search"), (0, 2, "gather_market")])
def test_route_after_screen(relevant, steps, want):
    from scout.schemas import Posting

    ids = [str(i) for i in range(relevant)]
    st = {
        "relevant_ids": ids,
        "broaden_steps": [None] * steps,
        "plan": SearchPlan(title_variants=["x"], where="", country="us"),
        "postings": {i: Posting(id=i, title="x") for i in ids},
        "request": HiringRequest(role="x"),
    }
    assert route_after_screen(st) == want


def test_route_after_pay_fans_out_main_and_extra_ads():
    from scout.nodes.search import route_after_pay
    from scout.schemas import Posting

    ids = [str(i) for i in range(30)]
    extra = [f"x{i}" for i in range(30)]
    st = {
        "relevant_ids": ids,
        "pay_extra_ids": extra,
        "postings": {i: Posting(id=i, title="x") for i in ids + extra},
        "request": HiringRequest(role="x"),
    }
    out = route_after_pay(st)
    assert isinstance(out, list) and {s.node for s in out} == {"extract_batch"}
    assert sum(len(s.arg["batch"]) for s in out) == 60
    assert route_after_pay({"relevant_ids": [], "pay_extra_ids": [], "postings": {}, "request": HiringRequest()}) == "gather_market"
