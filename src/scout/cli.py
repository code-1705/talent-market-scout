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
from typing import Callable

AnswerFn = Callable[[dict], str]


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def interactive_answer(q: dict) -> str:
    for i, o in enumerate(q.get("options") or [], 1):
        print(f"     {i}. {o}")
    a = input(f"   > {q['question']} ").strip()
    opts = q.get("options") or []
    if a.isdigit() and 1 <= int(a) <= len(opts):
        return opts[int(a) - 1]
    return a


def run(request: str, *, answer: AnswerFn, auto_approve: bool = True, approve_plan: Callable[[dict], dict] | None = None, out: Path | None = None, user: str = "default", quiet: bool = False) -> Path:
    """Run one request end to end. `answer(question) -> str` answers clarifying questions."""
    from langgraph.types import Command

    from scout import llm
    from scout.graph import make_app

    say = (lambda *a: None) if quiet else print
    app = make_app(persistent=True)
    tid = str(uuid.uuid4())
    cfg = {"configurable": {"thread_id": tid, "user_id": user}, "recursion_limit": 80}
    transcript = [f"# Transcript: {request}", "", f"- LLM: {llm.describe()}", ""]
    asked = False
    inp: object = {"raw_request": request, "auto_approve": auto_approve}
    while True:
        paused = None
        for chunk in app.stream(inp, cfg, stream_mode="updates"):
            for node, upd in chunk.items():
                if node == "__interrupt__":
                    paused = upd[0].value
                elif node == "tools" and upd:
                    parts = upd if isinstance(upd, list) else [upd]  # one update per tool call
                    for m in [m for u in parts if isinstance(u, dict) for m in u.get("messages", [])]:
                        say(f"  [search] {m.content}")
                else:
                    say(f"- {node}")
        if not paused:
            break
        if paused["type"] == "clarify":
            asked = True
            say(f"\n? The agent needs to know more (round {paused['round']}):")
            transcript.append(f"## Clarifying questions (round {paused['round']})")
            if paused.get("issues"):
                transcript.append("_Why: " + "; ".join(paused["issues"]) + "_")
            answers = {}
            for q in paused["questions"]:
                a = answer(q)
                say(f"   Q: {q['question']}\n   A: {a}")
                answers[q["id"]] = a
                transcript += [f"- **Q:** {q['question']}" + (f" _(options: {', '.join(q['options'])})_" if q.get("options") else ""), f"  **A:** {a or '(no answer)'}"]
            transcript.append("")
            inp = Command(resume=answers)
        else:  # review_plan
            plan = paused["plan"]
            decision = approve_plan(plan) if approve_plan else {"action": "approve"}
            transcript += ["## Search plan review", "", "```json", json.dumps(plan, indent=1), "```", f"Decision: {decision['action']}", ""]
            inp = Command(resume=decision)

    state = app.get_state(cfg).values
    brief, md = state["brief"], state["markdown"]
    out = out or Path("runs") / f"{slugify(request)}-{tid[:6]}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "brief.json").write_text(brief.model_dump_json(indent=2), encoding="utf-8")
    (out / "brief.md").write_text(md, encoding="utf-8")
    if not asked:
        transcript.append("No clarifying questions were asked: the request was clear enough to search.")
    (out / "transcript.md").write_text("\n".join(transcript) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scout", description="Talent Market Scout: hiring request -> market brief")
    ap.add_argument("request", help='e.g. "Data Analyst, Bangalore"')
    ap.add_argument("--review-plan", action="store_true", help="pause to approve or edit the search plan")
    ap.add_argument("--answers", nargs="*", default=[], metavar="ID=ANSWER", help="pre-filled answers to clarifying questions by question id (non-interactive)")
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

    from scout import llm
    from scout.config import settings

    s = settings()
    print(f"LLM: {llm.describe()} | jobs data: {'SYNTHETIC offline' if s.use_offline_jobs else 'Adzuna live'}" + (f" | chaos {s.chaos:.0%}" if s.chaos else ""))
    if s.use_offline_jobs and not args.offline:
        print("  (no ADZUNA_APP_ID/ADZUNA_APP_KEY found, using synthetic data)")
    if s.use_stub_llm and not args.offline:
        print("  (no ANTHROPIC_API_KEY found, using offline rules instead of Claude)")

    prefilled = dict(a.split("=", 1) for a in args.answers if "=" in a)

    def answer(q: dict) -> str:
        if q["id"] in prefilled:
            return prefilled[q["id"]]
        return interactive_answer(q) if sys.stdin.isatty() else ""

    def approve(plan: dict) -> dict:
        print("\n? Search plan:\n" + json.dumps(plan, indent=2))
        a = input("   Approve? [Enter = yes, or paste edited fields as JSON] ").strip() if sys.stdin.isatty() else ""
        return {"action": "edit", "plan": json.loads(a)} if a.startswith("{") else {"action": "approve"}

    out = run(args.request, answer=answer, auto_approve=not args.review_plan, approve_plan=approve, out=Path(args.out) if args.out else None, user=args.user)
    print("\n" + (out / "brief.md").read_text(encoding="utf-8"))
    print(f"Saved to {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
