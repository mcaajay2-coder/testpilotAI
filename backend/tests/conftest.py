"""Shared pytest fixtures.

Environment variables must be set before `app` is imported, because settings are
read at import time. Each test session gets a fresh SQLite database and artifact
directory in a temporary folder.
"""

import functools
import os
import socket
import tempfile
import threading
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="testpilot-tests-"))
DEMO_DIR = Path(__file__).resolve().parents[2] / "demo-website"

os.environ.update(
    {
        "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
        "ENVIRONMENT": "testing",
        "SECRET_KEY": "test-secret-key-for-pytest-only-0123456789",
        "ENCRYPTION_KEY": "test-encryption-key-32-bytes-long-xx",
        "ARTIFACT_STORAGE_PATH": str(_TMP / "artifacts"),
        "BROWSER_HEADLESS": "true",
        "ALLOW_PRIVATE_TARGETS": "true",
        "ACTION_TIMEOUT": "5000",
        "BROWSER_TIMEOUT": "15000",
    }
)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _quiet_handler(directory: str):
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):  # keep test output readable
            pass

    return functools.partial(Handler, directory=directory)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def demo_url():
    """Serve demo-website/ on a free localhost port for the duration of the session."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = ThreadingHTTPServer(("127.0.0.1", port), _quiet_handler(str(DEMO_DIR)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


@pytest.fixture
def user_headers(client):
    """Register a fresh user (own organization) and return auth headers."""
    suffix = uuid.uuid4().hex[:8]
    username = f"tester_{suffix}"
    password = "CorrectHorse9!"
    res = client.post(
        "/api/auth/register",
        json={"email": f"{username}@example.com", "username": username, "password": password},
    )
    assert res.status_code == 201, res.text
    login = client.post("/api/auth/login", data={"username": username, "password": password})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}
