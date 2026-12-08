"""Test execution, step execution, assertion, and agent action models."""

from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class TestExecution(Base):
    __tablename__ = "test_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=False
    )
    test_case_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_cases.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_session: Mapped["TestSession"] = relationship("TestSession", back_populates="test_executions")
    test_case: Mapped["TestCase"] = relationship("TestCase", back_populates="test_executions")
    step_executions: Mapped[list["StepExecution"]] = relationship(
        "StepExecution", back_populates="test_execution", cascade="all, delete-orphan"
    )
    assertions: Mapped[list["Assertion"]] = relationship(
        "Assertion", back_populates="test_execution", cascade="all, delete-orphan"
    )


class StepExecution(Base):
    __tablename__ = "step_executions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_execution_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_executions.id"), nullable=False
    )
    test_case_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_cases.id"), nullable=False
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_selector: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    target_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    actual_result: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_execution: Mapped["TestExecution"] = relationship(
        "TestExecution", back_populates="step_executions"
    )
    test_case: Mapped["TestCase"] = relationship("TestCase", back_populates="step_executions")


class Assertion(Base):
    __tablename__ = "assertions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_execution_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_executions.id"), nullable=False
    )
    assertion_type: Mapped[str] = mapped_column(String(100), nullable=False)
    expected_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_execution: Mapped["TestExecution"] = relationship(
        "TestExecution", back_populates="assertions"
    )


class AgentAction(Base):
    __tablename__ = "agent_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=False
    )
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    target_selector: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    target_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    result_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_session: Mapped["TestSession"] = relationship(
        "TestSession", back_populates="agent_actions"
    )
