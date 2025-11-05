"""Droq Pod Images Registry service.

This module provides Docker image discovery and metadata management for Droq workflow pods.
Pods use Docker images built from agents/ and sdk/operators/ directories.
"""

import subprocess
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any
import logging

logger = logging.getLogger(__name__)


class PodImageMetadata:
    """Metadata for a Droq pod Docker image."""
    
    def __init__(
        self,
        name: str,
        tag: str = "latest",
        digest: Optional[str] = None,
        size: Optional[int] = None,
        last_pulled: Optional[datetime] = None,
        agent_type: Optional[str] = None,
        agent_name: Optional[str] = None,
        dockerfile_path: Optional[str] = None,
    ):
        self.name = name
        self.tag = tag
        self.digest = digest
        self.size = size
        self.last_pulled = last_pulled or datetime.now(timezone.utc)
        self.agent_type = agent_type  # source, compute, sink, operator
        self.agent_name = agent_name  # sum, mul, etc. for compute agents
        self.dockerfile_path = dockerfile_path
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "name": self.name,
            "tag": self.tag,
            "digest": self.digest,
            "size": self.size,
            "last_pulled": self.last_pulled.isoformat() if self.last_pulled else None,
            "agent_type": self.agent_type,
            "agent_name": self.agent_name,
            "dockerfile_path": self.dockerfile_path,
            "full_name": f"{self.name}:{self.tag}",
        }


class DroqPodRegistry:
    """Registry for discovering and managing Droq pod Docker images.
    
    Discovers Docker images from agents/ and sdk/operators/ directories.
    These images are used by Kubernetes pods in Droq workflows.
    """
    
    def __init__(
        self,
        project_root: Optional[Path] = None,
        registry_endpoint: Optional[str] = None,
    ):
        """Initialize the Docker image registry.
        
        Args:
            project_root: Root directory of the Droq project (defaults to detecting from SDK location)
            registry_endpoint: Custom Docker registry endpoint (e.g., "docker.io", "registry.example.com")
        """
        if project_root is None:
            # Try to detect project root from common locations
            # When running in backend, SDK is at /app/sdk or project_root/sdk
            import sys
            import os
            current_file = Path(__file__).resolve()
            # Go up from: app/src/backend/base/langflow/services/droq/pods.py
            # to project root
            candidate_roots = [
                current_file.parent.parent.parent.parent.parent.parent.parent.parent,  # app/
                Path("/app"),  # Docker container path
                Path.cwd(),  # Current working directory
            ]
            
            for root in candidate_roots:
                if (root / "agents").exists() and (root / "sdk").exists():
                    project_root = root
                    break
            
            if project_root is None:
                # Fallback: assume we're in the project root
                project_root = Path.cwd()
        
        self.project_root = Path(project_root).resolve()
        self.registry_endpoint = registry_endpoint
        self._cache: Dict[str, PodImageMetadata] = {}
        self._cache_timestamp: Optional[datetime] = None
        
        # Validate project root
        if not (self.project_root / "agents").exists():
            logger.warning(f"Project root {self.project_root} does not contain 'agents' directory")
    
    def discover_images(self, use_cache: bool = True) -> List[PodImageMetadata]:
        """Discover available Docker images from agents/ and sdk/operators/ directories.
        
        These images are used by Droq workflow pods.
        
        Args:
            use_cache: If True, use cached results if available and recent (within 5 minutes)
        
        Returns:
            List of PodImageMetadata objects for discovered images
        """
        # Check cache
        if use_cache and self._cache_timestamp:
            cache_age = (datetime.now(timezone.utc) - self._cache_timestamp).total_seconds()
            if cache_age < 300:  # 5 minutes
                logger.debug("Using cached image metadata")
                return list(self._cache.values())
        
        images: List[PodImageMetadata] = []
        
        # Discover source agent (single shared image)
        source_dir = self.project_root / "agents" / "source"
        if source_dir.exists() and (source_dir / "Dockerfile").exists():
            images.append(PodImageMetadata(
                name="droq-source",
                tag="latest",
                agent_type="source",
                agent_name="source",
                dockerfile_path=str(source_dir / "Dockerfile"),
            ))
        
        # Discover compute agents (one image per agent)
        agents_dir = self.project_root / "agents"
        if agents_dir.exists():
            for agent_dir in agents_dir.iterdir():
                if agent_dir.is_dir() and agent_dir.name != "source" and agent_dir.name != "sink":
                    dockerfile = agent_dir / "Dockerfile"
                    if dockerfile.exists():
                        agent_name = agent_dir.name
                        sanitized_name = self._sanitize_name(agent_name)
                        images.append(PodImageMetadata(
                            name=f"droq-{sanitized_name}",
                            tag="latest",
                            agent_type="compute",
                            agent_name=agent_name,
                            dockerfile_path=str(dockerfile),
                        ))
        
        # Discover sink agent (single shared image)
        sink_dir = self.project_root / "agents" / "sink"
        if sink_dir.exists() and (sink_dir / "Dockerfile").exists():
            images.append(PodImageMetadata(
                name="droq-sink",
                tag="latest",
                agent_type="sink",
                agent_name="sink",
                dockerfile_path=str(sink_dir / "Dockerfile"),
            ))
        
        # Discover operators (single shared image)
        operators_dir = self.project_root / "sdk" / "operators"
        if operators_dir.exists() and (operators_dir / "Dockerfile").exists():
            images.append(PodImageMetadata(
                name="droq-operators",
                tag="latest",
                agent_type="operator",
                agent_name="operators",
                dockerfile_path=str(operators_dir / "Dockerfile"),
            ))
        
        # Note: Orchestrator images are workflow-specific (droq-{workflow_name}-orchestrator:latest)
        # and are not included in the standard discovery
        
        # Update cache
        self._cache = {f"{img.name}:{img.tag}": img for img in images}
        self._cache_timestamp = datetime.now(timezone.utc)
        
        logger.info(f"Discovered {len(images)} Docker images")
        return images
    
    def get_image(self, image_name: str, tag: str = "latest") -> Optional[PodImageMetadata]:
        """Get metadata for a specific pod image.
        
        Args:
            image_name: Image name (e.g., "droq-source", "droq-sum")
            tag: Image tag (default: "latest")
        
        Returns:
            PodImageMetadata if found, None otherwise
        """
        cache_key = f"{image_name}:{tag}"
        
        # Check cache first
        if cache_key in self._cache:
            return self._cache[cache_key]
        
        # Discover all images and check again
        images = self.discover_images()
        for img in images:
            if img.name == image_name and img.tag == tag:
                return img
        
        return None
    
    def check_image_exists(self, image_name: str, tag: str = "latest", local_only: bool = True) -> bool:
        """Check if a Docker image exists locally or in registry.
        
        Args:
            image_name: Image name (e.g., "droq-source")
            tag: Image tag (default: "latest")
            local_only: If True, only check local Docker daemon. If False, also check registry.
        
        Returns:
            True if image exists, False otherwise
        """
        full_name = f"{image_name}:{tag}"
        
        try:
            # Check local Docker daemon
            result = subprocess.run(
                ["docker", "image", "inspect", full_name],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                # Image exists locally, try to extract metadata
                try:
                    inspect_data = json.loads(result.stdout)[0]
                    digest = inspect_data.get("RepoDigests", [None])[0] if inspect_data.get("RepoDigests") else None
                    size = inspect_data.get("Size")
                    
                    # Update cache with actual metadata
                    img = self.get_image(image_name, tag)
                    if img:
                        img.digest = digest
                        img.size = size
                        img.last_pulled = datetime.now(timezone.utc)
                except (json.JSONDecodeError, KeyError, IndexError):
                    pass  # Metadata extraction failed, but image exists
                
                return True
        except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError) as e:
            logger.debug(f"Error checking image {full_name}: {e}")
        
        if not local_only and self.registry_endpoint:
            # TODO: Implement registry check (requires Docker registry API or docker manifest inspect)
            logger.warning("Registry checking not yet implemented")
        
        return False
    
    def list_images(
        self,
        agent_type: Optional[str] = None,
        include_existence_check: bool = False,
    ) -> List[PodImageMetadata]:
        """List all discovered pod images, optionally filtered by agent type.
        
        Args:
            agent_type: Filter by agent type ("source", "compute", "sink", "operator")
            include_existence_check: If True, check if images exist locally and update metadata
        
        Returns:
            List of PodImageMetadata objects
        """
        images = self.discover_images()
        
        if agent_type:
            images = [img for img in images if img.agent_type == agent_type]
        
        if include_existence_check:
            for img in images:
                exists = self.check_image_exists(img.name, img.tag)
                if not exists:
                    logger.debug(f"Image {img.full_name} not found locally")
        
        return images
    
    def _sanitize_name(self, name: str) -> str:
        """Sanitize agent name for Docker image naming (matching SDK logic).
        
        Args:
            name: Agent name
        
        Returns:
            Sanitized name suitable for Docker image naming
        """
        # Replace invalid characters with hyphens, lowercase
        sanitized = name.lower().replace("_", "-").replace(" ", "-")
        # Remove any remaining invalid characters
        sanitized = "".join(c if c.isalnum() or c == "-" else "" for c in sanitized)
        # Remove leading/trailing hyphens and limit length
        sanitized = sanitized.strip("-")[:128]
        return sanitized or "agent"
    

