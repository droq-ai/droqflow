"""ComponentExecutionStatus model for tracking individual component execution status within a workflow job."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, JSON, String
from sqlmodel import Field, SQLModel


class ComponentExecutionStatusBase(SQLModel):
    """Base model for component execution status tracking."""
    
    execution_id: str = Field(
        index=True,
        foreign_key="workflow_execution.execution_id",
        description="Foreign key to workflow execution (job_id)"
    )
    run_id: str = Field(
        index=True,
        description="Workflow run identifier"
    )
    component_id: str = Field(
        index=True,
        description="Component/node ID in the workflow"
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
    status: str = Field(
        default="PENDING",
        sa_column=Column(String(20)),
        description="Component status: PENDING, RUNNING, COMPLETED, FAILED"
    )
    started_at: datetime | None = Field(
        default=None,
        description="When the component started executing"
    )
    completed_at: datetime | None = Field(
        default=None,
        description="When the component completed (success or failure)"
    )
    error_message: str | None = Field(
        default=None,
        sa_column=Column(String(1000), nullable=True),
        description="Error message if component execution failed"
    )
    output_data: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Component output data if available"
    )


class ComponentExecutionStatusTable(ComponentExecutionStatusBase, table=True):  # type: ignore[call-arg]
    """Table model for component execution status tracking."""
    
    __tablename__ = "component_execution_status"
    
    id: UUID = Field(
        default_factory=uuid4,
        primary_key=True,
        description="Primary key"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="When the record was created"
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="When the record was last updated"
    )
