"""API tests: auth, organization isolation, validation, providers, export."""

import uuid


def _project(client, headers, target="http://127.0.0.1:9/"):
    res = client.post("/api/projects", headers=headers,
                      json={"name": f"P-{uuid.uuid4().hex[:6]}", "target_url": target})
    assert res.status_code == 201, res.text
    return res.json()


def _case(client, headers, project_id, steps=None):
    payload = {
        "project_id": project_id,
        "title": "Heading is visible",
        "priority": "high",
        "steps": steps or [
            {"action_type": "navigate", "value": "/"},
            {"action_type": "assert_visible", "selector": "h1", "expected_result": "heading visible"},
        ],
    }
    res = client.post("/api/test-cases", headers=headers, json=payload)
    return res


def test_register_login_and_me(client):
    name = f"u{uuid.uuid4().hex[:6]}"
    res = client.post("/api/auth/register", json={"email": f"{name}@example.com", "username": name,
                                                  "password": "longenough1"})
    assert res.status_code == 201, res.text
    assert "hashed_password" not in res.json()
    dup = client.post("/api/auth/register", json={"email": f"{name}@example.com", "username": name,
                                                  "password": "longenough1"})
    assert dup.status_code == 409
    bad = client.post("/api/auth/login", data={"username": name, "password": "wrong-password"})
    assert bad.status_code == 401
    ok = client.post("/api/auth/login", data={"username": f"{name}@example.com", "password": "longenough1"})
    assert ok.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok.json()['access_token']}"})
    assert me.json()["username"] == name


def test_protected_routes_require_a_token(client):
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_organization_isolation(client, user_headers):
    other = {}
    name = f"other{uuid.uuid4().hex[:6]}"
    client.post("/api/auth/register", json={"email": f"{name}@example.com", "username": name,
                                            "password": "longenough1"})
    token = client.post("/api/auth/login", data={"username": name, "password": "longenough1"}).json()["access_token"]
    other = {"Authorization": f"Bearer {token}"}

    project = _project(client, user_headers)
    assert client.get(f"/api/projects/{project['id']}", headers=other).status_code == 404
    listed = client.get("/api/projects", headers=other).json()
    assert all(p["id"] != project["id"] for p in listed)


def test_target_url_policy_on_projects(client, user_headers):
    res = client.post("/api/projects", headers=user_headers,
                      json={"name": "bad", "target_url": "http://169.254.169.254/latest/"})
    assert res.status_code == 422
    res = client.post("/api/projects", headers=user_headers,
                      json={"name": "bad", "target_url": "file:///etc/passwd"})
    assert res.status_code == 422


def test_project_default_allowlist_is_target_host(client, user_headers):
    project = _project(client, user_headers, target="http://127.0.0.1:9/")
    assert project["allowed_domains"] == ["127.0.0.1"]


def test_invalid_steps_are_rejected_before_saving(client, user_headers):
    project = _project(client, user_headers)
    res = _case(client, user_headers, project["id"],
                steps=[{"action_type": "delete_everything", "value": None}])
    assert res.status_code == 422
    res = _case(client, user_headers, project["id"],
                steps=[{"action_type": "repeated_click", "selector": "#b", "value": {"interval_ms": 1}}])
    assert res.status_code == 422


def test_test_case_crud_and_export(client, user_headers):
    project = _project(client, user_headers)
    created = _case(client, user_headers, project["id"])
    assert created.status_code == 201, created.text
    case = created.json()
    assert case["test_case_id"] == "TC-001"
    assert [s["action_type"] for s in case["steps"]] == ["navigate", "assert_visible"]

    patched = client.patch(f"/api/test-cases/{case['id']}", headers=user_headers,
                           json={"title": "Renamed", "steps": [{"action_type": "assert_title", "value": "Home"}]})
    assert patched.status_code == 200
    assert patched.json()["title"] == "Renamed"
    assert len(patched.json()["steps"]) == 1

    export = client.post(f"/api/test-cases/{case['id']}/export", headers=user_headers)
    assert export.status_code == 200
    script = export.text
    compile(script, "<export>", "exec")  # generated code must be valid Python
    assert "sync_playwright" in script
    # The patched step is assert_title "Home", so the export must check exactly that.
    assert "check('Home' in page.title()" in script


def test_session_without_plan_cannot_start(client, user_headers):
    project = _project(client, user_headers)
    session = client.post("/api/sessions", headers=user_headers, json={"project_id": project["id"]})
    assert session.status_code == 201, session.text
    start = client.post(f"/api/sessions/{session.json()['session_id']}/start", headers=user_headers)
    assert start.status_code == 422


def test_session_rejects_cases_from_other_projects(client, user_headers):
    p1 = _project(client, user_headers)
    p2 = _project(client, user_headers)
    case = _case(client, user_headers, p2["id"]).json()
    res = client.post("/api/sessions", headers=user_headers,
                      json={"project_id": p1["id"], "test_case_ids": [case["id"]]})
    assert res.status_code == 422


def test_provider_keys_are_encrypted_masked_and_validated(client, user_headers):
    secret = "nvapi-SECRET-VALUE-1234567890"
    res = client.post("/api/providers", headers=user_headers, json={
        "name": "NIM", "provider_type": "nvidia", "api_key": secret,
    })
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["has_api_key"] is True
    assert body["api_key_masked"].endswith("7890")
    assert secret not in res.text
    listing = client.get("/api/providers", headers=user_headers)
    assert secret not in listing.text

    bad = client.post("/api/providers", headers=user_headers, json={
        "name": "Metadata", "provider_type": "custom", "api_base_url": "http://169.254.169.254/v1",
        "api_key": "k",
    })
    assert bad.status_code == 422

    missing_key = client.post("/api/providers", headers=user_headers, json={
        "name": "NoKey", "provider_type": "groq",
    })
    assert missing_key.status_code == 422


def test_provider_connection_test_reports_failure_for_bad_key(client, user_headers):
    res = client.post("/api/providers", headers=user_headers, json={
        "name": "Bad", "provider_type": "groq", "api_key": "gsk_invalid_test_key_000000",
    })
    provider_id = res.json()["id"]
    test = client.post(f"/api/providers/{provider_id}/test", headers=user_headers)
    assert test.status_code == 200
    assert test.json()["ok"] is False  # a rejected or unreachable endpoint must never read as connected


def test_planner_unavailable_without_provider(client, user_headers):
    project = _project(client, user_headers)
    session = client.post("/api/sessions", headers=user_headers, json={
        "project_id": project["id"], "instruction": "Check the login page",
    }).json()
    res = client.post(f"/api/sessions/{session['session_id']}/plan", headers=user_headers)
    assert res.status_code == 503
    assert "No AI provider" in res.json()["detail"] or "provider" in res.json()["detail"].lower()


def test_interleaved_event_writers_never_reuse_a_sequence_number(client, user_headers):
    """Regression: the runner and the API (chat, manual actions) write events for the same
    session. Separate in-memory counters used to collide and fail the run."""
    from app.core.database import SessionLocal
    from app.services.events import load_events, writer_for

    project = _project(client, user_headers)
    session = client.post("/api/sessions", headers=user_headers, json={"project_id": project["id"]}).json()
    db_runner, db_api = SessionLocal(), SessionLocal()
    try:
        runner_writer = writer_for(db_runner, session["id"], session["session_id"])
        api_writer = writer_for(db_api, session["id"], session["session_id"])
        runner_writer.emit("step_started")
        api_writer.emit("manual_action")
        runner_writer.emit("agent_resumed")
        sequence = [e["sequence_number"] for e in load_events(db_api, session["id"], session["session_id"])]
        assert sequence == [1, 2, 3]
    finally:
        db_runner.close()
        db_api.close()


def test_reports_and_bugs_are_empty_for_new_users(client, user_headers):
    assert client.get("/api/reports", headers=user_headers).json() == []
    assert client.get("/api/bugs", headers=user_headers).json() == []
    assert client.get("/api/reports/rpt-missing/download", headers=user_headers).status_code == 404
    assert client.get("/api/reports/rpt-missing/download?format=pdf", headers=user_headers).status_code in (404, 501)
