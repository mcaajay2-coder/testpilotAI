"""Screenshot, network log, and console log models."""

from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Screenshot(Base):
    __tablename__ = "screenshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    screenshot_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    test_session_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=True
    )
    test_case_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_cases.id"), nullable=True
    )
    step_execution_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("step_executions.id"), nullable=True
    )
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(50), default="local", nullable=False)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    caption: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_session: Mapped[Optional["TestSession"]] = relationship("TestSession")
    test_case: Mapped[Optional["TestCase"]] = relationship("TestCase")


class NetworkLog(Base):
    __tablename__ = "network_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=False
    )
    request_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    request_headers: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    response_headers: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    request_body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    response_body: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_session: Mapped["TestSession"] = relationship("TestSession")


class ConsoleLog(Base):
    __tablename__ = "console_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    test_session_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_sessions.id"), nullable=False
    )
    log_level: Mapped[str] = mapped_column(String(50), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    line_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    test_session: Mapped["TestSession"] = relationship("TestSession")
