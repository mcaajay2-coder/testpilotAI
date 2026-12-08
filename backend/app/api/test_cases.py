"""Test case routes: CRUD, execution (via a session) and Playwright export."""

import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.access import get_project, get_test_case
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.session import TestSession
from app.models.test_case import TestCase, TestStep
from app.models.user import User
from app.schemas.session import SessionResponse
from app.schemas.test_case import (
    StepIn,
    TestCaseCreate,
    TestCaseResponse,
    TestCaseUpdate,
)
from app.security.redaction import redact_url
from app.services import ai_planner
from app.services import sessions as session_service
from app.services.runner import RUNNER
from app.testing.codegen import export_test_case_script
from app.testing.actions import validate_step

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/test-cases", tags=["test cases"])


def _load_value(raw: Optional[str]) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def step_to_dict(step: TestStep) -> Dict[str, Any]:
    return {
        "id": step.id,
        "step_number": step.step_number,
        "action_type": step.action_type,
        "selector": step.target_selector,
        "value": _load_value(step.target_value),
        "expected_result": step.expected_result,
        "status": step.status,
        "actual_result": step.actual_result,
        "execution_duration_ms": step.execution_duration_ms,
    }


def to_response(case: TestCase) -> TestCaseResponse:
    steps = sorted(case.test_steps, key=lambda s: s.step_number)
    return TestCaseResponse(
        id=case.id,
        test_case_id=case.test_case_id,
        title=case.title,
        description=case.description,
        preconditions=case.preconditions,
        test_data=case.test_data,
        test_category=case.test_category,
        priority=case.priority,
        expected_result=case.expected_result,
        actual_result=case.actual_result,
        status=case.status,
        execution_duration_ms=case.execution_duration_ms,
        project_id=case.project_id,
        test_suite_id=case.test_suite_id,
        generated_by_ai=case.generated_by_ai,
        steps=[step_to_dict(s) for s in steps],
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


def _next_case_id(db: Session, project_id: int) -> str:
    count = db.scalar(select(func.count(TestCase.id)).where(TestCase.project_id == project_id)) or 0
    number = count + 1
    while db.scalar(
        select(TestCase.id).where(
            TestCase.project_id == project_id,
            TestCase.test_case_id == f"TC-{number:03d}",
        )
    ):
        number += 1
    return f"TC-{number:03d}"


def _replace_steps(db: Session, case: TestCase, steps: List[StepIn]) -> None:
    for existing in list(case.test_steps):
        db.delete(existing)
    db.flush()
    for index, step in enumerate(steps, start=1):
        validate_step(step.action_type, step.selector, step.value)
        db.add(
            TestStep(
                test_case_id=case.id,
                step_number=step.step_number or index,
                action_type=step.action_type,
                target_selector=step.selector,
                target_value=json.dumps(step.value) if step.value is not None else None,
                expected_result=step.expected_result,
                status="pending",
            )
        )


@router.post("", response_model=TestCaseResponse, status_code=status.HTTP_201_CREATED)
def create_test_case(
    payload: TestCaseCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project(db, user, payload.project_id)
    try:
        for s in payload.steps:
            validate_step(s.action_type, s.selector, s.value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    case = TestCase(
        test_case_id=_next_case_id(db, project.id),
        title=payload.title,
        description=payload.description,
        preconditions=payload.preconditions,
        test_data=payload.test_data,
        test_category=payload.test_category,
        priority=payload.priority,
        expected_result=payload.expected_result,
        status="pending",
        project_id=project.id,
        test_suite_id=payload.test_suite_id,
        created_by_id=user.id,
        generated_by_ai=False,
    )
    db.add(case)
    db.flush()
    _replace_steps(db, case, payload.steps)
    db.commit()
    db.refresh(case)
    return to_response(case)


class GenerateRequest(BaseModel):
    project_id: int
    instruction: str = Field(min_length=3, max_length=5000)
    # The page where the tests start; defaults to the project's target URL.
    start_url: Optional[str] = Field(default=None, max_length=2000)


@router.post("/generate", response_model=List[TestCaseResponse], status_code=status.HTTP_201_CREATED)
async def generate_test_cases(
    payload: GenerateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Write test cases from a plain-language description.

    The start page is opened in a throwaway browser and its fields and buttons are
    given to the AI planner, so the steps use the page's real selectors. Typed
    secrets reach the model only as placeholders.
    """
    project = get_project(db, user, payload.project_id)
    target = session_service.resolve_target(project, None)
    start = session_service.resolve_in_scope(project, target, payload.start_url) if payload.start_url else target
    page_context = None
    try:
        page_context = await RUNNER.snapshot_url(start)
    except Exception as exc:
        logger.warning("Could not open %s to read the page: %s", redact_url(start), exc)
    try:
        ids = await ai_planner.plan_test_cases(db, user, project, payload.instruction, start, None,
                                               page_context=page_context)
    except ai_planner.PlannerUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except ai_planner.PlanInvalid as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The AI's test cases were rejected: {exc}") from exc
    cases = db.scalars(select(TestCase).where(TestCase.id.in_(ids))).all()
    by_id = {c.id: c for c in cases}
    return [to_response(by_id[i]) for i in ids]


@router.get("", response_model=List[TestCaseResponse])
def list_test_cases(
    project_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(TestCase).join(TestCase.project).where(
        TestCase.project.has(organization_id=user.organization_id)
    )
    if project_id is not None:
        stmt = stmt.where(TestCase.project_id == project_id)
    rows = db.scalars(stmt.order_by(TestCase.id).offset(skip).limit(limit)).all()
    return [to_response(c) for c in rows]


@router.get("/{test_case_id}", response_model=TestCaseResponse)
def get_test_case_route(
    test_case_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return to_response(get_test_case(db, user, test_case_id))


@router.patch("/{test_case_id}", response_model=TestCaseResponse)
def update_test_case(
    test_case_id: int,
    payload: TestCaseUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    case = get_test_case(db, user, test_case_id)
    data = payload.model_dump(exclude_unset=True)
    steps = data.pop("steps", None)
    if steps is not None:
        try:
            for s in steps:
                validate_step(s["action_type"], s.get("selector"), s.get("value"))
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
        _replace_steps(db, case, [StepIn(**s) for s in steps])
    for key, value in data.items():
        setattr(case, key, value)
    db.commit()
    db.refresh(case)
    return to_response(case)


@router.delete("/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_case(
    test_case_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    case = get_test_case(db, user, test_case_id)
    db.delete(case)
    db.commit()
    from fastapi import Response

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{test_case_id}/execute", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def execute_test_case(
    test_case_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Create a session that runs this single test case and start it."""
    case = get_test_case(db, user, test_case_id)
    session = session_service.create_session(
        db,
        user,
        project=case.project,
        target_url=None,
        instruction=f"Execute {case.test_case_id}: {case.title}",
        test_case_ids=[case.id],
        plan_source="manual",
    )
    RUNNER.start(session.session_id)
    db.refresh(session)
    return session_service.to_response(session)


@router.post("/{test_case_id}/export", response_class=PlainTextResponse)
def export_test_case(
    test_case_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Return a standalone Playwright (Python) script for this test case."""
    case = get_test_case(db, user, test_case_id)
    return PlainTextResponse(export_test_case_script(case), media_type="text/x-python")
