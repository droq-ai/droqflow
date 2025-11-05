"""Droq Artifact database model."""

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


class ArtifactTypeEnum(str, Enum):
    """Artifact type enumeration."""
    
    MANIFEST = "MANIFEST"
    SCRIPT = "SCRIPT"
    METADATA = "METADATA"
    YAML = "YAML"


class StorageBackendEnum(str, Enum):
    """Storage backend enumeration."""
    
    DATABASE = "DATABASE"
    BLOB = "BLOB"
    LOCAL = "LOCAL"


class DroqArtifactBase(SQLModel):
    """Base model for Droq artifact with shared fields."""
    
    deployment_id: UUID = Field(foreign_key="droq_deployment.id", index=True)
    workflow_id: UUID = Field(foreign_key="flow.id", index=True)
    artifact_type: ArtifactTypeEnum = Field(
        sa_column=Column(
            SQLEnum(
                ArtifactTypeEnum,
                name="artifact_type_enum",
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=False,
        ),
    )
    file_path: str = Field(description="Relative path within artifacts (e.g., 'k8s/namespace.yaml')")
    storage_backend: StorageBackendEnum = Field(
        default=StorageBackendEnum.DATABASE,
        sa_column=Column(
            SQLEnum(
                StorageBackendEnum,
                name="storage_backend_enum",
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=False,
        ),
    )
    storage_path: str | None = Field(
        default=None,
        nullable=True,
        description="Path in blob storage or database reference",
    )
    content: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
        description="For small files stored in database",
    )
    size: int = Field(default=0, description="File size in bytes")
    checksum: str | None = Field(
        default=None,
        nullable=True,
        description="SHA256 hash for integrity",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DroqArtifact(DroqArtifactBase, table=True):  # type: ignore[call-arg]
    """Droq artifact database table."""
    
    __tablename__ = "droq_artifact"
    
    id: UUIDstr = Field(default_factory=uuid4, primary_key=True)
    
    # Relationships
    deployment: Optional["DroqDeployment"] = Relationship()
    workflow: Optional["Flow"] = Relationship()
    
    # Table-level indexes
    __table_args__ = (
        Index("ix_droq_artifact_deployment_id", "deployment_id"),
        Index("ix_droq_artifact_workflow_id", "workflow_id"),
        Index("ix_droq_artifact_type", "artifact_type"),
        Index("ix_droq_artifact_file_path", "file_path"),
    )


class DroqArtifactCreate(SQLModel):
    """Schema for creating a Droq artifact."""
    
    deployment_id: UUID
    workflow_id: UUID
    artifact_type: ArtifactTypeEnum
    file_path: str
    storage_backend: StorageBackendEnum = StorageBackendEnum.DATABASE
    storage_path: str | None = None
    content: str | None = None
    size: int = 0
    checksum: str | None = None


class DroqArtifactRead(DroqArtifactBase):
    """Schema for reading a Droq artifact."""
    
    id: UUIDstr
    created_at: datetime

