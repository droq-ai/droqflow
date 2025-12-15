from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional


def _json_default(obj: Any) -> str:
    """Fallback JSON serializer."""
    try:
        return obj.__dict__
    except AttributeError:
        return str(obj)


def _resolve_artifacts_root() -> Path:
    """Locate the base artifacts directory, creating a sensible fallback if needed."""
    env_root = os.getenv("LANGFLOW_ARTIFACTS_ROOT")
    if env_root:
        expanded = Path(env_root).expanduser()
        expanded.mkdir(parents=True, exist_ok=True)
        return expanded

    current = Path(__file__).resolve()
    for parent in current.parents:
        app_dir = parent / "app"
        if app_dir.exists():
            artifacts_dir = app_dir / "artifacts"
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            return artifacts_dir

    default_dir = Path.cwd() / "app" / "artifacts"
    default_dir.mkdir(parents=True, exist_ok=True)
    return default_dir


def save_workflow_artifacts(
    *,
    user_id: str,
    workflow_name: str,
    langflow_data: Optional[Any] = None,
    droq_yaml: Optional[str] = None,
    logger: Any = None,
    context: str = "",
) -> None:
    """Persist Langflow JSON and/or Droq YAML for troubleshooting."""
    if langflow_data is None and droq_yaml is None:
        return

    artifacts_root = _resolve_artifacts_root()
    target_dir = artifacts_root / user_id / (workflow_name or "unnamed_workflow")
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        if logger:
            logger.warning("[Artifacts][%s] Failed to create directory %s: %s", context, target_dir, exc)
        return

    if langflow_data is not None:
        try:
            if isinstance(langflow_data, str):
                langflow_data = json.loads(langflow_data)
            langflow_path = target_dir / "workflow-langflow.json"
            langflow_path.write_text(
                json.dumps(langflow_data, indent=2, default=_json_default),
                encoding="utf-8",
            )
            if logger:
                logger.info("[Artifacts][%s] Saved Langflow JSON to %s", context, langflow_path)
        except Exception as exc:
            if logger:
                logger.warning("[Artifacts][%s] Failed to write Langflow JSON: %s", context, exc)

    if droq_yaml is not None:
        try:
            droq_path = target_dir / "workflow-converted.yaml"
            droq_path.write_text(droq_yaml, encoding="utf-8")
            if logger:
                logger.info("[Artifacts][%s] Saved Droq YAML to %s", context, droq_path)
        except Exception as exc:
            if logger:
                logger.warning("[Artifacts][%s] Failed to write Droq YAML: %s", context, exc)

