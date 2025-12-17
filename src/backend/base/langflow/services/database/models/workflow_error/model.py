"""WorkflowError model for storing workflow execution errors for analysis."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


class WorkflowErrorBase(SQLModel):
    """Base model for workflow execution errors."""

    flow_id: str = Field(
        index=True,
        description="Workflow/flow ID"
    )
    run_id: str = Field(
        index=True,
        description="Workflow run identifier (session_id)"
    )
    component_id: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True, index=True),
        description="Component/node ID where error occurred"
    )
    component_name: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
        description="Component display name"
    )
    component_type: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
        description="Component type/class name"
    )
    stream_topic: str | None = Field(
        default=None,
        sa_column=Column(String(500), nullable=True),
        description="NATS stream topic/subject where error occurred"
    )
    error_message: str = Field(
        sa_column=Column(Text, nullable=False),
        description="Error message"
    )
    error_type: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
        description="Error type/class name"
    )
    error_details: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
        description="Additional error details (stack trace, context, etc.)"
    )
    execution_id: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
        description="Workflow execution/job ID"
    )
    retry_count: int = Field(
        default=0,
        description="Number of retries attempted for this error"
    )


class WorkflowErrorTable(WorkflowErrorBase, table=True):  # type: ignore[call-arg]
    """Table model for workflow execution errors."""

    __tablename__ = "workflow_error"
    __table_args__ = (
        Index("ix_workflow_error_flow_run", "flow_id", "run_id"),
        Index("ix_workflow_error_execution", "execution_id"),
    )

    id: UUID = Field(
        default_factory=uuid4,
        primary_key=True,
        description="Primary key"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default="now()", index=True),
        description="When the error occurred"
    )
