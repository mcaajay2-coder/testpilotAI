"""Bug report creation from failed assertions.

Bug types follow the requirements:
- confirmed_defect   a deterministic assertion failed on measured values
- suspected_defect   evidence is suggestive but not conclusive (e.g. UI-level
                     duplicate submissions without backend record verification)
Environmental failures (timeouts, unreachable hosts) are never bugs; they are
recorded as INCONCLUSIVE steps instead.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.bug import BugReport
from app.models.project import Project
from app.models.test_case import TestCase
from app.testing.actions import StepOutcome

SUGGESTED_FIX = {
    "assert_alignment": "Check the CSS margin, padding or flex/grid settings on the misaligned element(s) against the design.",
    "assert_valid": "Add type/pattern validation for this input and make the form submit path respect it.",
    "assert_hidden": "Prevent the success path from running when required input is missing; validate before showing success.",
    "repeated_click": "Disable the submit control while a request is in flight and ignore duplicate submissions server-side.",
    "assert_visible": "Fix the broken navigation target or add the missing section/anchor.",
    "assert_no_console_errors": "Fix the JavaScript error logged on load (see console evidence).",
    "assert_no_server_errors": "Check the server logs for the failing endpoint(s) listed in the network evidence; an HTTP 5xx means an unhandled server-side error.",
    "assert_network": "Investigate the failing API endpoint (see network evidence) and its error handling.",
    "assert_no_horizontal_overflow": "Constrain the wide element with max-width or responsive CSS for narrow viewports.",
    "assert_labelled": "Associate a <label> (or aria-label) with the form control for assistive technology.",
}


def _severity(priority: str) -> str:
    return priority if priority in ("critical", "high", "medium", "low") else "medium"


def _next_bug_id(db: Session, project_id: int) -> str:
    count = db.scalar(select(func.count(BugReport.id)).where(BugReport.project_id == project_id)) or 0
    return f"BUG-{count + 1:04d}"


def create_bug(
    db: Session,
    *,
    project: Project,
    session_pk: int,
    case: TestCase,
    step: Dict[str, Any],
    outcome: StepOutcome,
    reported_by_id: Optional[int],
    environment: str,
    browser: str,
    viewport: str,
    screenshots: List[str],
    console_evidence: List[Dict[str, Any]],
    network_evidence: List[Dict[str, Any]],
    page_url: str,
    steps_before: List[str],
) -> BugReport:
    action = step["action_type"]
    is_duplicate_check = action == "repeated_click"
    bug_type = "suspected_defect" if is_duplicate_check else "confirmed_defect"
    confidence = "medium" if is_duplicate_check else "high"
    repro_steps = list(steps_before) + [f"{step['step_number']}. {action}" + (f" on {step['selector']}" if step.get("selector") else "")]
    title = f"{case.test_case_id}: {case.title}"
    bug = BugReport(
        bug_id=_next_bug_id(db, project.id),
        title=title[:255],
        description=(
            f"Step {step['step_number']} ({action}) failed in test {case.test_case_id}. "
            f"Measured: {outcome.actual}"
        ),
        severity=_severity(case.priority),
        priority=case.priority,
        affected_page_url=page_url[:500],
        environment=environment[:100],
        browser=browser[:100],
        viewport=viewport[:50],
        steps_to_reproduce="\n".join(repro_steps),
        expected_behavior=step.get("expected_result") or case.expected_result or "",
        actual_behavior=outcome.actual,
        screenshot_evidence=json.dumps(screenshots),
        network_evidence=json.dumps(network_evidence[-20:]),
        console_evidence=json.dumps(console_evidence[-20:]),
        related_test_case_id=case.id,
        reproduction_status="reproduced_in_run",
        confidence_level=confidence,
        suggested_fix=SUGGESTED_FIX.get(action, "Investigate the behaviour recorded in the evidence."),
        bug_type=bug_type,
        project_id=project.id,
        test_session_id=session_pk,
        reported_by_id=reported_by_id,
    )
    db.add(bug)
    db.commit()
    db.refresh(bug)
    return bug


def bug_to_dict(bug: BugReport) -> Dict[str, Any]:
    return {
        "id": bug.id,
        "bug_id": bug.bug_id,
        "title": bug.title,
        "description": bug.description,
        "severity": bug.severity,
        "priority": bug.priority,
        "affected_page_url": bug.affected_page_url,
        "environment": bug.environment,
        "browser": bug.browser,
        "viewport": bug.viewport,
        "steps_to_reproduce": bug.steps_to_reproduce,
        "expected_behavior": bug.expected_behavior,
        "actual_behavior": bug.actual_behavior,
        "screenshot_evidence": json.loads(bug.screenshot_evidence or "[]"),
        "network_evidence": json.loads(bug.network_evidence or "[]"),
        "console_evidence": json.loads(bug.console_evidence or "[]"),
        "related_test_case_id": bug.related_test_case_id,
        "reproduction_status": bug.reproduction_status,
        "confidence_level": bug.confidence_level,
        "suggested_fix": bug.suggested_fix,
        "bug_type": bug.bug_type,
        "project_id": bug.project_id,
        "test_session_id": bug.test_session_id,
        "created_at": bug.created_at,
        "updated_at": bug.updated_at,
    }
