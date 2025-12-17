"""API endpoints and utilities for tracking component execution status in background jobs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from langflow.api.utils import CurrentActiveUser, DbSession
from langflow.services.database.models.component_execution.model import ComponentExecutionStatusTable
from langflow.services.database.models.user.model import User
from langflow.services.database.models.workflow_execution.model import WorkflowExecutionTable
from langflow.services.database.models.runtime_output.model import RuntimeOutputTable
from langflow.services.database.models.workflow_error.model import WorkflowErrorTable
from langflow.services.deps import get_db_service

router = APIRouter(prefix="/component-status", tags=["component-status"])


async def update_component_status(
    execution_id: str,
    run_id: str,
    component_id: str,
    status: str,
    component_name: str | None = None,
    component_type: str | None = None,
    error_message: str | None = None,
    output_data: dict[str, Any] | None = None,
) -> ComponentExecutionStatusTable:
    """
    Update or create component execution status.
    
    This function can be called from the Celery worker to report component status.
    It's designed to be called from within the worker process.
    
    Args:
        execution_id: The workflow execution/job ID
        run_id: The workflow run identifier
        component_id: The component/node ID
        status: Component status (PENDING, RUNNING, COMPLETED, FAILED)
        component_name: Optional component display name
        component_type: Optional component type/class name
        error_message: Optional error message if failed
        output_data: Optional output data if completed
        
    Returns:
        ComponentExecutionStatusTable instance
    """
    database_service = get_db_service()
    
    async with database_service.with_session() as session:
        # Check if component status already exists
        result = await session.exec(
            select(ComponentExecutionStatusTable).where(
                ComponentExecutionStatusTable.execution_id == execution_id,
                ComponentExecutionStatusTable.component_id == component_id,
            )
        )
        component_status = result.first()
        
        now = datetime.now(timezone.utc)
        
        if component_status:
            # Update existing record
            component_status.status = status
            component_status.updated_at = now
            
            if status == "RUNNING" and not component_status.started_at:
                component_status.started_at = now
            elif status in ("COMPLETED", "FAILED"):
                component_status.completed_at = now
                if output_data:
                    component_status.output_data = output_data
                if error_message:
                    component_status.error_message = error_message
                    
            if component_name:
                component_status.component_name = component_name
            if component_type:
                component_status.component_type = component_type
                
            await session.commit()
            await session.refresh(component_status)
        else:
            # Create new record
            component_status = ComponentExecutionStatusTable(
                id=uuid4(),
                execution_id=execution_id,
                run_id=run_id,
                component_id=component_id,
                component_name=component_name,
                component_type=component_type,
                status=status,
                started_at=now if status == "RUNNING" else None,
                completed_at=now if status in ("COMPLETED", "FAILED") else None,
                error_message=error_message,
                output_data=output_data,
                created_at=now,
                updated_at=now,
            )
            session.add(component_status)
            await session.commit()
            await session.refresh(component_status)
        
        return component_status


async def save_runtime_output(
    flow_id: str,
    run_id: str,
    component_id: str,
    subject: str,
    payload: dict[str, Any],
    component_name: str | None = None,
    component_type: str | None = None,
) -> RuntimeOutputTable:
    """
    Save runtime output message to database.
    
    This function is called when consuming messages from NATS to persist
    them in PostgreSQL for later retrieval.
    
    Args:
        flow_id: Workflow ID
        run_id: Run/session ID
        component_id: Component ID
        subject: NATS subject
        payload: NATS message payload
        component_name: Optional component display name
        component_type: Optional component type/class name
        
    Returns:
        RuntimeOutputTable instance
    """
    database_service = get_db_service()
    
    async with database_service.with_session() as session:
        # Check if message already exists (deduplication by message_id)
        message_id = payload.get("message_id")
        if message_id:
            result = await session.exec(
                select(RuntimeOutputTable).where(
                    RuntimeOutputTable.message_id == message_id
                )
            )
            existing = result.first()
            if existing:
                # Message already saved, return existing
                return existing
        
        # Create new runtime output record
        runtime_output = RuntimeOutputTable.from_nats_message(
            flow_id=flow_id,
            run_id=run_id,
            component_id=component_id,
            subject=subject,
            payload=payload,
            component_name=component_name,
            component_type=component_type,
        )
        
        session.add(runtime_output)
        await session.commit()
        await session.refresh(runtime_output)
        
        return runtime_output


def save_runtime_output_sync(
    flow_id: str,
    run_id: str,
    component_id: str,
    subject: str,
    payload: dict[str, Any],
    component_name: str | None = None,
    component_type: str | None = None,
) -> None:
    """
    Synchronous wrapper for save_runtime_output.
    
    This can be called from sync contexts (like Celery workers) to save
    runtime output messages to the database.
    
    Uses ThreadPoolExecutor to run async code in a separate thread with its own event loop,
    avoiding the "AsyncToSync in the same thread as an async event loop" error.
    
    Args:
        flow_id: Workflow ID
        run_id: Run/session ID
        component_id: Component ID
        subject: NATS subject
        payload: NATS message payload
        component_name: Optional component display name
        component_type: Optional component type/class name
    """
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    
    def run_in_thread():
        """Run async function in a new thread with its own event loop."""
        # Create a new event loop for this thread
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # Run the async function
            loop.run_until_complete(
                save_runtime_output(
                    flow_id=flow_id,
                    run_id=run_id,
                    component_id=component_id,
                    subject=subject,
                    payload=payload,
                    component_name=component_name,
                    component_type=component_type,
                )
            )
        finally:
            loop.close()
    
    try:
        # Run in a thread pool executor to avoid async/sync conflicts
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(run_in_thread).result(timeout=10.0)
    except Exception as e:
        # Log but don't fail - message consumption should continue
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to save runtime output to database: {e}", exc_info=True)


def update_component_status_sync(
    execution_id: str,
    run_id: str,
    component_id: str,
    status: str,
    component_name: str | None = None,
    component_type: str | None = None,
    error_message: str | None = None,
    output_data: dict[str, Any] | None = None,
) -> None:
    """
    Synchronous wrapper for update_component_status.
    
    This can be called from Celery worker (sync context) to report component status.
    Uses asyncio.run() to create a new event loop, avoiding conflicts with existing async contexts.
    
    Args:
        execution_id: The workflow execution/job ID
        run_id: The workflow run identifier
        component_id: The component/node ID
        status: Component status (PENDING, RUNNING, COMPLETED, FAILED)
        component_name: Optional component display name
        component_type: Optional component type/class name
        error_message: Optional error message if failed
        output_data: Optional output data if completed
    """
    import asyncio
    import logging
    import threading
    
    logger = logging.getLogger(__name__)
    
    try:
        logger.info(
            f"[COMPONENT_STATUS] Reporting status: execution_id={execution_id}, "
            f"component_id={component_id}, status={status}"
        )
        
        # Check if we're in an async context (e.g., inside async_to_sync)
        # When called from Celery worker inside async_to_sync(simple_run_flow),
        # we need to use a thread pool to avoid "event loop is running" error
        try:
            loop = asyncio.get_running_loop()
            # We're in an async context - use thread pool executor to run in separate thread
            # This avoids conflicts with the existing event loop
            import concurrent.futures
            
            def run_in_new_loop():
                # Create a new event loop in this thread
                new_loop = asyncio.new_event_loop()
                asyncio.set_event_loop(new_loop)
                try:
                    return new_loop.run_until_complete(
                        update_component_status(
                            execution_id=execution_id,
                            run_id=run_id,
                            component_id=component_id,
                            status=status,
                            component_name=component_name,
                            component_type=component_type,
                            error_message=error_message,
                            output_data=output_data,
                        )
                    )
                finally:
                    new_loop.close()
            
            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(run_in_new_loop)
                future.result(timeout=5)  # 5 second timeout
        except RuntimeError:
            # No running loop - we can use asyncio.run() directly
            asyncio.run(
                update_component_status(
                    execution_id=execution_id,
                    run_id=run_id,
                    component_id=component_id,
                    status=status,
                    component_name=component_name,
                    component_type=component_type,
                    error_message=error_message,
                    output_data=output_data,
                )
            )
        
        logger.info(
            f"[COMPONENT_STATUS] Successfully reported status: execution_id={execution_id}, "
            f"component_id={component_id}, status={status}"
        )
    except Exception as e:
        logger.error(
            f"[COMPONENT_STATUS] Failed to report status: execution_id={execution_id}, "
            f"component_id={component_id}, status={status}, error={str(e)}",
            exc_info=True
        )
        # Don't raise - we don't want to fail workflow execution if status reporting fails


@router.get("/{execution_id}/components")
async def get_component_statuses(
    execution_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Get all component execution statuses for a workflow execution.
    
    Args:
        execution_id: The workflow execution/job ID
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - execution_id: The execution ID
        - run_id: The run ID
        - components: List of component status objects
    """
    # Verify execution exists
    execution = await session.get(WorkflowExecutionTable, execution_id)
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution {execution_id} not found"
        )
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    # Get all component statuses for this execution
    result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == execution_id
        ).order_by(ComponentExecutionStatusTable.created_at)
    )
    components = result.all()
    
    # Log for debugging
    import logging
    logger = logging.getLogger(__name__)
    logger.info(
        f"[COMPONENT_STATUS_API] get_component_statuses: execution_id={execution_id}, "
        f"found {len(components)} component statuses"
    )
    
    # Log component IDs for debugging
    if len(components) > 0:
        component_ids = [comp.component_id for comp in components[:10]]  # First 10
        logger.debug(
            f"[COMPONENT_STATUS_API] Component IDs: {component_ids}"
        )
    else:
        logger.warning(
            f"[COMPONENT_STATUS_API] No component statuses found for execution_id={execution_id}. "
            f"This could mean: 1) Workflow failed before components could report, 2) Component status reporting failed, "
            f"3) This is an old execution from before component status reporting was implemented"
        )
    
    return {
        "execution_id": execution_id,
        "run_id": execution.run_id,
        "components": [
            {
                "component_id": comp.component_id,
                "component_name": comp.component_name,
                "component_type": comp.component_type,
                "status": comp.status,
                "started_at": comp.started_at.isoformat() if comp.started_at else None,
                "completed_at": comp.completed_at.isoformat() if comp.completed_at else None,
                "error_message": comp.error_message,
            }
            for comp in components
        ],
    }


@router.get("/{execution_id}/components/{component_id}")
async def get_component_status(
    execution_id: str,
    component_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Get status for a specific component in a workflow execution.
    
    Args:
        execution_id: The workflow execution/job ID
        component_id: The component/node ID
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing component status information
    """
    # Verify execution exists
    execution = await session.get(WorkflowExecutionTable, execution_id)
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution {execution_id} not found"
        )
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    # Get component status
    result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == execution_id,
            ComponentExecutionStatusTable.component_id == component_id,
        )
    )
    component_status = result.first()
    
    if not component_status:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component {component_id} not found in execution {execution_id}"
        )
    
    return {
        "execution_id": execution_id,
        "run_id": execution.run_id,
        "component_id": component_status.component_id,
        "component_name": component_status.component_name,
        "component_type": component_status.component_type,
        "status": component_status.status,
        "started_at": component_status.started_at.isoformat() if component_status.started_at else None,
        "completed_at": component_status.completed_at.isoformat() if component_status.completed_at else None,
        "error_message": component_status.error_message,
        "output_data": component_status.output_data,
    }


@router.post("/runtime-output")
async def save_runtime_output_endpoint(
    flow_id: str,
    run_id: str,
    component_id: str,
    subject: str,
    payload: dict[str, Any],
    component_name: str | None = None,
    component_type: str | None = None,
) -> dict[str, Any]:
    """
    API endpoint to save runtime output message to database.
    
    This endpoint is called by the executor node after publishing to NATS
    to persist messages in PostgreSQL.
    """
    try:
        runtime_output = await save_runtime_output(
            flow_id=flow_id,
            run_id=run_id,
            component_id=component_id,
            subject=subject,
            payload=payload,
            component_name=component_name,
            component_type=component_type,
        )
        return {
            "success": True,
            "id": str(runtime_output.id),
            "message_id": runtime_output.message_id,
        }
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Failed to save runtime output via API: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to save runtime output: {str(e)}"
        )


@router.post("/{execution_id}/retroactive-extract")
async def retroactive_extract_component_statuses(
    execution_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Retroactively extract and save component statuses from a failed execution's error message.
    
    This endpoint is used for old executions that failed before component status reporting
    was implemented. It extracts component names from the error message and saves them
    as component statuses.
    
    Args:
        execution_id: The workflow execution/job ID
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - execution_id: The execution ID
        - extracted_count: Number of component statuses extracted and saved
        - components: List of extracted component statuses
    """
    import logging
    import re
    from uuid import UUID
    
    logger = logging.getLogger(__name__)
    
    # Verify execution exists
    execution = await session.get(WorkflowExecutionTable, execution_id)
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution {execution_id} not found"
        )
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    # Check if execution is failed
    if execution.status != "FAILED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Execution {execution_id} is not in FAILED status (current: {execution.status})"
        )
    
    # Check if component statuses already exist
    existing_result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == execution_id
        )
    )
    existing_components = existing_result.all()
    
    if len(existing_components) > 0:
        logger.info(
            f"[RETROACTIVE_EXTRACT] Execution {execution_id} already has {len(existing_components)} component statuses, skipping extraction"
        )
        return {
            "execution_id": execution_id,
            "extracted_count": 0,
            "message": f"Execution already has {len(existing_components)} component statuses",
            "components": [],
        }
    
    # Get error message
    error_msg = execution.error_message or ""
    
    # Check if error message is meaningful (not just a task name like 'langflow.jobs.execute_workflow')
    # If error message is too short or looks like a task name, we'll try to extract ALL components from the flow
    # and mark them as failed (since we don't know which specific ones failed)
    is_meaningful_error = error_msg and len(error_msg) > 50 and "Component" in error_msg
    
    if not is_meaningful_error:
        logger.warning(
            f"[RETROACTIVE_EXTRACT] Execution {execution_id} has no meaningful error message: {error_msg[:100]}. "
            f"Will attempt to extract all components from flow and mark as failed."
        )
        # Don't return early - continue to extract all components from flow
    
    logger.info(f"[RETROACTIVE_EXTRACT] Extracting component statuses from error message for execution: {execution_id}")
    logger.info(f"[RETROACTIVE_EXTRACT] Error message (first 500 chars): {error_msg[:500]}")
    
    # Get flow data to map component names to vertex IDs
    from langflow.services.database.models.flow.model import Flow
    
    flow_result = await session.exec(
        select(Flow).where(Flow.id == execution.flow_id)
    )
    flow = flow_result.first()
    
    if not flow:
        logger.warning(f"[RETROACTIVE_EXTRACT] Flow {execution.flow_id} not found for execution {execution_id}")
        return {
            "execution_id": execution_id,
            "extracted_count": 0,
            "message": "Flow not found",
            "components": [],
        }
    
    # Build vertex ID map from flow.data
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
            
            logger.info(f"[RETROACTIVE_EXTRACT] Built vertex ID map with {len(vertex_id_map)} entries")
    except Exception as map_err:
        logger.warning(f"[RETROACTIVE_EXTRACT] Could not build vertex ID map from flow data: {map_err}")
    
    # Extract component names from error message
    component_patterns = [
        r"Component\s+(\w+)",  # "Component Qdrant"
        r"building\s+Component\s+(\w+)",  # "building Component Qdrant"
        r"Error\s+building\s+Component\s+(\w+)",  # "Error building Component Qdrant"
    ]
    
    failed_components = set()
    for pattern in component_patterns:
        matches = re.findall(pattern, error_msg, re.IGNORECASE)
        if matches:
            logger.debug(f"[RETROACTIVE_EXTRACT] Pattern '{pattern}' matched: {matches}")
        failed_components.update(matches)
    
    # Also try to find component names from common error patterns
    component_type_pattern = r"(\w+Component)\b"
    type_matches = re.findall(component_type_pattern, error_msg)
    if type_matches:
        logger.debug(f"[RETROACTIVE_EXTRACT] Component type pattern matched: {type_matches}")
    failed_components.update(type_matches)
    
    logger.info(f"[RETROACTIVE_EXTRACT] Extracted {len(failed_components)} unique component names from error: {failed_components}")
    
    # If no components found in error message AND error message is not meaningful,
    # extract ALL components from the flow and mark them as failed
    if not failed_components and not is_meaningful_error:
        logger.info(
            f"[RETROACTIVE_EXTRACT] No component names found in error message. "
            f"Extracting ALL components from flow and marking as failed."
        )
        
        # Extract all component IDs from flow.data
        if flow and hasattr(flow, 'data') and flow.data:
            flow_data = flow.data if isinstance(flow.data, dict) else {}
            nodes = flow_data.get('nodes', []) or []
            
            for node in nodes:
                node_id = node.get('id', '')
                node_type = node.get('type', '')
                node_data = node.get('data', {})
                node_display_name = node_data.get('node', {}).get('display_name', '') if isinstance(node_data, dict) else ''
                
                if node_id and node_type:
                    # Use display name if available, otherwise use type
                    component_name = node_display_name or node_type
                    failed_components.add(component_name)
                    # Also map it in vertex_id_map for later use
                    vertex_id_map[component_name] = node_id
                    vertex_id_map[node_type] = node_id
                    if node_display_name:
                        vertex_id_map[node_display_name] = node_id
            
            logger.info(f"[RETROACTIVE_EXTRACT] Extracted {len(failed_components)} components from flow data")
    
    if not failed_components:
        logger.warning(f"[RETROACTIVE_EXTRACT] No component names found in error message or flow data for execution {execution_id}")
        return {
            "execution_id": execution_id,
            "extracted_count": 0,
            "message": "No component names found in error message or flow data",
            "components": [],
        }
    
    # Save component statuses
    saved_components = []
    saved_count = 0
    
    for component_name in failed_components:
        try:
            # Try to find matching vertex_id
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
            
            # Check if component status already exists (shouldn't, but check anyway)
            existing = await session.exec(
                select(ComponentExecutionStatusTable).where(
                    ComponentExecutionStatusTable.execution_id == execution_id,
                    ComponentExecutionStatusTable.component_id == vertex_id,
                )
            )
            if existing.first():
                logger.debug(f"[RETROACTIVE_EXTRACT] Component status already exists for {component_name} ({vertex_id}), skipping")
                continue
            
            # Create component status
            now = datetime.now(timezone.utc)
            component_status = ComponentExecutionStatusTable(
                id=uuid4(),
                execution_id=execution_id,
                run_id=execution.run_id,
                component_id=vertex_id,
                component_name=component_name,
                component_type=component_name if component_name.endswith("Component") else None,
                status="FAILED",
                started_at=None,  # We don't know when it started
                completed_at=execution.completed_at or now,
                error_message=error_msg[:1000],  # Limit error message length
            )
            
            session.add(component_status)
            saved_components.append({
                "component_id": vertex_id,
                "component_name": component_name,
                "status": "FAILED",
            })
            saved_count += 1
            
            logger.info(f"[RETROACTIVE_EXTRACT] Saved component status: component_name={component_name}, vertex_id={vertex_id}")
        except Exception as status_err:
            logger.warning(f"[RETROACTIVE_EXTRACT] Failed to save component status for {component_name}: {status_err}")
    
    # Commit all changes
    await session.commit()
    
    logger.info(f"[RETROACTIVE_EXTRACT] Saved {saved_count}/{len(failed_components)} component statuses for execution {execution_id}")
    
    return {
        "execution_id": execution_id,
        "extracted_count": saved_count,
        "message": f"Extracted and saved {saved_count} component statuses",
        "components": saved_components,
    }


async def save_workflow_error(
    flow_id: str,
    run_id: str,
    error_message: str,
    execution_id: str | None = None,
    component_id: str | None = None,
    component_name: str | None = None,
    component_type: str | None = None,
    stream_topic: str | None = None,
    error_type: str | None = None,
    error_details: dict[str, Any] | None = None,
    retry_count: int = 0,
) -> WorkflowErrorTable:
    """
    Save workflow execution error to database.
    
    This function is called when errors occur during workflow execution
    to persist them for analysis and debugging.
    
    Args:
        flow_id: Workflow ID
        run_id: Run/session ID
        error_message: Error message
        execution_id: Optional execution/job ID
        component_id: Optional component ID where error occurred
        component_name: Optional component display name
        component_type: Optional component type/class name
        stream_topic: Optional NATS stream topic
        error_type: Optional error type/class name
        error_details: Optional additional error details (stack trace, context, etc.)
        retry_count: Number of retries attempted
        
    Returns:
        WorkflowErrorTable instance
    """
    database_service = get_db_service()
    
    async with database_service.with_session() as session:
        error = WorkflowErrorTable(
            flow_id=flow_id,
            run_id=run_id,
            execution_id=execution_id,
            component_id=component_id,
            component_name=component_name,
            component_type=component_type,
            stream_topic=stream_topic,
            error_message=error_message,
            error_type=error_type,
            error_details=error_details,
            retry_count=retry_count,
        )
        
        session.add(error)
        await session.commit()
        await session.refresh(error)
        
        return error


def save_workflow_error_sync(
    flow_id: str,
    run_id: str,
    error_message: str,
    execution_id: str | None = None,
    component_id: str | None = None,
    component_name: str | None = None,
    component_type: str | None = None,
    stream_topic: str | None = None,
    error_type: str | None = None,
    error_details: dict[str, Any] | None = None,
    retry_count: int = 0,
) -> None:
    """
    Synchronous wrapper for save_workflow_error.
    
    This can be called from sync contexts (like Celery workers) to save
    workflow errors to the database.
    
    Uses ThreadPoolExecutor to run async code in a separate thread with its own event loop,
    avoiding the "AsyncToSync in the same thread as an async event loop" error.
    """
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    
    def run_in_thread():
        """Run async function in a new thread with its own event loop."""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(
                save_workflow_error(
                    flow_id=flow_id,
                    run_id=run_id,
                    error_message=error_message,
                    execution_id=execution_id,
                    component_id=component_id,
                    component_name=component_name,
                    component_type=component_type,
                    stream_topic=stream_topic,
                    error_type=error_type,
                    error_details=error_details,
                    retry_count=retry_count,
                )
            )
        finally:
            loop.close()
    
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(run_in_thread).result(timeout=10.0)
    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(f"Failed to save workflow error to database: {e}", exc_info=True)
