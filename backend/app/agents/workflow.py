"""LangGraph workflow for one testing session.

Graph:  prepare -> approvals -> run_case (loop over cases) -> review -> finalize -> END
        (review sends cases that could not be checked back to run_case once)

- prepare     opens the isolated browser context and marks the session running
- approvals   asks the user before risky steps (destructive actions, large repeat counts)
- run_case    executes one test case step by step (Observe-Act-Verify per step),
              honouring pause, takeover, stop and the action limit
- review      task monitor (agents/monitor.py): retries cases that could not be
              checked, then reports whether the request was fully covered
- finalize    writes bugs/report, sets the terminal session status

Browser steps are deterministic (see testing/actions.py), so regression runs do
not need an LLM. The AI planner only produces test cases; it never bypasses the
validated action vocabulary.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session
from typing_extensions import TypedDict

from app.agents import monitor
from app.browser.automation import browser_manager
from app.core.config import settings
from app.models.bug import BugReport  # noqa: F401  (ensures mapper registration)
from app.models.execution import AgentAction, Assertion, StepExecution, TestExecution
from app.models.project import Project
from app.models.report import Report
from app.models.session import TestSession
from app.models.test_case import TestCase, TestStep
from app.models.user import User  # noqa: F401
from app.models.config import ApprovalRequest
from app.reports.generator import build_report_data, write_html, write_json
from app.security.redaction import redact_text, redact_url
from app.services.bugs import bug_to_dict, create_bug
from app.services.events import EventWriter
from app.services.frames import stream_frames
from app.testing.actions import (
    BLOCKED,
    FAIL,
    INCONCLUSIVE,
    PASS,
    SKIPPED,
    ExecutionContext,
    StepOutcome,
    execute_step,
    is_assertion,
    requires_approval,
)

logger = logging.getLogger(__name__)


class RunState(TypedDict, total=False):
    session_id: str


@dataclass
class RunControl:
    """Flags written by API threads and read by the run loop."""

    loop: Optional[asyncio.AbstractEventLoop] = None
    paused: bool = False
    takeover: bool = False
    stop_requested: bool = False
    approvals: Dict[str, asyncio.Future] = field(default_factory=dict)


@dataclass
class RunContext:
    session_pk: int
    session_id: str
    project_id: int
    user_id: int
    target_url: str
    case_ids: List[int]
    db: Session
    control: RunControl
    artifact_root: Path
    writer: EventWriter
    index: int = 0
    action_count: int = 0
    skipped: Dict[int, str] = field(default_factory=dict)
    case_results: List[Dict[str, Any]] = field(default_factory=list)
    bugs: List[Dict[str, Any]] = field(default_factory=list)
    exec_ctx: Optional[ExecutionContext] = None
    console_seen: int = 0
    network_seen: int = 0
    stop_reason: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    artifact_dir: Optional[Path] = None
    viewport: Dict[str, int] = field(default_factory=dict)
    frame_task: Optional[asyncio.Task] = None
    # True when the user's interactive browser is open: the run reuses that page
    # (and its live frame stream) and leaves it open afterwards.
    live_browser: bool = False
    # Task monitor (agents/monitor.py): the page the run started on, the first
    # attempt of each retried case, and the final completion review.
    start_url: Optional[str] = None
    retried: Dict[int, Dict[str, Any]] = field(default_factory=dict)
    retrying: Optional[int] = None
    review: Optional[Dict[str, Any]] = None

    # ----- helpers -----

    @property
    def base_url(self) -> str:
        return self.target_url

    def project(self) -> Project:
        return self.db.get(Project, self.project_id)

    def session_row(self) -> TestSession:
        return self.db.get(TestSession, self.session_pk)

    def stop_requested(self) -> bool:
        return self.control.stop_requested

    async def wait_while_paused(self) -> bool:
        """Block while paused or under manual takeover. Returns False if a stop was requested."""
        announced = False
        while (self.control.paused or self.control.takeover) and not self.control.stop_requested:
            if not announced:
                announced = True
                if self.control.takeover:
                    self.writer.emit("manual_control_enabled", {"message": "Manual control enabled; agent paused"})
                else:
                    self.writer.emit("agent_paused", {"message": "Agent paused by user"})
                self._set_execution_status("takeover" if self.control.takeover else "paused")
            await asyncio.sleep(0.25)
        if announced and not self.control.stop_requested:
            self.writer.emit("agent_resumed", {"message": "Agent resumed"})
            self._set_execution_status("running")
        return not self.control.stop_requested

    def _set_execution_status(self, value: str) -> None:
        row = self.session_row()
        row.execution_status = value
        row.status = {"takeover": "takeover", "paused": "paused"}.get(value, "running")
        self.db.commit()

    def has_cases(self) -> bool:
        return bool(self.case_ids)

    def has_more(self) -> bool:
        return self.index < len(self.case_ids) and not self.control.stop_requested

    def total_cases(self) -> int:
        return len(dict.fromkeys(self.case_ids))  # a retried case counts once

    def _artifact_dir(self) -> Path:
        if self.artifact_dir is None:
            path = self.artifact_root / "sessions" / self.session_id
            path.mkdir(parents=True, exist_ok=True)
            self.artifact_dir = path
        return self.artifact_dir


# --------------------------------------------------------------------------- nodes


async def node_prepare(ctx: RunContext) -> None:
    row = ctx.session_row()
    row.status = "running"
    row.execution_status = "running"
    ctx.started_at = datetime.now(timezone.utc)
    row.started_at = ctx.started_at
    row.cancellation_requested = False
    ctx.db.commit()
    ctx.writer.emit(
        "session_started",
        {"target_url": ctx.target_url, "test_cases": len(ctx.case_ids), "instruction": row.instruction},
    )
    ctx.viewport = {"width": settings.browser_viewport_width, "height": settings.browser_viewport_height}
    existing = browser_manager.get(ctx.session_id)
    if existing is not None:
        # Reuse the page the user has open. Logs from manual browsing are not part of this run.
        handle = existing
        handle.console_logs.clear()
        handle.network_logs.clear()
        handle.page_errors.clear()
        ctx.viewport = dict(handle.viewport) or ctx.viewport
    else:
        handle = await browser_manager.open(ctx.session_id, ctx.viewport["width"], ctx.viewport["height"])
    ctx.exec_ctx = ExecutionContext(
        page=handle.page,
        artifact_dir=ctx._artifact_dir(),
        base_url=ctx.target_url,
        network_logs=handle.network_logs,
        console_logs=handle.console_logs,
        page_errors=handle.page_errors,
        handle=handle,
        notify=ctx.writer.emit,
        should_stop=lambda: ctx.control.stop_requested,
    )
    ctx.writer.emit(
        "browser_ready",
        {
            "browser": "chromium",
            "headless": settings.browser_headless,
            "viewport": ctx.viewport,
            "isolated_context": True,
            "reused_live_browser": existing is not None,
        },
    )
    page_url = handle.page.url or ""
    ctx.start_url = page_url if page_url.startswith(("http://", "https://")) else ctx.target_url
    if not ctx.live_browser:
        ctx.frame_task = asyncio.create_task(stream_frames(ctx.session_id, lambda: handle.page))


async def node_approvals(ctx: RunContext) -> None:
    """Ask for approval once per test case that contains risky steps."""
    pending: List[Dict[str, Any]] = []
    for case_id in ctx.case_ids:
        case = ctx.db.get(TestCase, case_id)
        for step in sorted(case.test_steps, key=lambda s: s.step_number):
            value = json.loads(step.target_value) if step.target_value else None
            if requires_approval(step.action_type, value):
                pending.append({"case_id": case_id, "test_case_id": case.test_case_id, "step": step.step_number,
                                "action_type": step.action_type, "value": value})
                break
    for item in pending:
        request_id = f"apr-{uuid.uuid4().hex[:12]}"
        approval = ApprovalRequest(
            request_id=request_id,
            test_session_id=ctx.session_pk,
            action_type=item["action_type"],
            description=f"{item['test_case_id']} step {item['step']}: {item['action_type']} with {item['value']!r}",
            status="pending",
        )
        ctx.db.add(approval)
        ctx.db.commit()
        future = ctx.control.loop.create_future()
        ctx.control.approvals[request_id] = future
        ctx._set_execution_status("awaiting_approval")
        ctx.writer.emit("approval_required", {"request_id": request_id, **{k: v for k, v in item.items() if k != 'case_id'}})
        decision = None
        while decision is None:
            if ctx.control.stop_requested:
                break
            try:
                decision = await asyncio.wait_for(asyncio.shield(future), timeout=0.5)
            except asyncio.TimeoutError:
                continue
        ctx.control.approvals.pop(request_id, None)
        approval.status = "approved" if decision else "denied"
        approval.responded_at = datetime.now(timezone.utc)
        ctx.db.commit()
        if not decision:
            ctx.skipped[item["case_id"]] = f"Approval denied for {item['action_type']}"
        ctx._set_execution_status("running")
        if ctx.control.stop_requested:
            break


async def node_run_case(ctx: RunContext) -> None:
    case_id = ctx.case_ids[ctx.index]
    ctx.index += 1
    case = ctx.db.get(TestCase, case_id)
    total = ctx.total_cases()
    position = ctx.case_ids.index(case_id) + 1
    is_retry = case_id in ctx.retried
    session_row = ctx.session_row()
    session_row.current_test_case_id = case.id
    ctx.db.commit()

    if case_id in ctx.skipped:
        _record_case_skipped(ctx, case, ctx.skipped[case_id])
        return

    ctx.writer.emit(
        "test_case_started",
        {"test_case_id": case.test_case_id, "title": case.title, "index": position, "total": total,
         "retry": is_retry},
    )
    if is_retry and ctx.start_url:
        # A second try starts from the page the run started on, not wherever the first try got stuck.
        try:
            await ctx.exec_ctx.page.goto(ctx.start_url, wait_until="domcontentloaded",
                                         timeout=settings.browser_timeout)
            await ctx.exec_ctx.settle(5000)
        except Exception as exc:
            logger.warning("Could not return to %s before retry: %s", redact_url(ctx.start_url), exc)
    execution = TestExecution(test_session_id=ctx.session_pk, test_case_id=case.id, status="running",
                              started_at=datetime.now(timezone.utc))
    ctx.db.add(execution)
    ctx.db.commit()
    case_start = time.monotonic()
    ctx.exec_ctx.begin_case()
    steps = sorted(case.test_steps, key=lambda s: s.step_number)
    step_results: List[Dict[str, Any]] = []
    abort_reason: Optional[str] = None

    for step in steps:
        step_dict = {
            "step_number": step.step_number,
            "action_type": step.action_type,
            "selector": step.target_selector,
            "value": json.loads(step.target_value) if step.target_value else None,
            "expected_result": step.expected_result,
        }
        if abort_reason or ctx.control.stop_requested:
            step.status = SKIPPED
            step.actual_result = abort_reason or "Stopped before this step"
            step_results.append(_step_record(step_dict, SKIPPED, step.actual_result, [], 0, {}, None))
            continue
        if not await ctx.wait_while_paused():
            abort_reason = "Stopped by user"
            step.status = SKIPPED
            step.actual_result = abort_reason
            step_results.append(_step_record(step_dict, SKIPPED, abort_reason, [], 0, {}, None))
            continue
        if ctx.action_count >= settings.max_actions_per_session:
            # Execution limit: end the session cleanly so the report is still written.
            ctx.stop_reason = f"Action limit of {settings.max_actions_per_session} reached"
            ctx.writer.emit("execution_limit_reached", {"message": ctx.stop_reason})
            ctx.control.stop_requested = True
            abort_reason = ctx.stop_reason
            step.status = SKIPPED
            step.actual_result = abort_reason
            step_results.append(_step_record(step_dict, SKIPPED, abort_reason, [], 0, {}, None))
            continue

        session_row.current_step = step.step_number
        ctx.db.commit()
        ctx.writer.emit(
            "step_started",
            {"test_case_id": case.test_case_id, "step_number": step.step_number,
             "action_type": step.action_type, "selector": step.target_selector,
             "expected_result": step.expected_result},
        )
        outcome = await _run_step_watched(ctx, step_dict)
        ctx.action_count += 1
        assertion = is_assertion(step.action_type)

        if outcome.status in (FAIL, INCONCLUSIVE, BLOCKED) and not outcome.evidence:
            name = await ctx.exec_ctx.screenshot(f"{case.test_case_id}_s{step.step_number}_{outcome.status}")
            outcome.evidence.append(name)
        for name in outcome.evidence:
            ctx.writer.emit("screenshot_captured", {"file": name, "test_case_id": case.test_case_id,
                                                     "step_number": step.step_number})

        step.status = outcome.status
        step.actual_result = outcome.actual
        step.execution_duration_ms = outcome.duration_ms
        record = _step_record(step_dict, outcome.status, outcome.actual, outcome.evidence,
                              outcome.duration_ms, outcome.measured, outcome.error)
        step_results.append(record)

        ctx.writer.emit(
            "action_executed",
            {"test_case_id": case.test_case_id, "step_number": step.step_number,
             "action_type": step.action_type, "status": outcome.status, "actual": outcome.actual,
             "duration_ms": outcome.duration_ms},
        )
        if assertion:
            event = "assertion_passed" if outcome.status == PASS else "assertion_failed"
            ctx.writer.emit(event, {"test_case_id": case.test_case_id, "step_number": step.step_number,
                                    "expected": outcome.expected, "actual": outcome.actual,
                                    "measured": outcome.measured})

        _persist_step(ctx, execution, case, step, outcome, step_dict)
        _emit_browser_observations(ctx, case)

        if outcome.status == FAIL:
            bug = create_bug(
                ctx.db,
                project=ctx.project(),
                session_pk=ctx.session_pk,
                case=case,
                step=step_dict,
                outcome=outcome,
                reported_by_id=ctx.user_id,
                environment=f"{settings.environment} / Chromium {'headless' if settings.browser_headless else 'headed'}",
                browser="Chromium",
                viewport=f"{ctx.viewport.get('width')}x{ctx.viewport.get('height')}",
                screenshots=outcome.evidence,
                console_evidence=[m for m in ctx.exec_ctx.console_logs if m["type"] == "error"],
                network_evidence=_network_evidence(ctx.exec_ctx),
                page_url=ctx.exec_ctx.page.url,
                steps_before=[f"{s['step_number']}. {s['action_type']}" for s in step_results[:-1]],
            )
            bug_dict = bug_to_dict(bug)
            ctx.bugs.append(bug_dict)
            ctx.writer.emit("bug_detected", {"bug_id": bug.bug_id, "title": bug.title,
                                             "severity": bug.severity, "bug_type": bug.bug_type,
                                             "test_case_id": case.test_case_id})
        if outcome.status in (INCONCLUSIVE, BLOCKED) and not assertion:
            abort_reason = f"Not run: step {step.step_number} was {outcome.status}"

    case_status, summary = _case_verdict(step_results, ctx.control.stop_requested)
    duration = int((time.monotonic() - case_start) * 1000)
    case.status = case_status
    case.actual_result = summary
    case.execution_duration_ms = duration
    execution.status = case_status
    execution.completed_at = datetime.now(timezone.utc)
    execution.duration_ms = duration
    ctx.db.commit()

    result = {
        "id": case.id,
        "test_case_id": case.test_case_id,
        "title": case.title,
        "test_category": case.test_category,
        "priority": case.priority,
        "expected_result": case.expected_result,
        "status": case_status,
        "actual_result": summary,
        "duration_ms": duration,
        "steps": step_results,
    }
    ctx.case_results.append(result)
    ctx.writer.emit(
        "test_case_completed",
        {"test_case_id": case.test_case_id, "status": case_status, "actual": summary, "duration_ms": duration},
    )
    ctx.writer.emit(
        "progress_updated",
        {"completed": len(ctx.case_results), "total": total,
         "percent": round(100 * len(ctx.case_results) / total, 1)},
    )


def _step_limit_seconds(step: Dict[str, Any]) -> int:
    """Watchdog time per step: a module visit clicks many controls, other steps are single actions."""
    action = step["action_type"]
    if action == "visit_module":
        return settings.step_watchdog_seconds * 3
    if action == "repeated_click":
        return settings.step_watchdog_seconds * 4
    return settings.step_watchdog_seconds


async def _run_step_watched(ctx: RunContext, step: Dict[str, Any]):
    """Run a step, but never let one stuck page hang the whole task."""
    limit = _step_limit_seconds(step)
    try:
        return await asyncio.wait_for(execute_step(ctx.exec_ctx, step), timeout=limit)
    except asyncio.TimeoutError:
        message = f"Step did not finish within {limit}s (the page seems stuck); the agent moved on"
        ctx.writer.emit("agent_message", {"text": f"Watchdog: step {step['step_number']} ({step['action_type']}) "
                                                  f"took longer than {limit}s, so it was stopped."})
        return StepOutcome(status=INCONCLUSIVE, actual=message, expected=step.get("expected_result"),
                           duration_ms=limit * 1000, error=message)


async def node_review(ctx: RunContext) -> None:
    """Task monitor: retry cases that could not be checked (once), then judge completeness."""
    if not ctx.control.stop_requested:
        again = monitor.retry_candidates(ctx.case_results, set(ctx.retried))
        if again:
            names = ", ".join(f"{r['test_case_id']} {r['title']}" for r in again[:6])
            more = f" and {len(again) - 6} more" if len(again) > 6 else ""
            ctx.writer.emit("agent_message", {"text": (
                f"Checking the work: {len(again)} test case(s) could not be checked ({names}{more}). "
                "Trying them once more from the start page.")})
            for r in again:
                ctx.retried[r["id"]] = r
                ctx.case_results.remove(r)
                ctx.case_ids.append(r["id"])
            return  # the graph goes back to run_case for the retries

    # Cases that never ran (stop, limit or abort before reaching them) are marked skipped.
    ran = {r["id"] for r in ctx.case_results}
    for case_id in dict.fromkeys(ctx.case_ids):
        if case_id not in ran:
            case = ctx.db.get(TestCase, case_id)
            reason = ctx.stop_reason or "Not executed (session ended before this case)"
            _record_case_skipped(ctx, case, reason)

    review = monitor.assess(ctx.case_results, ctx.retried, ctx.control.stop_requested, ctx.stop_reason)
    session_row = ctx.session_row()
    if not ctx.control.stop_requested:
        ai = await monitor.ai_review(ctx.db, ctx.project().organization_id, session_row.instruction or "",
                                     ctx.case_results)
        if ai is not None:
            review["ai"] = ai
            usage = json.loads(session_row.token_usage or "{}")
            usage["total_tokens"] = usage.get("total_tokens", 0) + ai.get("tokens", 0)
            usage["review_calls"] = usage.get("review_calls", 0) + 1
            session_row.token_usage = json.dumps(usage)
            ctx.db.commit()
    ctx.review = review
    ctx.writer.emit("task_review", review)
    ctx.writer.emit("agent_message", {"text": monitor.summary_text(review), "review": True,
                                      "complete": review["complete"]})


def _network_evidence(exec_ctx) -> List[Dict[str, Any]]:
    """Responses for a bug report: this case's errors (4xx/5xx, failed requests) first, then recent ones."""
    case_entries = exec_ctx.network_logs[exec_ctx.case_network_mark:]
    errors = [r for r in case_entries if r["type"] == "failed" or (r["type"] == "response" and r.get("status", 0) >= 400)]
    recent = [r for r in case_entries if r["type"] == "response" and r not in errors][-10:]
    return (errors[:10] + recent)[:20]


def _record_case_skipped(ctx: RunContext, case: TestCase, reason: str) -> None:
    for step in case.test_steps:
        step.status = SKIPPED
        step.actual_result = reason
    case.status = SKIPPED
    case.actual_result = reason
    ctx.db.commit()
    result = {
        "id": case.id, "test_case_id": case.test_case_id, "title": case.title,
        "test_category": case.test_category, "priority": case.priority,
        "expected_result": case.expected_result, "status": SKIPPED,
        "actual_result": reason, "duration_ms": 0, "steps": [],
    }
    ctx.case_results.append(result)
    ctx.writer.emit("test_case_completed", {"test_case_id": case.test_case_id, "status": SKIPPED, "actual": reason})


def _step_record(step: Dict[str, Any], status: str, actual: str, evidence: List[str], duration: int,
                 measured: Dict[str, Any], error: Optional[str]) -> Dict[str, Any]:
    return {
        "step_number": step["step_number"],
        "action_type": step["action_type"],
        "selector": step.get("selector"),
        "expected": step.get("expected_result"),
        "actual": actual,
        "status": status,
        "evidence": evidence,
        "duration_ms": duration,
        "measured": measured,
        "error": error,
    }


def _case_verdict(step_results: List[Dict[str, Any]], stopped: bool) -> tuple[str, str]:
    statuses = [s["status"] for s in step_results]
    assertion_steps = [s for s in step_results if is_assertion(s["action_type"]) and s["status"] != SKIPPED]
    failed = [s for s in step_results if s["status"] == FAIL]
    if failed:
        first = failed[0]
        return FAIL, f"{len(failed)} failed check(s). First: step {first['step_number']}: {first['actual']}"
    if stopped:
        return INCONCLUSIVE, "Stopped by user before the case completed"
    if BLOCKED in statuses:
        blocked = next(s for s in step_results if s["status"] == BLOCKED)
        return BLOCKED, f"Blocked at step {blocked['step_number']}: {blocked['actual']}"
    if INCONCLUSIVE in statuses:
        inc = next(s for s in step_results if s["status"] == INCONCLUSIVE)
        return INCONCLUSIVE, f"Could not verify at step {inc['step_number']}: {inc['actual']}"
    if not assertion_steps:
        return INCONCLUSIVE, "No assertions were executed, so nothing was verified"
    passed = sum(1 for s in assertion_steps if s["status"] == PASS)
    visits = [s for s in step_results if s["action_type"] == "visit_module" and s["status"] == PASS]
    if visits:  # a module check: say what was opened and clicked, not just "1 assertion passed"
        return PASS, " ".join(s["actual"] for s in visits)
    return PASS, f"All {passed} assertion(s) passed"


def _persist_step(ctx: RunContext, execution: TestExecution, case: TestCase, step: TestStep,
                  outcome, step_dict: Dict[str, Any]) -> None:
    safe_value = redact_text(json.dumps(step_dict.get("value"), default=str)) if step_dict.get("value") is not None else None
    if step.action_type == "fill" and isinstance(step_dict.get("value"), str):
        input_type = outcome.measured.get("input_type")
        if input_type == "password":
            safe_value = '"[REDACTED]"'
    step_row = StepExecution(
        test_execution_id=execution.id,
        test_case_id=case.id,
        step_number=step.step_number,
        action_type=step.action_type,
        target_selector=step.target_selector,
        target_value=safe_value,
        status=outcome.status,
        actual_result=outcome.actual,
        error_message=outcome.error,
        evidence_references=json.dumps(outcome.evidence),
        duration_ms=outcome.duration_ms,
    )
    ctx.db.add(step_row)
    ctx.db.add(AgentAction(
        test_session_id=ctx.session_pk,
        action_type=step.action_type,
        target_selector=step.target_selector,
        target_value=safe_value,
        status=outcome.status,
        result_summary=outcome.actual[:1000],
        evidence_references=json.dumps(outcome.evidence),
        duration_ms=outcome.duration_ms,
    ))
    if is_assertion(step.action_type):
        ctx.db.add(Assertion(
            test_execution_id=execution.id,
            assertion_type=step.action_type,
            expected_value=redact_text(json.dumps(step_dict.get("value"), default=str)),
            actual_value=outcome.actual[:2000],
            status=outcome.status,
            details=json.dumps(outcome.measured, default=str)[:4000],
            evidence_references=json.dumps(outcome.evidence),
        ))
    ctx.db.commit()


def _emit_browser_observations(ctx: RunContext, case: TestCase) -> None:
    """Emit console and network events that appeared since the last step."""
    console = ctx.exec_ctx.console_logs
    for entry in console[ctx.console_seen:]:
        if entry["type"] == "error":
            ctx.writer.emit("console_error", {"test_case_id": case.test_case_id, "text": entry["text"][:500]})
    ctx.console_seen = len(console)
    network = ctx.exec_ctx.network_logs
    for entry in network[ctx.network_seen:]:
        if entry["type"] == "response" and entry.get("status", 0) >= 400:
            ctx.writer.emit("network_error", {"test_case_id": case.test_case_id, "method": entry.get("method"),
                                              "url": entry["url"], "status": entry["status"]})
    ctx.network_seen = len(network)


async def node_finalize(ctx: RunContext) -> None:
    if ctx.frame_task is not None:
        ctx.frame_task.cancel()
    session_row = ctx.session_row()
    project = ctx.project()
    ctx.completed_at = datetime.now(timezone.utc)

    # Cases that never ran (stop, limit or abort before reaching them) are marked skipped.
    ran = {r["id"] for r in ctx.case_results}
    for case_id in dict.fromkeys(ctx.case_ids):
        if case_id not in ran:
            case = ctx.db.get(TestCase, case_id)
            reason = ctx.stop_reason or "Not executed (session ended before this case)"
            _record_case_skipped(ctx, case, reason)

    report_id = f"rpt-{uuid.uuid4().hex[:12]}"
    counts = {"PASS": 0, "FAIL": 0, "SKIPPED": 0, "BLOCKED": 0, "INCONCLUSIVE": 0}
    for r in ctx.case_results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    data = build_report_data(
        report_id=report_id,
        project={"id": project.id, "name": project.name, "target_url": project.target_url},
        session={"session_id": ctx.session_id, "target_url": ctx.target_url,
                 "instruction": session_row.instruction, "status": session_row.status},
        cases=ctx.case_results,
        bugs=ctx.bugs,
        environment={"browser": "Chromium", "headless": settings.browser_headless,
                     "viewport": ctx.viewport, "app_environment": settings.environment},
        started_at=ctx.started_at,
        completed_at=ctx.completed_at,
    )
    if ctx.review is not None:
        data["completion_review"] = ctx.review
    report_dir = ctx.artifact_root / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    base = report_dir / report_id
    write_json(data, base)
    write_html(data, base, ctx._artifact_dir())
    report = Report(
        report_id=report_id,
        title=data["title"],
        report_type="execution",
        format="json+html",
        project_id=project.id,
        test_session_id=ctx.session_pk,
        file_path=str(base),
        download_url=f"/api/reports/{report_id}/download",
        executive_summary=data["executive_summary"],
        total_test_cases=data["totals"]["total_test_cases"],
        passed=counts["PASS"],
        failed=counts["FAIL"],
        skipped=counts["SKIPPED"],
        blocked=counts["BLOCKED"],
        inconclusive=counts["INCONCLUSIVE"],
        pass_rate=data["totals"]["pass_rate"],
        execution_duration_ms=data["execution"]["duration_ms"],
    )
    ctx.db.add(report)
    ctx.db.commit()
    ctx.db.refresh(report)
    ctx.writer.emit("report_generated", {"report_id": report_id, "report_pk": report.id,
                                         "pass_rate": data["totals"]["pass_rate"],
                                         "bugs": len(ctx.bugs)})

    if ctx.control.stop_requested:
        final_status = "stopped"
        ctx.writer.emit("execution_cancelled", {"message": ctx.stop_reason or "Stopped by user",
                                                "completed_cases": len(ctx.case_results)})
    else:
        final_status = "completed"
        ctx.writer.emit("session_completed", {"completed_cases": len(ctx.case_results),
                                              "passed": counts["PASS"], "failed": counts["FAIL"]})

    session_row.status = final_status
    session_row.execution_status = "finished"
    session_row.completed_at = ctx.completed_at
    session_row.cancellation_requested = ctx.control.stop_requested
    session_row.current_test_case_id = None
    ctx.db.commit()


# ----------------------------------------------------------------------- graph


def build_graph(ctx: RunContext):
    async def prepare(_: RunState) -> Dict[str, Any]:
        await node_prepare(ctx)
        return {}

    async def approvals(_: RunState) -> Dict[str, Any]:
        await node_approvals(ctx)
        return {}

    async def run_case(_: RunState) -> Dict[str, Any]:
        await node_run_case(ctx)
        return {}

    async def review(_: RunState) -> Dict[str, Any]:
        await node_review(ctx)
        return {}

    async def finalize(_: RunState) -> Dict[str, Any]:
        await node_finalize(ctx)
        return {}

    graph = StateGraph(RunState)
    graph.add_node("prepare", prepare)
    graph.add_node("approvals", approvals)
    graph.add_node("run_case", run_case)
    graph.add_node("review", review)
    graph.add_node("finalize", finalize)
    graph.set_entry_point("prepare")
    graph.add_edge("prepare", "approvals")
    graph.add_conditional_edges(
        "approvals",
        lambda _: "run_case" if ctx.has_cases() and not ctx.control.stop_requested else "review",
        {"run_case": "run_case", "review": "review"},
    )
    graph.add_conditional_edges(
        "run_case",
        lambda _: "run_case" if ctx.has_more() else "review",
        {"run_case": "run_case", "review": "review"},
    )
    graph.add_conditional_edges(
        "review",
        lambda _: "run_case" if ctx.has_more() else "finalize",
        {"run_case": "run_case", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)
    return graph.compile()
