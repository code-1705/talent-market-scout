"""Turns a checked draft + the stats table into the final MarketBrief, and renders it as Markdown.

Also holds the deterministic template brief: used when the LLM draft fails verification twice, and in offline mode.
"""

from __future__ import annotations

from datetime import datetime, timezone

from scout.analysis import confidence
from scout.analysis.countries import format_money
from scout.schemas import (
    BriefDraft,
    DraftInsight,
    HiringOutlook,
    HiringRequest,
    Insight,
    MarketBrief,
    MarketStats,
    Recommendations,
    RunNotes,
)

MIN_PAY_N = 5


def template_draft(stats: MarketStats, req: HiringRequest) -> BriefDraft:
    S = stats.stats
    role = req.role or "this role"
    place = req.location or "this market"
    ins: list[DraftInsight] = [
        DraftInsight(
            claim=f"{S['relevant_postings'].display} relevant postings from {S['distinct_employers'].display} employers in the last {S['window_days'].display}.",
            stat_ids=["relevant_postings", "distinct_employers", "window_days"],
        ),
        DraftInsight(
            claim=f"{S['fresh_7d_share'].display} of postings went up in the last 7 days.",
            stat_ids=["fresh_7d_share"],
        ),
    ]
    if stats.pay.median is not None:
        ins.append(
            DraftInsight(
                claim=f"Median stated pay is {S['pay_median'].display} a year (middle half {S['pay_p25'].display} to {S['pay_p75'].display}); only {S['pay_disclosed_share'].display} of postings state pay.",
                stat_ids=["pay_median", "pay_p25", "pay_p75", "pay_disclosed_share"],
            )
        )
    else:
        ins.append(DraftInsight(claim=f"Only {S['pay_disclosed_share'].display} of postings state pay, too few for a pay range.", stat_ids=["pay_disclosed_share"]))
    if stats.skills:
        top = stats.skills[:3]
        ins.append(
            DraftInsight(
                claim="Most requested skills: " + ", ".join(f"{s.skill} ({S[s.stat_id].display})" for s in top) + ".",
                stat_ids=[s.stat_id for s in top],
            )
        )
    if stats.employers:
        e = stats.employers[0]
        ins.append(DraftInsight(claim=f"Top hiring employer is {e.company} with {S[e.stat_id].display} postings; the top 5 employers hold {S['top5_employer_share'].display} of postings.", stat_ids=[e.stat_id, "top5_employer_share"]))
    if len(ins) < 3:
        ins.append(DraftInsight(claim=f"{S['fetched_postings'].display} postings were fetched before relevance screening.", stat_ids=["fetched_postings"]))

    lead = [s.skill for s in stats.skills[:3]] or []
    pay_line = f" Pay: {S['pay_p25'].display} to {S['pay_p75'].display} a year." if stats.pay.n_disclosed >= MIN_PAY_N else ""
    opener = f"{role.title()}, {place}.{pay_line}" + (f" You will work with {', '.join(lead)}." if lead else "")
    reasons = [s for s in stats.outlook_signals if s.points != 0] or stats.outlook_signals[:1]
    return BriefDraft(
        summary=f"There are {S['relevant_postings'].display} relevant {role} postings in {place} from {S['distinct_employers'].display} employers. The market reads as {stats.outlook.lower()}.",
        insights=ins[:7],
        suggested_title=role.title(),
        lead_skills=lead or ["(not enough skill data)"],
        jd_opener=opener,
        outlook_reason="; ".join(f"{s.name.lower()}: {s.why.lower()}" for s in reasons[:2]) + ".",
    )


def assemble(draft: BriefDraft, stats: MarketStats, req: HiringRequest, notes: RunNotes) -> MarketBrief:
    insights = []
    for d in draft.insights:
        cited = [stats.stats[i] for i in d.stat_ids if i in stats.stats]
        tags = [confidence.stat_confidence(s) for s in cited]
        insights.append(Insight(claim=d.claim, stat_ids=d.stat_ids, confidence=confidence.weakest(tags), n=max((s.n for s in cited), default=0)))

    pay = stats.pay
    if pay.n_disclosed >= MIN_PAY_N and pay.p25 is not None:
        band = f"{format_money(pay.p25, req.country)} – {format_money(pay.p75, req.country)} per year"
        note = f"Middle 50% of {pay.n_disclosed} postings that state pay; Adzuna estimates excluded."
    else:
        band = None
        note = f"Only {pay.n_disclosed} postings state pay; not enough for a reliable band."

    return MarketBrief(
        role=req.role or "",
        location=req.location or "",
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        summary=draft.summary,
        insights=insights,
        recommendations=Recommendations(
            job_title=draft.suggested_title,
            salary_band=band,
            salary_band_note=note,
            top_skills=draft.lead_skills,
            jd_opener=draft.jd_opener,
        ),
        hiring_outlook=HiringOutlook(rating=stats.outlook, reason=draft.outlook_reason, signals=stats.outlook_signals),
        run_notes=notes,
        stats=stats.stats,
    )


def to_markdown(b: MarketBrief) -> str:
    rn = b.run_notes
    L = [f"# Talent market brief: {b.role}, {b.location}", "", f"_Generated {b.generated_at} · {rn.postings_analysed} postings analysed · data: {rn.data_source}_", ""]
    if rn.postings_relevant < 30:
        L += [f"> **Thin evidence.** Only {rn.postings_relevant} relevant postings were found" + (f" after {len(rn.broaden_steps)} broadened searches" if rn.broaden_steps else "") + ". Treat findings as directional.", ""]
    L += ["## Summary", "", b.summary, ""]
    L += ["## Hiring outlook", "", f"**{b.hiring_outlook.rating}** — {b.hiring_outlook.reason}", ""]
    L += ["| Signal | Value | Points | Why |", "|---|---|---|---|"]
    L += [f"| {s.name} | {s.value} | {s.points:+d} | {s.why} |" for s in b.hiring_outlook.signals]
    L += ["", "## Insights", "", "| Finding | Confidence | Postings |", "|---|---|---|"]
    L += [f"| {i.claim} | {i.confidence} | {i.n} |" for i in b.insights]
    r = b.recommendations
    L += ["", "## Recommendations", "", f"- **Job title:** {r.job_title}", f"- **Salary band:** {r.salary_band or 'not enough data'} ({r.salary_band_note})", f"- **Lead skills:** {', '.join(r.top_skills)}", "", "**Job ad opener**", "", f"> {r.jd_opener}", ""]
    L += ["## Run notes", ""]
    if rn.questions_asked:
        L += ["**Questions asked**", ""] + [f"- Q: {q.question}  \n  A: {q.answer}" for q in rn.questions_asked] + [""]
    else:
        L += ["- No clarifying questions were needed.", ""]
    if rn.assumptions:
        L += ["**Assumptions**", ""] + [f"- {a}" for a in rn.assumptions] + [""]
    if rn.search_plan:
        p = rn.search_plan
        L += [f"**Search plan:** titles {', '.join(p.title_variants)} · where '{p.where or 'whole country'}' ({p.country}) · {p.distance_km} km · last {p.max_days_old} days", ""]
    if rn.broaden_steps:
        L += ["**Broadened searches**", ""] + [f"- Step {s.rung}: {s.action} (had {s.relevant_before} relevant)" for s in rn.broaden_steps] + [""]
    L += [f"- Postings fetched: {rn.postings_fetched} · relevant: {rn.postings_relevant} · analysed: {rn.postings_analysed}", f"- Brief attempts: {rn.brief_attempts} · verifier: {rn.verifier}", f"- LLM: {rn.llm}"]
    if rn.errors:
        L += ["", "**Errors handled**", ""] + [f"- {e}" for e in rn.errors[:10]]
    L += ["", "## Evidence", "", "| Stat | Value | Sample | Postings behind it |", "|---|---|---|---|"]
    for s in b.stats.values():
        L.append(f"| {s.label} | {s.display} | {s.n} | {len(s.posting_ids)} |")
    return "\n".join(L) + "\n"
