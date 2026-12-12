"""The dashboard API: start a run, follow events, answer the pause, get the brief."""

import json
import time

from fastapi.testclient import TestClient


def _events(client, run_id, start=0, timeout=30):
    out = []
    with client.stream("GET", f"/api/runs/{run_id}/events?start={start}") as r:
        t0 = time.time()
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                out.append(ev)
                if ev["type"] in ("done", "error", "interrupt", "cancelled"):
                    break
            if time.time() - t0 > timeout:
                break
    return out


def test_dashboard_flow_with_clarification():
    from scout import api

    api.srv = None  # fresh server for this test's data dir
    c = TestClient(api.app)
    assert c.get("/api/config").json()["stub_llm"] is True
    rid = c.post("/api/runs", json={"request": "Engineer, Texas", "auto_approve": True}).json()["id"]
    evs = _events(c, rid)
    assert evs[-1]["type"] == "interrupt" and evs[-1]["payload"]["type"] == "clarify"
    c.post(f"/api/runs/{rid}/resume", json={"value": {"role_type": "Software Engineer", "location_scope": "Austin"}})
    evs2 = _events(c, rid, start=len(evs))
    assert evs2[-1]["type"] == "done", evs2[-1]
    assert any(e.get("node") == "compute_stats" and "stats" in e for e in evs2)
    run = c.get(f"/api/runs/{rid}").json()
    assert run["brief"]["role"] == "Software Engineer"
    some_stat = run["stats"]["stats"]["pay_median"]
    assert all(pid in run["postings"] for pid in some_stat["posting_ids"])
    md = c.get(f"/api/runs/{rid}/brief.md").text
    assert md.startswith("# Hiring market brief") and "## Evidence" in md and "## Job ad draft" in md
    client = c.get(f"/api/runs/{rid}/brief.md", params={"view": "client", "client": "Acme <b>Ltd</b>"}).text
    assert "Prepared for **Acme bLtdb**" in client and "## Evidence" not in client and "Run notes" not in client
    assert c.get("/api/history").json()[0]["id"] == rid


def test_empty_request_rejected():
    from scout import api

    api.srv = None
    assert TestClient(api.app).post("/api/runs", json={"request": "  "}).status_code == 400


def test_each_brief_has_its_own_link():
    """/brief/<id> serves the dashboard page, which then loads that brief by id."""
    from scout import api

    r = TestClient(api.app).get("/brief/abc123")
    assert r.status_code == 200 and "Talent Market Scout" in r.text


def test_front_page_and_dashboard_routes():
    """/ is the public front page; the app lives at /dashboard; brief links still work."""
    from scout import api

    c = TestClient(api.app)
    front = c.get("/")
    assert front.status_code == 200 and "Get the brief" in front.text and "/dashboard" in front.text
    dash = c.get("/dashboard")
    assert dash.status_code == 200 and 'id="brief"' in dash.text
    assert c.get("/brief/abc123").text == dash.text


def test_closing_the_questions_cancels_the_run():
    """Closing the dialog while questions wait stops the run: it cannot be resumed and its events end."""
    from scout import api

    api.srv = None
    c = TestClient(api.app)
    rid = c.post("/api/runs", json={"request": "Engineer, Texas", "auto_approve": True}).json()["id"]
    evs = _events(c, rid)
    assert evs[-1]["type"] == "interrupt"
    assert c.post(f"/api/runs/{rid}/cancel").json() == {"ok": True}
    assert _events(c, rid, start=len(evs))[-1]["type"] == "cancelled"
    assert c.post(f"/api/runs/{rid}/resume", json={"value": {}}).status_code == 409
    assert c.post("/api/runs/nope/cancel").json() == {"ok": True}  # unknown or finished runs: nothing to do
