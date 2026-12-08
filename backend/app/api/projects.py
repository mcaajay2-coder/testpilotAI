"""Project routes (organization-scoped)."""

import json
from typing import List
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.access import get_project
from app.core.database import get_db
from app.core.dependencies import get_current_user, get_org_id
from app.models.project import Project
from app.models.user import User
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate
from app.security.url_policy import URLPolicyError, check_url

router = APIRouter(prefix="/projects", tags=["projects"])


def _domains_to_text(domains: List[str]) -> str:
    cleaned = sorted({d.strip().lower().lstrip(".") for d in domains if d and d.strip()})
    return json.dumps(cleaned)


def _domains_from_text(value: str | None) -> List[str]:
    if not value:
        return []
    try:
        data = json.loads(value)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return [d.strip() for d in value.split(",") if d.strip()]


def to_response(project: Project) -> ProjectResponse:
    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        target_url=project.target_url,
        allowed_domains=_domains_from_text(project.allowed_domains),
        status=project.status,
        organization_id=project.organization_id,
        created_by_id=project.created_by_id,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _validate_target(url: str) -> None:
    try:
        check_url(url)
    except URLPolicyError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


def default_allowed_domains(target_url: str | None, allowed: List[str]) -> List[str]:
    domains = list(allowed)
    if target_url and not domains:
        host = urlsplit(target_url).hostname
        if host:
            domains.append(host)
    return domains


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if payload.target_url:
        _validate_target(payload.target_url)
    domains = default_allowed_domains(payload.target_url, payload.allowed_domains)
    project = Project(
        name=payload.name,
        description=payload.description,
        target_url=payload.target_url,
        allowed_domains=_domains_to_text(domains),
        status="active",
        organization_id=get_org_id(user),
        created_by_id=user.id,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return to_response(project)


@router.get("", response_model=List[ProjectResponse])
def list_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    base = select(Project).where(Project.organization_id == user.organization_id)
    rows = db.scalars(base.order_by(Project.id).offset(skip).limit(limit)).all()
    return [to_response(p) for p in rows]


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project_route(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return to_response(get_project(db, user, project_id))


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project(db, user, project_id)
    data = payload.model_dump(exclude_unset=True)
    if "target_url" in data and data["target_url"]:
        _validate_target(data["target_url"])
    if "allowed_domains" in data:
        data["allowed_domains"] = _domains_to_text(data["allowed_domains"] or [])
    for key, value in data.items():
        setattr(project, key, value)
    db.commit()
    db.refresh(project)
    return to_response(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    project = get_project(db, user, project_id)
    db.delete(project)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/demo-suite", response_model=List[int])
def load_demo_suite_route(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Add the demo-website test cases to this project (safe to call repeatedly)."""
    from app.services.demo import load_demo_suite

    project = get_project(db, user, project_id)
    return [case.id for case in load_demo_suite(db, user, project)]
