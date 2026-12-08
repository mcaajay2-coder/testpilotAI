"""Test case and step schemas."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class StepIn(BaseModel):
    step_number: Optional[int] = Field(default=None, ge=1)
    action_type: str = Field(min_length=1, max_length=100)
    selector: Optional[str] = Field(default=None, max_length=500)
    value: Any = None
    expected_result: Optional[str] = None


class StepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    step_number: int
    action_type: str
    selector: Optional[str] = None
    value: Any = None
    expected_result: Optional[str] = None
    status: str
    actual_result: Optional[str] = None
    execution_duration_ms: Optional[int] = None


class TestCaseCreate(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    preconditions: Optional[str] = None
    test_data: Optional[str] = None
    test_category: str = Field(default="functional", max_length=100)
    priority: str = Field(default="medium", pattern="^(critical|high|medium|low)$")
    expected_result: Optional[str] = None
    test_suite_id: Optional[int] = None
    steps: List[StepIn] = Field(default_factory=list)


class TestCaseUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    preconditions: Optional[str] = None
    test_data: Optional[str] = None
    test_category: Optional[str] = Field(default=None, max_length=100)
    priority: Optional[str] = Field(default=None, pattern="^(critical|high|medium|low)$")
    expected_result: Optional[str] = None
    test_suite_id: Optional[int] = None
    steps: Optional[List[StepIn]] = None


class TestCaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    test_case_id: str
    title: str
    description: Optional[str] = None
    preconditions: Optional[str] = None
    test_data: Optional[str] = None
    test_category: str
    priority: str
    expected_result: Optional[str] = None
    actual_result: Optional[str] = None
    status: str
    execution_duration_ms: Optional[int] = None
    project_id: int
    test_suite_id: Optional[int] = None
    generated_by_ai: bool
    steps: List[StepResponse] = []
    created_at: datetime
    updated_at: datetime
