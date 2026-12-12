"""The pay sample: extra ads that show a salary, a cap per company, the level the recruiter asked for."""

from datetime import date

from langgraph.types import Command

from scout.analysis import salary
from scout.analysis.stats import compute_stats
from scout.brief import actions, pay_source, target_pay
from scout.graph import make_app
from scout.nodes.intake import level_from_answer
from scout.schemas import Posting, PostingFacts


def P(i, **kw):
    return Posting(id=str(i), title=kw.pop("title", "Software Engineer"), **kw)


def F(i, level="unspecified"):
    return PostingFacts(posting_id=str(i), seniority=level)


def test_company_cap_keeps_the_newest_salaries_of_each_company():
    ps = [P(i, company="Trigent Software Pvt Ltd" if i < 8 else f"Co{i}", salary_min=1_000_000 + i, salary_max=1_000_000 + i, created=f"2026-12-{10 + i:02d}") for i in range(12)]
    capped, out = salary.cap_per_company(salary.normalise(ps, "in"), ps, 5)
    assert len(capped.points) == 9 and len(out) == 3
    assert sorted(out) == ["0", "1", "2"]  # the three oldest Trigent ads are left out
    nameless = [P(i, salary_min=900_000, salary_max=900_000) for i in range(9)]
    assert len(salary.cap_per_company(salary.normalise(nameless, "in"), nameless, 5)[0].points) == 9  # no name, no cap


def test_extra_pay_ads_feed_pay_but_not_the_share_or_counts():
    main = [P(i, company=f"Co{i}", salary_min=1_000_000, salary_max=1_000_000) if i < 2 else P(i, company=f"Co{i}") for i in range(20)]
    extra = [P(f"x{i}", company=f"X{i}", salary_min=2_000_000, salary_max=2_000_000) for i in range(12)]
    facts = [F(p.id) for p in main] + [F(p.id, "senior") for p in extra]
    st = compute_stats(main, 20, facts, "in", 30, date(2026, 12, 12), pay_extra=extra, pay_window_days=30, target_level="senior")
    assert st.relevant == 20 and st.stats["relevant_postings"].value == 20
    assert st.stats["pay_disclosed_share"].display == "10%"  # 2 of the 20 main ads, extra ads do not count here
    assert st.pay.n_in_sample == 2 and st.pay.n_extra == 12 and st.pay.n_disclosed == 14
    assert st.pay.window_days == 30
    assert st.stats["pay_median"].n == 14
    assert "senior" not in st.seniority_mix  # level mix is about the main ads only
    assert st.target_level == "senior" and st.target_level_n == 12
    assert st.stats["pay_median:senior"].display == st.stats["pay_p25:senior"].display == "₹20.0L"
    assert set(st.stats["pay_median"].posting_ids) >= {"x0", "0"}


def test_target_level_leads_the_salary_band_and_budget_action():
    main = [P(i, company=f"Co{i}", salary_min=800_000 + i * 10_000, salary_max=800_000 + i * 10_000) for i in range(30)]
    facts = [F(i, "senior" if i >= 15 else "junior") for i in range(30)]
    st = compute_stats(main, 30, facts, "in", 30, date(2026, 12, 12), target_level="senior")
    tp = target_pay(st)
    assert tp and tp[0] == "senior" and tp[1].n == 15
    a = actions(st)[0]
    assert "senior hire" in a.text and a.stat_ids == ["pay_p25:senior", "pay_p75:senior", "pay_median:senior"]
    thin = compute_stats(main, 30, facts, "in", 30, date(2026, 12, 12), target_level="lead")
    assert target_pay(thin) is None and thin.target_level_n == 0


def test_pay_source_note():
    main = [P(i, company="Same Co", salary_min=1_000_000, salary_max=1_000_000) for i in range(8)]
    extra = [P(f"x{i}", company=f"X{i}", salary_min=1_200_000, salary_max=1_200_000) for i in range(4)]
    st = compute_stats(main, 8, [], "in", 30, pay_extra=extra, pay_window_days=90)
    note = pay_source(st.pay)
    assert "5 from the matching job ads and 4 from an extra search" in note and "last 90 days" in note
    assert "At most 5 salaries per company are counted (3 left out)" in note


def test_level_answers():
    assert level_from_answer("Senior") == "senior"
    assert level_from_answer("Mid-level") == "mid"
    assert level_from_answer("junior / fresher") == "junior"
    assert level_from_answer("Lead") == "lead"
    assert level_from_answer("Any level") == "unspecified"
    assert level_from_answer("(no answer)") == "unspecified"


def _run(app, inp, thread):
    cfg = {"configurable": {"thread_id": thread, "user_id": "u"}, "recursion_limit": 80}
    ints, nodes = [], []
    for chunk in app.stream(inp, cfg, stream_mode="updates"):
        for k, v in chunk.items():
            (ints.append(v[0].value) if k == "__interrupt__" else nodes.append(k))
    return ints, nodes, app.get_state(cfg).values


def test_dashboard_asks_the_level_once_and_uses_it():
    app = make_app(persistent=False)
    ints, nodes, _ = _run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True, "ask_level": True}, "lvl")
    assert [q["id"] for q in ints[0]["questions"]] == ["seniority"]
    ints, nodes, st = _run(app, Command(resume={"seniority": "Senior"}), "lvl")
    assert ints == []
    assert st["request"].seniority == "senior"
    assert "pay_search" in nodes
    assert st["stats"].target_level == "senior"
    assert not any("levels included" in a.lower() for a in st["brief"].run_notes.assumptions)


def test_level_question_is_combined_with_other_questions_and_skipped_when_stated():
    app = make_app(persistent=False)
    ints, _, _ = _run(app, {"raw_request": "Engineer, Texas", "auto_approve": True, "ask_level": True}, "combo")
    assert [q["id"] for q in ints[0]["questions"]] == ["role_type", "location_scope", "seniority"]
    ints, _, st = _run(app, {"raw_request": "Senior Data Analyst, Bangalore", "auto_approve": True, "ask_level": True}, "stated")
    assert ints == [] and st["request"].seniority == "senior"


def test_pay_search_adds_salaries_without_touching_counts():
    app = make_app(persistent=False)
    _, nodes, st = _run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True}, "pay")
    extra = st.get("pay_extra_ids", [])
    assert extra and not set(extra) & set(st["relevant_ids"])
    stats = st["stats"]
    assert stats.relevant == len(st["relevant_ids"])
    assert stats.pay.n_extra > 0 and stats.pay.n_disclosed > stats.pay.n_in_sample - stats.pay.n_capped
    assert stats.stats["pay_disclosed_share"].alt_values == [stats.pay.n_in_sample]
    assert "extra search" in st["brief"].recommendations.salary_band_note


def test_saved_currency_from_another_country_is_not_claimed():
    from langgraph.store.memory import InMemoryStore

    store = InMemoryStore()
    store.put(("prefs", "u"), "defaults", {"country": "gb", "currency": "GBP"})
    app = make_app(persistent=False, store=store)
    _, _, st = _run(app, {"raw_request": "Data Analyst, Bangalore", "auto_approve": True}, "cur")
    assert st["request"].currency == "INR"
    assert not any("GBP" in a for a in st["brief"].run_notes.assumptions)
