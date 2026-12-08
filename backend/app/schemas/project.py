"""Project schemas."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    target_url: Optional[str] = Field(default=None, max_length=500)
    allowed_domains: List[str] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    target_url: Optional[str] = Field(default=None, max_length=500)
    allowed_domains: Optional[List[str]] = None
    status: Optional[str] = Field(default=None, pattern="^(active|archived)$")


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None
    target_url: Optional[str] = None
    allowed_domains: List[str] = []
    status: str
    organization_id: int
    created_by_id: int
    created_at: datetime
    updated_at: datetime
