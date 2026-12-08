"""End-to-end: real Chromium drives the demo website and the platform must find its planted defects.

Ground truth lives in app/testing/demo_suite.py (EXPECTED_STATUS). The test
checks that every case reaches its expected verdict through browser execution,
that bugs and reports are produced with evidence, and that secrets are redacted.
"""

import json
import time

import pytest

from app.testing.demo_suite import DEMO_CASES, EXPECTED_STATUS

FINAL = {"completed", "stopped", "failed"}


def _wait_for(predicate, timeout=240, interval=0.5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("timed out waiting for condition")


def _session_status(client, headers, session_id):
    return client.get(f"/api/sessions/{session_id}", headers=headers).json()


def _create_project(client, headers, target):
    res = client.post("/api/projects", headers=headers, json={"name": "Demo", "target_url": target})
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.fixture(scope="module")
def demo_run(client, demo_url):
    """Run the whole demo suite once and share the result between tests in this module."""
    import uuid

    suffix = uuid.uuid4().hex[:8]
    username = f"e2e_{suffix}"
    client.post("/api/auth/register", json={"email": f"{username}@example.com", "username": username,
                                            "password": "CorrectHorse9!"})
    token = client.post("/api/auth/login", data={"username": username, "password": "CorrectHorse9!"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    project_id = _create_project(client, headers, demo_url)
    case_ids = client.post(f"/api/projects/{project_id}/demo-suite", headers=headers).json()
    assert len(case_ids) == len(DEMO_CASES)

    session = client.post("/api/sessions", headers=headers,
                          json={"project_id": project_id, "test_case_ids": case_ids}).json()
    res = client.post(f"/api/sessions/{session['session_id']}/start", headers=headers)
    assert res.status_code == 200, res.text

    final = _wait_for(lambda: _session_status(client, headers, session["session_id"])["status"] in FINAL
                      and _session_status(client, headers, session["session_id"]), timeout=300)
    return {"headers": headers, "project_id": project_id, "session": final, "token": token}


def test_session_completes_with_all_cases_executed(client, demo_run):
    assert demo_run["session"]["status"] == "completed"
    assert demo_run["session"]["execution_status"] == "finished"


def test_every_demo_case_matches_its_ground_truth(client, demo_run):
    cases = client.get(f"/api/test-cases?project_id={demo_run['project_id']}",
                       headers=demo_run["headers"]).json()
    by_title = {c["title"]: c for c in cases}
    mismatches = []
    for spec in DEMO_CASES:
        case = by_title[spec["title"]]
        expected = EXPECTED_STATUS[spec["key"]]
        if case["status"] != expected:
            mismatches.append((spec["key"], expected, case["status"], case["actual_result"]))
    assert not mismatches, f"Verdicts differed from ground truth: {mismatches}"


def test_failing_cases_carry_measured_evidence(client, demo_run):
    cases = client.get(f"/api/test-cases?project_id={demo_run['project_id']}",
                       headers=demo_run["headers"]).json()
    by_title = {c["title"]: c for c in cases}
    alignment = by_title["Registration input fields share the same left edge"]
    failing_step = next(s for s in alignment["steps"] if s["action_type"] == "assert_alignment")
    assert failing_step["status"] == "FAIL"
    assert "differ by" in failing_step["actual_result"]

    duplicate = by_title["Registration click 10 times creates one submission"]
    click_step = next(s for s in duplicate["steps"] if s["action_type"] == "repeated_click")
    assert click_step["status"] == "FAIL"
    assert "Requested 10 clicks, dispatched 10" in click_step["actual_result"]


def test_bugs_are_classified_and_linked(client, demo_run):
    bugs = client.get(f"/api/bugs?project_id={demo_run['project_id']}", headers=demo_run["headers"]).json()
    failing_keys = [k for k, v in EXPECTED_STATUS.items() if v == "FAIL"]
    assert len(bugs) == len(failing_keys)
    suspected = [b for b in bugs if b["bug_type"] == "suspected_defect"]
    confirmed = [b for b in bugs if b["bug_type"] == "confirmed_defect"]
    assert len(suspected) == 1 and suspected[0]["title"].startswith("TC-")
    assert "repeated_click" in suspected[0]["steps_to_reproduce"]
    assert len(confirmed) == len(failing_keys) - 1
    for bug in bugs:
        assert bug["related_test_case_id"] is not None
        assert bug["actual_behavior"]
        assert bug["suggested_fix"]


def test_report_totals_and_downloads(client, demo_run):
    headers = demo_run["headers"]
    reports = client.get(f"/api/reports?project_id={demo_run['project_id']}", headers=headers).json()
    assert len(reports) == 1
    report = reports[0]
    passed = sum(1 for v in EXPECTED_STATUS.values() if v == "PASS")
    failed = sum(1 for v in EXPECTED_STATUS.values() if v == "FAIL")
    assert report["passed"] == passed
    assert report["failed"] == failed
    assert report["total_test_cases"] == len(DEMO_CASES)
    assert report["pass_rate"] == round(100 * passed / len(DEMO_CASES), 1)

    as_json = client.get(f"/api/reports/{report['report_id']}/download?format=json", headers=headers)
    assert as_json.status_code == 200
    data = json.loads(as_json.text)
    assert data["totals"]["failed"] == failed
    assert data["limitations"]

    as_html = client.get(f"/api/reports/{report['report_id']}/download?format=html", headers=headers)
    assert as_html.status_code == 200
    assert "Execution report" in as_html.text
    assert "data:image/png;base64," in as_html.text  # screenshots are embedded, not linked

    assert client.get(f"/api/reports/{report['report_id']}/download?format=pdf", headers=headers).status_code == 501


def test_events_are_persisted_in_order_and_cover_the_run(client, demo_run):
    events = client.get(f"/api/sessions/{demo_run['session']['session_id']}/events?limit=2000",
                        headers=demo_run["headers"]).json()
    sequence = [e["sequence_number"] for e in events]
    assert sequence == sorted(sequence) and len(set(sequence)) == len(sequence)
    types = {e["event_type"] for e in events}
    for required in ("session_started", "browser_ready", "test_case_started", "step_started",
                     "action_executed", "assertion_passed", "assertion_failed", "bug_detected",
                     "console_error", "report_generated", "session_completed"):
        assert required in types, f"missing event {required}"
    later = client.get(f"/api/sessions/{demo_run['session']['session_id']}/events?after={sequence[-1]}",
                       headers=demo_run["headers"]).json()
    assert later == []


def test_passwords_never_appear_in_stored_events_or_reports(client, demo_run):
    events_text = client.get(f"/api/sessions/{demo_run['session']['session_id']}/events?limit=2000",
                             headers=demo_run["headers"]).text
    assert "demopass123" not in events_text
    reports = client.get(f"/api/reports?project_id={demo_run['project_id']}", headers=demo_run["headers"]).json()
    report_json = client.get(f"/api/reports/{reports[0]['report_id']}/download?format=json",
                             headers=demo_run["headers"]).text
    assert "demopass123" not in report_json
    assert "[REDACTED]" in events_text or "[REDACTED]" in report_json


def test_websocket_replays_persisted_events(client, demo_run):
    session_id = demo_run["session"]["session_id"]
    with client.websocket_connect(f"/api/ws/sessions/{session_id}?after=0") as ws:
        ws.send_json({"type": "auth", "token": demo_run["token"]})
        first = ws.receive_json()
        assert first["event_type"] == "session_started"
        assert first["sequence_number"] == 1


def test_websocket_rejects_a_bad_token(client, demo_run):
    from starlette.websockets import WebSocketDisconnect

    session_id = demo_run["session"]["session_id"]
    with client.websocket_connect(f"/api/ws/sessions/{session_id}") as ws:
        ws.send_json({"type": "auth", "token": "not-a-token"})
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008


def test_stop_ends_run_with_partial_report(client, user_headers, demo_url):
    project_id = _create_project(client, user_headers, demo_url)
    steps = [{"action_type": "navigate", "value": "/"}]
    steps += [{"action_type": "wait_ms", "value": 1000} for _ in range(8)]
    steps.append({"action_type": "assert_title", "value": "DemoTest"})
    case = client.post("/api/test-cases", headers=user_headers, json={
        "project_id": project_id, "title": "Slow case for stop test", "steps": steps,
    }).json()
    session = client.post("/api/sessions", headers=user_headers,
                          json={"project_id": project_id, "test_case_ids": [case["id"]]}).json()
    sid = session["session_id"]
    assert client.post(f"/api/sessions/{sid}/start", headers=user_headers).status_code == 200

    _wait_for(lambda: any(e["event_type"] == "step_started"
                          for e in client.get(f"/api/sessions/{sid}/events", headers=user_headers).json()),
              timeout=60)
    assert client.post(f"/api/sessions/{sid}/pause", headers=user_headers).status_code == 200
    time.sleep(2.5)  # longer than one 1s wait step, so a step boundary falls inside the pause
    assert client.post(f"/api/sessions/{sid}/resume", headers=user_headers).status_code == 200
    time.sleep(1)  # let the agent observe the resume before the stop arrives
    assert client.post(f"/api/sessions/{sid}/stop", headers=user_headers).status_code == 200

    final = _wait_for(lambda: _session_status(client, user_headers, sid)["status"] in FINAL
                      and _session_status(client, user_headers, sid), timeout=120)
    assert final["status"] == "stopped"
    types = {e["event_type"] for e in client.get(f"/api/sessions/{sid}/events", headers=user_headers).json()}
    assert {"agent_paused", "agent_resumed", "execution_cancelled", "report_generated"} <= types
    reports = client.get(f"/api/reports?project_id={project_id}", headers=user_headers).json()
    assert len(reports) == 1
    assert reports[0]["inconclusive"] == 1  # stopped case is recorded, not passed
    assert reports[0]["passed"] == 0
