"""Droq Deployment database model."""

from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional
from uuid import UUID, uuid4

from sqlalchemy import Enum as SQLEnum
from sqlalchemy import Text
from sqlmodel import JSON, Column, Field, Relationship, SQLModel

from langflow.schema.serialize import UUIDstr

if TYPE_CHECKING:
    from langflow.services.database.models.flow.model import Flow
    from langflow.services.database.models.user.model import User


class DeploymentStatusEnum(str, Enum):
    """Deployment status states."""
    
    CREATED = "CREATED"
    BUILDING = "BUILDING"
    DEPLOYING = "DEPLOYING"
    RUNNING = "RUNNING"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


class DroqDeploymentBase(SQLModel):
    """Base model for Droq deployment with shared fields."""
    
    workflow_id: UUID = Field(foreign_key="flow.id", index=True)
    workflow_name: str = Field(index=True)
    namespace: str = Field(index=True, description="Kubernetes namespace")
    status: DeploymentStatusEnum = Field(
        default=DeploymentStatusEnum.CREATED,
        sa_column=Column(
            SQLEnum(
                DeploymentStatusEnum,
                name="deployment_status_enum",
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=False,
        ),
    )
    deployment_metadata: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSON, nullable=True),
        description="Additional deployment metadata (artifacts path, pod count, etc.)",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DroqDeployment(DroqDeploymentBase, table=True):  # type: ignore[call-arg]
    """Droq deployment database table."""
    
    __tablename__ = "droq_deployment"
    
    id: UUIDstr = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(index=True, foreign_key="user.id", nullable=True)
    
    # Relationships
    user: Optional["User"] = Relationship(back_populates="droq_deployments")
    flow: Optional["Flow"] = Relationship()


class DroqDeploymentCreate(DroqDeploymentBase):
    """Schema for creating a Droq deployment."""
    
    user_id: UUID | None = None


class DroqDeploymentRead(DroqDeploymentBase):
    """Schema for reading a Droq deployment."""
    
    id: UUIDstr
    user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class DroqDeploymentUpdate(SQLModel):
    """Schema for updating a Droq deployment."""
    
    status: DeploymentStatusEnum | None = None
    namespace: str | None = None
    deployment_metadata: dict[str, Any] | None = None

