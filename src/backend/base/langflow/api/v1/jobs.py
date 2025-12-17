"""Celery job definitions for background workflow execution.

This module contains Celery tasks (jobs) that execute workflows in the background.
We use 'job' terminology to avoid confusion with workflow tasks/components.
"""

from __future__ import annotations

from uuid import UUID
from datetime import datetime, timezone
from typing import Any

from asgiref.sync import async_to_sync
from celery import Task
from celery.exceptions import SoftTimeLimitExceeded

from langflow.api.v1.schemas import SimplifiedAPIRequest
from langflow.core.celery_app import celery_app
from langflow.services.database.models.flow.model import Flow
from langflow.services.database.models.user.model import User
from langflow.services.deps import get_db_service
from langflow.services.database.models.workflow_execution.model import WorkflowExecutionTable
from lfx.log.logger import logger


@celery_app.task(
    bind=True,
    name="langflow.jobs.execute_workflow",
    acks_late=True,
    soft_time_limit=3600,  # 1 hour soft limit
    time_limit=3700,  # 1 hour 10 minutes hard limit
    max_retries=0,  # Don't retry workflow executions automatically
    queue="langflow",  # Explicitly set queue to ensure routing works
)
def execute_workflow_job(
    self: Task,
    flow_id: str,
    user_id: str,
    input_request_data: dict[str, Any],
    context_data: dict[str, Any] | None,
    run_id: str,
    job_id: str = "",  # Optional, will use self.request.id if not provided
) -> dict[str, Any]:
    """
    Celery job that executes a workflow in the background.
    
    This function executes the EXACT same code path as the HTTP endpoint,
    ensuring identical execution behavior. The job runs asynchronously
    and can be monitored via the job_id.
    
    Args:
        self: Celery task instance (bound task)
        flow_id: UUID of the flow to execute
        user_id: UUID of the user executing the flow
        input_request_data: Serialized SimplifiedAPIRequest data
        context_data: Optional context data to pass to the workflow
        run_id: Unique run identifier for this execution
        job_id: Unique job identifier (Celery task ID), defaults to self.request.id
        
    Returns:
        dict containing execution results:
        - run_id: The run identifier
        - outputs: List of output data from the workflow
        - session_id: Session ID if applicable
        
    Raises:
        ValueError: If flow or user not found
        Exception: Any exception during workflow execution
    """
    # Use Celery task ID if job_id not provided
    if not job_id:
        job_id = self.request.id
    
    database_service = get_db_service()
    execution_record: WorkflowExecutionTable | None = None
    flow = None  # Initialize flow variable so it's available in exception handler
    user = None  # Initialize user variable so it's available in exception handler
    
    try:
        # Update job status to RUNNING
        async def update_to_running():
            async with database_service.with_session() as session:
                execution = await session.get(WorkflowExecutionTable, job_id)
                if execution:
                    # Only update if not already in a terminal state (prevents overwriting)
                    if execution.status not in ("COMPLETED", "FAILED", "CANCELLED"):
                        execution.status = "RUNNING"
                        execution.started_at = datetime.now(timezone.utc)
                        await session.commit()
                        logger.info(f"[JOB] Status updated to RUNNING: job_id={job_id}, run_id={run_id}")
                    else:
                        logger.warning(
                            f"[JOB] Not updating to RUNNING - already in terminal state: "
                            f"job_id={job_id}, current_status={execution.status}"
                        )
                else:
                    logger.warning(f"[JOB] Execution record not found for job_id={job_id} when updating to RUNNING")
        
        async_to_sync(update_to_running)()
        
        # Reconstruct Flow and User objects from database
        async def get_flow_and_user():
            async with database_service.with_session() as session:
                from sqlmodel import select
                
                flow_result = await session.exec(
                    select(Flow).where(Flow.id == UUID(flow_id))
                )
                flow = flow_result.first()
                
                if not flow:
                    raise ValueError(f"Flow {flow_id} not found")
                
                user_result = await session.exec(
                    select(User).where(User.id == UUID(user_id))
                )
                user = user_result.first()
                
                if not user:
                    raise ValueError(f"User {user_id} not found")
                
                return flow, user
        
        flow, user = async_to_sync(get_flow_and_user)()
        
        # Get or create execution record
        async def get_execution_record():
            async with database_service.with_session() as session:
                execution = await session.get(WorkflowExecutionTable, job_id)
                if not execution:
                    # Create if doesn't exist (should exist from endpoint)
                    execution = WorkflowExecutionTable(
                        execution_id=job_id,
                        task_id=job_id,
                        run_id=run_id,
                        flow_id=UUID(flow_id),
                        user_id=UUID(user_id),
                        status="RUNNING",
                        input_data=input_request_data,
                        started_at=datetime.now(timezone.utc),
                    )
                    session.add(execution)
                    await session.commit()
                    await session.refresh(execution)
                return execution
        
        execution_record = async_to_sync(get_execution_record)()
        
        # Reconstruct SimplifiedAPIRequest
        # IMPORTANT: Use run_id as session_id so runtime output can be queried by session_id
        # This ensures the frontend can fetch runtime output using the run_id from job status
        input_request_data_with_session = input_request_data.copy()
        if not input_request_data_with_session.get("session_id"):
            input_request_data_with_session["session_id"] = run_id
        
        input_request = SimplifiedAPIRequest(**input_request_data_with_session)
        
        # Add execution context to context_data so graph can report component status
        # This allows build_vertex to report component execution status to the backend
        execution_context = {
            "execution_id": job_id,
            "run_id": run_id,
            "is_background_job": True,
        }
        if context_data:
            context_data.update(execution_context)
        else:
            context_data = execution_context
        
        # Execute workflow using EXACT same function as HTTP endpoint
        # This ensures identical execution path
        # Lazy import to avoid circular dependency
        from langflow.api.v1.endpoints import simple_run_flow
        
        logger.info(f"[JOB] Starting workflow execution: job_id={job_id}, run_id={run_id}, flow_id={flow_id}")
        
        try:
            result = async_to_sync(simple_run_flow)(
                flow=flow,
                input_request=input_request,
                stream=False,  # Background jobs don't stream
                api_key_user=user,
                context=context_data,
                run_id=run_id,
            )
        except Exception as exec_error:
            # Log the full exception for debugging
            import traceback
            error_traceback = traceback.format_exc()
            logger.error(
                f"[JOB] Workflow execution raised exception: job_id={job_id}, "
                f"error={str(exec_error)}, traceback:\n{error_traceback}"
            )
            # Re-raise to be caught by outer exception handler
            # Pass the exception object so outer handler can access it
            raise exec_error
        
        logger.info(f"[JOB] Workflow execution finished (no exceptions): job_id={job_id}, run_id={run_id}")
        
        # Update execution record with success
        async def update_success():
            async with database_service.with_session() as session:
                execution = await session.get(WorkflowExecutionTable, job_id)
                if execution:
                    execution.status = "COMPLETED"
                    execution.output_data = {
                        "outputs": [output.model_dump() for output in result.outputs] if result.outputs else [],
                        "session_id": result.session_id,
                    }
                    execution.completed_at = datetime.now(timezone.utc)
                    execution.progress = 1.0
                    await session.commit()
                    logger.info(f"[JOB] Status updated to COMPLETED: job_id={job_id}")
                else:
                    logger.warning(f"[JOB] Execution record not found for job_id={job_id} when updating success")
        
        async_to_sync(update_success)()
        
        logger.info(f"[JOB] Workflow execution completed successfully: job_id={job_id}, run_id={run_id}")
        
        return {
            "run_id": run_id,
            "outputs": [output.model_dump() for output in result.outputs] if result.outputs else [],
            "session_id": result.session_id,
        }
        
    except SoftTimeLimitExceeded:
        # Handle timeout
        async def update_timeout():
            async with database_service.with_session() as session:
                execution = await session.get(WorkflowExecutionTable, job_id)
                if execution:
                    execution.status = "FAILED"
                    execution.error_message = "Workflow execution timed out"
                    execution.completed_at = datetime.now(timezone.utc)
                    await session.commit()
        
        async_to_sync(update_timeout)()
        logger.error(f"[JOB] Workflow execution timed out: job_id={job_id}")
        raise
        
    except Exception as e:
        # Update execution record with error
        import traceback
        error_traceback = traceback.format_exc()
        # Use the full error message from the exception, not just the type
        # If the exception has args, use the first arg (usually the message)
        # Otherwise fall back to str(e) or the traceback
        if hasattr(e, 'args') and e.args and len(e.args) > 0:
            error_msg = str(e.args[0]) if isinstance(e.args[0], str) else str(e)
        else:
            error_msg = str(e)
        
        # If error_msg is just the exception type (like 'langflow.jobs.execute_workflow'),
        # try to extract more details from the traceback
        if len(error_msg) < 50 and error_traceback:
            # Look for more detailed error messages in the traceback
            # Common patterns: "ValueError: ...", "Error building Component ...", etc.
            import re
            traceback_lines = error_traceback.split('\n')
            for line in traceback_lines:
                # Look for lines with actual error messages (not just file paths)
                if ':' in line and not line.strip().startswith('File') and not line.strip().startswith('Traceback'):
                    # Extract the error message part
                    match = re.search(r':\s*(.+)', line)
                    if match:
                        potential_msg = match.group(1).strip()
                        if len(potential_msg) > len(error_msg) and len(potential_msg) < 500:
                            error_msg = potential_msg
                            break
        
        logger.error(
            f"[JOB] Workflow execution failed: job_id={job_id}, run_id={run_id}, "
            f"error={error_msg}, traceback:\n{error_traceback}"
        )
        
        # Extract component information from error message for error saving
        component_id = None
        component_name = None
        component_type = None
        stream_topic = None
        
        # Try to extract component name from error message
        import re
        component_match = re.search(r"Component\s+(\w+)|building\s+Component\s+(\w+)|Error\s+building\s+Component\s+(\w+)", error_msg, re.IGNORECASE)
        if component_match:
            component_name = component_match.group(1) or component_match.group(2) or component_match.group(3)
            # Try to find component_id from flow data
            if flow and hasattr(flow, 'data') and flow.data:
                try:
                    flow_data = flow.data if isinstance(flow.data, dict) else {}
                    nodes = flow_data.get('nodes', []) or []
                    for node in nodes:
                        node_type = node.get('type', '')
                        node_display_name = node.get('data', {}).get('node', {}).get('display_name', '') if isinstance(node.get('data', {}), dict) else ''
                        if component_name in node_type or component_name in node_display_name:
                            component_id = node.get('id')
                            component_type = node_type
                            break
                except Exception:
                    pass
        
        # Get retry_enabled from context_data
        retry_enabled = False
        retry_count = 0
        if context_data:
            retry_enabled = context_data.get("retry_enabled", False)
            retry_count = context_data.get("retry_count", 0)
        
        # Save error to database
        try:
            from langflow.api.v1.component_status import save_workflow_error_sync
            save_workflow_error_sync(
                flow_id=flow_id,
                run_id=run_id,
                error_message=error_msg,
                execution_id=job_id,
                component_id=component_id,
                component_name=component_name,
                component_type=component_type,
                stream_topic=stream_topic,
                error_type=type(e).__name__,
                error_details={
                    "traceback": error_traceback,
                    "error_args": str(e.args) if hasattr(e, 'args') else None,
                },
                retry_count=retry_count,
            )
            logger.info(f"[JOB] Saved workflow error to database: job_id={job_id}, component={component_name}")
        except Exception as error_save_err:
            logger.warning(f"[JOB] Failed to save workflow error to database: {error_save_err}")
        
        # Try to save component statuses for components that were initialized but not executed
        # This ensures we have some record of what was attempted, even if execution failed early
        # This code MUST run to save component statuses even when workflow fails early
        # or when component status reporting during execution fails
        try:
            from langflow.api.v1.component_status import update_component_status_sync
            # Try to extract component information from error message
            # Error format is typically: "Error building Component <ComponentName>:" or "Error building Component <ComponentName>"
            import re
            
            logger.info(f"[JOB] Attempting to extract component statuses from error message for execution: {job_id}")
            logger.info(f"[JOB] Error message (first 500 chars): {error_msg[:500]}")
            
            # CRITICAL: Also check if we already have component statuses saved
            # If components reported status during execution, we don't need to extract from error
            # But if NO component statuses were saved, we MUST extract from error message
            async def check_existing_statuses():
                async with database_service.with_session() as session:
                    from sqlmodel import select
                    from langflow.services.database.models.component_execution.model import ComponentExecutionStatusTable
                    result = await session.exec(
                        select(ComponentExecutionStatusTable).where(
                            ComponentExecutionStatusTable.execution_id == job_id
                        )
                    )
                    existing = result.all()
                    return len(existing)
            
            existing_count = async_to_sync(check_existing_statuses)()
            logger.info(f"[JOB] Found {existing_count} existing component statuses for execution: {job_id}")
            
            # If we already have component statuses, we don't need to extract from error
            # But we should still try to extract in case some components failed before reporting
            if existing_count > 0:
                logger.info(f"[JOB] Component statuses already exist ({existing_count}), but will still try to extract additional failed components from error message")
            
            # Find ALL component names mentioned in the error message
            # Pattern matches: "Component <Name>" or "Component<Name>" or "building Component <Name>"
            component_patterns = [
                r"Component\s+(\w+)",  # "Component Qdrant"
                r"building\s+Component\s+(\w+)",  # "building Component Qdrant"
                r"Error\s+building\s+Component\s+(\w+)",  # "Error building Component Qdrant"
            ]
            
            failed_components = set()
            for pattern in component_patterns:
                matches = re.findall(pattern, error_msg, re.IGNORECASE)
                if matches:
                    logger.debug(f"[JOB] Pattern '{pattern}' matched: {matches}")
                failed_components.update(matches)
            
            # Also try to find component names from common error patterns
            # Look for patterns like "QdrantVectorStoreComponent", "AgentComponent", etc.
            component_type_pattern = r"(\w+Component)\b"
            type_matches = re.findall(component_type_pattern, error_msg)
            if type_matches:
                logger.debug(f"[JOB] Component type pattern matched: {type_matches}")
            failed_components.update(type_matches)
            
            logger.info(f"[JOB] Extracted {len(failed_components)} unique component names from error: {failed_components}")
            
            if failed_components:
                logger.info(f"[JOB] Found {len(failed_components)} failed components in error message: {failed_components}")
                
                # Try to map component names to vertex IDs using flow.data structure
                # flow.data contains the graph nodes with their IDs and types
                vertex_id_map = {}
                try:
                    if flow and hasattr(flow, 'data') and flow.data:
                        flow_data = flow.data if isinstance(flow.data, dict) else {}
                        nodes = flow_data.get('nodes', []) or []
                        
                        for node in nodes:
                            node_id = node.get('id', '')
                            node_type = node.get('type', '')
                            node_data = node.get('data', {})
                            node_display_name = node_data.get('node', {}).get('display_name', '') if isinstance(node_data, dict) else ''
                            
                            # Map by component type (e.g., "QdrantVectorStoreComponent")
                            if node_type:
                                # Remove "Component" suffix for matching
                                type_base = node_type.replace('Component', '')
                                vertex_id_map[node_type] = node_id
                                vertex_id_map[type_base] = node_id
                            
                            # Map by display name
                            if node_display_name:
                                vertex_id_map[node_display_name] = node_id
                            
                            # Also map by node ID itself
                            vertex_id_map[node_id] = node_id
                            
                        logger.debug(f"[JOB] Built vertex ID map with {len(vertex_id_map)} entries")
                except Exception as map_err:
                    logger.warning(f"[JOB] Could not build vertex ID map from flow data: {map_err}")
                
                # Save component status for each failed component
                saved_count = 0
                for component_name in failed_components:
                    try:
                        # Try to find matching vertex_id, otherwise use component_name as ID
                        # First try exact match, then try partial match
                        vertex_id = None
                        if component_name in vertex_id_map:
                            vertex_id = vertex_id_map[component_name]
                        else:
                            # Try partial matching (e.g., "Qdrant" matches "QdrantVectorStoreComponent")
                            for key, vid in vertex_id_map.items():
                                if component_name.lower() in key.lower() or key.lower() in component_name.lower():
                                    vertex_id = vid
                                    break
                        
                        # If still no match, use component_name as vertex_id (fallback)
                        if not vertex_id:
                            vertex_id = component_name
                        
                        logger.info(f"[JOB] Saving component status: component_name={component_name}, vertex_id={vertex_id}")
                        update_component_status_sync(
                            execution_id=job_id,
                            run_id=run_id,
                            component_id=vertex_id,
                            status="FAILED",
                            component_name=component_name,
                            component_type=component_name if component_name.endswith("Component") else None,
                            error_message=error_msg[:1000],
                        )
                        saved_count += 1
                    except Exception as status_err:
                        logger.warning(f"[JOB] Failed to save component status for {component_name}: {status_err}")
                
                logger.info(f"[JOB] Saved component statuses for {saved_count}/{len(failed_components)} failed components")
        except Exception as status_save_err:
            logger.warning(f"[JOB] Failed to save component statuses during error handling: {status_save_err}")
        
        async def update_error():
            async with database_service.with_session() as session:
                execution = await session.get(WorkflowExecutionTable, job_id)
                if execution:
                    # Only update to FAILED if not already in a terminal state
                    # This prevents overwriting COMPLETED status if there's a race condition
                    if execution.status not in ("COMPLETED", "FAILED", "CANCELLED"):
                        execution.status = "FAILED"
                        execution.error_message = error_msg[:1000]  # Limit error message length
                        execution.completed_at = datetime.now(timezone.utc)
                        await session.commit()
                        logger.info(f"[JOB] Status updated to FAILED: job_id={job_id}")
                    else:
                        logger.warning(
                            f"[JOB] Not updating status to FAILED - already in terminal state: "
                            f"job_id={job_id}, current_status={execution.status}"
                        )
                else:
                    logger.warning(f"[JOB] Execution record not found for job_id={job_id} when updating error")
        
        async_to_sync(update_error)()
        
        # Check if retry is enabled and retry the workflow
        if retry_enabled:
            max_retries = context_data.get("max_retries", 10) if context_data else 10
            if retry_count < max_retries:
                # Increment retry count
                new_retry_count = retry_count + 1
                logger.info(
                    f"[JOB] Retry enabled: retrying workflow execution "
                    f"(attempt {new_retry_count}/{max_retries}): job_id={job_id}, run_id={run_id}"
                )
                
                # Update context_data with new retry count
                if context_data:
                    context_data["retry_count"] = new_retry_count
                else:
                    context_data = {"retry_count": new_retry_count}
                
                # Wait a bit before retrying (exponential backoff: 2^retry_count seconds, max 60s)
                import time
                wait_time = min(2 ** new_retry_count, 60)
                logger.info(f"[JOB] Waiting {wait_time} seconds before retry...")
                time.sleep(wait_time)
                
                # Create new run_id for retry
                from uuid import uuid4
                new_run_id = str(uuid4())
                
                # Retry the workflow execution
                try:
                    # Update execution record to show retry attempt
                    async def update_retry():
                        async with database_service.with_session() as session:
                            execution = await session.get(WorkflowExecutionTable, job_id)
                            if execution:
                                execution.status = "RUNNING"
                                execution.error_message = f"Retrying (attempt {new_retry_count}/{max_retries}): {error_msg[:500]}"
                                execution.started_at = datetime.now(timezone.utc)
                                await session.commit()
                    
                    async_to_sync(update_retry)()
                    
                    # Recursively call execute_workflow_job with new run_id and updated retry_count
                    return execute_workflow_job(
                        flow_id=flow_id,
                        user_id=user_id,
                        input_request_data=input_request_data,
                        context_data=context_data,
                        run_id=new_run_id,
                        job_id=job_id,  # Keep same job_id for tracking
                    )
                except Exception as retry_err:
                    logger.error(f"[JOB] Retry attempt {new_retry_count} also failed: {retry_err}")
                    # Save the retry error
                    try:
                        from langflow.api.v1.component_status import save_workflow_error_sync
                        save_workflow_error_sync(
                            flow_id=flow_id,
                            run_id=new_run_id,
                            error_message=f"Retry attempt {new_retry_count} failed: {str(retry_err)}",
                            execution_id=job_id,
                            error_type=type(retry_err).__name__,
                            retry_count=new_retry_count,
                        )
                    except Exception:
                        pass
                    raise
            else:
                logger.warning(
                    f"[JOB] Max retries ({max_retries}) reached for job_id={job_id}, "
                    f"stopping retry attempts"
                )
        
        raise

