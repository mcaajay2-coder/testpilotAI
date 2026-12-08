"""Module sweep: "check every module for error 500" on a small ERP-like site.

The site (tests/sites/erp) has a sidebar with collapsed sub-menus, hash routes,
tabs that load data, a link that opens a new tab, and two endpoints that return
HTTP 500: one when a page opens, one only after a tab is clicked. Its Delete,
Save and Logout controls must never be used by the explorer.
"""

import functools
import json
import socket
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.browser import explorer

SITE_DIR = Path(__file__).parent / "sites" / "erp"
FAILING = {"/api/students/attendance", "/api/fees/reports/monthly"}
FORBIDDEN = {"/api/delete", "/api/save", "/api/logout"}


@pytest.fixture
def erp_site():
    hits = []

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _api(self):
            path = self.path.split("?")[0]
            hits.append(path)
            status = 500 if path in FAILING else 200
            body = json.dumps({"text": f"data for {path}"} if status == 200 else {"error": "boom"}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/"):
                return self._api()
            return super().do_GET()

        def do_POST(self):
            return self._api()

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(SITE_DIR)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{port}/", "hits": hits}
    server.shutdown()


def test_sweep_intent_and_button_safety():
    assert explorer.is_sweep_request("check all the modules each and every sub modules ... which ocuring error code 500")
    assert explorer.is_sweep_request("test every page for server errors")
    assert explorer.is_sweep_request("find any 500 errors")
    assert not explorer.is_sweep_request("log in with the demo user and check the dashboard title")
    assert explorer.safe_to_click("Monthly", "tab")
    assert explorer.safe_to_click("Search", "button", "submit")
    for label in ("Delete All", "Save", "Logout", "Submit", "Pay now", "Approve"):
        assert not explorer.safe_to_click(label, "button"), label


def _login(client):
    suffix = uuid.uuid4().hex[:6]
    username = f"sweep_{suffix}"
    client.post("/api/auth/register", json={"email": f"{username}@example.com", "username": username,
                                            "password": "CorrectHorse9!"})
    token = client.post("/api/auth/login", data={"username": username, "password": "CorrectHorse9!"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_module_sweep_finds_server_errors_and_never_clicks_unsafe_buttons(client, erp_site):
    headers = _login(client)  # no AI provider: the sweep does not need one
    project = client.post("/api/projects", headers=headers, json={"name": "ERP", "target_url": erp_site["url"]}).json()
    session = client.post("/api/sessions", headers=headers, json={"project_id": project["id"]}).json()
    sid = session["session_id"]

    res = client.post(f"/api/sessions/{sid}/instruct", headers=headers,
                      json={"message": "check all the modules and sub modules for error code 500"})
    assert res.status_code == 200, res.text
    assert res.json()["plan_source"] == "explorer"

    deadline = time.time() + 150
    while time.time() < deadline:
        if client.get(f"/api/sessions/{sid}", headers=headers).json()["status"] in ("completed", "stopped", "failed"):
            break
        time.sleep(0.5)
    final = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert final["status"] == "completed", final

    cases = {c["title"].split(":")[0]: c for c in
             client.get(f"/api/test-cases?project_id={project['id']}", headers=headers).json()}
    # Real menu items, including sub-modules from collapsed menus; no logout, no other sites.
    assert set(cases) == {"Dashboard", "Students › Student List", "Students › Attendance",
                          "Fees › Fee Collection", "Fees › Fee Reports", "Library"}, set(cases)
    status = {name: c["status"] for name, c in cases.items()}
    assert status["Students › Attendance"] == "FAIL"  # 500 as soon as the page opens
    assert status["Fees › Fee Reports"] == "FAIL"  # 500 only after clicking the Monthly tab
    for name in ("Dashboard", "Students › Student List", "Fees › Fee Collection", "Library"):
        assert status[name] == "PASS", (name, cases[name]["actual_result"])
    reports = cases["Fees › Fee Reports"]["actual_result"]
    assert "/api/fees/reports/monthly" in reports and "HTTP 500" in reports and "Monthly" in reports, reports

    hits = erp_site["hits"]
    assert "/api/fees/reports/daily" in hits  # tabs were clicked
    assert "/api/catalogue" in hits  # the link that opens a new tab was followed
    assert not FORBIDDEN & set(hits), [h for h in hits if h in FORBIDDEN]

    events = client.get(f"/api/sessions/{sid}/events?limit=2000", headers=headers).json()
    texts = [e["payload"].get("text", "") for e in events if e["event_type"] == "agent_message"]
    assert any(t.startswith("Found 6 module(s)") for t in texts), texts
    assert any("Problem in" in t and "/api/students/attendance" in t for t in texts), texts
    bugs = [e for e in events if e["event_type"] == "bug_detected"]
    assert len(bugs) == 2
    # Task monitor: every module opened, so the task is reported complete (failures still count as checked).
    final = next(t for t in texts if t.startswith("Task complete"))
    assert "all 6 test case(s)" in final and "Modules: 6 of 6 opened." in final, final
