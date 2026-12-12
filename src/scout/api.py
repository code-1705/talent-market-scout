"""FastAPI server for the dashboard.

    uv run uvicorn scout.api:app --reload      ->  http://127.0.0.1:8000

Each run is a graph thread. The graph runs in a worker thread and appends events to the run's event list; the
browser follows them over Server-Sent Events. A pause (interrupt) becomes an event; the browser answers with
POST /resume, which continues the same thread with Command(resume=...).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel

from scout import llm
from scout.config import ROOT, settings
from scout.graph import make_app

WEB = ROOT / "web"

NODE_LABELS = {
    "load_prefs": "Loaded your saved preferences",
    "assess_clarity": "Read the request",
    "clarify": "Got your answers",
    "plan_search": "Planned the search",
    "review_plan": "Search plan approved",
    "scout": "Searching job postings",
    "tools": "Fetched postings",
    "screen": "Removed duplicates and unrelated titles",
    "broaden": "Too few postings: widened the search",
    "pay_search": "Looked for more ads that show a salary",
    "extract_batch": "Read a batch of postings",
    "gather_market": "Checked public market data (trend, official pay, skills)",
    "compute_stats": "Counted pay, skills and employers",
    "write_brief": "Wrote the brief",
    "verify_brief": "Checked every number against the postings",
    "finalize": "Brief ready",
    "save_prefs": "Saved your preferences",
}


@dataclass
class Run:
    id: str
    request: str
    status: str = "running"  # running | waiting | done | error | cancelled
    cancelled: bool = False
    events: list[dict] = field(default_factory=list)
    created: float = field(default_factory=time.time)


class Server:
    def __init__(self) -> None:
        self.graph = make_app(persistent=True)
        self.runs: dict[str, Run] = {}
        self.lock = threading.Lock()
        self.history_file: Path = settings().data_dir / "history.json"

    # ---- history of finished briefs (shown in the sidebar)
    def history(self) -> list[dict]:
        if self.history_file.exists():
            try:
                return json.loads(self.history_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return []
        return []

    def _add_history(self, run_id: str, brief) -> None:
        h = [x for x in self.history() if x["id"] != run_id]
        h.insert(0, {"id": run_id, "role": brief.role, "location": brief.location, "outlook": brief.hiring_outlook.rating, "generated_at": brief.generated_at, "postings": brief.run_notes.postings_relevant})
        self.history_file.write_text(json.dumps(h[:50], indent=1), encoding="utf-8")

    # ---- running the graph
    def cfg(self, run_id: str) -> dict:
        return {"configurable": {"thread_id": run_id, "user_id": "dashboard"}, "recursion_limit": 80}

    def emit(self, run: Run, ev: dict) -> None:
        ev["t"] = round(time.time() - run.created, 2)
        with self.lock:
            run.events.append(ev)

    def start(self, run: Run, inp: Any) -> None:
        threading.Thread(target=self._drive, args=(run, inp), daemon=True).start()

    def _drive(self, run: Run, inp: Any) -> None:
        run.status = "running"
        try:
            paused = None
            for chunk in self.graph.stream(inp, self.cfg(run.id), stream_mode="updates"):
                if run.cancelled:  # the user closed the dialog: stop between steps, keep nothing running
                    run.status = "cancelled"
                    self.emit(run, {"type": "cancelled"})
                    return
                for node, upd in chunk.items():
                    if node == "__interrupt__":
                        paused = upd[0].value
                        continue
                    try:
                        self.emit(run, self._node_event(node, upd or {}))
                    except Exception:  # a progress message must never break the run
                        self.emit(run, {"type": "node", "node": node, "label": NODE_LABELS.get(node, node)})
            if paused:
                run.status = "waiting"
                self.emit(run, {"type": "interrupt", "payload": paused})
                return
            st = self.graph.get_state(self.cfg(run.id)).values
            self._add_history(run.id, st["brief"])
            run.status = "done"
            self.emit(run, {"type": "done", "brief": json.loads(st["brief"].model_dump_json())})
        except Exception as e:  # never leave the browser hanging
            run.status = "error"
            self.emit(run, {"type": "error", "message": f"{type(e).__name__}: {str(e)[:300]}"})

    def _node_event(self, node: str, upd) -> dict:
        ev: dict = {"type": "node", "node": node, "label": NODE_LABELS.get(node, node)}
        if isinstance(upd, list):  # ToolNode returns one update per tool call (Commands)
            merged: dict = {"messages": []}
            for u in upd:
                if isinstance(u, dict):
                    merged["messages"] += u.get("messages", [])
            upd = merged
        if node == "tools":
            ev["detail"] = [m.content for m in upd.get("messages", [])]
        elif node == "screen":
            ev["detail"] = [f"{len(upd.get('relevant_ids', []))} relevant of {upd.get('fetched_count', 0)} unique postings"]
        elif node == "pay_search":
            w = upd.get("pay_window_days")
            ev["detail"] = [f"{len(upd.get('pay_extra_ids', []))} more ads that show a salary" + (f" (last {w} days)" if w else "")]
        elif node == "broaden":
            ev["detail"] = [s.action for s in upd.get("broaden_steps", [])]
        elif node == "plan_search" and "plan" in upd:
            p = upd["plan"]
            ev["detail"] = [f"{', '.join(p.title_variants)} · {p.where or 'whole country'} · last {p.max_days_old} days"]
        elif node == "extract_batch":
            ev["detail"] = [f"{len(upd.get('facts', []))} postings read"]
        elif node == "compute_stats" and "stats" in upd:
            ev["stats"] = json.loads(upd["stats"].model_dump_json())
        elif node == "verify_brief":
            issues = upd.get("verify_issues") or []
            ev["detail"] = ["All numbers match" if not issues else f"{len(issues)} numbers did not match: rewriting"]
        elif node == "assess_clarity" and "request" in upd:
            r = upd["request"]
            ev["detail"] = [f"{r.role or '?'} · {r.location or '?'}"]
        return ev


srv: Server | None = None
app = FastAPI(title="Talent Market Scout")


@app.middleware("http")
async def no_stale_ui(request, call_next):
    # The UI has no build step; make browsers re-check it so a new version shows up on reload.
    resp = await call_next(request)
    if request.url.path in ("/", "/dashboard") or request.url.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


_srv_lock = threading.Lock()


def server() -> Server:
    # Requests arrive on several threads at once; build the graph (and set up its databases) only once.
    global srv
    if srv is None:
        with _srv_lock:
            if srv is None:
                srv = Server()
    return srv


class StartBody(BaseModel):
    request: str
    auto_approve: bool = False
    ask_level: bool = True  # ask which level the recruiter is hiring for, if the request does not say


class ResumeBody(BaseModel):
    value: Any


@app.get("/api/config")
def config() -> dict:
    s = settings()
    return {"llm": llm.describe(), "stub_llm": s.use_stub_llm, "offline_jobs": s.use_offline_jobs, "chaos": s.chaos}


@app.get("/api/history")
def history() -> list[dict]:
    return server().history()


_starts: list[tuple[float, str]] = []  # (time, client ip) of recent new runs
_starts_lock = threading.Lock()


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")  # set by the reverse proxy in front of the app
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def check_run_limits(ip: str, now: float | None = None) -> None:
    """Refuse a new run past the daily or per-IP hourly cap (both off by default; set on a public server)."""
    s, now = settings(), now if now is not None else time.time()
    with _starts_lock:
        _starts[:] = [x for x in _starts if now - x[0] < 86400]
        if s.runs_per_day and len(_starts) >= s.runs_per_day:
            raise HTTPException(429, f"This demo runs at most {s.runs_per_day} new briefs a day. Try again tomorrow, or open one of the saved briefs.")
        if s.runs_per_ip_hour and sum(1 for t, i in _starts if i == ip and now - t < 3600) >= s.runs_per_ip_hour:
            raise HTTPException(429, f"At most {s.runs_per_ip_hour} new briefs an hour from one place. Try again a bit later.")
        _starts.append((now, ip))


@app.post("/api/runs")
def start(body: StartBody, request: Request) -> dict:
    text = body.request.strip()
    if not text:
        raise HTTPException(400, "Empty request")
    if len(text) > 300:
        raise HTTPException(400, "Request is too long: give a role and a place.")
    check_run_limits(_client_ip(request))
    S = server()
    run = Run(id=uuid.uuid4().hex[:12], request=text)
    S.runs[run.id] = run
    S.emit(run, {"type": "started", "request": text})
    S.start(run, {"raw_request": text, "auto_approve": body.auto_approve, "ask_level": body.ask_level})
    return {"id": run.id}


@app.post("/api/runs/{run_id}/resume")
def resume(run_id: str, body: ResumeBody) -> dict:
    S = server()
    run = S.runs.get(run_id)
    if run is None:  # server restarted: the checkpoint is on disk, so the run can still continue
        run = Run(id=run_id, request="(resumed)")
        S.runs[run_id] = run
    if run.status == "running":
        raise HTTPException(409, "Run is already running")
    if run.status == "cancelled":
        raise HTTPException(409, "This run was cancelled. Start a new brief.")
    S.emit(run, {"type": "resumed"})
    S.start(run, Command(resume=body.value))
    return {"ok": True}


@app.post("/api/runs/{run_id}/cancel")
def cancel(run_id: str) -> dict:
    """Stop a run the user walked away from. A paused run just stays as a checkpoint; a running one stops at its next step."""
    run = server().runs.get(run_id)
    if run is None or run.status in ("done", "error", "cancelled"):
        return {"ok": True}
    run.cancelled = True
    if run.status == "waiting":
        run.status = "cancelled"
        server().emit(run, {"type": "cancelled"})
    return {"ok": True}


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, start: int = 0):
    S = server()
    if run_id not in S.runs:
        raise HTTPException(404, "Unknown run")

    async def gen():
        i = start
        idle = 0
        while True:
            run = S.runs[run_id]
            with S.lock:
                new = run.events[i:]
            for ev in new:
                yield f"id: {i}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                i += 1
            if new and new[-1]["type"] in ("done", "error", "interrupt", "cancelled"):
                return
            idle = 0 if new else idle + 1
            if idle and idle % 75 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _state(run_id: str) -> dict:
    st = server().graph.get_state(server().cfg(run_id)).values
    if not st or "brief" not in st:
        raise HTTPException(404, "No brief for this run")
    return st


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    st = _state(run_id)
    postings = st.get("postings", {})
    rel = list(st.get("relevant_ids", [])) + list(st.get("pay_extra_ids", []))  # extra ads with pay back the pay figures
    return {
        "brief": json.loads(st["brief"].model_dump_json()),
        "stats": json.loads(st["stats"].model_dump_json()),
        "postings": {i: {k: getattr(postings[i], k) for k in ("title", "company", "location", "created", "salary_min", "salary_max", "salary_is_predicted", "url", "applicants", "source")} for i in rel if i in postings},
    }


@app.get("/api/runs/{run_id}/brief.md", response_class=PlainTextResponse)
def download_md(run_id: str, view: str = "internal", client: str = ""):
    """view=client gives the version to send outside (no run notes or evidence ids); client= adds 'Prepared for'."""
    from scout.brief import to_markdown

    b = _state(run_id)["brief"]
    who = re.sub(r"[^\w &.,'()-]", "", client)[:80].strip() or None
    v = "client" if view == "client" else "internal"
    name = re.sub(r"[^a-z0-9]+", "-", f"{b.role} {b.location} {'client' if v == 'client' else 'internal'}".lower()).strip("-")
    return PlainTextResponse(to_markdown(b, v, who), headers={"Content-Disposition": f'attachment; filename="{name}.md"'})


@app.get("/api/runs/{run_id}/brief.json")
def download_json(run_id: str):
    return PlainTextResponse(_state(run_id)["brief"].model_dump_json(indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="brief-{run_id}.json"'})


@app.get("/")
def landing():
    """The public front page: what the product does, with real example results."""
    return FileResponse(WEB / "landing.html")


@app.get("/dashboard")
def dashboard():
    return FileResponse(WEB / "index.html")


@app.get("/brief/{run_id}")
def brief_page(run_id: str):
    """Every brief has its own link; the page reads the id from the address and loads it."""
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")
