"""Organization-scoped object lookups.

Every lookup filters by the caller's organization. Objects outside the
organization return 404 (not 403) so their existence is not revealed.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.bug import BugReport
from app.models.project import Project
from app.models.report import Report
from app.models.session import TestSession
from app.models.test_case import TestCase
from app.models.user import User


def get_project(db: Session, user: User, project_id: int) -> Project:
    project = db.scalar(
        select(Project).where(
            Project.id == project_id, Project.organization_id == user.organization_id
        )
    )
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def get_test_case(db: Session, user: User, test_case_id: int) -> TestCase:
    case = db.get(TestCase, test_case_id)
    if case is None or case.project.organization_id != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test case not found")
    return case


def get_session(db: Session, user: User, session_id: str) -> TestSession:
    session = db.scalar(select(TestSession).where(TestSession.session_id == session_id))
    if session is None or session.project.organization_id != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found")
    return session


def get_bug(db: Session, user: User, bug_pk: int) -> BugReport:
    bug = db.get(BugReport, bug_pk)
    if bug is None or bug.project.organization_id != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bug not found")
    return bug


def get_report(db: Session, user: User, report_pk: int) -> Report:
    report = db.get(Report, report_pk)
    if report is None or report.project.organization_id != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report
