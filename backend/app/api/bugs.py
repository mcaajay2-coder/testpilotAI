"""Bug report routes (organization-scoped)."""

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import get_bug
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.bug import BugReport
from app.models.project import Project
from app.models.user import User
from app.schemas.bug import BugResponse, BugUpdate
from app.services.bugs import bug_to_dict

router = APIRouter(prefix="/bugs", tags=["bugs"])


@router.get("", response_model=List[BugResponse])
def list_bugs(
    project_id: Optional[int] = Query(None),
    severity: Optional[str] = Query(None, pattern="^(critical|high|medium|low)$"),
    bug_type: Optional[str] = Query(None, pattern="^(confirmed_defect|suspected_defect)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(BugReport).join(Project, BugReport.project_id == Project.id).where(
        Project.organization_id == user.organization_id
    )
    if project_id is not None:
        stmt = stmt.where(BugReport.project_id == project_id)
    if severity:
        stmt = stmt.where(BugReport.severity == severity)
    if bug_type:
        stmt = stmt.where(BugReport.bug_type == bug_type)
    rows = db.scalars(stmt.order_by(BugReport.id.desc()).offset(skip).limit(limit)).all()
    return [BugResponse(**bug_to_dict(b)) for b in rows]


@router.get("/{bug_pk}", response_model=BugResponse)
def get_bug_route(bug_pk: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return BugResponse(**bug_to_dict(get_bug(db, user, bug_pk)))


@router.patch("/{bug_pk}", response_model=BugResponse)
def update_bug(
    bug_pk: int,
    payload: BugUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    bug = get_bug(db, user, bug_pk)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(bug, key, value)
    db.commit()
    db.refresh(bug)
    return BugResponse(**bug_to_dict(bug))
