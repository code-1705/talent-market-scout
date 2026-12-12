"""Pydantic models. Every LLM output and the final brief go through one of these; nothing is parsed from free text."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Seniority = Literal["intern", "junior", "mid", "senior", "lead", "unspecified"]
WorkMode = Literal["remote", "hybrid", "onsite", "unspecified"]
Confidence = Literal["High", "Medium", "Low"]
OutlookRating = Literal["Favourable", "Competitive", "Hard to fill"]
PayPeriod = Literal["hour", "day", "week", "month", "year", "unknown"]


# ---------------------------------------------------------------- intake & clarification


PERKS = ["Bonus", "Health insurance", "Stock options", "Learning budget", "Flexible hours", "Relocation support", "Wellness", "Meals", "Extra leave", "Retirement plan"]

class HiringRequest(BaseModel):
    """What the user wants to hire. Filled by the intake node, refined by clarification."""

    role: str | None = Field(None, description="Job role as the user means it, e.g. 'Data Analyst'. None if not given.")
    location: str | None = Field(None, description="City, region or country as given, e.g. 'Bangalore'. None if not given.")
    country: str | None = Field(
        None, description="Two-letter Adzuna country code for the location, lowercase, e.g. 'in', 'us', 'gb'. None if unknown."
    )
    seniority: Seniority = "unspecified"
    work_mode: WorkMode = "unspecified"
    currency: str | None = Field(None, description="ISO currency the user wants pay in, e.g. 'INR'. None = local currency.")
    notes: str | None = Field(None, description="Any other detail from the request worth keeping.")


class ClarifyQuestion(BaseModel):
    id: str = Field(description="Short slug, e.g. 'role_type' or 'location_scope'.")
    question: str = Field(description="One short question in plain words.")
    options: list[str] = Field(default_factory=list, description="2-4 likely answers the user can pick from.")


class AmbiguityReport(BaseModel):
    """The assess_clarity node's verdict. Questions are only asked when the answer would change the search."""

    is_clear: bool
    issues: list[str] = Field(default_factory=list, description="What is unclear and why it matters for the search.")
    questions: list[ClarifyQuestion] = Field(default_factory=list, max_length=3)
    request: HiringRequest = Field(description="The request with everything that is already clear filled in.")
    assumptions: list[str] = Field(
        default_factory=list, description="Safe defaults taken instead of asking, e.g. 'Pay in INR (local currency)'."
    )


class QA(BaseModel):
    id: str = ""
    question: str
    answer: str


# ---------------------------------------------------------------- search


class SearchPlan(BaseModel):
    title_variants: list[str] = Field(min_length=1, max_length=5, description="Job titles to search, most specific first.")
    where: str = Field(description="Location string for the jobs API, e.g. 'Bangalore'. Empty string = whole country.")
    country: str = Field(description="Two-letter Adzuna country code.")
    distance_km: int = Field(25, ge=0, le=200)
    max_days_old: int = Field(30, ge=1, le=90)
    target_postings: int = Field(150, ge=20, le=400)
    broader_where: str = Field("", description="A wider area to use if the first area is too thin. Empty = whole country.")
    broader_titles: list[str] = Field(default_factory=list, max_length=4, description="Wider but still relevant titles.")


class Posting(BaseModel):
    id: str
    title: str
    company: str | None = None
    location: str | None = None
    created: str | None = None  # ISO date
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool = False
    contract_time: str | None = None
    contract_type: str | None = None
    category: str | None = None
    description: str = ""
    url: str | None = None
    found_by: str = ""  # which search query found it
    source: str = "adzuna"  # which job board it came from
    applicants: int | None = None  # how many people applied, if the board says (Reed does)


class BroadenStep(BaseModel):
    rung: int
    action: str
    relevant_before: int


class SearchLog(BaseModel):
    query: str
    where: str
    returned: int
    new: int
    total_available: int | None = None
    error: str | None = None
    source: str = "adzuna"
    covered_since: str | None = None  # the board had more ads than we read: date of the oldest ad read (newest come first)


class TitleVerdict(BaseModel):
    title: str
    relevant: bool


class MeaningIssue(BaseModel):
    where: str = Field(description="Which part: 'summary', 'outlook_reason' or 'insight N' (1-based).")
    problem: str = Field(description="One sentence: what the words say versus what the cited numbers show.")


class MeaningReport(BaseModel):
    """Second check on the draft: do the words match the numbers they cite? Only clear contradictions."""

    issues: list[MeaningIssue] = Field(default_factory=list)


class TitleVerdicts(BaseModel):
    verdicts: list[TitleVerdict]


# ---------------------------------------------------------------- extraction


class PostingFacts(BaseModel):
    posting_id: str
    skills: list[str] = Field(default_factory=list, description="Skills the posting asks for, canonical names, max 12.")
    seniority: Seniority = "unspecified"
    work_mode: WorkMode = "unspecified"
    pay_period: PayPeriod = Field("unknown", description="Pay period if the text states one (per hour, per month...).")
    years_min: int | None = Field(None, ge=0, le=40, description="Least years of experience the ad asks for, e.g. 3 for '3-5 years'. None if not stated.")
    degree: Literal["required", "preferred", "not mentioned"] = Field("not mentioned", description="Is a university degree required, preferred, or not mentioned?")
    perks: list[str] = Field(default_factory=list, description="Benefits the ad offers, using only these names: " + ", ".join(PERKS) + ".")


class BatchFacts(BaseModel):
    facts: list[PostingFacts]


# ---------------------------------------------------------------- stats (computed in Python, never by the LLM)


class Stat(BaseModel):
    """One number in the brief, with the postings it came from."""

    id: str
    label: str
    value: float | None
    display: str
    n: int = Field(description="Size of the sample this number is computed over.")
    posting_ids: list[str] = Field(default_factory=list, description="Postings that support the number.")
    alt_values: list[float] = Field(default_factory=list, description="Other numbers that may be quoted for it, e.g. a count.")
    consistent: bool = True


class SkillCount(BaseModel):
    skill: str
    count: int
    share: float
    stat_id: str
    tier: Literal["must-have", "common", "differentiator"] = "differentiator"  # >=50%, 25-50%, <25% of postings
    niche: bool = False  # only in ads for a specialist version of the job (e.g. SAP in "SAP Data Migration Analyst")


class Bucket(BaseModel):
    """One bar of a chart: a label, a count and the postings in it (so the bar is clickable)."""

    label: str
    count: int
    posting_ids: list[str] = Field(default_factory=list)
    lo: float | None = None
    hi: float | None = None
    stat_id: str | None = None


class LevelPay(BaseModel):
    level: str
    median: float
    n: int
    stat_id: str


class TitleCount(BaseModel):
    title: str
    count: int
    stat_id: str


class SkillPay(BaseModel):
    """Typical pay of ads that ask for a skill vs ads that do not."""

    skill: str
    boost: float  # e.g. 0.18 = ads asking for it pay 18% more
    with_median: float
    without_median: float
    n_with: int
    n_without: int
    stat_id: str


class EmployerPay(BaseModel):
    company: str
    median: float
    n: int
    stat_id: str


class EmployerCount(BaseModel):
    company: str
    count: int
    stat_id: str
    agency: bool = False  # a recruitment agency posting for a client, not a competing employer


class PayStats(BaseModel):
    currency: str
    period: Literal["year"] = "year"
    n_disclosed: int
    n_predicted_excluded: int
    n_dropped_outliers: int
    share_disclosed: float
    median: float | None
    p25: float | None
    p75: float | None
    min: float | None
    max: float | None
    hourly_converted: int = 0
    monthly_converted: int = 0
    # Where the salaries came from. share_disclosed is always about the main job ads; the pay figures may also use
    # ads from an extra search for ads that show a salary (most job ads hide pay, so the main ads alone are thin).
    n_in_sample: int = 0  # salaries among the main job ads
    n_extra: int = 0  # salaries from the extra search for ads with pay
    n_capped: int = 0  # salaries left out because one company already had `company_cap` of them
    company_cap: int = 0
    window_days: int | None = None  # date window of the extra pay search, when it ran


class OutlookSignal(BaseModel):
    name: str
    value: str
    points: int
    why: str


# ---------------------------------------------------------------- wider market (public data, not job ads)


class TrendPoint(BaseModel):
    date: str
    value: float


class JobTrend(BaseModel):
    """Indeed Hiring Lab job postings index: 100 = the level on 1 Feb 2020."""

    name: str  # e.g. "Software Development job ads in the United States"
    scope: Literal["job family", "country", "state", "city"]
    latest_date: str
    latest: float
    change_3m: float | None = None  # % change in the index over about 3 months
    change_12m: float | None = None
    points: list[TrendPoint] = Field(default_factory=list)  # weekly, last 12 months


class OfficialPay(BaseModel):
    """US Bureau of Labor Statistics (OEWS) yearly pay for an occupation in an area."""

    occupation: str
    soc: str
    area: str
    area_kind: Literal["national", "state", "metro"]
    year: str
    p25: float | None = None
    median: float | None = None
    p75: float | None = None
    employment: int | None = None


class TechSkill(BaseModel):
    name: str
    share: int | None = None  # % of job ads that mention it, as O*NET reports
    hot: bool = False


class OnetSkills(BaseModel):
    occupation: str
    code: str
    skills: list[TechSkill] = Field(default_factory=list)


class TalentPool(BaseModel):
    """GitHub users who give this place as their location: a rough count of developers, not job seekers."""

    location: str
    total: int
    by_language: list[TitleCount] = Field(default_factory=list)


class SourceUse(BaseModel):
    name: str
    label: str
    kind: Literal["job ads", "market data"]
    status: str  # "used", "no results", "needs KEY", "not for this country", "failed: ...", "off", "only for software jobs"
    count: int | None = None  # job ads used, or data points
    url: str = ""
    what: str = ""


class MarketContext(BaseModel):
    trends: list[JobTrend] = Field(default_factory=list)
    official_pay: list[OfficialPay] = Field(default_factory=list)
    tech_skills: OnetSkills | None = None
    talent_pool: TalentPool | None = None
    sources: list[SourceUse] = Field(default_factory=list)


class MarketStats(BaseModel):
    relevant: int
    fetched: int
    stats: dict[str, Stat]
    skills: list[SkillCount]
    employers: list[EmployerCount]
    pay: PayStats
    seniority_mix: dict[str, int]
    work_mode_mix: dict[str, int]
    pay_histogram: list[Bucket] = Field(default_factory=list)
    pay_by_level: list[LevelPay] = Field(default_factory=list)
    weekly: list[Bucket] = Field(default_factory=list)
    titles: list[TitleCount] = Field(default_factory=list)
    areas: list[TitleCount] = Field(default_factory=list, description="Where the job ads are, most first (title = area).")
    contract_mix: dict[str, int] = Field(default_factory=dict, description="permanent / contract / part-time / not stated.")
    median_age_days: float | None = None
    n_not_stated: int = 0
    skill_pay: list[SkillPay] = Field(default_factory=list)
    top_payers: list[EmployerPay] = Field(default_factory=list)
    perks: list[TitleCount] = Field(default_factory=list, description="Benefits offered, most common first (title = perk).")
    experience: list[Bucket] = Field(default_factory=list, description="Ads by least years of experience asked.")
    n_years_stated: int = 0
    degree_mix: dict[str, int] = Field(default_factory=dict)
    pay_points: list[float] = Field(default_factory=list, description="Every yearly salary used, sorted: for the budget check.")
    reposted: int = 0
    applicants_median: float | None = None
    n_applicants: int = 0
    by_source: dict[str, int] = Field(default_factory=dict, description="Job ads used, per job board.")
    n_agency_ads: int = 0
    n_agencies: int = 0
    market: MarketContext | None = None
    target_level: str | None = Field(None, description="The level the recruiter is hiring for, if they said one.")
    target_level_n: int = Field(0, description="Salaries at the target level.")
    covered_days: int | None = Field(None, description="Set when the job board had more ads than we read: the days back our ads reach (newest first).")
    ads_available: int | None = Field(None, description="Ads the job board says it has for the main search, when we read only some of them.")
    weekly_source: str = Field("ads", description="'ads' = weekly bars count our matching ads; 'board' = the job board's own counts.")
    weekly_query: str | None = Field(None, description="The search the job board counts are for, when weekly_source is 'board'.")
    outlook_signals: list[OutlookSignal]
    outlook_score: int
    outlook: OutlookRating


# ---------------------------------------------------------------- brief


class DraftInsight(BaseModel):
    headline: str = Field(description="The finding in at most 8 words, e.g. 'SQL is the entry ticket'.")
    claim: str = Field(description="The evidence in one sentence. Every number in it must come from the stats table.")
    so_what: str = Field(description="One sentence: what this means for the recruiter or the client's job ad.")
    stat_ids: list[str] = Field(min_length=1, description="IDs of the stats this claim is based on.")


class BriefDraft(BaseModel):
    """What the LLM writes. Confidence, n, salary band and the outlook rating are filled in by code, not the LLM."""

    summary: str = Field(description="2-3 sentences on the market for this role and location.")
    insights: list[DraftInsight] = Field(min_length=3, max_length=7)
    suggested_title: str
    lead_skills: list[str] = Field(default_factory=list, max_length=5, description="Skills to lead the job description with: only skills named in 10%+ of ads; empty if none.")
    jd_opener: str = Field(description="2-3 lines a recruiter can paste at the top of the job ad.")
    outlook_reason: str = Field(description="One line explaining the hiring outlook, citing the signals.")


class Insight(BaseModel):
    headline: str
    claim: str
    so_what: str
    stat_ids: list[str]
    confidence: Confidence
    n: int


class Action(BaseModel):
    """A recommended action, generated by rules from the stats (not by the LLM), with its evidence."""

    text: str
    stat_ids: list[str]


class AdCheck(BaseModel):
    ok: bool
    text: str


class JobAd(BaseModel):
    """A full job ad draft built from the market data. [Square brackets] mark what the client must fill in."""

    title: str
    location: str
    work_pattern: str
    job_type: str
    level: str
    salary: str
    about: str
    duties: list[str]
    must_have: list[str]
    nice_to_have: list[str]
    experience: str | None = None
    benefits: list[str]
    benefits_note: str = ""
    apply: str
    reports_to: str = "[Reports to: job title of the manager]"
    visa: str = "[Visa sponsorship: yes / no]"
    closing: str = "[Closing date]"
    fair_hiring: str = ""
    checks: list[AdCheck] = Field(default_factory=list)
    text: str = ""


class Recommendations(BaseModel):
    job_title: str
    salary_band: str | None
    salary_band_note: str
    pay_level: str | None = None  # the level the salary band is for; None = all levels
    top_skills: list[str]
    jd_opener: str
    actions: list[Action] = Field(default_factory=list)
    job_ad: JobAd | None = None


class HiringOutlook(BaseModel):
    rating: OutlookRating
    reason: str
    signals: list[OutlookSignal]


class RunNotes(BaseModel):
    questions_asked: list[QA]
    assumptions: list[str]
    search_plan: SearchPlan | None
    searches: list[SearchLog]
    broaden_steps: list[BroadenStep]
    postings_fetched: int
    postings_relevant: int
    postings_analysed: int
    data_source: str
    llm: str
    errors: list[str]
    brief_attempts: int
    verifier: str


class MarketBrief(BaseModel):
    role: str
    location: str
    generated_at: str
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    hiring_outlook: HiringOutlook
    run_notes: RunNotes
    stats: dict[str, Stat]
    market: MarketContext | None = None
