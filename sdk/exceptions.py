"""
Structured exception hierarchy for Droq workflow operations.

Provides specific exception types for different failure scenarios,
enabling better error handling and debugging in backend integrations.
"""

from typing import Any, Dict, Optional


class DroqWorkflowError(Exception):
    """Base exception for all Droq workflow-related errors."""
    
    def __init__(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        details: Optional[str] = None
    ):
        super().__init__(message)
        self.message = message
        self.context = context or {}
        self.details = details
    
    def __str__(self) -> str:
        parts = [self.message]
        if self.context:
            ctx_str = ", ".join(f"{k}={v}" for k, v in self.context.items())
            parts.append(f"Context: {ctx_str}")
        if self.details:
            parts.append(f"Details: {self.details}")
        return " | ".join(parts)


class YAMLParseError(DroqWorkflowError):
    """Raised when YAML parsing fails."""
    pass


class WorkflowValidationError(DroqWorkflowError):
    """Raised when workflow validation fails (missing required fields, invalid structure)."""
    pass


class ArtifactGenerationError(DroqWorkflowError):
    """Raised when artifact generation fails (metadata, manifests, scripts)."""
    pass


class ManifestValidationError(DroqWorkflowError):
    """Raised when Kubernetes manifest validation fails (syntax, required fields, resource constraints)."""
    pass


class DeploymentError(DroqWorkflowError):
    """Raised when Kubernetes deployment fails."""
    pass

