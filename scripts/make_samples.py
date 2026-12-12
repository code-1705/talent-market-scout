"""Generate the sample runs in samples/.

    uv run python scripts/make_samples.py            # live: needs ANTHROPIC_API_KEY + Adzuna keys
    uv run python scripts/make_samples.py --offline  # synthetic, for testing only: writes to runs/offline/ (not committed)

Questions are answered by matching keywords, because a live model picks its own question ids and wording.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SAMPLES = [
    ("01_clear_data-analyst-bangalore", "Data Analyst, Bangalore", {}),
    (
        "02_ambiguous_engineer-texas",
        "Engineer, Texas",
        {
            "Software Engineer": ["engineer", "kind", "type", "discipline", "field", "specialt", "role"],
            "Austin": ["city", "texas", "state", "where", "location", "area", "region", "metro"],
        },
    ),
    ("03_niche_underwater-welder-aberdeen", "Underwater Welder, Aberdeen", {}),
]


def keyword_answerer(groups: dict[str, list[str]]):
    def answer(q: dict) -> str:
        text = (q["id"] + " " + q["question"]).lower()
        scored = sorted(groups.items(), key=lambda kv: -sum(k in text for k in kv[1]))
        if scored and sum(k in text for k in scored[0][1]) > 0:
            best = scored[0][0]
            # prefer an offered option that contains our answer, so the model sees its own wording
            for o in q.get("options") or []:
                if best.lower() in o.lower():
                    return o
            return best
        return (q.get("options") or [""])[0]

    return answer


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    if args.offline:
        os.environ["SCOUT_LLM"] = "stub"
        os.environ["SCOUT_JOBS"] = "offline"
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from scout.cli import run
    from scout.config import settings

    s = settings()
    if not args.offline and (s.use_stub_llm or s.use_offline_jobs):
        print("Live samples need ANTHROPIC_API_KEY, ADZUNA_APP_ID and ADZUNA_APP_KEY in .env (or use --offline).")
        return 1
    base = ROOT / "runs" / "offline" if args.offline else ROOT / "samples"
    for folder, request, groups in SAMPLES:
        print(f"\n=== {request}")
        out = run(request, answer=keyword_answerer(groups), auto_approve=True, out=base / folder, user=f"samples-{folder}")
        print(f"    -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
