"""Pydantic schemas for Droq service."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ConvertRequest(BaseModel):
    """Request schema for workflow conversion."""
    flow_id: Optional[str] = None
    workflow_name: Optional[str] = None
    workflow_version: str = "1.0.0"
    environment: str = "local"
    description: Optional[str] = None


class ConvertResponse(BaseModel):
    """Response schema for workflow conversion."""
    yaml_content: str
    workflow_name: str
    workflow_version: str
    environment: str
    nodes_count: int
    streams_count: int


class DeployRequest(BaseModel):
    """Request schema for workflow deployment."""
    flow_id: Optional[str] = None
    yaml_content: Optional[str] = None
    workflow_version: Optional[str] = None
    environment: Optional[str] = "local"


class DeployResponse(BaseModel):
    """Response schema for workflow deployment."""
    deployment_id: str
    status: str
    artifact_path: str
    yaml_path: str


class ValidateRequest(BaseModel):
    """Request schema for YAML validation."""
    yaml_content: Optional[str] = None
    flow_id: Optional[str] = None


class ValidateResponse(BaseModel):
    """Response schema for YAML validation."""
    valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class DeploymentStatusResponse(BaseModel):
    """Response schema for deployment status."""
    deployment_id: str
    status: str
    pods: List[Dict[str, Any]] = Field(default_factory=list)
    logs_url: Optional[str] = None


class DeploymentRegisterRequest(BaseModel):
    """Request schema for registering a deployment."""
    workflow_id: str
    workflow_name: str
    namespace: str
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class DeploymentUpdateRequest(BaseModel):
    """Request schema for updating a deployment."""
    status: Optional[str] = None
    deployment_metadata: Optional[Dict[str, Any]] = None


class DeploymentListResponse(BaseModel):
    """Response schema for listing deployments."""
    deployments: List[Dict[str, Any]]
    total: int

