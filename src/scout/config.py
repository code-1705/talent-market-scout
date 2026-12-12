"""All tunable settings in one place. Values come from the environment (.env) with safe defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[2]


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    # LLM
    llm_mode: str = field(default_factory=lambda: os.getenv("SCOUT_LLM", "auto"))  # auto | anthropic | stub
    model: str = field(default_factory=lambda: os.getenv("SCOUT_MODEL", "claude-haiku-5-5"))
    extract_model: str = field(default_factory=lambda: os.getenv("SCOUT_EXTRACT_MODEL", "") or os.getenv("SCOUT_MODEL", "claude-haiku-5-5"))
    effort: str = field(default_factory=lambda: os.getenv("SCOUT_EFFORT", "low"))  # one effort level for every call

    # Jobs data
    adzuna_app_id: str = field(default_factory=lambda: os.getenv("ADZUNA_APP_ID", ""))
    adzuna_app_key: str = field(default_factory=lambda: os.getenv("ADZUNA_APP_KEY", ""))
    jobs_mode: str = field(default_factory=lambda: os.getenv("SCOUT_JOBS", "auto"))  # auto | live | offline
    # More free sources. Each one switches on when its key is set; the ones with no key are always on in live mode.
    jooble_key: str = field(default_factory=lambda: os.getenv("JOOBLE_KEY", ""))
    jooble_host: str = field(default_factory=lambda: os.getenv("JOOBLE_HOST", "jooble.org"))
    reed_key: str = field(default_factory=lambda: os.getenv("REED_KEY", ""))
    usajobs_key: str = field(default_factory=lambda: os.getenv("USAJOBS_KEY", ""))
    usajobs_email: str = field(default_factory=lambda: os.getenv("USAJOBS_EMAIL", ""))
    bls_key: str = field(default_factory=lambda: os.getenv("BLS_KEY", ""))
    onet_key: str = field(default_factory=lambda: os.getenv("ONET_KEY", ""))
    github_token: str = field(default_factory=lambda: os.getenv("GITHUB_TOKEN", ""))
    sources_off: str = field(default_factory=lambda: os.getenv("SCOUT_SOURCES_OFF", ""))  # comma list, e.g. "remotive,github"
    chaos: float = field(default_factory=lambda: _float("SCOUT_CHAOS", 0.0))  # 0..1 chance of an injected API failure
    cache_ttl_hours: int = field(default_factory=lambda: _int("SCOUT_CACHE_TTL_HOURS", 24))

    # Agent limits (each one is a decision documented in the README)
    enough_relevant: int = field(default_factory=lambda: _int("SCOUT_ENOUGH_RELEVANT", 30))
    max_broaden: int = 2
    max_clarify_rounds: int = 2
    max_scout_steps: int = 6
    max_postings: int = field(default_factory=lambda: _int("SCOUT_MAX_POSTINGS", 400))
    batch_size: int = 25
    # Extra search for ads that show a salary (pay figures only). Stop at enough_pay salaries; at most max_pay_extra ads.
    enough_pay: int = field(default_factory=lambda: _int("SCOUT_ENOUGH_PAY", 20))
    max_pay_extra: int = field(default_factory=lambda: _int("SCOUT_MAX_PAY_EXTRA", 200))
    pay_company_cap: int = field(default_factory=lambda: _int("SCOUT_PAY_COMPANY_CAP", 5))
    max_brief_attempts: int = 3  # writer gets two chances to fix what the checks flag

    # Public server guard: caps on new runs so a public link cannot run up the API bill (0 = no cap)
    runs_per_day: int = field(default_factory=lambda: _int("SCOUT_RUNS_PER_DAY", 0))
    runs_per_ip_hour: int = field(default_factory=lambda: _int("SCOUT_RUNS_PER_IP_HOUR", 0))

    # Storage
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("SCOUT_DATA_DIR", ROOT / ".scout")))

    @property
    def anthropic_ready(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))

    @property
    def use_stub_llm(self) -> bool:
        if self.llm_mode == "stub":
            return True
        if self.llm_mode == "anthropic":
            return False
        return not self.anthropic_ready

    @property
    def adzuna_ready(self) -> bool:
        return bool(self.adzuna_app_id and self.adzuna_app_key)

    def source_off(self, name: str) -> bool:
        return name in {x.strip().lower() for x in self.sources_off.split(",") if x.strip()}

    @property
    def use_offline_jobs(self) -> bool:
        if self.jobs_mode == "offline":
            return True
        if self.jobs_mode == "live":
            return False
        # auto: live as soon as any job-board key is set; otherwise the synthetic demo data
        return not (self.adzuna_ready or self.jooble_key or self.reed_key or self.usajobs_key)


def settings() -> Settings:
    """Read settings fresh each call so tests and the CLI can change env vars at runtime."""
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
