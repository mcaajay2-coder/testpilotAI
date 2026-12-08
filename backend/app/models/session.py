"""Browser session and test session models."""

from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class BrowserSession(Base):
    __tablename__ = "browser_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    test_session_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=True
    )
    browser_type: Mapped[str] = mapped_column(String(50), default="chromium", nullable=False)
    viewport_width: Mapped[int] = mapped_column(default=1280, nullable=False)
    viewport_height: Mapped[int] = mapped_column(default=720, nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="initializing", nullable=False)
    vnc_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    novnc_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    streaming_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    worker_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    test_session: Mapped[Optional["TestSession"]] = relationship(
        "TestSession", back_populates="browser_session"
    )


class TestSession(Base):
    __tablename__ = "test_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id"), nullable=False
    )
    created_by_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    target_url: Mapped[str] = mapped_column(String(500), nullable=False)
    instruction: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="pending", nullable=False)
    current_test_case_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_cases.id"), nullable=True
    )
    current_step: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=False)
    execution_status: Mapped[str] = mapped_column(String(50), default="idle", nullable=False)
    retry_count: Mapped[int] = mapped_column(default=0, nullable=False)
    token_usage: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pending_approvals: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # JSON list of test case ids to execute, in order.
    plan_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # JSON summary of the planning step (source: "manual" | "ai" | "demo").
    plan_source: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    cancellation_requested: Mapped[bool] = mapped_column(default=False, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    project: Mapped["Project"] = relationship("Project", back_populates="test_sessions")
    created_by_user: Mapped["User"] = relationship("User", back_populates="test_sessions")
    browser_session: Mapped[Optional["BrowserSession"]] = relationship(
        "BrowserSession", back_populates="test_session", uselist=False
    )
    test_executions: Mapped[list["TestExecution"]] = relationship(
        "TestExecution", back_populates="test_session", cascade="all, delete-orphan"
    )
    agent_actions: Mapped[list["AgentAction"]] = relationship(
        "AgentAction", back_populates="test_session", cascade="all, delete-orphan"
    )
    bug_reports: Mapped[list["BugReport"]] = relationship(
        "BugReport", back_populates="test_session", cascade="all, delete-orphan"
    )
    execution_events: Mapped[list["ExecutionEvent"]] = relationship(
        "ExecutionEvent", back_populates="test_session", cascade="all, delete-orphan"
    )
    approval_requests: Mapped[list["ApprovalRequest"]] = relationship(
        "ApprovalRequest", back_populates="test_session", cascade="all, delete-orphan"
    )
    current_test_case: Mapped[Optional["TestCase"]] = relationship(
        "TestCase", foreign_keys=[current_test_case_id]
    )
