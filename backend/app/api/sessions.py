"""Test session routes: create, plan, start, control, live browser, events and artifacts."""

import logging
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.access import get_project, get_session
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.config import ApprovalRequest, ExecutionEvent
from app.models.report import Report
from app.models.session import TestSession
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.session import (
    ApprovalDecision,
    EventResponse,
    SessionControlResponse,
    SessionCreate,
    SessionResponse,
)
from app.security.redaction import mask_secrets, redact_url
from app.browser import explorer
from app.services import ai_planner
from app.services import sessions as session_service
from app.services.events import load_events, writer_for
from app.services.runner import RUNNER

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sessions", tags=["sessions"])


def serialize(db: Session, session: TestSession) -> SessionResponse:
    report_id = db.scalar(
        select(Report.id).where(Report.test_session_id == session.id).order_by(Report.id.desc()).limit(1)
    )
    response = session_service.to_response(session, report_id=report_id)
    pending = db.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.test_session_id == session.id, ApprovalRequest.status == "pending"
        )
    ).all()
    response.pending_approvals = [
        {"request_id": a.request_id, "action_type": a.action_type, "description": a.description}
        for a in pending
    ]
    response.browser_open = RUNNER.is_browser_open(session.session_id)
    return response


def _require_idle(session: TestSession) -> None:
    if RUNNER.is_active(session.session_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Session is already running")


@router.post("", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project(db, user, payload.project_id)
    target = str(payload.target_url) if payload.target_url else None
    session = session_service.create_session(
        db,
        user,
        project=project,
        target_url=target,
        instruction=mask_secrets(payload.instruction),
        test_case_ids=payload.test_case_ids,
        plan_source="manual" if payload.test_case_ids else None,
    )
    if payload.use_ai_planner:
        if not payload.instruction:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "use_ai_planner requires an instruction")
        await _plan(db, user, project, session, payload.instruction)
    return serialize(db, session)


async def _page_context(url: str):
    """Snapshot the start page so the planner sees real fields and buttons. None if unreachable."""
    try:
        return await RUNNER.snapshot_url(url)
    except Exception as exc:
        logger.warning("Could not snapshot %s for planning: %s", redact_url(url), exc)
        return None


async def _plan(db: Session, user: User, project, session: TestSession, instruction: Optional[str] = None) -> None:
    # The stored instruction has typed secrets masked; the caller passes the original when it has it.
    instruction = instruction or session.instruction
    if not instruction:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Planning requires an instruction")
    page_context = await _page_context(session.target_url)
    try:
        case_ids = await ai_planner.plan_test_cases(
            db, user, project, instruction, session.target_url, session.id, page_context=page_context
        )
    except ai_planner.PlannerUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except ai_planner.PlanInvalid as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    session_service.set_plan(session, case_ids, source="ai")
    db.commit()
    db.refresh(session)


@router.get("", response_model=List[SessionResponse])
def list_sessions(
    project_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(TestSession).where(
        TestSession.project.has(organization_id=user.organization_id)
    )
    if project_id is not None:
        stmt = stmt.where(TestSession.project_id == project_id)
    rows = db.scalars(stmt.order_by(TestSession.id.desc()).offset(skip).limit(limit)).all()
    return [serialize(db, s) for s in rows]


@router.get("/{session_id}", response_model=SessionResponse)
def get_session_route(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return serialize(db, get_session(db, user, session_id))


@router.post("/{session_id}/plan", response_model=SessionResponse)
async def generate_plan(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Generate test cases from the session instruction with the configured AI provider."""
    session = get_session(db, user, session_id)
    _require_idle(session)
    await _plan(db, user, session.project, session)
    return serialize(db, session)


@router.post("/{session_id}/plan/clear", response_model=SessionResponse)
async def clear_plan(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Remove all test cases from this session's plan."""
    session = get_session(db, user, session_id)
    _require_idle(session)
    session_service.set_plan(session, [], source="manual")
    db.commit()
    db.refresh(session)
    return serialize(db, session)


@router.post("/{session_id}/start", response_model=SessionControlResponse)
def start_session(
    session_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = get_session(db, user, session_id)
    _require_idle(session)
    if session.status in ("completed", "stopped", "failed") and not session_service.plan_ids(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "Session already finished")
    if not session_service.plan_ids(session):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No test cases in this session. Select test cases or generate a plan first.",
        )
    RUNNER.start(session.session_id)
    session.status = "running"
    session.execution_status = "running"
    db.commit()
    return SessionControlResponse(session_id=session.session_id, status="running",
                                  execution_status="running", message="Session started")


def _control(session_id: str, db: Session, user: User, action, message: str, new_status: str,
             new_execution: str) -> SessionControlResponse:
    session = get_session(db, user, session_id)
    action(session.session_id)
    return SessionControlResponse(session_id=session.session_id, status=new_status,
                                  execution_status=new_execution, message=message)


@router.post("/{session_id}/pause", response_model=SessionControlResponse)
def pause_session(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _control(session_id, db, user, RUNNER.pause, "Pause requested; the agent stops after the current step",
                    "paused", "paused")


@router.post("/{session_id}/resume", response_model=SessionControlResponse)
def resume_session(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _control(session_id, db, user, RUNNER.resume, "Resumed", "running", "running")


@router.post("/{session_id}/stop", response_model=SessionControlResponse)
def stop_session(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _control(session_id, db, user, RUNNER.stop, "Stop requested; a report will be generated",
                    "stopping", "running")


@router.post("/{session_id}/takeover", response_model=SessionControlResponse)
def takeover_session(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _control(session_id, db, user, RUNNER.takeover, "Manual control enabled; agent paused",
                    "takeover", "takeover")


@router.post("/{session_id}/release-control", response_model=SessionControlResponse)
def release_control(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _control(session_id, db, user, RUNNER.release_control, "Control returned to the agent",
                    "running", "running")


@router.post("/{session_id}/approve", response_model=SessionControlResponse)
def approve_action(
    session_id: str,
    payload: ApprovalDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = get_session(db, user, session_id)
    RUNNER.approve(session.session_id, payload.request_id, payload.approve)
    decision = "approved" if payload.approve else "denied"
    return SessionControlResponse(session_id=session.session_id, status="running",
                                  execution_status="running", message=f"Action {decision}")


class InstructRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ManualRequest(BaseModel):
    kind: str = Field(pattern="^(click|type|key)$")
    x: Optional[float] = Field(default=None, ge=0)
    y: Optional[float] = Field(default=None, ge=0)
    text: Optional[str] = Field(default=None, max_length=1000)
    key: Optional[str] = Field(default=None, max_length=50)


class BrowserInput(BaseModel):
    kind: str = Field(pattern="^(click|dblclick|type|key|scroll|navigate|back|forward|reload)$")
    x: Optional[float] = Field(default=None, ge=0, le=10000)
    y: Optional[float] = Field(default=None, ge=0, le=10000)
    dx: Optional[float] = Field(default=None, ge=-10000, le=10000)
    dy: Optional[float] = Field(default=None, ge=-10000, le=10000)
    text: Optional[str] = Field(default=None, max_length=2000)
    # Playwright key names: "Enter", "Backspace", "ArrowLeft", "Control+a", ...
    key: Optional[str] = Field(default=None, max_length=40, pattern=r"^[A-Za-z0-9+\-_ ]+$")
    url: Optional[str] = Field(default=None, max_length=2000)


class BrowserState(BaseModel):
    open: bool
    url: Optional[str] = None
    message: Optional[str] = None


def _audit_input(payload: BrowserInput, url: Optional[str]) -> dict:
    """What is recorded for a user browser action: never the typed text, only its length."""
    detail = {"kind": payload.kind}
    if payload.kind in ("click", "dblclick"):
        detail.update(x=payload.x, y=payload.y)
    if payload.kind == "key":
        detail["key"] = payload.key
    if payload.kind == "type":
        detail["text_length"] = len(payload.text or "")
    if payload.kind in ("navigate", "back", "forward", "reload") and url:
        detail["url"] = redact_url(url)
    return detail


async def _ensure_browser(db: Session, session: TestSession) -> dict:
    if RUNNER.is_browser_open(session.session_id):
        return {"url": None, "warning": None, "opened": False}
    hosts = session_service.allowed_hosts(session.project, session.target_url)
    info = await RUNNER.open_browser(session.session_id, session.id, session.target_url, hosts)
    writer = writer_for(db, session.id, session.session_id)
    writer.emit("browser_opened", {"url": redact_url(info["url"]), "warning": info.get("warning")})
    return {**info, "opened": True}


@router.post("/{session_id}/browser/open", response_model=BrowserState)
async def open_browser(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Open an interactive browser for this session at its target URL. It stays open between runs."""
    session = get_session(db, user, session_id)
    info = await _ensure_browser(db, session)
    return BrowserState(open=True, url=info.get("url"), message=info.get("warning"))


@router.post("/{session_id}/browser/close", response_model=BrowserState)
async def close_browser(session_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    session = get_session(db, user, session_id)
    if RUNNER.is_browser_open(session.session_id):
        await RUNNER.close_browser(session.session_id)
        writer_for(db, session.id, session.session_id).emit("browser_closed", {"reason": "Closed by user"})
    return BrowserState(open=False)


@router.post("/{session_id}/browser/input", response_model=BrowserState)
async def browser_input(
    session_id: str,
    payload: BrowserInput,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Click, type, scroll or navigate in the session's browser.

    Allowed while no run is active, or during manual takeover of a run.
    URL-bar navigation is limited to the project's allowed domains.
    """
    session = get_session(db, user, session_id)
    params = payload.model_dump(exclude={"kind"})
    if payload.kind == "navigate":
        if not payload.url:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "navigate needs a url")
        params["url"] = session_service.resolve_in_scope(session.project, session.target_url, payload.url)
    url = await RUNNER.browser_input(session.session_id, payload.kind, **params)
    writer_for(db, session.id, session.session_id).emit("manual_action", _audit_input(payload, url))
    return BrowserState(open=True, url=redact_url(url))


@router.post("/{session_id}/instruct", response_model=SessionResponse)
async def instruct_session(
    session_id: str,
    payload: InstructRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Chat instruction: look at the page open in the browser, plan test cases, then run them there.

    The browser is opened at the session target if it is not open yet, and it
    stays open afterwards so the user can continue from where the run ended.
    """
    session = get_session(db, user, session_id)
    if RUNNER.is_active(session.session_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Stop the current run before sending a new instruction")
    writer = writer_for(db, session.id, session.session_id)
    # Typed secrets (e.g. "password: x") are never stored or shown; the planner gets placeholders.
    safe_message = mask_secrets(payload.message) or ""
    writer.emit("user_message", {"text": safe_message})
    session.instruction = safe_message
    db.commit()
    sweep = explorer.is_sweep_request(payload.message)
    if not sweep:
        try:
            ai_planner.ensure_available(db, user)
        except ai_planner.PlannerUnavailable as exc:
            writer.emit("agent_message", {"text": str(exc), "error": True})
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    if sweep:
        swept = await _start_sweep(db, user, session, writer)
        if swept is not None:
            return swept
        try:
            ai_planner.ensure_available(db, user)
        except ai_planner.PlannerUnavailable as exc:
            writer.emit("agent_message", {"text": str(exc), "error": True})
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    page_context = None
    try:
        await _ensure_browser(db, session)
        page_context = await RUNNER.page_snapshot(session.session_id)
    except HTTPException:
        raise
    except Exception as exc:  # planning still works without a snapshot, just with guessed selectors
        logger.warning("Page snapshot failed for %s: %s", session.session_id, exc)
    navigation = None
    try:
        navigation = await RUNNER.discover_modules(session.session_id, expand=False)
    except Exception as exc:  # optional context for the planner
        logger.warning("Navigation discovery failed for %s: %s", session.session_id, exc)
    if page_context:
        fields = sum(1 for e in page_context["elements"] if e.get("tag") in ("input", "textarea", "select"))
        writer.emit("agent_message", {
            "text": f"Reading the page at {page_context['url']}: {fields} field(s), "
                    f"{len(page_context['elements']) - fields} button(s)/link(s). Planning the tests…"
        })
    try:
        case_ids = await ai_planner.plan_test_cases(
            db, user, session.project, payload.message, session.target_url, session.id,
            page_context=page_context, navigation=navigation,
        )
    except ai_planner.PlannerUnavailable as exc:
        writer.emit("agent_message", {"text": str(exc), "error": True})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    except ai_planner.PlanInvalid as exc:
        writer.emit("agent_message", {"text": f"The plan was rejected: {exc}", "error": True})
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    # Merge new AI-generated cases with the existing plan so previously selected
    # test cases are not discarded when the user sends a chat instruction.
    existing_ids = session_service.plan_ids(session)
    combined_ids = list(dict.fromkeys(existing_ids + case_ids))  # preserve order, drop duplicates
    session_service.set_plan(session, combined_ids, source="ai")
    db.commit()
    titles = [c.title for c in db.scalars(select(TestCase).where(TestCase.id.in_(combined_ids))).all()]
    writer.emit("plan_generated", {"test_case_ids": combined_ids, "count": len(combined_ids), "titles": titles})
    writer.emit("agent_message", {"text": f"Planned {len(combined_ids)} test case(s) total. They are queued in the session plan — start the run when you're ready."})
    db.commit()
    db.refresh(session)
    return serialize(db, session)


async def _start_sweep(db: Session, user: User, session: TestSession, writer):
    """Module sweep: read the site's real menu in the open browser, make one test case per
    module, and run them. Returns None if no menu was found (the AI planner is used instead)."""
    try:
        await _ensure_browser(db, session)
        writer.emit("agent_message", {"text": "Reading the site's menu (opening collapsed menus to find sub-modules)…"})
        discovery = await RUNNER.discover_modules(session.session_id, expand=True)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Module discovery failed for %s: %s", session.session_id, exc)
        discovery = None
    modules = (discovery or {}).get("modules") or []
    if not modules:
        writer.emit("agent_message", {"text": "I could not find a menu on this page, so I will plan the tests with AI "
                                              "instead. Tip: log in and open the app's main page first."})
        return None
    cases = explorer.build_sweep_cases(discovery)
    case_ids = ai_planner.save_cases(db, user, session.project, cases, session.id, generated_by_ai=False)
    # Merge swept module cases with the existing plan so previously selected
    # test cases are not discarded by a module sweep.
    existing_ids = session_service.plan_ids(session)
    combined_ids = list(dict.fromkeys(existing_ids + case_ids))
    session_service.set_plan(session, combined_ids, source="explorer")
    db.commit()
    names = [m["label"] if not m.get("parent") else f"{m['parent']} › {m['label']}" for m in modules]
    shown = ", ".join(names[:25]) + (f" and {len(names) - 25} more" if len(names) > 25 else "")
    limit_note = ""
    if len(modules) > len(cases):
        limit_note = f" Testing the first {len(cases)} (limit EXPLORE_MAX_MODULES)."
    writer.emit("plan_generated", {"test_case_ids": case_ids, "count": len(case_ids), "titles": [c["title"] for c in cases]})
    writer.emit("agent_message", {"text": (
        f"Found {len(modules)} module(s) in the menu: {shown}.{limit_note} {len(case_ids)} case(s) are queued in the "
        f"session plan — start the run when you're ready. For each module I will open it, click its tabs and safe "
        f"buttons (up to {settings.explore_max_clicks}), and record every HTTP 500 / failed request / error page. "
        "Buttons that could change data (save, delete, submit…) are not clicked."
    )})
    db.commit()
    db.refresh(session)
    return serialize(db, session)


@router.post("/{session_id}/manual", response_model=SessionControlResponse)
async def manual_action(
    session_id: str,
    payload: ManualRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Click, type or press keys in the live browser (older form of /browser/input)."""
    session = get_session(db, user, session_id)
    url = await RUNNER.browser_input(session.session_id, payload.kind, x=payload.x, y=payload.y,
                                     text=payload.text, key=payload.key)
    writer = writer_for(db, session.id, session.session_id)
    detail = {"kind": payload.kind, "x": payload.x, "y": payload.y, "key": payload.key,
              "text_length": len(payload.text or "")}
    writer.emit("manual_action", detail)
    return SessionControlResponse(session_id=session.session_id, status=session.status,
                                  execution_status=session.execution_status, message=f"Done. Now at {redact_url(url)}")


@router.get("/{session_id}/events", response_model=List[EventResponse])
def get_events(
    session_id: str,
    after: int = Query(0, ge=0, description="Return events with sequence_number greater than this"),
    limit: int = Query(500, ge=1, le=2000),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    session = get_session(db, user, session_id)
    return load_events(db, session.id, session.session_id, after=after, limit=limit)


@router.get("/{session_id}/artifacts/{name}")
def get_artifact(
    session_id: str,
    name: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Serve a screenshot from this session's artifact directory only."""
    session = get_session(db, user, session_id)
    base = (Path(settings.artifact_storage_path) / "sessions" / session.session_id).resolve()
    target = (base / name).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Artifact not found")
    return FileResponse(target, media_type="image/png")
