"""
Shared types for Droq SDK integration.

Defines common data structures used across the SDK for consistent interfaces
between build, deploy, and execution components.
"""

from __future__ import annotations

from typing import Callable, Optional, List, Dict, Any
from dataclasses import dataclass
from pathlib import Path


# Type alias for progress callbacks
ProgressCallback = Callable[[float, str], None]
"""Progress callback function type: (progress: float, stage: str) -> None
   
   Args:
       progress: Progress value between 0.0 and 1.0
       stage: Human-readable description of current stage
"""


@dataclass
class DeploymentResult:
    """Result of a deployment operation"""
    namespace: str
    """Kubernetes namespace where workflow was deployed"""
    
    applied_manifests: List[str]
    """List of manifest file names that were successfully applied"""
    
    failed_manifests: List[str]
    """List of manifest file names that failed to apply"""
    
    errors: List[Dict[str, Any]]
    """List of error dictionaries with details about failures
    
    Each error dict contains:
        - manifest: str - Name of the manifest file
        - error_type: str - Type of error (e.g., "api_exception", "validation_error")
        - message: str - Human-readable error message
        - details: Dict[str, Any] - Additional error context
    """
    
    status: str
    """Overall deployment status: "success", "partial", "failed" """
    
    def __post_init__(self):
        """Validate deployment result"""
        if not isinstance(self.applied_manifests, list):
            self.applied_manifests = []
        if not isinstance(self.failed_manifests, list):
            self.failed_manifests = []
        if not isinstance(self.errors, list):
            self.errors = []
    
    @property
    def is_success(self) -> bool:
        """Check if deployment was fully successful"""
        return self.status == "success" and len(self.failed_manifests) == 0
    
    @property
    def is_partial(self) -> bool:
        """Check if deployment was partially successful"""
        return self.status == "partial" or (len(self.applied_manifests) > 0 and len(self.failed_manifests) > 0)
    
    @property
    def is_failed(self) -> bool:
        """Check if deployment completely failed"""
        return self.status == "failed" or (len(self.applied_manifests) == 0 and len(self.failed_manifests) > 0)


@dataclass
class DeploymentStatus:
    """Status of a deployed workflow"""
    namespace: str
    """Kubernetes namespace"""
    
    total_pods: int
    """Total number of pods in the deployment"""
    
    running_pods: int
    """Number of pods in Running state"""
    
    ready_pods: int
    """Number of pods with all containers ready"""
    
    failed_pods: List[str]
    """List of pod names that have failed"""
    
    pending_pods: List[str]
    """List of pod names that are pending"""
    
    all_ready: bool
    """Whether all pods are ready"""
    
    def __post_init__(self):
        """Validate deployment status"""
        if not isinstance(self.failed_pods, list):
            self.failed_pods = []
        if not isinstance(self.pending_pods, list):
            self.pending_pods = []
    
    @property
    def readiness_percentage(self) -> float:
        """Calculate readiness percentage (0.0 to 1.0)"""
        if self.total_pods == 0:
            return 0.0
        return self.ready_pods / self.total_pods
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API responses"""
        return {
            "namespace": self.namespace,
            "total_pods": self.total_pods,
            "running_pods": self.running_pods,
            "ready_pods": self.ready_pods,
            "failed_pods": self.failed_pods,
            "pending_pods": self.pending_pods,
            "all_ready": self.all_ready,
            "readiness_percentage": self.readiness_percentage
        }


@dataclass
class ArtifactManifests:
    """In-memory representation of generated artifacts"""
    manifests: Dict[str, str]
    """Dictionary mapping manifest file paths to their YAML content
    
    Example:
        {
            "k8s/namespace.yaml": "<yaml content>",
            "k8s/infrastructure.yaml": "<yaml content>",
            ...
        }
    """
    
    scripts: Dict[str, str]
    """Dictionary mapping script file paths to their content
    
    Example:
        {
            "scripts/build.sh": "<bash script content>",
            "scripts/deploy.sh": "<bash script content>",
            ...
        }
    """
    
    metadata: Dict[str, Dict[str, Any]]
    """Dictionary mapping metadata file paths to their JSON content
    
    Example:
        {
            "metadata/metadata-source-1.json": {...},
            "metadata/metadata-sum.json": {...},
            ...
        }
    """
    
    def __post_init__(self):
        """Initialize empty dicts if None"""
        if self.manifests is None:
            self.manifests = {}
        if self.scripts is None:
            self.scripts = {}
        if self.metadata is None:
            self.metadata = {}
    
    def get_all_paths(self) -> List[str]:
        """Get all artifact file paths"""
        return list(self.manifests.keys()) + list(self.scripts.keys()) + list(self.metadata.keys())
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        return {
            "manifests": self.manifests,
            "scripts": self.scripts,
            "metadata": self.metadata
        }

