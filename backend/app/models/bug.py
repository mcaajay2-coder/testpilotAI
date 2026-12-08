"""Bug report model."""

from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class BugReport(Base):
    __tablename__ = "bug_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    bug_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    severity: Mapped[str] = mapped_column(String(50), default="medium", nullable=False)
    priority: Mapped[str] = mapped_column(String(50), default="medium", nullable=False)
    affected_page_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    environment: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    browser: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    viewport: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    steps_to_reproduce: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_behavior: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actual_behavior: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    screenshot_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    network_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    console_evidence: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    related_test_case_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_cases.id"), nullable=True
    )
    reproduction_status: Mapped[str] = mapped_column(
        String(50), default="unverified", nullable=False
    )
    confidence_level: Mapped[str] = mapped_column(String(50), default="medium", nullable=False)
    suggested_fix: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    bug_type: Mapped[str] = mapped_column(
        String(50), default="confirmed", nullable=False
    )
    project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("projects.id"), nullable=False
    )
    test_session_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=True
    )
    reported_by_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    project: Mapped["Project"] = relationship("Project", back_populates="bug_reports")
    test_session: Mapped[Optional["TestSession"]] = relationship(
        "TestSession", back_populates="bug_reports"
    )
    test_case: Mapped[Optional["TestCase"]] = relationship(
        "TestCase", back_populates="bug_reports"
    )
    reported_by_user: Mapped[Optional["User"]] = relationship(
        "User", back_populates="bug_reports"
    )

    __table_args__ = (
        sa.UniqueConstraint("bug_id", "project_id", name="uq_bug_id_project"),
    )
