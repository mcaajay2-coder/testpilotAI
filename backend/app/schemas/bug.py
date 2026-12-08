"""Bug report schemas."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class BugResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bug_id: str
    title: str
    description: Optional[str] = None
    severity: str
    priority: str
    affected_page_url: Optional[str] = None
    environment: Optional[str] = None
    browser: Optional[str] = None
    viewport: Optional[str] = None
    steps_to_reproduce: Optional[str] = None
    expected_behavior: Optional[str] = None
    actual_behavior: Optional[str] = None
    screenshot_evidence: List[str] = []
    network_evidence: List[Dict[str, Any]] = []
    console_evidence: List[Dict[str, Any]] = []
    related_test_case_id: Optional[int] = None
    reproduction_status: str
    confidence_level: str
    suggested_fix: Optional[str] = None
    bug_type: str
    project_id: int
    test_session_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class BugUpdate(BaseModel):
    severity: Optional[str] = Field(default=None, pattern="^(critical|high|medium|low)$")
    priority: Optional[str] = Field(default=None, pattern="^(critical|high|medium|low)$")
    reproduction_status: Optional[str] = Field(default=None, max_length=50)
    bug_type: Optional[str] = Field(default=None, max_length=50)
    description: Optional[str] = None
