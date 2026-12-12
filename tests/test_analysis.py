from datetime import date

import pytest

from scout.analysis import confidence, outlook, salary, skills
from scout.analysis.countries import format_money
from scout.analysis.stats import compute_stats
from scout.schemas import Posting, PostingFacts


def P(i, **kw):
    return Posting(id=str(i), title=kw.pop("title", "Data Analyst"), **kw)


# ---------------------------------------------------------------- salary


def test_predicted_salaries_are_excluded_from_pay_and_disclosure():
    ps = [P(1, salary_min=800_000, salary_max=1_000_000), P(2, salary_min=2_000_000, salary_max=2_000_000, salary_is_predicted=True), P(3)]
    res = salary.normalise(ps, "in")
    assert [p.posting_id for p in res.points] == ["1"]
    assert res.predicted_excluded == ["2"]
    st = salary.pay_stats(res, 3, "INR")
    assert st.n_disclosed == 1 and st.share_disclosed == pytest.approx(1 / 3)
    assert st.median == 900_000


def test_us_hourly_pay_is_annualised():
    res = salary.normalise([P(1, salary_min=40, salary_max=50)], "us")
    assert res.points[0].period == "hour"
    assert res.points[0].annual == 45 * 2080


def test_period_hint_from_text_wins_over_magnitude():
    res = salary.normalise([P(1, salary_min=60_000, salary_max=60_000)], "in", {"1": "month"})
    assert res.points[0].annual == 720_000


def test_pay_far_from_the_sample_median_is_dropped():
    """A senior engineer ad saying '10' (read as $10/hour) must not pull the range down."""
    ps = [P(i, salary_min=150_000 + i * 1000, salary_max=170_000 + i * 1000) for i in range(10)] + [P(99, salary_min=10, salary_max=10)]
    res = salary.normalise(ps, "us")
    assert "99" in res.dropped and all(p.posting_id != "99" for p in res.points)
    few = salary.normalise([P(1, salary_min=150_000, salary_max=150_000), P(2, salary_min=10, salary_max=10)], "us")
    assert len(few.points) == 2  # too few salaries to judge what is far off


def test_implausible_values_are_dropped_and_counted():
    res = salary.normalise([P(1, salary_min=99_000_000, salary_max=99_000_000)], "us")
    assert res.points == [] and res.dropped == ["1"]


def test_percentiles():
    assert salary.percentile([1, 2, 3, 4, 5], 0.25) == 2
    assert salary.percentile([10.0], 0.75) == 10.0


def test_money_format():
    assert format_money(850_000, "in") == "₹8.5L"
    assert format_money(95_400, "us") == "$95k"
    assert format_money(25_000_000, "in") == "₹2.50Cr"


# ---------------------------------------------------------------- skills


@pytest.mark.parametrize("raw,want", [("Postgres", "PostgreSQL"), ("postgresql", "PostgreSQL"), ("MS Excel", "Excel"), ("k8s", "Kubernetes"), ("PowerBI", "Power BI"), ("node.js", "Node.js")])
def test_aliases(raw, want):
    assert skills.canonicalize(raw) == want


def test_skill_counted_once_per_posting():
    counted = skills.count_skills({"a": ["Postgres", "PostgreSQL", "SQL"], "b": ["postgresql"]})
    assert counted["PostgreSQL"] == {"a", "b"}
    assert counted["SQL"] == {"a"}


def test_keyword_extractor_does_not_read_nodejs_as_javascript():
    assert "JavaScript" not in skills.keyword_skills("We use Node.js and Python")


# ---------------------------------------------------------------- confidence & outlook


def test_confidence_thresholds():
    assert confidence.tag(30) == "High"
    assert confidence.tag(30, consistent=False) == "Medium"
    assert confidence.tag(10) == "Medium"
    assert confidence.tag(9) == "Low"
    assert confidence.weakest(["High", "Low", "Medium"]) == "Low"


def test_outlook_hard_when_fresh_competitive_senior():
    _, score, rating = outlook.score(200, 0.5, 150, 0.1, 0.6, 0.1, 0.3)
    assert rating == "Hard to fill" and score >= 2


def test_outlook_favourable_when_slow_concentrated_junior():
    _, _, rating = outlook.score(40, 0.1, 5, 0.8, 0.1, 0.7, 0.2)
    assert rating == "Favourable"


# ---------------------------------------------------------------- stats table


def test_stats_every_number_has_ids_and_postings():
    today = date(2026, 12, 12)
    ps = [P(i, company=f"Co{i % 3}", created="2026-12-10T00:00:00Z", salary_min=900_000 + i * 10_000, salary_max=1_100_000) for i in range(12)]
    facts = [PostingFacts(posting_id=str(i), skills=["SQL", "Postgres"] if i % 2 else ["SQL"], seniority="mid") for i in range(12)]
    st = compute_stats(ps, 15, facts, "in", 30, today)
    assert st.relevant == 12
    assert st.stats["skill:sql"].alt_values == [12]
    assert st.stats["skill:postgresql"].alt_values == [6]
    assert st.stats["fresh_7d_share"].value == 100.0
    assert st.pay.n_disclosed == 12
    for s in st.stats.values():
        assert s.id and s.display


def test_stats_with_no_postings_does_not_crash():
    st = compute_stats([], 0, [], "gb", 30)
    assert st.relevant == 0 and st.pay.median is None and st.skills == []


def test_dashboard_stats_and_actions():
    """Histogram, pay by level, weekly buckets, titles and actions are all built from traceable stats."""
    from scout.analysis.stats import compute_stats
    from scout.brief import actions
    from scout.offline import facts_for
    from scout.tools import adzuna

    posts = adzuna.search("in", "Data Analyst", "Bangalore", page=1)[1] + adzuna.search("in", "Data Analyst", "Bangalore", page=2)[1]
    st = compute_stats(posts, len(posts), facts_for(posts).facts, "in", 30)
    paid = sum(b.count for b in st.pay_histogram)
    assert paid == st.pay.n_disclosed
    assert all(b.lo < b.hi for b in st.pay_histogram)
    assert sum(w.count for w in st.weekly) <= st.relevant
    assert [lv.level for lv in st.pay_by_level] == sorted([lv.level for lv in st.pay_by_level], key=["intern", "junior", "mid", "senior", "lead"].index)
    assert st.titles and not any(w in st.titles[0].title.lower() for w in ("senior", "junior", "lead"))
    for a in actions(st):
        assert a.stat_ids and all(sid in st.stats for sid in a.stat_ids)


def test_markdown_has_areas_and_job_type():
    """The download lists where the jobs are and the type of job, from the same stats as the dashboard."""
    from scout.brief import to_markdown

    import json
    from pathlib import Path

    from scout.schemas import MarketBrief

    b = MarketBrief.model_validate(json.loads(next(Path("samples").glob("01_*/brief.json")).read_text(encoding="utf-8")))
    md = to_markdown(b)
    assert "## Where the jobs are" in md and "Bangalore" in md
    assert "## Type of job" in md


def test_pay_boost_payers_perks_experience_reposts():
    """The deeper insights are built from traceable stats, like every other number."""
    from scout.analysis.stats import compute_stats
    from scout.offline import facts_for
    from scout.tools import adzuna

    posts = []
    for pg in (1, 2, 3):
        posts += adzuna.search("in", "Data Analyst", "Bangalore", page=pg)[1]
    st = compute_stats(posts, len(posts), facts_for(posts).facts, "in", 30, reposts={posts[0].id: 3})
    assert st.skill_pay and all(st.stats[x.stat_id].posting_ids for x in st.skill_pay)
    assert st.skill_pay == sorted(st.skill_pay, key=lambda x: -x.boost)
    assert all(x.n >= 3 for x in st.top_payers)
    assert st.perks and st.stats[st.perks[0].stat_id].posting_ids
    assert sum(b.count for b in st.experience) == st.n_years_stated > 0
    assert st.reposted == 1 and st.stats["reposted_share"].posting_ids == [posts[0].id]
    assert any(s.name == "Ads posted again" for s in st.outlook_signals)


def test_agencies_specialist_skills_places_and_thin_data():
    """Review fixes: agencies are marked and kept out of 'who pays most', a skill that only appears in a specialist
    job title is never a lead skill, one-off places are grouped, and thin evidence is not quoted."""
    from scout.analysis.agency import is_agency
    from scout.brief import assemble, template_draft, to_markdown
    from scout.schemas import HiringRequest, RunNotes

    assert is_agency("ITOL Recruit") and is_agency("Michael Page Technology") and is_agency("Acme", "We are recruiting on behalf of our client")
    assert not is_agency("Jacobs", "Join our data team") and not is_agency(None)

    posts = [P(i, company="Jacobs", location="Manchester", created="2026-12-01", salary_min=40_000 + i * 1000, salary_max=40_000 + i * 1000) for i in range(6)]
    posts += [P(10 + i, company="Hays", location="Manchester", created="2026-12-01", salary_min=90_000, salary_max=90_000) for i in range(3)]
    posts += [P(20, title="SAP Data Migration Analyst", company="Bank", location="Rusholme, Manchester"),
              P(21, title="SAP Data Analyst", company="Shop", location="Leyland, Lancashire"),
              P(22, company="Firm", location="Trafford Park, Manchester")]
    facts = [PostingFacts(posting_id=p.id, skills=["SQL"] + (["SAP"] if "SAP" in p.title else []), seniority="mid", years_min=3 if p.id == "0" else None) for p in posts]
    st = compute_stats(posts, len(posts), facts, "gb", 30, today=date(2026, 12, 12))

    hays = next(e for e in st.employers if e.company == "Hays")
    assert hays.agency and st.n_agencies == 1 and st.stats["agency_share"].display == "25%"
    assert [x.company for x in st.top_payers] == ["Jacobs"]  # Hays pays more but is an agency
    assert next(s for s in st.skills if s.skill == "SAP").niche
    assert [a.title for a in st.areas] == ["Manchester", "Other places"] and st.areas[1].count == 3
    assert "years_median" not in st.stats  # 1 ad states the years: too few
    assert [lv.level for lv in st.pay_by_level] == ["mid"]  # 9 salaries at mid-level, so it is shown

    req = HiringRequest(role="Data Analyst", location="Manchester", country="gb")
    notes = RunNotes(questions_asked=[], assumptions=[], search_plan=None, searches=[], broaden_steps=[], postings_fetched=12, postings_relevant=12, postings_analysed=12, data_source="test", llm="stub", errors=[], brief_attempts=1, verifier="passed")
    draft = template_draft(st, req)
    assert "SAP" not in draft.lead_skills
    b = assemble(draft, st, req, notes)
    ad = b.recommendations.job_ad
    assert ad and ad.must_have == ["SQL"] and "SAP" not in ad.text and "[Company name]" in ad.text
    assert any(not c.ok and "square brackets" in c.text for c in ad.checks)
    md = to_markdown(b, "client", "Acme")
    assert "Prepared for **Acme**" in md and "_(recruitment agency)_" in md and "## Job ad draft" in md and "## Evidence" not in md


def test_company_legal_forms_are_merged():
    from scout.analysis.demand import employers

    e = employers([P(1, company="Oracle"), P(2, company="Oracle Corporation"), P(3, company="ORACLE Inc."), P(4, company="Visa")])
    assert e == {"Oracle": ["1", "2", "3"], "Visa": ["4"]}


def test_second_review_rules():
    """Rare skills are not must-haves; silence is 'not stated'; experience matches the level; pay advice is a range."""
    from scout.brief import NO_SKILLS, actions, assemble, template_draft, to_markdown
    from scout.schemas import HiringRequest, RunNotes

    posts = [P(i, company=f"Co{i % 12}", location="Austin", created="2026-12-05", salary_min=100_000 + i * 1000, salary_max=100_000 + i * 1000) for i in range(40)]
    facts = [PostingFacts(posting_id=p.id, skills=["Java"] if i < 2 else [], seniority="mid" if i < 30 else "lead",
                          work_mode="hybrid" if i < 4 else "unspecified", years_min=3 if i < 6 else (12 if 30 <= i < 36 else None)) for i, p in enumerate(posts)]
    st = compute_stats(posts, 40, facts, "us", 30, today=date(2026, 12, 12))
    assert st.stats["work_mode_stated_share"].display == "10%" and st.stats["flexible_share"].display == "100%"
    assert "years_median" in st.stats and st.stats["years_median:mid"].display == "3 years" and st.pay_points == sorted(st.pay_points)

    req = HiringRequest(role="Software Engineer", location="Austin", country="us")
    notes = RunNotes(questions_asked=[], assumptions=[], search_plan=None, searches=[], broaden_steps=[], postings_fetched=40, postings_relevant=40, postings_analysed=40, data_source="test", llm="stub", errors=[], brief_attempts=1, verifier="passed")
    draft = template_draft(st, req)
    assert draft.lead_skills == [NO_SKILLS]
    assert any(i.headline == "Few ads name specific skills" for i in draft.insights)
    assert any(i.headline == "Most ads do not say where people work" for i in draft.insights)
    acts = " ".join(a.text for a in actions(st))
    assert "Budget within" in acts and "Offer at least" not in acts and "about 3 years" in acts and "12 years" not in acts
    b = assemble(draft, st, req, notes)
    ad = b.recommendations.job_ad
    assert ad.must_have[0].startswith("[Key skills") and ad.experience == "About 3 years of experience."
    assert "equal opportunity employer" in ad.text and "[Visa sponsorship" in ad.text and "[Closing date]" in ad.text
    assert any("California" in c.text for c in ad.checks)
    md = to_markdown(b, "client")
    assert "## At a glance" not in md and "## Summary" not in md and "not stated" in md.lower()


def test_zero_ads_template_reads_honestly():
    """No matching ads: no '0 job ads from 0 companies', no hiring-speed verdict from a share of nothing."""
    from scout.brief import _tidy, template_draft
    from scout.schemas import HiringRequest
    from scout.verify import verify_draft

    st = compute_stats([], 1, [], "gb", 60, today=date(2026, 12, 12))
    d = template_draft(st, HiringRequest(role="Underwater Welder", location="Aberdeen", country="gb"))
    assert d.summary.startswith("No matching job ads were found") and "0 companies" not in d.summary
    assert d.insights[0].headline == "No matching job ads found"
    assert all(s.points == 0 for s in st.outlook_signals if s.name == "New job ads")
    assert verify_draft(d, st) == []
    assert "rough guess" in d.outlook_reason
    from scout.brief import actions
    acts = [a.text for a in actions(st)]
    assert not any("only 0" in a for a in acts), acts  # say "no matching job ads", not "only 0%"
    assert _tidy("down −7.1% and up +6%, a change of +0.2%") == "down 7.1% and up 6%, a change of +0.2%"


def test_verifier_allows_time_spans_and_outlook_signal_numbers():
    from scout.verify import check_text, allowed_numbers

    assert check_text("Job ads are down over the past 12 months and up in the last 3 months.", [], "x") == []
    assert check_text("Pay rose 12 percent.", [], "x") != []
    assert check_text("Job ads are below their level in February 2020 and since 2020.", [], "x") == []  # calendar years
    assert check_text("There are 2020 job ads.", [], "x") != []  # a count that happens to look like a year
    st = compute_stats([P(i, company=f"Co{i}", location="Austin", created="2026-12-05") for i in range(20)], 20,
                       [PostingFacts(posting_id=str(i), seniority="senior" if i < 15 else "mid") for i in range(20)], "us", 30, today=date(2026, 12, 12))
    sig = next(s for s in st.outlook_signals if s.name == "Experience asked for")
    assert "of ads that state a level" in sig.value
    pct = float(sig.value.split("%")[0])
    assert any(abs(pct - a) < 0.6 for a in allowed_numbers(st))


def test_verifier_rejects_zero_counts_in_words():
    import re as _re
    from scout import verify
    src = open(verify.__file__, encoding="utf-8").read()
    pat = _re.compile(r"(?<![\d.])0\s?%|\bonly 0\b|(?<![\d.,])0 (?:matching |current )?(?:job )?ads\b", _re.I)
    assert pat.search("We found 0 matching job ads") and pat.search("0% of job ads show a salary") and pat.search("only 0 ads")
    assert not pat.search("10% of ads") and not pat.search("100 job ads") and not pat.search("2.0 ads")
    assert "write 'no ads'" in src


def test_no_ads_brief_skips_the_model(monkeypatch):
    """With no matching ads the writer uses the rules brief and never calls the model."""
    from scout import llm
    from scout.nodes import write
    from scout.schemas import HiringRequest

    def boom(*a, **k):
        raise AssertionError("model called")

    monkeypatch.setattr(llm, "structured", boom)
    st = compute_stats([], 1, [], "gb", 60, today=date(2026, 12, 12))
    out = write.write_brief({"request": HiringRequest(role="Underwater Welder", location="Aberdeen", country="gb"), "stats": st})
    assert out["draft"].summary.startswith("No matching job ads")
