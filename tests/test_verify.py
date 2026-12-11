from datetime import date

from scout.analysis.stats import compute_stats
from scout.brief import template_draft
from scout.schemas import BriefDraft, DraftInsight, HiringRequest, Posting, PostingFacts
from scout.verify import extract_numbers, verify_draft


def _stats():
    ps = [Posting(id=str(i), title="Data Analyst", company=f"Co{i % 4}", created="2026-12-10T00:00:00Z", salary_min=800_000 + i * 20_000, salary_max=1_000_000 + i * 20_000) for i in range(40)]
    facts = [PostingFacts(posting_id=str(i), skills=["SQL", "Python"] if i % 2 else ["SQL"], seniority="mid") for i in range(40)]
    return compute_stats(ps, 52, facts, "in", 30, date(2026, 12, 12))


def _draft(**kw):
    base = dict(summary="There are 40 relevant postings.", insights=[DraftInsight(headline="Busy market", claim="40 postings.", so_what="Act fast.", stat_ids=["relevant_postings"])] * 3, suggested_title="Data Analyst", lead_skills=["SQL"], jd_opener="Data Analyst.", outlook_reason="Fresh ads.")
    base.update(kw)
    return BriefDraft(**base)


def test_number_parsing_handles_lakh_k_percent():
    vals = {raw: v for raw, v, _ in extract_numbers("pay ₹8.5L or 12 LPA, $95k, 38% and 1,200 jobs")}
    assert vals["8.5L"] == 850_000
    assert vals["12 LPA"] == 1_200_000
    assert vals["95k"] == 95_000
    assert vals["38%"] == 38
    assert vals["1,200"] == 1200


def test_template_brief_passes_verifier():
    st = _stats()
    assert verify_draft(template_draft(st, HiringRequest(role="Data Analyst", location="Bangalore", country="in")), st) == []


def test_invented_number_is_caught():
    st = _stats()
    issues = verify_draft(_draft(summary="There are 4,700 open roles paying ₹30L."), st)
    assert len(issues) == 2


def test_unknown_stat_id_and_unseen_skill_are_caught():
    st = _stats()
    issues = verify_draft(_draft(insights=[DraftInsight(headline="x", claim="x", so_what="x", stat_ids=["made_up"])] * 3, lead_skills=["Rust"]), st)
    assert any("unknown stat ids" in i for i in issues)
    assert any("Rust" in i for i in issues)


def test_quoted_median_matches():
    st = _stats()
    med = st.stats["pay_median"].display
    assert verify_draft(_draft(summary=f"Median pay is {med} across 40 postings; 50% ask for Python."), st) == []
