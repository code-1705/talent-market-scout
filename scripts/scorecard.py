"""Run the agent on a set of role/location pairs and write docs/SCORECARD.md.

    uv run python scripts/scorecard.py            # live (needs keys); costs money: ~10 runs
    uv run python scripts/scorecard.py --offline  # synthetic, for checking the script itself

Ambiguous requests are answered by keyword so the run is unattended.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

# $ per million tokens (input, output). Update if you change SCOUT_MODEL.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}

PAIRS = [
    ("Data Analyst, Bangalore", {}),
    ("Software Engineer, London", {}),
    ("Registered Nurse, Chicago", {}),
    ("Product Manager, Berlin", {}),
    ("Civil Engineer, Toronto", {}),
    ("Data Scientist, Singapore", {}),
    ("Accountant, Sydney", {}),
    ("Engineer, Texas", {"Software Engineer": ["engineer", "kind", "type", "field", "role"], "Austin": ["city", "texas", "state", "where", "location", "area"]}),
    ("Analyst, Mumbai", {"Data Analyst": ["analyst", "kind", "type", "field", "role"], "Mumbai": ["city", "where", "location", "area"]}),
    ("Underwater Welder, Aberdeen", {}),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--limit", type=int, default=len(PAIRS))
    args = ap.parse_args()
    if args.offline:
        os.environ["SCOUT_LLM"] = "stub"
        os.environ["SCOUT_JOBS"] = "offline"
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from langchain_core.callbacks import get_usage_metadata_callback

    from make_samples import keyword_answerer
    from scout import llm
    from scout.cli import run
    from scout.config import settings

    s = settings()
    if not args.offline and (s.use_stub_llm or s.use_offline_jobs):
        print("Needs ANTHROPIC_API_KEY and Adzuna keys (or --offline).")
        return 1

    rows = []
    for request, groups in PAIRS[: args.limit]:
        print(f"=== {request}")
        t0 = time.time()
        try:
            with get_usage_metadata_callback() as cb:
                out = run(request, answer=keyword_answerer(groups), auto_approve=True, out=ROOT / "runs" / "scorecard" / request.lower().replace(", ", "_").replace(" ", "-"), quiet=True)
            usage = cb.usage_metadata
        except Exception as e:  # record the failure, keep going
            rows.append({"request": request, "error": f"{type(e).__name__}: {str(e)[:120]}"})
            continue
        b = json.loads((out / "brief.json").read_text(encoding="utf-8"))
        n = b["run_notes"]
        cost = 0.0
        for model, u in usage.items():
            pin, pout = next((v for k, v in PRICES.items() if model.startswith(k)), (0, 0))
            cost += u.get("input_tokens", 0) / 1e6 * pin + u.get("output_tokens", 0) / 1e6 * pout
        rows.append(
            {
                "request": request,
                "questions": len(n["questions_asked"]),
                "fetched": n["postings_fetched"],
                "relevant": n["postings_relevant"],
                "broadened": len(n["broaden_steps"]),
                "first_try": n["brief_attempts"] == 1 and n["verifier"].startswith("passed"),
                "verifier": n["verifier"],
                "outlook": b["hiring_outlook"]["rating"],
                "pay": b["recommendations"]["salary_band"] or "n/a",
                "errors": len(n["errors"]),
                "seconds": round(time.time() - t0),
                "cost": cost,
            }
        )

    ok = [r for r in rows if "error" not in r]
    L = [
        "# Scorecard",
        "",
        f"Mode: {llm.describe()} · {'SYNTHETIC data' if s.use_offline_jobs else 'Adzuna live'} · {time.strftime('%Y-%m-%d')}",
        "",
        "| Request | Questions | Fetched | Relevant | Broadened | Verifier 1st try | Outlook | Pay band | Handled errors | Time | Cost |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "error" in r:
            L.append(f"| {r['request']} | crashed: {r['error']} |||||||||")
        else:
            L.append(f"| {r['request']} | {r['questions']} | {r['fetched']} | {r['relevant']} | {r['broadened']} | {'yes' if r['first_try'] else 'no'} | {r['outlook']} | {r['pay']} | {r['errors']} | {r['seconds']}s | ${r['cost']:.3f} |")
    if ok:
        L += [
            "",
            f"- Runs completed: {len(ok)}/{len(rows)}",
            f"- Verifier passed on the first draft: {sum(r['first_try'] for r in ok)}/{len(ok)}",
            f"- Median time: {sorted(r['seconds'] for r in ok)[len(ok) // 2]}s · total cost ${sum(r['cost'] for r in ok):.2f}",
        ]
    path = ROOT / "docs" / ("SCORECARD.offline.md" if args.offline else "SCORECARD.md")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    print(f"\nWrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
