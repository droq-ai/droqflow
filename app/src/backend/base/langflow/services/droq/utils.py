"""Utility functions for Droq services."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from lfx.log.logger import logger  # type: ignore


def setup_sdk_path() -> None:
    """Add SDK to Python path for imports.
    
    Handles both container and local development environments:
    - Container: SDK is at /app/sdk
    - Local dev: SDK is at project_root/sdk
    
    This function is idempotent - it won't add the same path twice.
    """
    sdk_paths = []
    
    # Container path: /app contains /app/sdk
    if os.path.exists("/app/sdk"):
        sdk_paths.append("/app")
    
    # Local dev: Calculate project root from common file location
    # Try to detect from current file location
    try:
        # Get the directory of this file
        current_file = Path(__file__).resolve()
        # Go up from: app/src/backend/base/langflow/services/droq/utils.py
        # to project root (go up 8 levels: droq -> services -> langflow -> base -> backend -> src -> app -> project_root)
        project_root = current_file.parent.parent.parent.parent.parent.parent.parent.parent
        if os.path.exists(project_root / "sdk"):
            sdk_paths.append(str(project_root))
            logger.debug(f"Found SDK at project root: {project_root}")
    except Exception as e:
        logger.debug(f"Could not detect project root from file location: {e}")
        pass
    
    # Also try current working directory
    cwd = Path.cwd()
    if (cwd / "sdk").exists():
        sdk_paths.append(str(cwd))
    
    # Add each path to sys.path if not already present
    for sdk_path in sdk_paths:
        sdk_path = os.path.abspath(sdk_path)
        if sdk_path not in sys.path:
            sys.path.insert(0, sdk_path)
            break  # Only add the first valid path

