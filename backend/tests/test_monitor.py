"""Task monitor: retries cases that could not be checked and says whether the task was fully done."""

import functools
import socket
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.agents import monitor

SITE_DIR = Path(__file__).parent / "sites" / "flaky"


@pytest.fixture
def flaky_site():
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(SITE_DIR)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}/"
    server.shutdown()


def _result(i, status, actual="", steps=None):
    return {"id": i, "test_case_id": f"TC-{i:03d}", "title": f"Case {i}", "status": status,
            "actual_result": actual, "steps": steps or []}


def test_only_cases_that_could_not_be_checked_are_retried():
    results = [_result(1, "PASS"), _result(2, "FAIL"), _result(3, "BLOCKED"),
               _result(4, "INCONCLUSIVE", "Element not found on the page: #x"),
               _result(5, "INCONCLUSIVE", "Stopped by user before the case completed"),
               _result(6, "INCONCLUSIVE", "Element not found on the page: #y")]
    assert [r["id"] for r in monitor.retry_candidates(results, set())] == [4, 6]
    assert [r["id"] for r in monitor.retry_candidates(results, {4})] == [6]


def test_review_summary_uses_measured_facts_and_labels_the_ai_opinion():
    visit = {"action_type": "visit_module", "status": "PASS",
             "measured": {"module": "Fees", "clicked": 12, "safe_found": 20, "click_failures": 1}}
    results = [_result(1, "PASS", steps=[visit]), _result(2, "FAIL", steps=[dict(visit, measured={"module": "Library"})])]
    review = monitor.assess(results, {}, stopped=False, stop_reason=None)
    assert review["complete"] and review["sweep"]["opened"] == 2
    review["ai"] = monitor._parse('ok {"complete": false, "missing": ["Exam module"], "comment": "Exams not covered."}')
    text = monitor.summary_text(review)
    assert text.startswith("Task complete: all 2 test case(s) ran to a result (1 passed, 1 failed)")
    assert "Fees (12 of 20)" in text and "1 control(s) could not be clicked" in text
    assert "AI review (opinion of the AI)" in text and "Not tested yet: Exam module" in text
    assert monitor._parse("no json here") is None
    assert monitor._parse('{"complete": "yes"}') is None


def _login(client):
    name = f"mon_{uuid.uuid4().hex[:6]}"
    client.post("/api/auth/register", json={"email": f"{name}@example.com", "username": name,
                                            "password": "CorrectHorse9!"})
    token = client.post("/api/auth/login", data={"username": name, "password": "CorrectHorse9!"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_run_retries_unfinished_cases_and_reports_what_is_not_done(client, flaky_site):
    headers = _login(client)
    project = client.post("/api/projects", headers=headers, json={"name": "Flaky", "target_url": flaky_site}).json()

    def case(title, steps):
        res = client.post("/api/test-cases", headers=headers,
                          json={"project_id": project["id"], "title": title, "priority": "high", "steps": steps})
        assert res.status_code == 201, res.text
        return res.json()["id"]

    ids = [
        case("Orders open", [{"action_type": "navigate", "value": "/"},
                             {"action_type": "click", "selector": "#later"},
                             {"action_type": "assert_visible", "selector": "#done", "expected_result": "opened"}]),
        case("Missing button", [{"action_type": "navigate", "value": "/"},
                                {"action_type": "click", "selector": "#never"},
                                {"action_type": "assert_visible", "selector": "h1", "expected_result": "heading"}]),
        case("Heading", [{"action_type": "navigate", "value": "/"},
                         {"action_type": "assert_visible", "selector": "h1", "expected_result": "heading"}]),
    ]
    session = client.post("/api/sessions", headers=headers, json={"project_id": project["id"], "test_case_ids": ids}).json()
    sid = session["session_id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=headers).status_code == 200

    deadline = time.time() + 120
    while time.time() < deadline:
        if client.get(f"/api/sessions/{sid}", headers=headers).json()["status"] in ("completed", "stopped", "failed"):
            break
        time.sleep(0.5)
    assert client.get(f"/api/sessions/{sid}", headers=headers).json()["status"] == "completed"

    status = {c["title"]: c["status"] for c in client.get(f"/api/test-cases?project_id={project['id']}", headers=headers).json()}
    assert status == {"Orders open": "PASS", "Missing button": "INCONCLUSIVE", "Heading": "PASS"}, status

    events = client.get(f"/api/sessions/{sid}/events?limit=2000", headers=headers).json()
    review = [e["payload"] for e in events if e["event_type"] == "task_review"]
    assert len(review) == 1 and review[0]["complete"] is False
    assert review[0]["retried"] == 2 and [r["title"] for r in review[0]["recovered"]] == ["Orders open"]
    texts = [e["payload"].get("text", "") for e in events if e["event_type"] == "agent_message"]
    assert any(t.startswith("Checking the work: 2 test case(s) could not be checked") for t in texts), texts
    final = next(t for t in texts if t.startswith("Task NOT fully complete"))
    assert "2 of 3 test case(s) were checked" in final and "#never" in final, final
    progress = [e["payload"] for e in events if e["event_type"] == "progress_updated"]
    assert progress[-1]["completed"] == 3 and progress[-1]["total"] == 3
