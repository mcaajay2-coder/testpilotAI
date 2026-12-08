"""Report routes: list, metadata and download (JSON and HTML)."""

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import get_report
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.project import Project
from app.models.report import Report
from app.models.user import User
from app.schemas.report import ReportResponse

router = APIRouter(prefix="/reports", tags=["reports"])

FORMATS = {"json": "application/json", "html": "text/html"}
UNSUPPORTED = {"pdf": "PDF export is planned for Phase 2 and is not available yet",
               "xlsx": "Excel export is planned for Phase 2 and is not available yet"}


def _by_report_id(db: Session, user: User, report_id: str) -> Report:
    report = db.scalar(select(Report).where(Report.report_id == report_id))
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    if report.project.organization_id != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return report


@router.get("", response_model=List[ReportResponse])
def list_reports(
    project_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(Report).join(Project, Report.project_id == Project.id).where(
        Project.organization_id == user.organization_id
    )
    if project_id is not None:
        stmt = stmt.where(Report.project_id == project_id)
    return db.scalars(stmt.order_by(Report.id.desc()).offset(skip).limit(limit)).all()


@router.get("/{report_id}", response_model=ReportResponse)
def get_report_route(report_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _by_report_id(db, user, report_id)


@router.get("/{report_id}/download")
def download_report(
    report_id: str,
    format: str = Query("html", pattern="^(json|html|pdf|xlsx)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if format in UNSUPPORTED:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, UNSUPPORTED[format])
    report = _by_report_id(db, user, report_id)
    path = Path(report.file_path).with_suffix(f".{format}")
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report file is missing from storage")
    return FileResponse(
        path,
        media_type=FORMATS[format],
        filename=f"{report.report_id}.{format}",
    )
