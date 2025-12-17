"""WorkflowExecutionTable model for tracking background workflow job executions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, JSON, String
from sqlmodel import Field, SQLModel


class WorkflowExecutionBase(SQLModel):
    """Base model for workflow execution tracking."""
    
    task_id: str = Field(
        index=True,
        description="Celery task/job ID"
    )
    run_id: str = Field(
        index=True,
        description="Workflow run identifier"
    )
    flow_id: UUID = Field(foreign_key="flow.id", index=True)
    user_id: UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(
        default="PENDING",
        sa_column=Column(String(20)),
        description="Job status: PENDING, RUNNING, COMPLETED, FAILED, CANCELLED"
    )
    input_data: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Input data for the workflow execution"
    )
    output_data: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Output data from the workflow execution"
    )
    error_message: str | None = Field(
        default=None,
        sa_column=Column(String(1000), nullable=True),
        description="Error message if execution failed"
    )
    progress: float = Field(
        default=0.0,
        description="Execution progress (0.0 to 1.0)"
    )
    started_at: datetime | None = Field(
        default=None,
        description="When the job started executing"
    )
    completed_at: datetime | None = Field(
        default=None,
        description="When the job completed (success or failure)"
    )


class WorkflowExecutionTable(WorkflowExecutionBase, table=True):  # type: ignore[call-arg]
    """Table model for workflow execution tracking."""
    
    __tablename__ = "workflow_execution"
    execution_id: str = Field(
        primary_key=True,
        description="Primary key - Celery job/task ID"
    )

