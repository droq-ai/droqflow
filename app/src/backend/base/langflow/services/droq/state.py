"""Droq Workflow Execution State and Error Handling.

Defines state models, error types, and status tracking for Droq workflow execution.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class DroqWorkflowState(str, Enum):
    """Workflow execution states."""
    
    IDLE = "IDLE"
    VALIDATING = "VALIDATING"
    BUILDING = "BUILDING"
    DEPLOYING = "DEPLOYING"
    RUNNING = "RUNNING"
    ERROR = "ERROR"
    STOPPED = "STOPPED"


class DroqErrorStage(str, Enum):
    """Error stage categories."""
    
    VALIDATION = "validation"
    BUILD = "build"
    DEPLOY = "deploy"
    RUNTIME = "runtime"


class DroqErrorType(str, Enum):
    """Error type categories."""
    
    # Validation errors
    YAML_PARSE = "yaml_parse"
    WORKFLOW_VALIDATION = "workflow_validation"
    
    # Build errors
    ARTIFACT_GENERATION = "artifact_generation"
    MANIFEST_INVALID = "manifest_invalid"
    DOCKER_BUILD = "docker_build"
    
    # Deploy errors
    K8S_API = "k8s_api"
    POD_FAILED = "pod_failed"
    IMAGE_PULL_BACKOFF = "image_pull_backoff"
    CRASH_LOOP_BACKOFF = "crash_loop_backoff"
    PENDING_RESOURCES = "pending_resources"
    DAPR_SIDECAR = "dapr_sidecar"
    INSUFFICIENT_CPU = "insufficient_cpu"
    INSUFFICIENT_MEMORY = "insufficient_memory"
    
    # Runtime errors
    POD_CRASH = "pod_crash"
    STREAM_ERROR = "stream_error"
    AGENT_ERROR = "agent_error"


@dataclass
class DroqWorkflowError:
    """Detailed error information for Droq workflow execution."""
    
    stage: str  # validation, build, deploy, runtime
    error_type: str  # yaml_parse, artifact_generation, k8s_apply, pod_failed, etc.
    message: str
    details: Dict[str, Any] = field(default_factory=dict)  # agent_name, pod_name, logs, events, etc.
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "stage": self.stage,
            "error_type": self.error_type,
            "message": self.message,
            "details": self.details,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class DroqWorkflowStatus:
    """Comprehensive status tracking for Droq workflow execution."""
    
    workflow_name: str
    user_id: str
    state: DroqWorkflowState = DroqWorkflowState.IDLE
    progress: float = 0.0  # 0.0-1.0
    current_stage: str = ""
    errors: List[DroqWorkflowError] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    build_artifacts_path: Optional[str] = None
    deployment_info: Optional[Dict[str, Any]] = None  # namespace, pod_count, ready_pods, etc.
    namespace: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    
    def add_error(
        self,
        stage: str,
        error_type: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Add an error to the status."""
        error = DroqWorkflowError(
            stage=stage,
            error_type=error_type,
            message=message,
            details=details or {},
        )
        self.errors.append(error)
        self.state = DroqWorkflowState.ERROR
        self.updated_at = datetime.now(timezone.utc)
    
    def add_warning(self, message: str) -> None:
        """Add a warning to the status."""
        self.warnings.append(message)
        self.updated_at = datetime.now(timezone.utc)
    
    def update_progress(self, progress: float, stage: str) -> None:
        """Update progress and current stage."""
        self.progress = max(0.0, min(1.0, progress))
        self.current_stage = stage
        self.updated_at = datetime.now(timezone.utc)
    
    def update_state(self, state: DroqWorkflowState, stage: Optional[str] = None) -> None:
        """Update workflow state."""
        self.state = state
        if stage:
            self.current_stage = stage
        self.updated_at = datetime.now(timezone.utc)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "workflow_name": self.workflow_name,
            "user_id": self.user_id,
            "state": self.state.value,
            "progress": self.progress,
            "current_stage": self.current_stage,
            "errors": [error.to_dict() for error in self.errors],
            "warnings": self.warnings,
            "build_artifacts_path": self.build_artifacts_path,
            "deployment_info": self.deployment_info,
            "namespace": self.namespace,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }
    
    def is_success(self) -> bool:
        """Check if workflow is in a success state."""
        return self.state == DroqWorkflowState.RUNNING and len(self.errors) == 0
    
    def is_error(self) -> bool:
        """Check if workflow is in an error state."""
        return self.state == DroqWorkflowState.ERROR
    
    def is_running(self) -> bool:
        """Check if workflow is currently running."""
        return self.state in {
            DroqWorkflowState.VALIDATING,
            DroqWorkflowState.BUILDING,
            DroqWorkflowState.DEPLOYING,
            DroqWorkflowState.RUNNING,
        }

