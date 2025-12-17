"""RuntimeOutput model for storing component execution results from NATS stream."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Column, DateTime, Index, JSON, String, Text
from sqlmodel import Field, SQLModel


class RuntimeOutputBase(SQLModel):
    """Base model for runtime output messages from component executions."""
    
    flow_id: str = Field(
        index=True,
        description="Workflow/flow ID"
    )
    run_id: str = Field(
        index=True,
        description="Workflow run identifier (session_id)"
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
    message_id: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True, index=True),
        description="NATS message ID for deduplication"
    )
    subject: str = Field(
        sa_column=Column(String(500), nullable=False),
        description="NATS subject where message was published"
    )
    result: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Component execution result data"
    )
    result_type: str | None = Field(
        default=None,
        sa_column=Column(String(255), nullable=True),
        description="Type of the result (e.g., Message, Data, str)"
    )
    execution_time: float | None = Field(
        default=None,
        description="Component execution time in seconds"
    )
    success: bool = Field(
        default=True,
        description="Whether the component execution was successful"
    )
    error_message: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
        description="Error message if execution failed"
    )
    raw_payload: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Raw NATS message payload for debugging"
    )


class RuntimeOutputTable(RuntimeOutputBase, table=True):  # type: ignore[call-arg]
    """Table model for runtime output messages."""
    
    __tablename__ = "runtime_output"
    __table_args__ = (
        Index("ix_runtime_output_flow_run", "flow_id", "run_id"),
    )
    
    id: UUID = Field(
        default_factory=uuid4,
        primary_key=True,
        description="Primary key"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False, server_default="now()", index=True),
        description="When the message was received and stored"
    )
    
    @classmethod
    def from_nats_message(
        cls,
        flow_id: str,
        run_id: str,
        component_id: str,
        subject: str,
        payload: dict[str, Any],
        component_name: str | None = None,
        component_type: str | None = None,
    ) -> "RuntimeOutputTable":
        """Create a RuntimeOutputTable instance from a NATS message payload.
        
        Args:
            flow_id: Workflow ID
            run_id: Run/session ID
            component_id: Component ID
            subject: NATS subject
            payload: NATS message payload (from executor node)
            component_name: Optional component display name
            component_type: Optional component type/class name
            
        Returns:
            RuntimeOutputTable instance
        """
        message_id = payload.get("message_id")
        result = payload.get("result")
        result_type = payload.get("result_type")
        execution_time = payload.get("execution_time")
        success = payload.get("success", True)
        error_message = payload.get("error") if not success else None
        
        return cls(
            flow_id=flow_id,
            run_id=run_id,
            component_id=component_id,
            component_name=component_name,
            component_type=component_type,
            message_id=message_id,
            subject=subject,
            result=result,
            result_type=result_type,
            execution_time=execution_time,
            success=success,
            error_message=error_message,
            raw_payload=payload,
        )
