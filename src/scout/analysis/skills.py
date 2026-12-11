"""Skill canonicalisation and counting.

The LLM is asked for canonical names; this module catches what slips through ("Postgres" -> "PostgreSQL")
and counts each skill once per posting.
"""

from __future__ import annotations

import re
from collections import defaultdict

# Canonical skill -> regex used by the offline/fallback extractor. Also the source of canonical spellings.
VOCAB: dict[str, str] = {
    "SQL": r"\bsql\b",
    "Python": r"\bpython\b",
    "R": r"\bR\b(?![&-])",
    "Excel": r"\b(ms[- ]?)?excel\b",
    "Power BI": r"\bpower ?bi\b",
    "Tableau": r"\btableau\b",
    "Looker": r"\blooker\b",
    "PostgreSQL": r"\bpostgres(ql)?\b",
    "MySQL": r"\bmysql\b",
    "MongoDB": r"\bmongo(db)?\b",
    "Snowflake": r"\bsnowflake\b",
    "BigQuery": r"\bbig ?query\b",
    "Spark": r"\b(apache )?spark\b|\bpyspark\b",
    "Hadoop": r"\bhadoop\b",
    "Airflow": r"\bairflow\b",
    "dbt": r"\bdbt\b",
    "ETL": r"\betl\b",
    "Statistics": r"\bstatistic(s|al)\b",
    "Machine Learning": r"\bmachine learning\b|\bml\b",
    "Data Visualization": r"\bdata visuali[sz]ation\b|\bdashboards?\b",
    "Pandas": r"\bpandas\b",
    "AWS": r"\baws\b|\bamazon web services\b",
    "Azure": r"\bazure\b",
    "GCP": r"\bgcp\b|\bgoogle cloud\b",
    "Java": r"\bjava\b(?!script)",
    "JavaScript": r"\bjavascript\b|(?<!\.)\bjs\b",
    "TypeScript": r"\btypescript\b",
    "React": r"\breact(\.js|js)?\b",
    "Node.js": r"\bnode(\.js|js)?\b",
    "Go": r"\bgolang\b",
    "C++": r"\bc\+\+",
    "C#": r"\bc#",
    ".NET": r"\.net\b",
    "Docker": r"\bdocker\b",
    "Kubernetes": r"\bkubernetes\b|\bk8s\b",
    "Terraform": r"\bterraform\b",
    "CI/CD": r"\bci/cd\b|\bcontinuous integration\b",
    "Git": r"\bgit\b|\bgithub\b",
    "Linux": r"\blinux\b",
    "REST APIs": r"\brest(ful)? ?apis?\b",
    "Microservices": r"\bmicro-?services\b",
    "AutoCAD": r"\bautocad\b",
    "SolidWorks": r"\bsolidworks\b",
    "Revit": r"\brevit\b",
    "MATLAB": r"\bmatlab\b",
    "Civil 3D": r"\bcivil 3d\b",
    "PLC Programming": r"\bplc\b",
    "Project Management": r"\bproject management\b",
    "Stakeholder Management": r"\bstakeholder\b",
    "Agile": r"\bagile\b|\bscrum\b",
    "SAP": r"\bsap\b",
    "Salesforce": r"\bsalesforce\b",
    "Figma": r"\bfigma\b",
    "Communication": r"\bcommunication skills?\b",
    "Customer Service": r"\bcustomer service\b",
    "Nursing License": r"\b(rn|registered nurse) licen[sc]e\b",
    "Welding": r"\bweld(ing|er)\b",
}

# Spelling variants -> canonical. Keys are lowercase with spaces collapsed.
ALIASES: dict[str, str] = {
    "postgres": "PostgreSQL",
    "postgre sql": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "advanced excel": "Excel",
    "excel (advanced)": "Excel",
    "powerbi": "Power BI",
    "microsoft power bi": "Power BI",
    "k8s": "Kubernetes",
    "js": "JavaScript",
    "ts": "TypeScript",
    "nodejs": "Node.js",
    "node": "Node.js",
    "node js": "Node.js",
    "reactjs": "React",
    "react.js": "React",
    "golang": "Go",
    "amazon web services": "AWS",
    "google cloud": "GCP",
    "google cloud platform": "GCP",
    "ml": "Machine Learning",
    "data visualisation": "Data Visualization",
    "data viz": "Data Visualization",
    "pyspark": "Spark",
    "apache spark": "Spark",
    "apache airflow": "Airflow",
    "restful apis": "REST APIs",
    "rest api": "REST APIs",
    "rest": "REST APIs",
    "ci cd": "CI/CD",
    "cicd": "CI/CD",
    "github": "Git",
    "scrum": "Agile",
    "statistical analysis": "Statistics",
    "communication skills": "Communication",
    "mongo": "MongoDB",
    "big query": "BigQuery",
    "dotnet": ".NET",
    "c sharp": "C#",
    "cpp": "C++",
}

_LOWER_VOCAB = {k.lower(): k for k in VOCAB}
_COMPILED = {k: re.compile(v, re.IGNORECASE if k != "R" else 0) for k, v in VOCAB.items()}


def _key(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip().strip(".,;:").lower())


def canonicalize(raw: str) -> str | None:
    """Map a raw skill string to one canonical spelling. Returns None for empty/junk strings."""
    if not raw or not raw.strip():
        return None
    k = _key(raw)
    if len(k) < 1 or len(k) > 40:
        return None
    if k in ALIASES:
        return ALIASES[k]
    if k in _LOWER_VOCAB:
        return _LOWER_VOCAB[k]
    k2 = k.replace("-", " ")
    if k2 in ALIASES:
        return ALIASES[k2]
    if k2 in _LOWER_VOCAB:
        return _LOWER_VOCAB[k2]
    cleaned = raw.strip().strip(".,;:")
    return cleaned.title() if cleaned.islower() and len(cleaned) > 3 else cleaned


def keyword_skills(text: str) -> list[str]:
    """Deterministic fallback extractor: used offline and when the LLM extraction fails for a batch."""
    return [skill for skill, rx in _COMPILED.items() if rx.search(text or "")]


def count_skills(skills_by_posting: dict[str, list[str]]) -> dict[str, set[str]]:
    """skill -> set of posting ids. A skill named three times in one posting counts once."""
    out: dict[str, set[str]] = defaultdict(set)
    for pid, skills in skills_by_posting.items():
        for s in {c for c in (canonicalize(x) for x in skills) if c}:
            out[s].add(pid)
    return dict(out)
