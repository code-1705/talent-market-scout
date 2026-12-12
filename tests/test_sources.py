"""The extra job boards and public market data, tested offline with responses shaped like the real ones."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from scout.schemas import MarketContext, OfficialPay, Posting, TalentPool, TitleCount
from scout.tools import boards, market

NOW = datetime.now(timezone.utc)
ISO = NOW.strftime("%Y-%m-%dT%H:%M:%S")


class FakeResp:
    def __init__(self, payload):
        self.payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)

    def json(self):
        return self.payload


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv("SCOUT_JOBS", "live")
    for k in ("JOOBLE_KEY", "REED_KEY", "USAJOBS_KEY", "USAJOBS_EMAIL", "ONET_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY"):
        monkeypatch.setenv(k, "")
    calls: list[str] = []

    def route(responses):
        def fake_get(url, **kw):
            calls.append(url)
            for frag, payload in responses.items():
                if frag in url:
                    return FakeResp(payload(kw) if callable(payload) else payload)
            raise boards.BoardError(f"no fake for {url}")

        monkeypatch.setattr(boards, "_get", fake_get)
        monkeypatch.setattr(market, "_get", fake_get)
        return calls

    return route


def test_parse_salary_keeps_only_the_local_currency():
    assert boards.parse_salary("$80k - $100k", "USD") == (80000, 100000)
    assert boards.parse_salary("50,000 - 60,000 GBP", "GBP") == (50000, 60000)
    assert boards.parse_salary("€55.000 - €65.000", "EUR") == (55000, 65000)
    assert boards.parse_salary("$80k - $100k", "INR") == (None, None)  # never mix currencies in one brief
    assert boards.parse_salary("", "USD") == (None, None)


def test_title_match():
    assert boards.title_match("Senior Data Analyst (m/f/d)", "Data Analyst")
    assert not boards.title_match("Data Engineer", "Data Analyst")
    assert boards.title_match("Software Engineers", "software engineer")


def test_boards_need_their_key_and_country(live, monkeypatch):
    live({})
    st = {b.name: b.status("gb") for b in boards.BOARDS}
    assert st == {"jooble": "needs JOOBLE_KEY", "reed": "needs REED_KEY", "usajobs": "not for this country", "arbeitnow": "ready", "remotive": "ready"}
    monkeypatch.setenv("USAJOBS_KEY", "k")
    assert boards.BOARDS[2].status("us") == "needs USAJOBS_EMAIL"
    monkeypatch.setenv("SCOUT_SOURCES_OFF", "remotive")
    assert [b.name for b in boards.ready("gb")] == ["arbeitnow"]
    monkeypatch.setenv("SCOUT_JOBS", "offline")
    assert boards.ready("gb") == []  # sample mode never touches the network


def test_each_board_maps_to_postings(live, monkeypatch):
    monkeypatch.setenv("JOOBLE_KEY", "j")
    monkeypatch.setenv("REED_KEY", "r")
    monkeypatch.setenv("USAJOBS_KEY", "u")
    monkeypatch.setenv("USAJOBS_EMAIL", "me@example.com")
    live({
        "jooble.org": {"totalCount": 7, "jobs": [{"id": 11, "title": "<b>Data Analyst</b>", "location": "London", "snippet": "SQL and Python", "salary": "£40,000 - £50,000", "type": "Full-time", "link": "https://j/11", "company": "Acme", "updated": ISO}]},
        "reed.co.uk": {"totalResults": 3, "results": [{"jobId": 5, "jobTitle": "Data Analyst", "employerName": "Beta", "locationName": "EC1A1BB", "minimumSalary": 45000, "maximumSalary": 55000, "currency": "GBP", "date": NOW.strftime("%d/%m/%Y"), "jobDescription": "Excel", "applications": 23, "jobUrl": "https://r/5"}]},
        "usajobs.gov": {"SearchResult": {"SearchResultCountAll": 2, "SearchResultItems": [{"MatchedObjectId": "9", "MatchedObjectDescriptor": {"PositionID": "P9", "PositionTitle": "Data Analyst", "OrganizationName": "Census Bureau", "PositionLocationDisplay": "Washington, DC", "PositionRemuneration": [{"MinimumRange": "86962", "MaximumRange": "113047", "RateIntervalCode": "PA"}], "PositionSchedule": [{"Name": "Full-time"}], "PositionOfferingType": [{"Name": "Permanent"}], "PublicationStartDate": ISO, "PositionURI": "https://u/9", "UserArea": {"Details": {"JobSummary": "Analyse data."}}}}]}},
        "arbeitnow.com": lambda kw: {"data": [
            {"slug": "a1", "title": "Data Analyst (m/w/d)", "company_name": "Gamma", "location": "Berlin", "remote": False, "job_types": ["Full Time"], "created_at": int(NOW.timestamp()), "description": "<p>SQL</p>", "url": "https://a/1"},
            {"slug": "a2", "title": "Data Analyst", "company_name": "Delta", "location": "Paris", "remote": False, "job_types": [], "created_at": int(NOW.timestamp()), "description": "", "url": "https://a/2"},
            {"slug": "a3", "title": "Backend Engineer", "company_name": "Eps", "location": "Berlin", "remote": False, "job_types": [], "created_at": int(NOW.timestamp()), "description": "", "url": "https://a/3"},
            {"slug": "a4", "title": "Data Analyst", "company_name": "Old", "location": "Berlin", "remote": False, "job_types": [], "created_at": int((NOW - timedelta(days=90)).timestamp()), "description": "", "url": "https://a/4"},
        ], "links": {"next": None}},
        "remotive.com": {"jobs": [
            {"id": 1, "title": "Senior Data Analyst", "company_name": "Zeta", "candidate_required_location": "Worldwide", "salary": "$90k - $110k", "job_type": "full_time", "publication_date": ISO, "description": "<p>dbt</p>", "url": "https://rm/1"},
            {"id": 2, "title": "Data Analyst", "company_name": "Eta", "candidate_required_location": "LATAM only", "salary": "", "job_type": "contract", "publication_date": ISO, "description": "", "url": "https://rm/2"},
        ]},
    })
    by = {b.name: b for b in boards.BOARDS}

    n, ps = boards.search(by["jooble"], "gb", "Data Analyst", "London", 30)
    assert n == 7 and ps[0].id == "jooble:11" and ps[0].title == "Data Analyst" and ps[0].salary_min == 40000 and ps[0].source == "jooble"

    n, ps = boards.search(by["reed"], "gb", "Data Analyst", "London", 30)
    assert ps[0].location == "London" and ps[0].applicants == 23 and ps[0].salary_max == 55000 and ps[0].created.startswith(NOW.strftime("%Y-%m-%d"))

    n, ps = boards.search(by["usajobs"], "us", "Data Analyst", "Washington, DC", 30)
    assert n == 2 and ps[0].company == "Census Bureau" and ps[0].salary_min == 86962 and ps[0].contract_type == "permanent"

    n, ps = boards.search(by["arbeitnow"], "de", "Data Analyst", "Berlin", 30)
    assert [p.company for p in ps] == ["Gamma"]  # wrong city, wrong title and too old are all dropped

    n, ps = boards.search(by["remotive"], "us", "Data Analyst", "", 30)
    assert [p.company for p in ps] == ["Zeta"] and ps[0].salary_min == 90000  # LATAM-only job is not open to US candidates


def test_a_bad_response_becomes_a_board_error(live):
    live({"remotive.com": {"jobs": "the API changed its shape"}})
    with pytest.raises(boards.BoardError):
        boards.search(boards.BOARDS[4], "us", "Data Analyst", "", 30)


# ------------------------------------------------------------------ market data


def _hl_csv(header, rows):
    return "\n".join([header] + [",".join(map(str, r)) for r in rows]) + "\n"


def _daily(last: date, days: int, start: float, end: float):
    return [((last - timedelta(days=days - 1 - i)).isoformat(), round(start + (end - start) * i / (days - 1), 2)) for i in range(days)]


def test_hiring_lab_trend_by_job_family(live):
    last = date(2026, 12, 4)
    series = _daily(last, 400, 80, 100)
    files = {
        "sector-job-title-examples.csv": _hl_csv("sector,job_titles", [("Accounting", '"accountant, financial analyst"'), ("Software Development", '"software engineer, full stack developer"')]),
        "US/job_postings_by_sector_US.csv": _hl_csv("date,jobcountry,indeed_job_postings_index,variable,display_name", [(d, "US", v, "total postings", "Software Development") for d, v in series] + [(d, "US", 50, "total postings", "Accounting") for d, _ in series]),
        "US/aggregate_job_postings_US.csv": _hl_csv("date,jobcountry,indeed_job_postings_index_SA,indeed_job_postings_index_NSA,variable", [(d, "US", 90, 88, "total postings") for d, _ in series]),
        "US/state_job_postings_us.csv": _hl_csv("date,state,indeed_job_postings_index", [(d, "tx", 120, ) for d, _ in series]),
    }
    live({k: v for k, v in files.items()})
    tr = market.hiring_trends("us", "Senior Software Engineer", "Austin, TX")
    assert [t.scope for t in tr] == ["job family", "country", "state"]
    t = tr[0]
    assert t.name == "Software Development job ads in United States" and t.latest == 100 and t.latest_date == "2026-12-04"
    assert t.change_12m == pytest.approx((100 / series[-366][1] - 1) * 100, abs=0.2)
    assert 50 <= len(t.points) <= 54 and t.points[-1].date == "2026-12-04"
    assert tr[2].name == "All job ads in Texas"


def test_pick_sector_and_us_place():
    table = [("Data & Analytics", "data analyst, data scientist"), ("Mathematics", "analyst, data scientist"), ("Nursing", "registered nurse")]
    assert market.pick_sector("Senior Data Analyst", table) == "Data & Analytics"
    assert market.pick_sector("ICU Registered Nurse", table) == "Nursing"
    assert market.pick_sector("Underwater Welder", table) is None
    assert market.us_place("Austin, TX") == ((12420, "Austin"), "tx")
    assert market.us_place("Seattle") == ((42660, "Seattle"), "wa")
    assert market.us_place("Boise, Idaho") == (None, "id")


def test_bls_pay_for_metro_state_and_country(live):
    def bls(kw):
        ids = kw["json"]["seriesid"]
        vals = {"01": 31960, "12": 104000, "13": 134120, "14": 168730}
        return {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": i, "data": [{"year": "2025", "period": "A01", "value": str(vals[i[-2:]])}]} for i in ids]}}

    live({"api.bls.gov": bls})
    soc = market.soc_for("Senior Software Engineer")
    assert soc[0] == "151252"
    out = market.bls_pay(*soc, "Austin, TX")
    assert [o.area_kind for o in out] == ["metro", "state", "national"]
    assert out[0].median == 134120 and out[0].employment == 31960 and out[0].soc == "15-1252" and out[0].year == "2025"


def test_gather_never_fails_the_run(live):
    live({})  # every request errors
    ctx, errors = market.gather("us", "Software Engineer", "Austin, TX", ["Python"])
    st = {s.name: s.status for s in ctx.sources}
    assert st["hiringlab"].startswith("failed") and st["bls"].startswith("failed") and st["github"].startswith("failed")
    assert st["onet"] == "needs ONET_KEY" and errors
    ctx, _ = market.gather("in", "Data Analyst", "Bangalore", [])
    st = {s.name: s.status for s in ctx.sources}
    assert st == {"hiringlab": "not for India", "onet": "US jobs only", "bls": "US jobs only", "github": "only for software jobs"}


def test_github_pool_counts_languages(live, monkeypatch):
    monkeypatch.setattr(market, "_gh_count", lambda q: 7000 if "Python" in q else (900 if "Go" in q else 40000))
    tp = market.github_pool("Berlin", ["SQL", "Python", "Golang", "Docker"])
    assert tp.total == 40000 and [(x.title, x.count) for x in tp.by_language] == [("Python", 7000), ("Go", 900)]


# ------------------------------------------------------------------ in the pipeline


def test_same_ad_on_two_boards_is_not_a_repost():
    from scout.nodes.search import screen
    from scout.schemas import HiringRequest, SearchPlan

    a = Posting(id="adzuna:1", title="Data Analyst", company="Acme", location="London", created="2026-12-01", source="adzuna")
    b = Posting(id="reed:1", title="Data Analyst", company="Acme", location="London", created="2026-12-02", salary_min=50000, source="reed")
    c = Posting(id="adzuna:2", title="Data Analyst", company="Acme", location="London", created="2026-11-01", source="adzuna")
    plan = SearchPlan(title_variants=["Data Analyst"], where="London", country="gb")
    out = screen({"postings": {"adzuna:1": a, "reed:1": b}, "plan": plan, "request": HiringRequest(role="Data Analyst")})
    assert out["repost_counts"] == {} and out["relevant_ids"] == ["reed:1"]  # one job; the copy with a salary is kept
    out = screen({"postings": {"adzuna:1": a, "adzuna:2": c, "reed:1": b}, "plan": plan, "request": HiringRequest(role="Data Analyst")})
    assert out["repost_counts"] == {"reed:1": 2}  # twice on Adzuna = re-posted


def test_market_numbers_become_checked_stats_and_a_signal():
    from scout.analysis.stats import compute_stats
    from scout.offline import facts_for
    from scout.schemas import JobTrend
    from scout.tools import adzuna
    from scout.verify import allowed_numbers, check_text

    posts = []
    for pg in (1, 2):
        posts += adzuna.search("us", "Data Analyst", "Austin", page=pg)[1]
    old = (date.today() - timedelta(days=10)).isoformat()
    for i, p in enumerate(posts[:8]):
        p.applicants, p.created = 5 + i, old
    posts[8].applicants, posts[8].created = 0, date.today().isoformat()  # too new to count
    ctx = MarketContext(
        trends=[JobTrend(name="Data & Analytics job ads in United States", scope="job family", latest_date="2026-12-04", latest=85.0, change_3m=-2.5, change_12m=-14.2)],
        official_pay=[OfficialPay(occupation="Data Scientists", soc="15-2051", area="Austin metro area", area_kind="metro", year="2025", p25=90000, median=120000, p75=150000, employment=5000)],
        talent_pool=TalentPool(location="Austin", total=41000, by_language=[TitleCount(title="Python", count=4500, stat_id="ext:gh_python")]),
    )
    st = compute_stats(posts, len(posts), facts_for(posts).facts, "us", 30, market=ctx)
    S = st.stats
    assert S["ext:trend_12m"].display == "−14.2%" and S["ext:official_median"].display == "$120k" and S["ext:gh_python"].value == 4500
    assert S["applicants_median"].value == 8.5 and st.applicants_median == 8.5
    assert S["ext:ads_vs_official"].value == round((st.pay.median / 120000 - 1) * 100)
    sig = {s.name: s.points for s in st.outlook_signals}
    assert sig["Market trend"] == -1 and sig["People applying"] == 0  # shown, not scored
    assert st.by_source == {"adzuna": len(posts)} and st.market is ctx
    allowed = allowed_numbers(st)
    assert check_text("Data job ads are down 14.2% in a year; official median $120k; 4,500 Python developers.", allowed, "x") == []


def test_offline_brief_lists_sources_as_off(tmp_path):
    from scout.cli import run

    out = run("Data Analyst, Bangalore", answer=lambda q: "", out=tmp_path / "b", quiet=True)
    brief = json.loads((out / "brief.json").read_text(encoding="utf-8"))
    st = {s["name"]: s["status"] for s in brief["market"]["sources"]}
    assert "## Where the data came from" in (out / "brief.md").read_text(encoding="utf-8")
    assert st["adzuna"] == "used" and st["jooble"] == "off with sample data" and st["hiringlab"] == "off with sample data"
