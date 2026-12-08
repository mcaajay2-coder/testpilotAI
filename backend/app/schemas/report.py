"""Report schemas."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict


class ReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    report_id: str
    title: str
    report_type: str
    format: str
    project_id: int
    test_session_id: Optional[int] = None
    executive_summary: Optional[str] = None
    total_test_cases: int
    passed: int
    failed: int
    skipped: int
    blocked: int
    inconclusive: int
    pass_rate: Optional[float] = None
    execution_duration_ms: Optional[int] = None
    created_at: datetime
