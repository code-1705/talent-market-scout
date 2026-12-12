"""More free job boards next to Adzuna. Each one turns its own answer into the same `Posting` shape.

| Board     | Key            | Covers                      | Notes                                         |
|-----------|----------------|-----------------------------|-----------------------------------------------|
| Jooble    | JOOBLE_KEY     | most countries              | ads from many sites; short text only          |
| Reed      | REED_KEY       | United Kingdom              | salaries, and how many people applied          |
| USAJOBS   | USAJOBS_KEY    | United States (government)  | needs USAJOBS_EMAIL too                       |
| Arbeitnow | none           | Germany and nearby, UK      | a feed of the newest ads: we filter it        |
| Remotive  | none           | remote jobs only            | small feed, delayed 24 hours: call it rarely   |

Boards only run in live mode (SCOUT_JOBS=live, or auto with Adzuna keys), never in offline/test mode.
Every response goes through the shared cache, so a repeat search costs nothing.
A salary is kept only when it is in the country's own currency, so one brief never mixes currencies.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx

from scout.analysis import countries
from scout.config import settings
from scout.schemas import Posting
from scout.tools.adzuna import cached

UA = "talent-market-scout/0.1 (+https://github.com/code-1705/talent-market-scout)"


class BoardError(Exception):
    pass


@dataclass(frozen=True)
class Board:
    name: str
    label: str
    home: str
    key: str | None  # env var that must be set, or None
    covers: str  # plain words for the dashboard
    countries: frozenset[str] | None  # None = any country
    fetch: Callable[[str, str, str, int], tuple[int | None, list[Posting]]]

    def status(self, country: str) -> str:
        """'ready', 'off', 'needs KEY', or 'not for this country'."""
        s = settings()
        if s.source_off(self.name):
            return "off"
        if self.countries is not None and country not in self.countries:
            return "not for this country"
        if self.key and not getattr(s, self.key.lower()):
            return f"needs {self.key}"
        if self.name == "usajobs" and not s.usajobs_email:
            return "needs USAJOBS_EMAIL"
        return "ready"


# ------------------------------------------------------------------ helpers

def clean(text: str | None) -> str:
    t = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


_SYM = {"$": "USD", "£": "GBP", "€": "EUR", "₹": "INR"}


def parse_salary(text: str | None, want: str) -> tuple[float | None, float | None]:
    """'$80k - $100k', '50000 - 60000 GBP', '€55.000' -> (min, max) if the currency is `want`, else (None, None)."""
    t = (text or "").replace(",", "")
    if not t:
        return None, None
    code = re.search(r"\b(USD|GBP|EUR|INR|CAD|AUD|CHF|SGD|NZD)\b", t, re.I)
    cur = code.group(1).upper() if code else next((c for sym, c in _SYM.items() if sym in t), None)
    if cur != want:
        return None, None
    t = re.sub(r"(\d)\.(\d{3})\b", r"\1\2", t)  # 55.000 -> 55000
    vals = [float(n) * (1000 if k else 1) for n, k in re.findall(r"(\d+(?:\.\d+)?)\s*([kK])?\b", t)]
    vals = [v for v in vals if v >= 5]
    if not vals:
        return None, None
    return min(vals[:2]), max(vals[:2])


def _words(s: str) -> list[str]:
    return [w.rstrip("s") for w in re.findall(r"[a-z0-9+#]+", s.lower()) if len(w) > 1]


def title_match(title: str, query: str) -> bool:
    """Every word of the searched title appears in the ad title ('data analyst' matches 'Senior Data Analyst (m/f/d)')."""
    have = set(_words(title))
    return all(w in have for w in _words(query))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fresh(created: str | None, days: int) -> bool:
    if not created:
        return True
    try:
        d = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return True
    return d >= datetime.now(timezone.utc) - timedelta(days=days)


def _get(url: str, **kw) -> httpx.Response:
    try:
        r = httpx.request(kw.pop("method", "GET"), url, timeout=25, headers={"User-Agent": UA, **kw.pop("headers", {})}, **kw)
    except (httpx.TimeoutException, httpx.TransportError) as e:
        raise BoardError(f"network: {type(e).__name__}") from e
    if r.status_code >= 400:
        raise BoardError(f"HTTP {r.status_code}: {r.text[:160]}")
    return r


def _currency(country: str) -> str:
    c = countries.get(country)
    return c.currency if c else "USD"


# ------------------------------------------------------------------ Jooble

_CITY_ALIASES = {"bangalore": ["bengaluru"], "bengaluru": ["bangalore"], "mumbai": ["bombay"], "gurgaon": ["gurugram"], "gurugram": ["gurgaon"],
                 "chennai": ["madras"], "kolkata": ["calcutta"], "munich": ["münchen"], "cologne": ["köln"]}
_POSTCODE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$", re.I)

def _jooble(country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    s = settings()
    # A jooble.org key searches the US site: "Manchester" alone means Manchester, New Hampshire. Name the country.
    cname = countries.get(country).name if countries.get(country) else ""
    place = where if (country == "us" or cname.lower() in where.lower()) else ", ".join(x for x in (where, cname) if x)
    body = {"keywords": title, "location": place, "radius": "26", "page": 1, "ResultOnPage": 50}
    data = cached(["jooble", s.jooble_host, body], lambda: _get(f"https://{s.jooble_host}/api/{s.jooble_key}", method="POST", json=body).json(), 12)
    cur = _currency(country)
    out = []
    for j in data.get("jobs", []):
        lo, hi = parse_salary(j.get("salary"), cur)
        typ = (j.get("type") or "").lower()
        out.append(Posting(
            id=f"jooble:{j.get('id')}", title=clean(j.get("title")), company=j.get("company") or None, location=j.get("location") or None,
            created=(j.get("updated") or "")[:19] + "Z" if j.get("updated") else None, salary_min=lo, salary_max=hi,
            contract_time="part_time" if "part" in typ else ("full_time" if "full" in typ else None),
            contract_type="contract" if ("contract" in typ or "temporary" in typ) else ("permanent" if "permanent" in typ else None),
            description=clean(j.get("snippet")), url=j.get("link"), found_by=title, source="jooble",
        ))
    city = where.split(",")[0].strip().lower()
    if city and country != "us":  # outside the US many results name only the country: not evidence for this city
        names = {city, *_CITY_ALIASES.get(city, [])}
        out = [p for p in out if any(n in (p.location or "").lower() for n in names)]
    return data.get("totalCount"), [p for p in out if _fresh(p.created, days)]


# ------------------------------------------------------------------ Reed (UK)

def _reed_date(s: str | None) -> str | None:
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return _iso(datetime.strptime(s[:19], fmt).replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    return None


def _reed(country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    s = settings()
    params = {"keywords": title, "resultsToTake": 100}
    if where:
        params |= {"locationName": where, "distanceFromLocation": 15}
    data = cached(["reed", params], lambda: _get("https://www.reed.co.uk/api/1.0/search", params=params, auth=(s.reed_key, "")).json(), 12)
    out = []
    for j in data.get("results", []):
        cur = (j.get("currency") or "GBP").upper()
        ok = cur == "GBP"
        out.append(Posting(
            id=f"reed:{j.get('jobId')}", title=clean(j.get("jobTitle")), company=j.get("employerName"),
            location=(where.split(",")[0].strip() or None) if _POSTCODE.match((j.get("locationName") or "").strip()) else j.get("locationName"),  # "M25DB" -> the city searched
            created=_reed_date(j.get("date")), salary_min=j.get("minimumSalary") if ok else None, salary_max=j.get("maximumSalary") if ok else None,
            description=clean(j.get("jobDescription")), url=j.get("jobUrl"), found_by=title, source="reed",
            applicants=j.get("applications") if isinstance(j.get("applications"), int) else None,
        ))
    return data.get("totalResults"), [p for p in out if _fresh(p.created, days)]


# ------------------------------------------------------------------ USAJOBS (US government)

def _usajobs(country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    s = settings()
    params = {"Keyword": title, "ResultsPerPage": 100, "DatePosted": min(days, 60)}
    if where:
        params |= {"LocationName": where, "Radius": 25}
    headers = {"Host": "data.usajobs.gov", "User-Agent": s.usajobs_email, "Authorization-Key": s.usajobs_key}
    data = cached(["usajobs", params], lambda: _get("https://data.usajobs.gov/api/Search", params=params, headers=headers).json(), 12)
    res = data.get("SearchResult") or {}
    out = []
    for item in res.get("SearchResultItems", []):
        d = item.get("MatchedObjectDescriptor") or {}
        pay = (d.get("PositionRemuneration") or [{}])[0]
        sched = ((d.get("PositionSchedule") or [{}])[0].get("Name") or "").lower()
        offer = ((d.get("PositionOfferingType") or [{}])[0].get("Name") or "").lower()
        details = ((d.get("UserArea") or {}).get("Details") or {})
        num = lambda v: float(v) if v not in (None, "") else None  # noqa: E731
        out.append(Posting(
            id=f"usajobs:{d.get('PositionID') or item.get('MatchedObjectId')}", title=clean(d.get("PositionTitle")),
            company=d.get("OrganizationName") or d.get("DepartmentName"), location=d.get("PositionLocationDisplay"),
            created=(d.get("PublicationStartDate") or "")[:19] + "Z" if d.get("PublicationStartDate") else None,
            salary_min=num(pay.get("MinimumRange")), salary_max=num(pay.get("MaximumRange")),
            contract_time="part_time" if "part" in sched else ("full_time" if "full" in sched else None),
            contract_type="permanent" if "permanent" in offer else ("contract" if offer else None),
            description=clean(" ".join(filter(None, [details.get("JobSummary"), d.get("QualificationSummary")]))),
            url=d.get("PositionURI"), found_by=title, source="usajobs",
        ))
    total = res.get("SearchResultCountAll")
    return int(total) if total is not None else None, out


# ------------------------------------------------------------------ Arbeitnow (feed, no key)

# The feed mixes countries and has no country field, so a whole-country search keeps only ads that name the country or a big city.
_LOCAL = {
    "de": ["germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "frankfurt", "cologne", "köln", "stuttgart", "düsseldorf",
           "leipzig", "dortmund", "essen", "bremen", "dresden", "hannover", "nuremberg", "nürnberg", "karlsruhe", "mannheim", "bonn"],
    "gb": ["united kingdom", "england", "scotland", "wales", "london", "manchester", "edinburgh", "glasgow", "birmingham", "leeds", "bristol", " uk"],
    "at": ["austria", "österreich", "vienna", "wien", "graz", "linz", "salzburg"],
    "ch": ["switzerland", "schweiz", "zurich", "zürich", "geneva", "basel", "bern", "lausanne"],
    "nl": ["netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"],
}

def _arbeitnow(country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    jobs: list[dict] = []
    for page in range(1, 6):  # the 1,500 newest ads; the feed has no search, so we filter here
        data = cached(["arbeitnow", page], lambda p=page: _get("https://www.arbeitnow.com/api/job-board-api", params={"page": p}).json(), 6)
        jobs += data.get("data", [])
        if not (data.get("links") or {}).get("next"):
            break
    place = where.lower().split(",")[0].strip()
    name = (countries.get(country).name if countries.get(country) else "").lower()
    out = []
    for j in jobs:
        if not title_match(j.get("title") or "", title):
            continue
        loc = (j.get("location") or "").lower()
        if place and place not in loc and not (j.get("remote") and country == "de"):
            continue
        if not place and not (any(w in loc for w in _LOCAL.get(country, [name])) or (j.get("remote") and country == "de")):
            continue
        types = " ".join(j.get("job_types") or []).lower()
        ts = j.get("created_at")
        out.append(Posting(
            id=f"arbeitnow:{j.get('slug')}", title=clean(j.get("title")), company=j.get("company_name"), location=j.get("location"),
            created=_iso(datetime.fromtimestamp(int(ts), timezone.utc)) if ts else None,
            contract_time="part_time" if "part" in types else ("full_time" if "full" in types else None),
            contract_type="contract" if ("contract" in types or "freelance" in types) else ("permanent" if "permanent" in types else None),
            description=clean(j.get("description")) + (" This is a remote job." if j.get("remote") else ""),
            url=j.get("url"), found_by=title, source="arbeitnow",
        ))
    out = [p for p in out if _fresh(p.created, days)]
    return len(out), out


# ------------------------------------------------------------------ Remotive (remote only, no key)

_REGIONS = {
    "us": ["usa", "united states", "us only", "americas", "north america"],
    "ca": ["canada", "americas", "north america"],
    "gb": ["uk", "united kingdom", "europe", "emea"],
    "in": ["india", "apac", "asia"],
    "au": ["australia", "apac"],
    "nz": ["new zealand", "apac"],
    "sg": ["singapore", "apac", "asia"],
}


def _remotive(country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    # The free feed ignores the search word and holds only a few dozen jobs, so one cached call a day serves every title.
    data = cached(["remotive"], lambda: _get("https://remotive.com/api/remote-jobs", params={"limit": 200}).json(), 24)
    c = countries.get(country)
    ok_words = ["worldwide", "anywhere"] + _REGIONS.get(country, [c.name.lower()] if c else []) + (["europe", "emea", "eu"] if c and c.currency == "EUR" else [])
    cur = _currency(country)
    out = []
    for j in data.get("jobs", []):
        if not title_match(j.get("title") or "", title):
            continue
        loc = (j.get("candidate_required_location") or "").lower()
        if not any(w in loc for w in ok_words):
            continue
        lo, hi = parse_salary(j.get("salary"), cur)
        typ = (j.get("job_type") or "").lower()
        out.append(Posting(
            id=f"remotive:{j.get('id')}", title=clean(j.get("title")), company=j.get("company_name"),
            location=f"Remote ({j.get('candidate_required_location') or 'anywhere'})",
            created=(j.get("publication_date") or "")[:19] + "Z" if j.get("publication_date") else None, salary_min=lo, salary_max=hi,
            contract_time="part_time" if "part" in typ else ("full_time" if "full" in typ else None),
            contract_type="contract" if ("contract" in typ or "freelance" in typ) else None,
            description=clean(j.get("description")) + " This is a remote job.", url=j.get("url"), found_by=title, source="remotive",
        ))
    out = [p for p in out if _fresh(p.created, days)]
    return len(out), out


BOARDS: list[Board] = [
    Board("jooble", "Jooble", "https://jooble.org/api/about", "JOOBLE_KEY", "ads from many job sites, most countries", None, _jooble),
    Board("reed", "Reed", "https://www.reed.co.uk/developers/jobseeker", "REED_KEY", "UK jobs, with how many people applied", frozenset({"gb"}), _reed),
    Board("usajobs", "USAJOBS", "https://developer.usajobs.gov", "USAJOBS_KEY", "US government jobs", frozenset({"us"}), _usajobs),
    Board("arbeitnow", "Arbeitnow", "https://www.arbeitnow.com/blog/job-board-api", None, "Germany and nearby, some UK", frozenset({"de", "at", "ch", "gb", "nl"}), _arbeitnow),
    Board("remotive", "Remotive", "https://remotive.com/remote-jobs", None, "remote jobs only (a small free feed)", None, _remotive),
]


def ready(country: str) -> list[Board]:
    """Boards to search for this country. None in offline mode: tests and demos never touch the network."""
    s = settings()
    if s.use_offline_jobs:
        return []
    return [b for b in BOARDS if b.status(country) == "ready"]


def search(board: Board, country: str, title: str, where: str, days: int) -> tuple[int | None, list[Posting]]:
    try:
        return board.fetch(country, title, where, days)
    except BoardError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as e:  # a changed response shape should not stop the run
        raise BoardError(f"unexpected response: {type(e).__name__}: {e}") from e
