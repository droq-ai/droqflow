from __future__ import annotations

from typing import TYPE_CHECKING, Any

from asgiref.sync import async_to_sync
from celery.exceptions import SoftTimeLimitExceeded

from langflow.core.celery_app import celery_app

# Import background job tasks so they're registered with Celery
# This ensures the worker can discover and execute these tasks
# Note: jobs.py uses lazy import for endpoints to avoid circular dependency
import sys
try:
    from langflow.api.v1.jobs import execute_workflow_job  # noqa: F401
    
    # Verify task is registered
    task_name = execute_workflow_job.name
    if task_name in celery_app.tasks:
        print(f"✅ Successfully registered task: {task_name}", file=sys.stderr, flush=True)
    else:
        print(f"⚠️  Task {task_name} not found in celery_app.tasks", file=sys.stderr, flush=True)
        print(f"Available tasks: {list(celery_app.tasks.keys())[:10]}", file=sys.stderr, flush=True)
except Exception as e:
    print(f"❌ ERROR: Failed to import jobs module: {e}", file=sys.stderr, flush=True)
    import traceback
    traceback.print_exc(file=sys.stderr)
    # Don't exit - let worker start with other tasks

# Re-export celery_app for compatibility with celery CLI commands
# This allows: celery -A langflow.worker.celery_app worker
# The celery_app is imported from core.celery_app, and we need to make it available here
from langflow.core.celery_app import celery_app  # noqa: F401

__all__ = ["celery_app"]

if TYPE_CHECKING:
    from lfx.graph.vertex.base import Vertex


@celery_app.task(acks_late=True)
def test_celery(word: str) -> str:
    return f"test task return {word}"


@celery_app.task(bind=True, soft_time_limit=30, max_retries=3)
def build_vertex(self, vertex: Vertex) -> Vertex:
    """Build a vertex.

    Returns:
        The built vertex.
    """
    try:
        vertex.task_id = self.request.id
        async_to_sync(vertex.build)()
    except SoftTimeLimitExceeded as e:
        raise self.retry(exc=SoftTimeLimitExceeded("Task took too long"), countdown=2) from e
    return vertex


@celery_app.task(acks_late=True)
def process_graph_cached_task() -> dict[str, Any]:
    msg = "This task is not implemented yet"
    raise NotImplementedError(msg)
