"""AI planner path, exercised through the real provider and router code.

A local OpenAI-compatible test double stands in for a hosted model. It is only
used by tests: production code paths (provider class, router, validation) are the
same ones a NVIDIA or Groq key would use. Hosted-provider behaviour itself still
needs a live key to verify (see README, "Known limitations").
"""

import functools
import json
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def _plan_content(navigate_to="/", extra_steps=None):
    plan = {
        "test_cases": [
            {
                "title": "Page title is DemoTest",
                "priority": "high",
                "test_category": "functional",
                "steps": [
                    {"action_type": "navigate", "value": navigate_to},
                    {"action_type": "assert_title", "value": "DemoTest",
                     "expected_result": "Title contains DemoTest"},
                    *(extra_steps or []),
                ],
            }
        ]
    }
    return json.dumps(plan)


class _FakeOpenAI(BaseHTTPRequestHandler):
    content = ""
    requests: list = []

    def log_message(self, *args):
        pass

    def _send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            ids = getattr(type(self), "models", None) or ["fake-model-1"]
            self._send({"object": "list", "data": [{"id": i} for i in ids]})
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        type(self).requests.append(body.decode("utf-8", "replace"))
        if self.path.rstrip("/").endswith("/chat/completions"):
            self._send({
                "id": "cmpl-test",
                "object": "chat.completion",
                "model": "fake-model-1",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": type(self).content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
            })
        else:
            self.send_response(404)
            self.end_headers()


@pytest.fixture
def fake_llm():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    handler = type("Handler", (_FakeOpenAI,), {"content": _plan_content(), "requests": []})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield {"base": f"http://127.0.0.1:{port}/v1", "handler": handler}
    server.shutdown()


def _user_and_project(client, target):
    suffix = uuid.uuid4().hex[:6]
    username = f"ai_{suffix}"
    client.post("/api/auth/register", json={"email": f"{username}@example.com", "username": username,
                                            "password": "CorrectHorse9!"})
    token = client.post("/api/auth/login", data={"username": username, "password": "CorrectHorse9!"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    project = client.post("/api/projects", headers=headers,
                          json={"name": "AI", "target_url": target}).json()
    return headers, project


def test_provider_connection_test_uses_the_models_endpoint(client, fake_llm):
    headers, _ = _user_and_project(client, "http://127.0.0.1:9/")
    created = client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
    })
    assert created.status_code == 201, created.text
    result = client.post(f"/api/providers/{created.json()['id']}/test", headers=headers).json()
    assert result["ok"] is True, result
    assert "fake-model-1" in result["models"]


def test_ai_planner_creates_validated_cases_and_records_usage(client, fake_llm):
    headers, project = _user_and_project(client, "http://127.0.0.1:8001/")
    client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
        "model_name": "fake-model-1",
    })
    session = client.post("/api/sessions", headers=headers, json={
        "project_id": project["id"], "instruction": "Check the demo page title",
        "target_url": "http://127.0.0.1:8001/",
    }).json()
    planned = client.post(f"/api/sessions/{session['session_id']}/plan", headers=headers)
    assert planned.status_code == 200, planned.text
    body = planned.json()
    assert body["plan_source"] == "ai"
    assert len(body["plan"]) == 1
    assert body["token_usage"]["total_tokens"] == 30

    cases = client.get(f"/api/test-cases?project_id={project['id']}", headers=headers).json()
    assert cases[0]["generated_by_ai"] is True
    assert [s["action_type"] for s in cases[0]["steps"]] == ["navigate", "assert_title"]


def _events(client, headers, session_id):
    return client.get(f"/api/sessions/{session_id}/events?limit=2000", headers=headers).json()


def test_chat_without_provider_records_the_reason(client):
    headers, project = _user_and_project(client, "http://127.0.0.1:8001/")
    session = client.post("/api/sessions", headers=headers, json={"project_id": project["id"]}).json()
    res = client.post(f"/api/sessions/{session['session_id']}/instruct", headers=headers,
                      json={"message": "Test the login form"})
    assert res.status_code == 503
    types = [e["event_type"] for e in _events(client, headers, session["session_id"])]
    assert types == ["user_message", "agent_message"]
    status = client.get("/api/providers/status", headers=headers).json()
    assert status["configured"] is False


def test_chat_instruction_plans_and_runs_in_the_browser(client, fake_llm, demo_url):
    import time

    headers, project = _user_and_project(client, demo_url)
    client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
    })
    assert client.get("/api/providers/status", headers=headers).json()["configured"] is True
    # The model answers with a fill step that uses the placeholder it was given.
    fake_llm["handler"].content = _plan_content(extra_steps=[
        {"action_type": "fill", "selector": "#loginPassword", "value": "{{SECRET_1}}"},
    ])
    session = client.post("/api/sessions", headers=headers, json={"project_id": project["id"]}).json()
    sid = session["session_id"]
    res = client.post(f"/api/sessions/{sid}/instruct", headers=headers,
                      json={"message": "Check the page title is DemoTest, then log in with password -- hunter2secret"})
    assert res.status_code == 200, res.text
    assert res.json()["plan_source"] == "ai"

    deadline = time.time() + 90
    while time.time() < deadline:
        if client.get(f"/api/sessions/{sid}", headers=headers).json()["status"] in ("completed", "stopped", "failed"):
            break
        time.sleep(0.5)
    final = client.get(f"/api/sessions/{sid}", headers=headers).json()
    assert final["status"] == "completed", final
    events = _events(client, headers, sid)
    types = [e["event_type"] for e in events]
    assert types[:5] == ["user_message", "browser_opened", "agent_message", "plan_generated", "agent_message"]
    assert "assertion_passed" in types and "session_completed" in types

    # The model saw the page and a placeholder, never the password.
    sent = "\n".join(fake_llm["handler"].requests)
    assert "PAGE SNAPSHOT" in sent and "#loginEmail" in sent
    assert "{{SECRET_1}}" in sent and "hunter2secret" not in sent
    # The chat log and the stored instruction are redacted too.
    assert "hunter2secret" not in json.dumps(events)
    assert "hunter2secret" not in (final["instruction"] or "")
    # The placeholder was filled back in locally so the step types the real value.
    case = client.get(f"/api/test-cases?project_id={project['id']}", headers=headers).json()[0]
    assert case["steps"][-1]["value"] == "hunter2secret"

    # The browser stays open for the user after the run.
    assert final["browser_open"] is True
    nav = client.post(f"/api/sessions/{sid}/browser/input", headers=headers,
                      json={"kind": "navigate", "url": "/#register"})
    assert nav.status_code == 200, nav.text
    assert nav.json()["url"].endswith("/#register")
    click = client.post(f"/api/sessions/{sid}/browser/input", headers=headers,
                        json={"kind": "click", "x": 100, "y": 100})
    assert click.status_code == 200, click.text
    outside = client.post(f"/api/sessions/{sid}/browser/input", headers=headers,
                          json={"kind": "navigate", "url": "https://example.com/"})
    assert outside.status_code == 403
    closed = client.post(f"/api/sessions/{sid}/browser/close", headers=headers)
    assert closed.status_code == 200
    assert client.get(f"/api/sessions/{sid}", headers=headers).json()["browser_open"] is False
    fake_llm["handler"].content = _plan_content()


def test_generate_test_cases_from_a_description(client, fake_llm, demo_url):
    headers, project = _user_and_project(client, demo_url)
    client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
    })
    res = client.post("/api/test-cases/generate", headers=headers,
                      json={"project_id": project["id"], "instruction": "Check the page title"})
    assert res.status_code == 201, res.text
    assert [c["generated_by_ai"] for c in res.json()] == [True]
    assert "PAGE SNAPSHOT" in fake_llm["handler"].requests[-1]


def test_provider_test_corrects_a_model_name_missing_its_prefix(client, fake_llm):
    fake_llm["handler"].models = ["vendor/fake-model-1"]
    headers, _ = _user_and_project(client, "http://127.0.0.1:9/")
    created = client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
        "model_name": "fake-model-1",
    }).json()
    result = client.post(f"/api/providers/{created['id']}/test", headers=headers).json()
    assert result["ok"] is True, result
    assert "corrected" in result["detail"]
    listed = client.get("/api/providers", headers=headers).json()
    assert listed[0]["model_name"] == "vendor/fake-model-1"


def test_manual_actions_require_takeover(client, user_headers):
    project = client.post("/api/projects", headers=user_headers,
                          json={"name": "M", "target_url": "http://127.0.0.1:8001/"}).json()
    session = client.post("/api/sessions", headers=user_headers, json={"project_id": project["id"]}).json()
    res = client.post(f"/api/sessions/{session['session_id']}/manual", headers=user_headers,
                      json={"kind": "click", "x": 10, "y": 10})
    assert res.status_code == 409


def test_ai_plan_outside_scope_is_rejected_and_nothing_is_saved(client, fake_llm):
    fake_llm["handler"].content = _plan_content(navigate_to="https://evil.example.net/")
    headers, project = _user_and_project(client, "http://127.0.0.1:8001/")
    client.post("/api/providers", headers=headers, json={
        "name": "Local", "provider_type": "custom", "api_base_url": fake_llm["base"], "api_key": "local-test-key",
    })
    session = client.post("/api/sessions", headers=headers, json={
        "project_id": project["id"], "instruction": "Open an external site",
        "target_url": "http://127.0.0.1:8001/",
    }).json()
    res = client.post(f"/api/sessions/{session['session_id']}/plan", headers=headers)
    assert res.status_code == 502
    assert "outside the session target" in res.json()["detail"]
    assert client.get(f"/api/test-cases?project_id={project['id']}", headers=headers).json() == []
    fake_llm["handler"].content = _plan_content()
