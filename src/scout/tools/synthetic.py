"""Deterministic SYNTHETIC job postings in Adzuna's response shape.

Not real data. Used only for tests and for trying the agent without an Adzuna key. Every company name ends in
"(synthetic)" and every URL points at example.com, so synthetic output can never be mistaken for a real run.

The generator is shaped to exercise the agent's edge cases: irrelevant titles mixed in, duplicate re-posts,
missing salaries, Adzuna-style predicted salaries, hourly pay in the US, and very few results for niche roles.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, timedelta

VERSION = 4  # bump when the generator changes, so cached sample results are not reused

ROLE_POOLS = {
    "data analyst": {
        "titles": ["Data Analyst", "Senior Data Analyst", "Junior Data Analyst", "Business Data Analyst", "Data Analyst - Marketing", "Lead Data Analyst"],
        "noise": ["Data Entry Operator", "Data Entry Clerk", "Business Analyst", "Data Engineer"],
        "skills": ["SQL", "Python", "Excel", "Power BI", "Tableau", "Statistics", "PostgreSQL", "Postgres", "R", "Looker", "Snowflake", "ETL", "dashboards", "stakeholder"],
        "volume": 320,
    },
    "software engineer": {
        "titles": ["Software Engineer", "Senior Software Engineer", "Backend Engineer", "Full Stack Engineer", "Software Developer", "Staff Software Engineer"],
        "noise": ["Sales Engineer", "Support Engineer", "QA Tester"],
        "skills": ["Python", "Java", "JavaScript", "TypeScript", "React", "Node.js", "AWS", "Docker", "Kubernetes", "k8s", "SQL", "Git", "microservices", "REST APIs", "CI/CD"],
        "volume": 900,
    },
    "civil engineer": {
        "titles": ["Civil Engineer", "Senior Civil Engineer", "Structural Engineer", "Site Civil Engineer", "Civil Project Engineer"],
        "noise": ["Civil Service Clerk", "Mechanical Engineer"],
        "skills": ["AutoCAD", "Civil 3D", "Revit", "project management", "stakeholder", "MATLAB", "communication skills"],
        "volume": 140,
    },
    "mechanical engineer": {
        "titles": ["Mechanical Engineer", "Senior Mechanical Engineer", "Mechanical Design Engineer", "Manufacturing Engineer"],
        "noise": ["Mechanic", "Maintenance Technician"],
        "skills": ["SolidWorks", "AutoCAD", "MATLAB", "PLC", "project management", "communication skills"],
        "volume": 110,
    },
    "registered nurse": {
        "titles": ["Registered Nurse", "RN - ICU", "Staff Nurse", "Charge Nurse"],
        "noise": ["Nursing Assistant", "Care Assistant"],
        "skills": ["registered nurse licence", "customer service", "communication skills"],
        "volume": 400,
    },
}

COMPANIES = [
    "Northwind", "Contoso", "Fabrikam", "Tailspin", "Wingtip", "Lumen Labs", "Blue Yonder Retail", "Proseware",
    "Adatum", "Litware", "Fourth Coffee", "Margie's Travel", "Woodgrove Bank", "Alpine Ski House", "Coho Vineyard",
    "Trey Research", "Graphic Design Institute", "Humongous Insurance", "Relecloud", "VanArsdel",
]
COMPANIES = COMPANIES + [f"{c} {s}" for s in ("Systems", "Group", "Digital") for c in COMPANIES]
CITIES = {"us": ["Austin", "Seattle", "New York", "Chicago", "Boston", "Denver"], "in": ["Bangalore", "Pune", "Hyderabad", "Mumbai"], "gb": ["London", "Manchester", "Leeds", "Glasgow"]}

# annual pay ranges (min, max) by country, used for mid-level; seniority scales it
PAY = {"in": (350_000, 1_800_000), "us": (60_000, 140_000), "gb": (30_000, 75_000), "ca": (60_000, 120_000), "au": (70_000, 140_000)}
HOURLY_US = (22, 65)

SKILL_PAY = {"Python": 0.12, "Snowflake": 0.15, "Statistics": 0.06, "R": 0.05, "Kubernetes": 0.14, "AWS": 0.1, "TypeScript": 0.06, "Civil 3D": 0.08, "SolidWorks": 0.06, "Excel": -0.08, "dashboards": -0.04}

PERK_TEXT = ["an annual bonus", "health insurance", "stock options", "a learning budget", "flexible hours", "relocation support", "a gym membership", "free meals", "extra leave", "a pension plan"]

# sub-areas so the "where are the jobs" chart has something to show; keys are lower-case search locations
AREAS = {
    "bangalore": ["Whitefield", "Koramangala", "Electronic City", "Outer Ring Road", "HSR Layout", "Manyata Tech Park"],
    "bengaluru": ["Whitefield", "Koramangala", "Electronic City", "Outer Ring Road", "HSR Layout", "Manyata Tech Park"],
    "texas": ["Austin", "Dallas", "Houston", "San Antonio", "Plano", "Fort Worth"],
    "aberdeen": ["Aberdeen", "Dyce", "Altens"],
}


def _area(r: random.Random, where: str, country: str) -> str:
    areas = AREAS.get(where.strip().lower())
    if areas:  # skewed, like real markets: the first areas get most ads
        return f"{areas[min(len(areas) - 1, int(r.random() ** 1.8 * len(areas)))]}, {where.title()}"
    return where.title() or r.choice(CITIES.get(country, [country.upper()]))


def _rng(*parts) -> random.Random:
    h = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def _pool(title: str) -> tuple[str, dict] | tuple[None, None]:
    t = title.lower()
    for k, v in ROLE_POOLS.items():
        if all(w in t for w in k.split()):
            return k, v
    if "analyst" in t:
        return "data analyst", ROLE_POOLS["data analyst"]
    if "developer" in t or "software" in t or "backend" in t:
        return "software engineer", ROLE_POOLS["software engineer"]
    if "nurse" in t:
        return "registered nurse", ROLE_POOLS["registered nurse"]
    return None, None


def _total(title: str, where: str, max_days_old: int, distance: int) -> int:
    key, pool = _pool(title)
    base = pool["volume"] if pool else 6  # unknown/niche roles get very few postings
    if where:
        small = any(s in where.lower() for s in ["aberdeen", "shimla", "boise", "village", "inverness"])
        base = base // 12 if small else base // 2
    scale = min(max_days_old, 90) / 30 * (1 + distance / 100)
    exact = key is not None and title.lower().strip() == key
    if key and not exact:
        base = int(base * 0.4)
    return max(0, int(base * scale))


def search(country: str, page: int, params: dict) -> dict:
    if params.get("salary_min"):  # like Adzuna's salary filter: walk the plain listing, keep ads that state a salary
        plain = {k: v for k, v in params.items() if k != "salary_min"}
        per_page = int(plain.get("results_per_page", 50))
        first = search(country, 1, plain)
        rows, pg, want = [], 1, page * per_page
        data = first
        while True:
            rows += [x for x in data["results"] if (x["salary_min"] or x["salary_max"]) and x["salary_is_predicted"] == "0"]
            if len(rows) >= want or pg * per_page >= data["count"]:
                break
            pg += 1
            data = search(country, pg, plain)
        return {"count": int(first["count"] * 0.45), "results": rows[(page - 1) * per_page : want]}
    title = params.get("title_only") or params.get("what") or ""
    where = params.get("where", "")
    per_page = int(params.get("results_per_page", 50))
    max_days = int(params.get("max_days_old", 30))
    distance = int(params.get("distance", 0))
    total = _total(title, where, max_days, distance)
    start = (page - 1) * per_page
    key, pool = _pool(title)
    pool = pool or {"titles": [title.title()], "noise": [], "skills": ["communication skills", "customer service"], "volume": 6}
    today = date.today()
    results = []
    for i in range(start, min(start + per_page, total)):
        r = _rng(country, title.lower(), where.lower(), i)
        is_noise = pool["noise"] and r.random() < 0.15
        t = r.choice(pool["noise"]) if is_noise else r.choice(pool["titles"])
        senior = 1.45 if "Senior" in t or "Lead" in t or "Staff" in t else (0.7 if "Junior" in t else 1.0)
        company = r.choice(COMPANIES[: 8 + (i % 72)]) + " (synthetic)"
        skills = r.sample(pool["skills"], k=min(len(pool["skills"]), r.randint(2, 6)))
        mode = r.choice(["", "", "Hybrid working. ", "Fully remote. ", "On-site role. "])
        yrs = r.choice(["5+ years experience. ", "6-8 years experience. "]) if senior > 1.2 else r.choice(["0-1 years experience. ", "1-2 years experience. "]) if senior < 1 else r.choice(["2-4 years experience. ", "3-5 years experience. ", "", ""])
        deg = r.choice(["Bachelor's degree required. ", "Degree preferred. ", "", ""])
        perks = r.sample(PERK_TEXT, k=r.choice([0, 1, 1, 2, 2, 3]))
        desc = f"{mode}We are hiring a {t}. You will use {', '.join(skills)} day to day. {yrs}{deg}" + (f"We offer {', '.join(perks)}. " if perks else "")
        lo, hi = PAY.get(country, (40_000, 90_000))
        senior *= 1 + sum(SKILL_PAY.get(s, 0.0) for s in skills)  # some skills pay more, like real markets
        roll = r.random()
        sal_min = sal_max = None
        predicted = "0"
        if roll < 0.45:
            if country == "us" and r.random() < 0.2:
                a = r.uniform(*HOURLY_US)
                sal_min, sal_max = round(a), round(a * 1.15)
            else:
                a = r.uniform(lo, hi) * senior
                sal_min, sal_max = round(a, -3), round(a * r.uniform(1.05, 1.3), -3)
        elif roll < 0.65:
            a = r.uniform(lo, hi)
            sal_min = sal_max = round(a, -3)
            predicted = "1"
        age = int(r.random() ** 1.6 * max_days)
        rid = hashlib.md5(f"{country}{title.lower()}{where}{i}".encode()).hexdigest()[:10]
        if i % 17 == 5 and results:  # re-post of the previous job on another board, new id: near-duplicate
            results.append({**results[-1], "id": rid, "redirect_url": f"https://example.com/synthetic/{rid}"})
            continue
        results.append(
            {
                "id": rid,
                "title": t,
                "company": {"display_name": company},
                "location": {"display_name": _area(r, where, country)},
                "created": (today - timedelta(days=age)).isoformat() + "T00:00:00Z",
                "salary_min": sal_min,
                "salary_max": sal_max,
                "salary_is_predicted": predicted,
                "description": desc,
                "redirect_url": f"https://example.com/synthetic/{rid}",
                "category": {"label": "Synthetic"},
                "contract_type": "contract" if r.random() < 0.14 else "permanent",
                "contract_time": "part_time" if r.random() < 0.06 else "full_time",
            }
        )
    return {"count": total, "results": results}
