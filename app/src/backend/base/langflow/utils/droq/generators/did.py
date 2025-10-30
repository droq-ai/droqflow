"""
Deterministic DID Generator for Droq Workflows

Generates reproducible DIDs (Decentralized Identifiers) for workflow nodes
using SHA-256 hashing. Ensures the same workflow/node/version combination
always produces the same DID.
"""

import hashlib
import re
from typing import Dict


def sanitize_name(name: str) -> str:
    """Sanitize node name for use in DID (Kubernetes-compatible)."""
    # Replace underscores and spaces with hyphens, remove special characters
    sanitized = re.sub(r'[^a-zA-Z0-9-]', '-', name)
    # Remove consecutive hyphens
    sanitized = re.sub(r'-+', '-', sanitized)
    # Remove leading/trailing hyphens
    sanitized = sanitized.strip('-')
    # Convert to lowercase
    sanitized = sanitized.lower()
    # Ensure it's not empty
    if not sanitized:
        sanitized = "node"
    return sanitized


def generate_did(
    workflow_name: str,
    node_type: str,
    node_name: str,
    workflow_version: str,
) -> str:
    """
    Generate a deterministic DID for a workflow node.
    
    Args:
        workflow_name: Name of the workflow
        node_type: Type of node (stream-source, compute, condition, etc.)
        node_name: Name of the node
        workflow_version: Version of the workflow (e.g., "1.0.0")
    
    Returns:
        DID string in format: did:droq:{type_prefix}:{sanitized_name}-{hash_digest}
    """
    # Create hash input - must be deterministic
    hash_input = f"{workflow_name}:{node_type}:{node_name}:{workflow_version}"
    
    # Generate SHA-256 hash and take first 16 characters
    hash_digest = hashlib.sha256(hash_input.encode()).hexdigest()[:16]
    
    # Map node types to DID type prefixes
    type_prefix_map: Dict[str, str] = {
        "stream-source": "source",
        "compute": "agent",
        "condition": "operator",
        "split": "operator",
        "merge": "operator",
        "stream-sink": "sink",
    }
    
    type_prefix = type_prefix_map.get(node_type, "agent")
    sanitized = sanitize_name(node_name)
    
    return f"did:droq:{type_prefix}:{sanitized}-{hash_digest}"


class DIDGenerator:
    """Helper class for generating DIDs with workflow context."""
    
    def __init__(self, workflow_name: str, workflow_version: str = "1.0.0"):
        """
        Initialize DID generator with workflow context.
        
        Args:
            workflow_name: Name of the workflow
            workflow_version: Version of the workflow
        """
        self.workflow_name = workflow_name
        self.workflow_version = workflow_version
        self._generated_dids: Dict[str, str] = {}
    
    def generate(self, node_type: str, node_name: str) -> str:
        """
        Generate DID for a node.
        
        Args:
            node_type: Type of node
            node_name: Name of the node
        
        Returns:
            DID string
        """
        # Use cached if already generated for this node
        cache_key = f"{node_type}:{node_name}"
        if cache_key in self._generated_dids:
            return self._generated_dids[cache_key]
        
        did = generate_did(
            self.workflow_name,
            node_type,
            node_name,
            self.workflow_version,
        )
        self._generated_dids[cache_key] = did
        return did
    
    def get_all_dids(self) -> Dict[str, str]:
        """Get all generated DIDs keyed by node name."""
        return self._generated_dids.copy()

