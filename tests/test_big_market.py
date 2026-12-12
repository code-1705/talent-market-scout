"""Big markets: the job board has thousands of ads and we read only the newest few hundred.

Then almost every ad we read is from this week, so our own ads cannot show the weekly trend, the share posted this
week or the typical ad age. Those come from the job board's own counts, or are left out.
"""

from datetime import date, timedelta

from scout.analysis.stats import compute_stats
from scout.brief import template_draft
from scout.nodes import analyse
from scout.schemas import HiringRequest, Posting, PostingFacts, SearchLog, SearchPlan
from scout.tools import adzuna, jobs

TODAY = date(2026, 12, 12)


def newest(n=60, days=2):
    """n ads, all from the last `days` days: what a newest-first read of a big market looks like."""
    return [Posting(id=str(i), title="Software Engineer", company=f"Co{i}", created=(TODAY - timedelta(days=i % (days + 1))).isoformat() + "T00:00:00Z") for i in range(n)]


def facts(ps):
    return [PostingFacts(posting_id=p.id) for p in ps]


def test_partial_sample_without_board_counts_hides_trend_freshness_and_age():
    ps = newest()
    st = compute_stats(ps, 60, facts(ps), "in", 30, TODAY, covered_since=(TODAY - timedelta(days=2)).isoformat(), ads_available=5151)
    assert "fresh_7d_share" not in st.stats and "fresh_30d_share" not in st.stats
    assert "median_age_days" not in st.stats and st.median_age_days is None
    assert st.weekly == []  # two days of ads cannot fill a single week
    assert st.covered_days == 2 and st.ads_available == 5151 and st.stats["ads_covered_days"].value == 2
    sig = next(x for x in st.outlook_signals if x.name == "New job ads")
    assert sig.points == 0 and sig.value == "not measured"
    d = template_draft(st, HiringRequest(role="Software Engineer", location="India", country="in"))  # no KeyError
    assert "fresh_7d_share" not in d.insights[0].stat_ids


def test_partial_sample_uses_the_job_boards_own_weekly_counts():
    ps = newest()
    bc = {7: 1200, 14: 2400, 21: 3700, 28: 4900, 30: 5151}
    st = compute_stats(ps, 60, facts(ps), "in", 30, TODAY, covered_since=(TODAY - timedelta(days=2)).isoformat(), ads_available=5151, board_counts=bc, board_query="Software Engineer")
    assert [w.count for w in st.weekly] == [1200, 1300, 1200, 1200]  # oldest week first
    assert st.weekly_source == "board" and st.weekly_query == "Software Engineer"
    assert st.stats["fresh_7d_share"].display == "23%"  # 1200 of 5151, not the ~100% our newest ads would say
    assert len(st.weekly[-1].posting_ids) == 60  # the bar still opens the ads we read
    sig = next(x for x in st.outlook_signals if x.name == "New job ads")
    assert sig.points == 0  # 23% is a normal week, not "lots of new ads"


def test_board_counts_with_string_keys_still_work():
    ps = newest()
    st = compute_stats(ps, 60, facts(ps), "in", 30, TODAY, covered_since=(TODAY - timedelta(days=2)).isoformat(), board_counts={"7": 100, "14": 200, "21": 300, "28": 400, "30": 430}, board_query="X")
    assert [w.count for w in st.weekly] == [100, 100, 100, 100]


def test_partial_sample_reaching_two_weeks_keeps_only_full_weeks():
    ps = newest(days=16)
    st = compute_stats(ps, 60, facts(ps), "in", 30, TODAY, covered_since=(TODAY - timedelta(days=16)).isoformat())
    assert len(st.weekly) == 2 and st.weekly_source == "ads"


def test_complete_sample_is_unchanged():
    ps = newest(days=29)
    st = compute_stats(ps, 60, facts(ps), "in", 30, TODAY)
    assert "fresh_7d_share" in st.stats and "median_age_days" in st.stats
    assert len(st.weekly) == 4 and st.covered_days is None and "ads_covered_days" not in st.stats
    # our ads reach the whole window: not partial even if the board had more
    st2 = compute_stats(ps, 60, facts(ps), "in", 30, TODAY, covered_since=(TODAY - timedelta(days=30)).isoformat())
    assert st2.covered_days is None and "fresh_7d_share" in st2.stats


def test_search_tool_marks_a_newest_first_partial_read(monkeypatch):
    def fake(country, title, where, distance_km=25, max_days_old=30, page=1, per_page=50, salary_only=False):
        res = [Posting(id=f"{page}-{i}", title=title, created=(TODAY - timedelta(days=page)).isoformat() + "T00:00:00Z") for i in range(per_page)]
        return 5151, res

    monkeypatch.setattr(adzuna, "search", fake)
    monkeypatch.setenv("SCOUT_OFFLINE_JOBS", "1")
    cmd = jobs.search_jobs.func(title="Software Engineer", where="", state={"request": HiringRequest(country="in"), "postings": {}}, tool_call_id="t1", max_results=100)
    log = cmd.update["searches"][0]
    assert log.total_available == 5151 and log.covered_since == (TODAY - timedelta(days=2)).isoformat()


def test_board_counts_asks_the_board_per_week(monkeypatch):
    calls = []

    def fake(country, title, where, distance_km=25, max_days_old=30, page=1, per_page=50, salary_only=False):
        calls.append((title, where, max_days_old))
        return max_days_old * 10, []

    monkeypatch.setattr(adzuna, "search", fake)
    cut = (date.today() - timedelta(days=2)).isoformat()
    state = {
        "request": HiringRequest(role="Software Engineer", country="in"),
        "plan": SearchPlan(title_variants=["Software Engineer"], where="", country="in", max_days_old=30),
        "searches": [
            SearchLog(query="Software Engineer", where="(whole country)", returned=200, new=200, total_available=5151, covered_since=cut),
            SearchLog(query="Developer", where="(whole country)", returned=100, new=90, total_available=900, covered_since=cut),
            SearchLog(query="Software Engineer (ads with pay, 30 days)", where="(whole country)", returned=50, new=50, total_available=9999, covered_since=cut),
        ],
    }
    out = analyse.board_counts(state)
    assert out["board_query"] == "Software Engineer"  # the biggest main search, never the pay search
    assert out["board_counts"] == {7: 70, 14: 140, 21: 210, 28: 280, 30: 300}
    assert all(c[1] == "" for c in calls)
    assert analyse.board_counts({**state, "searches": [state["searches"][0].model_copy(update={"covered_since": None})]}) == {}
