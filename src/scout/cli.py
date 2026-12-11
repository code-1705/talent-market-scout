"""Command-line runner. Handles both pauses in the terminal.

    uv run scout "Data Analyst, Bangalore"
    uv run scout "Engineer, Texas" --answers role_type="Software Engineer" location_scope="Austin"
    uv run scout "Data Analyst, Bangalore" --offline        # synthetic data + no LLM, no keys needed
    uv run scout "Data Analyst, Bangalore" --chaos 0.3       # inject API failures
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from pathlib import Path


def _ask(prompt: str, options: list[str]) -> str:
    if options:
        for i, o in enumerate(options, 1):
            print(f"     {i}. {o}")
    a = input(f"   > {prompt} ").strip()
    if a.isdigit() and options and 1 <= int(a) <= len(options):
        return options[int(a) - 1]
    return a


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scout", description="Talent Market Scout: hiring request -> market brief")
    ap.add_argument("request", help='e.g. "Data Analyst, Bangalore"')
    ap.add_argument("--auto-approve", action="store_true", help="skip the plan review pause")
    ap.add_argument("--answers", nargs="*", default=[], metavar="ID=ANSWER", help="pre-filled answers to clarifying questions (non-interactive)")
    ap.add_argument("--offline", action="store_true", help="synthetic jobs data and no LLM (no keys needed)")
    ap.add_argument("--chaos", type=float, default=None, help="probability of an injected jobs-API failure, 0..1")
    ap.add_argument("--out", default=None, help="folder to write brief.json, brief.md, transcript.md")
    ap.add_argument("--user", default="default", help="user id for saved preferences")
    args = ap.parse_args(argv)

    if args.offline:
        os.environ["SCOUT_LLM"] = "stub"
        os.environ["SCOUT_JOBS"] = "offline"
    if args.chaos is not None:
        os.environ["SCOUT_CHAOS"] = str(args.chaos)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from langgraph.types import Command

    from scout import llm
    from scout.config import settings
    from scout.graph import make_app

    s = settings()
    print(f"LLM: {llm.describe()} | jobs data: {'SYNTHETIC offline' if s.use_offline_jobs else 'Adzuna live'}" + (f" | chaos {s.chaos:.0%}" if s.chaos else ""))
    if s.use_offline_jobs and not args.offline:
        print("  (no ADZUNA_APP_ID/ADZUNA_APP_KEY found, using synthetic data)")
    if s.use_stub_llm and not args.offline:
        print("  (no ANTHROPIC_API_KEY found, using offline heuristics instead of Claude)")

    prefilled = dict(a.split("=", 1) for a in args.answers if "=" in a)
    app = make_app(persistent=True)
    cfg = {"configurable": {"thread_id": str(uuid.uuid4()), "user_id": args.user}, "recursion_limit": 80}
    transcript = [f"# Transcript: {args.request}", "", f"- LLM: {llm.describe()}", ""]
    inp: object = {"raw_request": args.request, "auto_approve": args.auto_approve}

    while True:
        interrupted = None
        for chunk in app.stream(inp, cfg, stream_mode="updates"):
            for node, upd in chunk.items():
                if node == "__interrupt__":
                    interrupted = upd[0].value
                elif node == "tools" and upd:
                    parts = upd if isinstance(upd, list) else [upd]  # one update per tool call
                    msgs = [m for u in parts if isinstance(u, dict) for m in u.get("messages", [])]
                    for m in msgs:
                        print(f"  [search] {m.content}")
                else:
                    print(f"- {node}")
        if not interrupted:
            break
        if interrupted["type"] == "clarify":
            print(f"\n? The agent needs to know more (round {interrupted['round']}):")
            answers = {}
            transcript.append(f"## Clarifying questions (round {interrupted['round']})")
            for q in interrupted["questions"]:
                a = prefilled.get(q["id"]) or (_ask(q["question"], q["options"]) if sys.stdin.isatty() else "")
                if q["id"] in prefilled:
                    print(f"   > {q['question']} {a}")
                answers[q["id"]] = a
                transcript += [f"- **Q:** {q['question']}", f"  **A:** {a or '(no answer)'}"]
            transcript.append("")
            inp = Command(resume=answers)
        elif interrupted["type"] == "review_plan":
            plan = interrupted["plan"]
            print("\n? Search plan:\n" + json.dumps(plan, indent=2))
            a = input("   Approve? [Y/n/edit as JSON] ").strip() if sys.stdin.isatty() else "y"
            if a.startswith("{"):
                inp = Command(resume={"action": "edit", "plan": json.loads(a)})
            else:
                inp = Command(resume={"action": "approve"})
            transcript += ["## Search plan review", "", "```json", json.dumps(plan, indent=1), "```", f"Decision: {'edited' if a.startswith('{') else 'approved'}", ""]

    state = app.get_state(cfg).values
    brief, md = state["brief"], state["markdown"]
    out = Path(args.out) if args.out else Path("runs") / f"{slugify(args.request)}-{cfg['configurable']['thread_id'][:6]}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
    (out / "brief.md").write_text(md, encoding="utf-8")
    if len(transcript) == 4:
        transcript.append("No clarifying questions were asked: the request was clear.")
    (out / "transcript.md").write_text("\n".join(transcript) + "\n", encoding="utf-8")
    print("\n" + md)
    print(f"Saved to {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
