"""The wider market: free public data that is not job ads, fetched once per brief.

| Source                 | Key       | Gives                                                          |
|------------------------|-----------|----------------------------------------------------------------|
| Indeed Hiring Lab      | none      | trend of job ads since 2020, by job family and some cities     |
| US BLS (OEWS)          | optional  | official yearly pay for the occupation, US and big US cities   |
| O*NET                  | ONET_KEY  | the software and tools most ads for the occupation ask for (US) |
| GitHub user search     | optional  | how many developers list the city: a rough supply signal       |

Every call is cached (Hiring Lab files for a week, BLS for a month). A failure here never stops the brief:
the source is listed as failed and the brief is written from the job ads alone.
"""

from __future__ import annotations

import csv
import io
import re
import time
from datetime import date, timedelta

import httpx

from scout.analysis import countries
from scout.config import settings
from scout.schemas import JobTrend, MarketContext, OfficialPay, OnetSkills, SourceUse, TalentPool, TechSkill, TitleCount, TrendPoint
from scout.tools.adzuna import cached
from scout.tools.boards import UA, BoardError, _get, _words

HIRING_LAB = "https://raw.githubusercontent.com/hiring-lab/job_postings_tracker/master"
HL_HOME = "https://github.com/hiring-lab/job_postings_tracker"
BLS_API = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
BLS_HOME = "https://www.bls.gov/oes/"
ONET_API = "https://api-v2.onetcenter.org"
ONET_HOME = "https://services.onetcenter.org/"
GH_HOME = "https://docs.github.com/en/rest/search/search#search-users"

HL_COUNTRY = {"us": "US", "gb": "GB", "ca": "CA", "au": "AU", "de": "DE", "fr": "FR", "ie": "IE", "es": "ES", "it": "IT", "nl": "NL"}
HL_SECTORS = {"US", "GB", "CA", "AU", "DE", "FR"}

# --------------------------------------------------------------- Hiring Lab


def _hl_file(path: str) -> str:
    """Download a Hiring Lab CSV once a week and keep it on disk (some files are 12 MB)."""
    f = settings().data_dir / "market" / path.replace("/", "_")
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists() and time.time() - f.stat().st_mtime < 7 * 86400:
        return f.read_text(encoding="utf-8")
    text = _get(f"{HIRING_LAB}/{path}").text
    f.write_text(text, encoding="utf-8")
    return text


_GENERIC = {"management", "service", "support", "information", "design", "documentation", "technician", "care", "public", "safety",
            "community", "social", "personal", "home", "health", "and", "medical", "scientific", "research", "development", "logistic"}


# Example titles for job families that are newer than Hiring Lab's examples file (country files differ).
_EXTRA_EXAMPLES = {
    "Data & Analytics": "data analyst, data scientist, data engineer, business intelligence analyst, analytics engineer",
    "IT Systems & Solutions": "systems administrator, it consultant, solutions architect, erp consultant",
    "IT Infrastructure, Operations & Support": "it support, helpdesk, network engineer, devops engineer, it manager",
    "IT Operations & Helpdesk": "devops engineer, network engineer, it support",
    "Mechanical Engineering": "mechanical engineer, design engineer",
    "Chemical Engineering": "chemical engineer, process chemist",
    "Real Estate": "real estate agent, property manager, estate agent",
    "Social Science": "economist, policy analyst, researcher",
    "Agriculture & Forestry": "farm worker, forester",
    "Production & Manufacturing": "welder, machine operator, assembler",
}


def pick_sector(title: str, table: list[tuple[str, str]]) -> str | None:
    """Match a job title to one of Hiring Lab's job families using its own example titles."""
    tw = set(_words(title))
    best, score = None, 0
    for sector, examples in table:
        sc = 0
        for ex in examples.split(","):
            ew = set(_words(ex))
            if ew and ew <= tw:
                sc = max(sc, 10 + len(ew))
        sw = set(_words(sector)) - _GENERIC
        if sw & tw:
            sc = max(sc, 5 * len(sw & tw))
        if sc > score:
            best, score = sector, sc
    return best


def _series(rows: list[tuple[str, float]], name: str, scope: str) -> JobTrend | None:
    rows = sorted(rows)
    if not rows:
        return None
    last_d, last_v = rows[-1]
    by_date = dict(rows)

    def back(days: int) -> float | None:
        d = date.fromisoformat(last_d) - timedelta(days=days)
        for i in range(8):  # nearest earlier day with data
            v = by_date.get((d - timedelta(days=i)).isoformat())
            if v is not None:
                return v
        return None

    def pct(v: float | None) -> float | None:
        return round((last_v / v - 1) * 100, 1) if v else None

    start = date.fromisoformat(last_d) - timedelta(days=365)
    pts = [TrendPoint(date=d, value=round(v, 1)) for d, v in rows if date.fromisoformat(d) >= start][::-7][::-1]
    return JobTrend(name=name, scope=scope, latest_date=last_d, latest=round(last_v, 1), change_3m=pct(back(91)), change_12m=pct(back(365)), points=pts)


_US_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co", "connecticut": "ct", "delaware": "de",
    "florida": "fl", "georgia": "ga", "hawaii": "hi", "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks",
    "kentucky": "ky", "louisiana": "la", "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn",
    "mississippi": "ms", "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv", "new hampshire": "nh", "new jersey": "nj",
    "new mexico": "nm", "new york": "ny", "north carolina": "nc", "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or",
    "pennsylvania": "pa", "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn", "texas": "tx", "utah": "ut",
    "vermont": "vt", "virginia": "va", "washington": "wa", "west virginia": "wv", "wisconsin": "wi", "wyoming": "wy", "district of columbia": "dc",
}
_STATE_FIPS = {
    "al": 1, "ak": 2, "az": 4, "ar": 5, "ca": 6, "co": 8, "ct": 9, "de": 10, "dc": 11, "fl": 12, "ga": 13, "hi": 15, "id": 16, "il": 17, "in": 18,
    "ia": 19, "ks": 20, "ky": 21, "la": 22, "me": 23, "md": 24, "ma": 25, "mi": 26, "mn": 27, "ms": 28, "mo": 29, "mt": 30, "ne": 31, "nv": 32,
    "nh": 33, "nj": 34, "nm": 35, "ny": 36, "nc": 37, "nd": 38, "oh": 39, "ok": 40, "or": 41, "pa": 42, "ri": 44, "sc": 45, "sd": 46, "tn": 47,
    "tx": 48, "ut": 49, "vt": 50, "va": 51, "wa": 53, "wv": 54, "wi": 55, "wy": 56,
}
# Big US metro areas (BLS / Census CBSA codes, checked against the BLS API) and the state each one is mostly in.
_METROS = {
    "new york": (35620, "ny"), "los angeles": (31080, "ca"), "chicago": (16980, "il"), "dallas": (19100, "tx"), "fort worth": (19100, "tx"),
    "houston": (26420, "tx"), "washington": (47900, "dc"), "philadelphia": (37980, "pa"), "miami": (33100, "fl"), "atlanta": (12060, "ga"),
    "boston": (14460, "ma"), "phoenix": (38060, "az"), "san francisco": (41860, "ca"), "oakland": (41860, "ca"), "riverside": (40140, "ca"),
    "detroit": (19820, "mi"), "seattle": (42660, "wa"), "minneapolis": (33460, "mn"), "san diego": (41740, "ca"), "tampa": (45300, "fl"),
    "denver": (19740, "co"), "baltimore": (12580, "md"), "st. louis": (41180, "mo"), "orlando": (36740, "fl"), "charlotte": (16740, "nc"),
    "san antonio": (41700, "tx"), "portland": (38900, "or"), "sacramento": (40900, "ca"), "pittsburgh": (38300, "pa"), "austin": (12420, "tx"),
    "las vegas": (29820, "nv"), "cincinnati": (17140, "oh"), "kansas city": (28140, "mo"), "columbus": (18140, "oh"),
    "indianapolis": (26900, "in"), "san jose": (41940, "ca"), "nashville": (34980, "tn"), "raleigh": (39580, "nc"), "salt lake city": (41620, "ut"),
}


def us_place(where: str) -> tuple[tuple[int, str] | None, str | None]:
    """'Austin, TX' -> ((12420, 'Austin'), 'tx'). Metro if it is a big one; state from the name or 'XX' code."""
    w = where.lower().strip()
    metro = next(((code, name.title()) for name, (code, _) in _METROS.items() if re.search(rf"\b{re.escape(name)}\b", w)), None)
    state = None
    m = re.search(r",\s*([a-z]{2})\b", w)
    if m and m.group(1) in _STATE_FIPS:
        state = m.group(1)
    if not state:
        state = next((ab for nm, ab in _US_STATES.items() if re.search(rf"\b{nm}\b", w) and not (nm == "washington" and metro)), None)
    if not state and metro:
        state = next(st for name, (code, st) in _METROS.items() if code == metro[0])
    return metro, state


def hiring_trends(country: str, title: str, where: str) -> list[JobTrend]:
    cc = HL_COUNTRY.get(country)
    if not cc:
        return []
    cname = countries.get(country).name if countries.get(country) else cc
    out: list[JobTrend] = []
    sector = None
    if cc in HL_SECTORS:
        data = [r for r in csv.DictReader(io.StringIO(_hl_file(f"{cc}/job_postings_by_sector_{cc}.csv"))) if r["variable"] == "total postings"]
        names = {r["display_name"] for r in data}
        examples = dict(_EXTRA_EXAMPLES)
        for r in list(csv.reader(io.StringIO(_hl_file("sector-job-title-examples.csv"))))[1:]:
            if len(r) >= 2:
                examples[r[0]] = r[1] + ", " + examples.get(r[0], "")
        sector = pick_sector(title, [(n, examples.get(n, "")) for n in sorted(names)])
    if sector:
        rows = [(r["date"], float(r["indeed_job_postings_index"])) for r in data if r["display_name"] == sector and r["indeed_job_postings_index"]]
        t = _series(rows, f"{sector} job ads in {cname}", "job family")
        if t:
            out.append(t)
    rows = [(r["date"], float(r["indeed_job_postings_index_SA"])) for r in csv.DictReader(io.StringIO(_hl_file(f"{cc}/aggregate_job_postings_{cc}.csv")))
            if r["variable"] == "total postings" and r["indeed_job_postings_index_SA"]]
    t = _series(rows, f"All job ads in {cname}", "country")
    if t:
        out.append(t)
    w = where.lower()
    if cc == "US" and where:
        _, st = us_place(where)
        if st:
            rows = [(r["date"], float(r["indeed_job_postings_index"])) for r in csv.DictReader(io.StringIO(_hl_file("US/state_job_postings_us.csv")))
                    if r["state"] == st and r["indeed_job_postings_index"]]
            name = next((k.title() for k, v in _US_STATES.items() if v == st), st.upper())
            t = _series(rows, f"All job ads in {name}", "state")
            if t:
                out.append(t)
    if cc == "GB" and where:
        data = list(csv.DictReader(io.StringIO(_hl_file("GB/city_postings_gb.csv"))))
        city = next((c for c in sorted({r["cities"] for r in data}, key=len, reverse=True) if c.lower() in w), None)
        if city:
            t = _series([(r["date"], float(r["indeed_job_postings_index"])) for r in data if r["cities"] == city and r["indeed_job_postings_index"]],
                        f"All job ads in {city}", "city")
            if t:
                out.append(t)
    return out


# --------------------------------------------------------------- O*NET


def _onet(path: str, params: dict) -> dict:
    key = settings().onet_key
    return cached(["onet", path, params], lambda: _get(f"{ONET_API}{path}", params=params, headers={"X-API-Key": key, "Accept": "application/json"}).json(), 24 * 30)


def onet_occupation(title: str) -> tuple[str, str] | None:
    data = _onet("/online/search", {"keyword": title, "end": 5})
    occ = (data.get("occupation") or [])
    return (occ[0]["code"], occ[0]["title"]) if occ else None


def onet_skills(code: str, name: str) -> OnetSkills:
    data = _onet(f"/online/occupations/{code}/hot_technology", {"end": 12})
    skills = [TechSkill(name=e.get("title", ""), share=e.get("percentage"), hot=bool(e.get("hot_technology"))) for e in data.get("example", [])]
    return OnetSkills(occupation=name, code=code, skills=[s for s in skills if s.name][:12])


# --------------------------------------------------------------- BLS


# Common job titles -> US Standard Occupational Classification (SOC) code, for when there is no O*NET key.
SOC = {
    "data analyst": ("152051", "Data Scientists (the BLS group that includes data analysts)"),
    "data scientist": ("152051", "Data Scientists"), "business intelligence": ("152051", "Data Scientists"),
    "software engineer": ("151252", "Software Developers"), "software developer": ("151252", "Software Developers"),
    "backend": ("151252", "Software Developers"), "frontend": ("151254", "Web Developers"), "full stack": ("151252", "Software Developers"),
    "web developer": ("151254", "Web Developers"), "devops": ("151244", "Network and Computer Systems Administrators"),
    "qa engineer": ("151253", "Software Quality Assurance Analysts and Testers"), "test engineer": ("151253", "Software Quality Assurance Analysts and Testers"),
    "database administrator": ("151242", "Database Administrators"), "security analyst": ("151212", "Information Security Analysts"),
    "systems analyst": ("151211", "Computer Systems Analysts"), "network engineer": ("151241", "Computer Network Architects"),
    "data engineer": ("151243", "Database Architects"), "machine learning": ("152051", "Data Scientists"),
    "product manager": ("112021", "Marketing Managers"), "project manager": ("131082", "Project Management Specialists"),
    "business analyst": ("131111", "Management Analysts"), "financial analyst": ("132051", "Financial and Investment Analysts"),
    "accountant": ("132011", "Accountants and Auditors"), "marketing manager": ("112021", "Marketing Managers"),
    "recruiter": ("131071", "Human Resources Specialists"), "hr ": ("131071", "Human Resources Specialists"),
    "registered nurse": ("291141", "Registered Nurses"), "nurse": ("291141", "Registered Nurses"), "pharmacist": ("291051", "Pharmacists"),
    "physical therapist": ("291123", "Physical Therapists"), "mechanical engineer": ("172141", "Mechanical Engineers"),
    "electrical engineer": ("172071", "Electrical Engineers"), "civil engineer": ("172051", "Civil Engineers"),
    "welder": ("514121", "Welders, Cutters, Solderers, and Brazers"), "truck driver": ("533032", "Heavy and Tractor-Trailer Truck Drivers"),
    "graphic designer": ("271024", "Graphic Designers"), "customer service": ("434051", "Customer Service Representatives"),
    "sales representative": ("414012", "Sales Representatives, Wholesale and Manufacturing"), "teacher": ("252031", "Secondary School Teachers"),
}


def soc_for(title: str, onet_code: str | None = None, onet_name: str | None = None) -> tuple[str, str] | None:
    if onet_code:
        return onet_code.split(".")[0].replace("-", ""), onet_name or onet_code
    t = f" {title.lower()} "
    hit = max((k for k in SOC if k in t), key=len, default=None)
    return SOC[hit] if hit else None


def bls_pay(soc: str, occupation: str, where: str) -> list[OfficialPay]:
    metro, st = us_place(where) if where else (None, None)
    areas: list[tuple[str, str, str]] = [("N0000000", "United States", "national")]
    if st and st in _STATE_FIPS:
        areas.insert(0, (f"S{_STATE_FIPS[st]:02d}00000", next((k.title() for k, v in _US_STATES.items() if v == st), st.upper()), "state"))
    if metro:
        areas.insert(0, (f"M{metro[0]:07d}", f"{metro[1]} metro area", "metro"))
    dts = {"01": "employment", "12": "p25", "13": "median", "14": "p75"}
    ids = [f"OEU{a}000000{soc}{dt}" for a, _, _ in areas for dt in dts]
    yr = date.today().year
    body = {"seriesid": ids, "startyear": str(yr - 3), "endyear": str(yr)}
    if settings().bls_key:
        body["registrationkey"] = settings().bls_key
    data = cached(["bls", ids, yr], lambda: _get(BLS_API, method="POST", json=body).json(), 24 * 30)
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise BoardError(f"BLS: {data.get('status')} {(data.get('message') or [''])[0]}")
    res = data.get("Results") or {}
    series = res.get("series") if isinstance(res, dict) else (res[0].get("series") if res else [])
    latest: dict[str, tuple[str, float]] = {}
    for s in series or []:
        pts = [d for d in s.get("data", []) if d.get("value") not in (None, "", "-", "*")]
        if pts:
            p = max(pts, key=lambda d: d["year"])
            try:
                latest[s["seriesID"]] = (p["year"], float(p["value"]))
            except ValueError:
                continue
    out = []
    for a, label, kind in areas:
        vals = {name: latest.get(f"OEU{a}000000{soc}{dt}") for dt, name in dts.items()}
        if not vals["median"]:
            continue
        out.append(OfficialPay(
            occupation=occupation, soc=f"{soc[:2]}-{soc[2:]}", area=label, area_kind=kind, year=vals["median"][0],
            p25=vals["p25"][1] if vals["p25"] else None, median=vals["median"][1], p75=vals["p75"][1] if vals["p75"] else None,
            employment=int(vals["employment"][1]) if vals["employment"] else None,
        ))
    return out


# --------------------------------------------------------------- GitHub


_TECH = {"engineer", "developer", "programmer", "devops", "sre", "scientist", "software", "frontend", "backend", "fullstack", "full-stack",
         "web", "mobile", "ios", "android", "ml", "architect"}
_GH_LANGS = {"python": "Python", "java": "Java", "javascript": "JavaScript", "typescript": "TypeScript", "go": "Go", "golang": "Go",
             "rust": "Rust", "c++": "C++", "c#": "C#", "ruby": "Ruby", "php": "PHP", "kotlin": "Kotlin", "swift": "Swift", "scala": "Scala",
             "r": "R", "dart": "Dart", "react": "JavaScript", "node.js": "JavaScript", ".net": "C#"}


def is_tech(title: str) -> bool:
    return bool(set(re.findall(r"[a-z+#-]+", title.lower())) & _TECH)


def _gh_count(q: str) -> int:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA}
    if settings().github_token:
        headers["Authorization"] = f"Bearer {settings().github_token}"
    data = cached(["github", q], lambda: _get("https://api.github.com/search/users", params={"q": q, "per_page": 1}, headers=headers).json(), 24 * 7)
    return int(data.get("total_count", 0))


def github_pool(where: str, skills: list[str]) -> TalentPool | None:
    city = where.split(",")[0].strip()
    if not city:
        return None
    total = _gh_count(f'location:"{city}" type:user')
    langs, seen = [], set()
    for sk in skills:
        lang = _GH_LANGS.get(sk.lower())
        if lang and lang not in seen and len(langs) < 3:
            seen.add(lang)
            n = _gh_count(f'location:"{city}" language:"{lang}" type:user')
            langs.append(TitleCount(title=lang, count=n, stat_id=f"ext:gh_{re.sub(r'[^a-z0-9]', '', lang.lower())}"))
    return TalentPool(location=city, total=total, by_language=langs)


# --------------------------------------------------------------- all together


def gather(country: str, title: str, where: str, top_skills: list[str]) -> tuple[MarketContext, list[str]]:
    """Fetch every market source that fits this request. Returns the context and any errors (never raises)."""
    s = settings()
    ctx = MarketContext()
    errors: list[str] = []
    cname = countries.get(country).name if countries.get(country) else country.upper()

    def use(name, label, url, what, fn, applies: str | None = None, key: str | None = None):
        if s.source_off(name):
            ctx.sources.append(SourceUse(name=name, label=label, kind="market data", status="off", url=url, what=what))
            return None
        if applies:
            ctx.sources.append(SourceUse(name=name, label=label, kind="market data", status=applies, url=url, what=what))
            return None
        if key:
            ctx.sources.append(SourceUse(name=name, label=label, kind="market data", status=f"needs {key}", url=url, what=what))
            return None
        try:
            res = fn()
        except (BoardError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError) as e:
            errors.append(f"{label}: {e}")
            ctx.sources.append(SourceUse(name=name, label=label, kind="market data", status=f"failed: {str(e)[:80]}", url=url, what=what))
            return None
        n = len(res) if isinstance(res, list) else (1 if res else 0)
        ctx.sources.append(SourceUse(name=name, label=label, kind="market data", status="used" if n else "no results", count=n or None, url=url, what=what))
        return res

    ctx.trends = use("hiringlab", "Indeed Hiring Lab", HL_HOME, "Trend of job ads since 2020",
                     lambda: hiring_trends(country, title, where),
                     applies=None if country in HL_COUNTRY else f"not for {cname}") or []

    occ = None
    if country == "us":
        occ = use("onet", "O*NET", ONET_HOME, "Software and tools ads for this job ask for", lambda: onet_occupation(title),
                  key=None if s.onet_key else "ONET_KEY")
        if occ:
            ctx.sources.pop()
            ctx.tech_skills = use("onet", "O*NET", ONET_HOME, "Software and tools ads for this job ask for", lambda: onet_skills(*occ))
        soc = soc_for(title, *(occ or (None, None)))
        ctx.official_pay = use("bls", "US Bureau of Labor Statistics", BLS_HOME, "Official yearly pay for the occupation",
                               lambda: bls_pay(soc[0], soc[1], where), applies=None if soc else "no matching occupation") or []
    else:
        use("onet", "O*NET", ONET_HOME, "Software and tools ads for this job ask for", lambda: None, applies="US jobs only")
        use("bls", "US Bureau of Labor Statistics", BLS_HOME, "Official yearly pay for the occupation", lambda: None, applies="US jobs only")

    ctx.talent_pool = use("github", "GitHub", GH_HOME, "Developers who list this city on GitHub",
                          lambda: github_pool(where, top_skills),
                          applies=None if (is_tech(title) and where) else ("only for software jobs" if where else "needs a city"))
    return ctx, errors
