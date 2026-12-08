"""Test session schemas."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class SessionCreate(BaseModel):
    project_id: int
    target_url: Optional[HttpUrl] = None
    instruction: Optional[str] = Field(default=None, max_length=5000)
    test_case_ids: List[int] = Field(default_factory=list)
    # When true and an instruction is given, the AI planner creates test cases first.
    use_ai_planner: bool = False


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    project_id: int
    created_by_id: int
    target_url: str
    instruction: Optional[str] = None
    status: str
    execution_status: str
    current_test_case_id: Optional[int] = None
    current_step: int
    retry_count: int
    token_usage: Dict[str, Any] = {}
    pending_approvals: List[Dict[str, Any]] = []
    plan: List[int] = []
    plan_source: Optional[str] = None
    cancellation_requested: bool
    report_id: Optional[int] = None
    # True while the interactive browser for this session is open.
    browser_open: bool = False
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class SessionControlResponse(BaseModel):
    session_id: str
    status: str
    execution_status: str
    message: str


class ApprovalDecision(BaseModel):
    request_id: str
    approve: bool


class EventResponse(BaseModel):
    event_id: str
    session_id: str
    sequence_number: int
    event_type: str
    timestamp: datetime
    payload: Dict[str, Any] = {}
