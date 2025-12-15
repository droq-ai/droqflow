"""Droq Deployment Log database model."""

from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional
from uuid import UUID, uuid4

from sqlalchemy import Enum as SQLEnum
from sqlalchemy import Text, Index
from sqlmodel import JSON, Column, Field, Relationship, SQLModel

from langflow.schema.serialize import UUIDstr

if TYPE_CHECKING:
    from langflow.services.database.models.droq_deployment.model import DroqDeployment
    from langflow.services.database.models.flow.model import Flow


class LogLevelEnum(str, Enum):
    """Log level enumeration."""
    
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    DEBUG = "DEBUG"


class DeploymentStageEnum(str, Enum):
    """Deployment stage enumeration."""
    
    VALIDATING = "VALIDATING"
    BUILDING = "BUILDING"
    DEPLOYING = "DEPLOYING"
    RUNNING = "RUNNING"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


class DroqDeploymentLogBase(SQLModel):
    """Base model for Droq deployment log with shared fields."""
    
    deployment_id: UUID = Field(foreign_key="droq_deployment.id", index=True)
    workflow_id: UUID = Field(foreign_key="flow.id", index=True)
    log_level: LogLevelEnum = Field(
        default=LogLevelEnum.INFO,
        sa_column=Column(
            SQLEnum(
                LogLevelEnum,
                name="log_level_enum",
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=False,
        ),
    )
    stage: DeploymentStageEnum = Field(
        default=DeploymentStageEnum.VALIDATING,
        sa_column=Column(
            SQLEnum(
                DeploymentStageEnum,
                name="deployment_stage_enum",
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=False,
        ),
    )
    message: str = Field(sa_column=Column(Text, nullable=False), description="Log message content")
    details: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Additional structured data",
    )
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        index=True,
        description="Log timestamp",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DroqDeploymentLog(DroqDeploymentLogBase, table=True):  # type: ignore[call-arg]
    """Droq deployment log database table."""
    
    __tablename__ = "droq_deployment_log"
    
    id: UUIDstr = Field(default_factory=uuid4, primary_key=True)
    
    # Relationships
    deployment: Optional["DroqDeployment"] = Relationship()
    workflow: Optional["Flow"] = Relationship()
    
    # Table-level indexes
    __table_args__ = (
        Index("ix_droq_deployment_log_deployment_id", "deployment_id"),
        Index("ix_droq_deployment_log_workflow_id", "workflow_id"),
        Index("ix_droq_deployment_log_timestamp", "timestamp"),
        Index("ix_droq_deployment_log_stage", "stage"),
        Index("ix_droq_deployment_log_level", "log_level"),
    )


class DroqDeploymentLogCreate(SQLModel):
    """Schema for creating a Droq deployment log."""
    
    deployment_id: UUID
    workflow_id: UUID
    log_level: LogLevelEnum = LogLevelEnum.INFO
    stage: DeploymentStageEnum = DeploymentStageEnum.VALIDATING
    message: str
    details: dict[str, Any] | None = None
    timestamp: datetime | None = None


class DroqDeploymentLogRead(DroqDeploymentLogBase):
    """Schema for reading a Droq deployment log."""
    
    id: UUIDstr
    created_at: datetime

