"""Deterministic stand-ins for each LLM step.

Used in stub mode (tests, keyless demos) and as the fallback when an LLM step fails in a live run.
They are deliberately simple; the real agent uses Claude for these judgements.
"""

from __future__ import annotations

import re

from scout.analysis import countries
from scout.analysis.skills import keyword_skills
from scout.schemas import (
    QA,
    AmbiguityReport,
    BatchFacts,
    ClarifyQuestion,
    HiringRequest,
    Posting,
    PostingFacts,
    SearchPlan,
    TitleVerdict,
    TitleVerdicts,
)

AMBIGUOUS_ROLES = {
    "engineer": ["Software Engineer", "Civil Engineer", "Mechanical Engineer", "Electrical Engineer"],
    "developer": ["Software Developer", "Web Developer", "Mobile Developer"],
    "analyst": ["Data Analyst", "Business Analyst", "Financial Analyst"],
    "manager": ["Product Manager", "Project Manager", "Sales Manager"],
    "designer": ["UX Designer", "Graphic Designer", "Interior Designer"],
    "nurse": ["Registered Nurse", "ICU Nurse", "Nurse Practitioner"],
}

US_STATES = {
    "texas": ["Houston", "Austin", "Dallas"], "california": ["San Francisco", "Los Angeles", "San Diego"],
    "new york": ["New York City", "Buffalo"], "florida": ["Miami", "Orlando", "Tampa"],
    "washington": ["Seattle", "Spokane"], "illinois": ["Chicago"], "massachusetts": ["Boston"],
    "georgia": ["Atlanta"], "colorado": ["Denver"], "arizona": ["Phoenix"],
}
REGIONS = {"karnataka": ["Bangalore", "Mysore"], "maharashtra": ["Mumbai", "Pune"], "scotland": ["Edinburgh", "Glasgow", "Aberdeen"]}

CITY_COUNTRY = {
    "bangalore": "in", "bengaluru": "in", "mumbai": "in", "delhi": "in", "pune": "in", "hyderabad": "in", "chennai": "in",
    "gurgaon": "in", "noida": "in", "kolkata": "in", "shimla": "in", "india": "in", "karnataka": "in", "maharashtra": "in",
    "london": "gb", "manchester": "gb", "edinburgh": "gb", "glasgow": "gb", "aberdeen": "gb", "inverness": "gb", "uk": "gb", "scotland": "gb",
    "toronto": "ca", "vancouver": "ca", "sydney": "au", "melbourne": "au", "singapore": "sg", "berlin": "de", "paris": "fr",
    "boise": "us", "chicago": "us", "seattle": "us", "austin": "us", "houston": "us", "dallas": "us", "boston": "us",
    "new york city": "us", "san francisco": "us", "usa": "us", "united states": "us",
}
VAGUE = {"", "any", "anything", "whatever", "not sure", "dont know", "don't know", "idk", "the usual", "you decide", "either", "both"}


def _country_for(loc: str | None) -> str | None:
    if not loc:
        return None
    l = loc.lower().strip()
    if l in US_STATES:
        return "us"
    for k, v in CITY_COUNTRY.items():
        if k in l:
            return v
    return None


def parse_request(raw: str, prefs: dict | None = None) -> HiringRequest:
    prefs = prefs or {}
    parts = [p.strip() for p in re.split(r",| in | at ", raw, maxsplit=1) if p.strip()]
    role = parts[0] if parts else None
    location = parts[1] if len(parts) > 1 else None
    role = re.sub(r"^(i need|need|hire|hiring|looking for|we need|we are hiring)( an?| a)?\s+", "", role or "", flags=re.I).strip() or None
    if role and role.islower():
        role = role.title()
    sen = "unspecified"
    for k in ["intern", "junior", "senior", "lead"]:
        if role and re.search(rf"\b{k}\b", role, re.I):
            sen = k
    mode = "remote" if re.search(r"\bremote\b", raw, re.I) else ("hybrid" if re.search(r"\bhybrid\b", raw, re.I) else "unspecified")
    country = _country_for(location) or (prefs.get("country") if not location else None)
    c = countries.get(country)
    return HiringRequest(role=role, location=location, country=country, seniority=sen, work_mode=mode, currency=c.currency if c else prefs.get("currency"))


def _apply_answers(req: HiringRequest, qa: list[QA]) -> HiringRequest:
    req = req.model_copy()
    for q in qa:
        qid = q.id
        a = q.answer.strip()
        if a.lower() in VAGUE:
            continue
        if qid == "role_type":
            base = (req.role or "").lower()
            req.role = a if base in a.lower() or len(a.split()) > 1 else f"{a.title()} {req.role}"
        elif qid == "location_scope":
            if re.search(r"\b(whole|entire|all|state|anywhere)\b", a, re.I):
                req.location = req.location
            else:
                req.location = a
                req.country = _country_for(a) or req.country
        elif qid == "location":
            req.location = a
            req.country = _country_for(a)
        elif qid == "role":
            req.role = a
    return req


def assess(raw: str, qa: list[QA], prefs: dict | None = None) -> AmbiguityReport:
    req = _apply_answers(parse_request(raw, prefs), qa)
    questions: list[ClarifyQuestion] = []
    issues: list[str] = []
    answered = {q.id for q in qa if q.answer.strip().lower() not in VAGUE}
    role_l = (req.role or "").lower().strip()
    if not req.role and "role" not in answered:
        questions.append(ClarifyQuestion(id="role", question="Which role are you hiring for?", options=[]))
        issues.append("No role given")
    elif role_l in AMBIGUOUS_ROLES and "role_type" not in answered:
        questions.append(ClarifyQuestion(id="role_type", question=f"Which kind of {role_l}?", options=AMBIGUOUS_ROLES[role_l]))
        issues.append(f"'{req.role}' covers very different jobs with different skills and pay")
    loc_l = (req.location or "").lower().strip()
    if not req.location and "location" not in answered:
        questions.append(ClarifyQuestion(id="location", question="Where is the role based?", options=[]))
        issues.append("No location given")
    elif (loc_l in US_STATES or loc_l in REGIONS) and "location_scope" not in answered:
        cities = US_STATES.get(loc_l) or REGIONS.get(loc_l, [])
        questions.append(ClarifyQuestion(id="location_scope", question=f"The whole of {req.location}, or one city?", options=[f"Whole of {req.location}"] + cities))
        issues.append(f"'{req.location}' is a large region; pay and demand differ by city")
    if req.location and not req.country and "location" not in answered:
        questions.append(ClarifyQuestion(id="location", question=f"Which country is {req.location} in? (supported: {', '.join(countries.SUPPORTED)})", options=[]))
        issues.append("Country not recognised")
    assumptions = []
    if req.country and not req.currency:
        req.currency = countries.get(req.country).currency
    if req.currency:
        assumptions.append(f"Pay reported in {req.currency}, annualised")
    if req.seniority == "unspecified":
        assumptions.append("All seniority levels included")
    return AmbiguityReport(is_clear=not questions, issues=issues, questions=questions[:3], request=req, assumptions=assumptions)


_VARIANTS = {
    "data analyst": ["Data Analyst", "Business Data Analyst", "Analytics Analyst"],
    "software engineer": ["Software Engineer", "Software Developer", "Backend Engineer"],
    "civil engineer": ["Civil Engineer", "Structural Engineer", "Site Engineer"],
    "mechanical engineer": ["Mechanical Engineer", "Mechanical Design Engineer"],
    "registered nurse": ["Registered Nurse", "Staff Nurse"],
}


def plan(req: HiringRequest) -> SearchPlan:
    role = req.role or "Analyst"
    core = re.sub(r"\b(senior|junior|lead|intern|mid)\b", "", role, flags=re.I).strip()
    variants = _VARIANTS.get(core.lower(), [core.title()])
    where = req.location or ""
    if where.lower().startswith("whole of "):
        where = where[9:]
    if where.lower() in ("india", "usa", "united states", "uk"):
        where = ""
    broader = ""
    for region, cities in {**US_STATES, **REGIONS}.items():
        if any(c.lower() == where.lower() for c in cities):
            broader = region.title()
    return SearchPlan(title_variants=variants[:3], where=where, country=req.country or "us", distance_km=25, max_days_old=30, target_postings=150, broader_where=broader, broader_titles=[core.split()[-1].title()] if len(core.split()) > 1 else [])


def title_relevance(role: str, variants: list[str], titles: list[str]) -> TitleVerdicts:
    stop = {"senior", "junior", "lead", "staff", "principal", "intern", "mid", "-", "the", "of"}
    role_tokens = [t for t in re.findall(r"[a-z]+", role.lower()) if t not in stop]
    var_tokens = [[t for t in re.findall(r"[a-z]+", v.lower()) if t not in stop] for v in variants]
    out = []
    for t in titles:
        tt = set(re.findall(r"[a-z]+", t.lower()))
        rel = all(x in tt for x in role_tokens) or any(v and all(x in tt for x in v) for v in var_tokens)
        out.append(TitleVerdict(title=t, relevant=rel))
    return TitleVerdicts(verdicts=out)


PERK_WORDS = {
    "Bonus": r"\bbonus", "Health insurance": r"health (?:insurance|cover)|medical insurance", "Stock options": r"stock options|\besops?\b|\bequity\b|\brsus?\b",
    "Learning budget": r"learning budget|training budget|certification", "Flexible hours": r"flexible (?:hours|working)", "Relocation support": r"relocation",
    "Wellness": r"wellness|\bgym\b", "Meals": r"free meals|\bmeals\b|lunch", "Extra leave": r"extra leave|paid time off|\bpto\b|annual leave", "Retirement plan": r"pension|401\(?k|retirement",
}


def facts_for(postings: list[Posting]) -> BatchFacts:
    out = []
    for p in postings:
        text = f"{p.title}. {p.description}"
        t = p.title.lower()
        sen = "lead" if re.search(r"\b(lead|principal|staff)\b", t) else "senior" if "senior" in t or re.search(r"\b[5-9]\+? years", text) else "junior" if re.search(r"\b(junior|graduate|entry)\b", t) else "intern" if "intern" in t else "mid"
        mode = "remote" if re.search(r"\bremote\b", text, re.I) else "hybrid" if re.search(r"\bhybrid\b", text, re.I) else "onsite" if re.search(r"\bon-?site\b", text, re.I) else "unspecified"
        period = "hour" if re.search(r"per hour|/hr|hourly", text, re.I) else "month" if re.search(r"per month|monthly", text, re.I) else "unknown"
        yrs = [y for y in (int(m) for m in re.findall(r"\b(\d{1,2})\s*(?:\+|-\s*\d{1,2}|to\s*\d{1,2})?\s*(?:years|yrs)", text, re.I)) if y <= 25]  # "60 years" is company age, not experience
        deg = "required" if re.search(r"degree[^.]{0,30}required|(?:bachelor|master)'?s?[^.]{0,30}(?:required|must)", text, re.I) else "preferred" if re.search(r"degree[^.]{0,30}(?:preferred|a plus|desirable)", text, re.I) else "not mentioned"
        perks = [name for name, pat in PERK_WORDS.items() if re.search(pat, text, re.I)]
        out.append(PostingFacts(posting_id=p.id, skills=keyword_skills(text), seniority=sen, work_mode=mode, pay_period=period, years_min=min(yrs) if yrs else None, degree=deg, perks=perks))
    return BatchFacts(facts=out)
