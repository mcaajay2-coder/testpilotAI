"""Load the bundled demo-website test suite into a project (idempotent)."""

from __future__ import annotations

import json
from typing import List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.test_case import TestCase, TestStep, TestSuite
from app.models.user import User
from app.testing.demo_suite import DEMO_CASES, DEMO_SUITE_NAME


def load_demo_suite(db: Session, user: User, project: Project) -> List[TestCase]:
    suite = db.scalar(
        select(TestSuite).where(TestSuite.project_id == project.id, TestSuite.name == DEMO_SUITE_NAME)
    )
    if suite is None:
        suite = TestSuite(
            name=DEMO_SUITE_NAME,
            description="Cases for demo-website/index.html. Defect cases are expected to FAIL.",
            project_id=project.id,
            created_by_id=user.id,
            status="active",
        )
        db.add(suite)
        db.flush()

    created: List[TestCase] = []
    for spec in DEMO_CASES:
        existing = db.scalar(
            select(TestCase).where(TestCase.project_id == project.id, TestCase.title == spec["title"])
        )
        if existing is not None:
            created.append(existing)
            continue
        count = db.scalar(select(func.count(TestCase.id)).where(TestCase.project_id == project.id)) or 0
        case = TestCase(
            test_case_id=f"TC-{count + 1:03d}",
            title=spec["title"],
            description=spec["description"],
            test_category=spec["category"],
            priority=spec["priority"],
            expected_result=spec["expected_result"],
            status="pending",
            project_id=project.id,
            test_suite_id=suite.id,
            created_by_id=user.id,
            generated_by_ai=False,
        )
        db.add(case)
        db.flush()
        for number, step in enumerate(spec["steps"], start=1):
            db.add(TestStep(
                test_case_id=case.id,
                step_number=number,
                action_type=step["action_type"],
                target_selector=step.get("selector"),
                target_value=json.dumps(step.get("value")) if step.get("value") is not None else None,
                expected_result=step.get("expected_result"),
                status="pending",
            ))
        created.append(case)
    db.commit()
    return created
