"""Test session domain logic: creation, planning helpers and serialization."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.session import TestSession
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.session import SessionResponse
from app.security.url_policy import URLPolicyError, check_url, host_allowed


def _load_json(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def to_response(session: TestSession, report_id: Optional[int] = None) -> SessionResponse:
    return SessionResponse(
        id=session.id,
        session_id=session.session_id,
        project_id=session.project_id,
        created_by_id=session.created_by_id,
        target_url=session.target_url,
        instruction=session.instruction,
        status=session.status,
        execution_status=session.execution_status,
        current_test_case_id=session.current_test_case_id,
        current_step=session.current_step or 0,
        retry_count=session.retry_count or 0,
        token_usage=_load_json(session.token_usage, {}),
        pending_approvals=_load_json(session.pending_approvals, []),
        plan=_load_json(session.plan_json, []),
        plan_source=session.plan_source,
        cancellation_requested=session.cancellation_requested,
        report_id=report_id,
        started_at=session.started_at,
        completed_at=session.completed_at,
        created_at=session.created_at,
        updated_at=session.updated_at,
    )


def resolve_target(project: Project, target_url: Optional[str]) -> str:
    """Return the target URL for a session and enforce the project's domain allowlist."""
    url = str(target_url) if target_url else project.target_url
    if not url:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "No target URL: set one on the project or the session")
    try:
        checked = check_url(url)
    except URLPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    allowed = _load_json(project.allowed_domains, [])
    if not allowed:
        allowed = [checked.host]
    if not host_allowed(checked.host, allowed):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Target host '{checked.host}' is not in this project's allowed domains",
        )
    return checked.url


def allowed_hosts(project: Project, target_url: str) -> List[str]:
    """Domains the session's browser may visit: the project's allowlist, or the target host."""
    allowed = _load_json(project.allowed_domains, [])
    return allowed or [host_of(target_url)]


def resolve_in_scope(project: Project, session_target: str, url: str) -> str:
    """Resolve a URL typed in the workspace URL bar and enforce the session scope.

    A path is resolved against the session target. The result must pass the
    SSRF policy and the project's allowed domains.
    """
    text = url.strip()
    if not text.startswith(("http://", "https://")):
        if "://" in text:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Only http and https URLs are allowed")
        parts = urlsplit(session_target)
        if text.startswith("/"):
            text = f"{parts.scheme}://{parts.netloc}{text}"
        elif "/" in text.split("?")[0] and "." in text.split("/")[0]:
            text = f"{parts.scheme}://{text}"  # "example.com/path" typed without a scheme
        else:
            text = session_target.rstrip("/") + "/" + text
    try:
        checked = check_url(text)
    except URLPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if not host_allowed(checked.host, allowed_hosts(project, session_target)):
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            f"'{checked.host}' is outside this project's allowed domains")
    return checked.url


def create_session(
    db: Session,
    user: User,
    project: Project,
    target_url: Optional[str],
    instruction: Optional[str],
    test_case_ids: List[int],
    plan_source: Optional[str],
) -> TestSession:
    target = resolve_target(project, target_url)
    valid_ids = []
    if test_case_ids:
        rows = db.scalars(
            select(TestCase.id).where(TestCase.project_id == project.id, TestCase.id.in_(test_case_ids))
        ).all()
        missing = set(test_case_ids) - set(rows)
        if missing:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Test cases not in project: {sorted(missing)}")
        # Keep the caller's order.
        valid_ids = [tid for tid in test_case_ids if tid in rows]
    session = TestSession(
        session_id=f"sess-{uuid.uuid4().hex[:16]}",
        project_id=project.id,
        created_by_id=user.id,
        target_url=target,
        instruction=instruction,
        status="ready" if valid_ids else "pending",
        execution_status="idle",
        current_step=0,
        retry_count=0,
        plan_json=json.dumps(valid_ids),
        plan_source=plan_source if valid_ids else None,
        cancellation_requested=False,
        token_usage=json.dumps({"input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": 0.0}),
        pending_approvals=json.dumps([]),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def set_plan(session: TestSession, test_case_ids: List[int], source: str) -> None:
    session.plan_json = json.dumps(test_case_ids)
    session.plan_source = source
    session.status = "ready" if test_case_ids else "pending"


def plan_ids(session: TestSession) -> List[int]:
    return list(_load_json(session.plan_json, []))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""
