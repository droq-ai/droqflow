"""API endpoints and utilities for tracking component execution status in background jobs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
import asyncio
import json
from langflow.api.utils import CurrentActiveUser, DbSession
from langflow.services.database.models.component_execution.model import ComponentExecutionStatusTable
from langflow.services.database.models.user.model import User
from langflow.services.database.models.workflow_execution.model import WorkflowExecutionTable
from langflow.services.database.models.runtime_output.model import RuntimeOutputTable
from langflow.services.database.models.workflow_error.model import WorkflowErrorTable
from langflow.services.deps import get_db_service

router = APIRouter(prefix="/component-status", tags=["component-status"])


async def update_component_status(
    run_id: str,
    component_id: str,
    status: str,
    component_name: str | None = None,
    component_type: str | None = None,
    error_message: str | None = None,
    output_data: dict[str, Any] | None = None,
    execution_time: float | None = None,
    execution_id: str | None = None,  # Optional, defaults to run_id (for database column)
) -> ComponentExecutionStatusTable | None:
    """
    Update or create component execution status.
    
    This function can be called from the Celery worker to report component status.
    It's designed to be called from within the worker process.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID, primary API identifier)
        component_id: The component/node ID
        status: Component status (PENDING, RUNNING, COMPLETED, FAILED)
        component_name: Optional component display name
        component_type: Optional component type/class name
        error_message: Optional error message if failed
        output_data: Optional output data if completed
        execution_time: Optional execution time in seconds
        execution_id: Optional execution_id (defaults to run_id, used for database column)
        
    Returns:
        ComponentExecutionStatusTable instance, or None if workflow execution doesn't exist
    """
    database_service = get_db_service()
    
    async with database_service.with_session() as session:
        # Find the execution to get its execution_id (may differ from run_id for old records)
        execution = None
        stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.run_id == run_id)
        result = await session.exec(stmt)
        execution = result.first()
        
        # If not found by run_id, try by execution_id (backward compatibility)
        if not execution:
            stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.execution_id == run_id)
            result = await session.exec(stmt)
            execution = result.first()
        
        # If execution doesn't exist, we can't create component status (foreign key constraint)
        # This can happen if the workflow execution failed to be created or there's a race condition
        if not execution:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(
                f"[COMPONENT_STATUS] Cannot create component status: "
                f"Workflow execution with run_id={run_id} not found. "
                f"Skipping component status update for component_id={component_id}, status={status}"
            )
            # Return None to indicate the status update was skipped
            return None
        
        # Use execution's execution_id (may differ from run_id for old records)
        execution_id_to_use = execution.execution_id
        
        # Check if component status already exists - query by execution_id (database column)
        result = await session.exec(
            select(ComponentExecutionStatusTable).where(
                ComponentExecutionStatusTable.execution_id == execution_id_to_use,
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
                # Use execution_time to calculate accurate started_at if provided
                if execution_time is not None and execution_time > 0:
                    from datetime import timedelta
                    component_status.started_at = now - timedelta(seconds=execution_time)
                elif not component_status.started_at:
                    # Fallback: if started_at was never set, set it to completed_at (0ms duration)
                    component_status.started_at = now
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
            # Calculate started_at based on execution_time if provided
            started_at = None
            if status == "RUNNING":
                started_at = now
            elif status in ("COMPLETED", "FAILED"):
                if execution_time is not None and execution_time > 0:
                    from datetime import timedelta
                    started_at = now - timedelta(seconds=execution_time)
                # If no execution_time, started_at remains None (will show 0ms duration)
            
            component_status = ComponentExecutionStatusTable(
                id=uuid4(),
                execution_id=execution_id_to_use,  # Database column (use execution's execution_id)
                run_id=run_id,
                component_id=component_id,
                component_name=component_name,
                component_type=component_type,
                status=status,
                started_at=started_at,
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
    run_id: str,
    component_id: str,
    status: str,
    component_name: str | None = None,
    component_type: str | None = None,
    error_message: str | None = None,
    output_data: dict[str, Any] | None = None,
    execution_time: float | None = None,
) -> None:
    """
    Synchronous wrapper for update_component_status.
    
    This can be called from Celery worker (sync context) to report component status.
    Uses asyncio.run() to create a new event loop, avoiding conflicts with existing async contexts.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID)
        component_id: The component/node ID
        status: Component status (PENDING, RUNNING, COMPLETED, FAILED)
        component_name: Optional component display name
        component_type: Optional component type/class name
        error_message: Optional error message if failed
        output_data: Optional output data if completed
        execution_time: Optional execution time in seconds
    """
    import asyncio
    import logging
    import threading
    
    logger = logging.getLogger(__name__)
    
    try:
        logger.info(
            f"[COMPONENT_STATUS] Reporting status: run_id={run_id}, "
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
                            execution_id=run_id,
                            run_id=run_id,
                            component_id=component_id,
                            status=status,
                            component_name=component_name,
                            component_type=component_type,
                            error_message=error_message,
                            output_data=output_data,
                            execution_time=execution_time,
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
                    execution_id=run_id,
                    run_id=run_id,
                    component_id=component_id,
                    status=status,
                    component_name=component_name,
                    component_type=component_type,
                    error_message=error_message,
                    output_data=output_data,
                    execution_time=execution_time,
                )
            )
        
        logger.info(
            f"[COMPONENT_STATUS] Successfully reported status: run_id={run_id}, "
            f"component_id={component_id}, status={status}"
        )
    except Exception as e:
        logger.error(
            f"[COMPONENT_STATUS] Failed to report status: run_id={run_id}, "
            f"component_id={component_id}, status={status}, error={str(e)}",
            exc_info=True
        )
        # Don't raise - we don't want to fail workflow execution if status reporting fails


@router.get("/{run_id}/components")
async def get_component_statuses(
    run_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Get all component execution statuses for a workflow execution.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: The run ID
        - components: List of component status objects
    """
    # Verify execution exists - query by run_id first (primary identifier)
    # Then try by execution_id if not found (for backward compatibility with old records where execution_id != run_id)
    execution = None
    stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.run_id == run_id)
    result = await session.exec(stmt)
    execution = result.first()
    
    # If not found by run_id, try by execution_id (backward compatibility with old records)
    # This handles cases where execution_id != run_id (from before the refactoring)
    if not execution:
        stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.execution_id == run_id)
        result = await session.exec(stmt)
        execution = result.first()
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution with run_id {run_id} not found"
        )
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    # Get all component statuses for this run - query by execution_id (run_id = execution_id)
    result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == run_id
        ).order_by(ComponentExecutionStatusTable.created_at)
    )
    components = result.all()
    
    # Log for debugging
    import logging
    logger = logging.getLogger(__name__)
    logger.info(
        f"[COMPONENT_STATUS_API] get_component_statuses: run_id={run_id}, "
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
            f"[COMPONENT_STATUS_API] No component statuses found for run_id={run_id}. "
            f"This could mean: 1) Workflow failed before components could report, 2) Component status reporting failed, "
            f"3) This is an old execution from before component status reporting was implemented"
        )
    
    return {
        "run_id": run_id,
        "components": [
            {
                "component_id": comp.component_id,
                "component_name": comp.component_name,
                "component_type": comp.component_type,
                "status": comp.status,
                "started_at": comp.started_at.isoformat() if comp.started_at else None,
                "completed_at": comp.completed_at.isoformat() if comp.completed_at else None,
                "execution_time": (
                    (comp.completed_at - comp.started_at).total_seconds()
                    if comp.started_at and comp.completed_at
                    else None
                ),
                "error_message": comp.error_message,
            }
            for comp in components
        ],
    }


@router.get("/{run_id}/stream")
async def stream_component_statuses(
    run_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
):
    """
    Stream component execution statuses for a workflow execution via Server-Sent Events (SSE).
    
    This endpoint provides real-time component status updates, replacing the need for
    client-side polling. It streams updates as they happen in the database.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        StreamingResponse with Server-Sent Events containing component status updates
    """
    # Verify execution exists and user has access
    execution = None
    stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.run_id == run_id)
    result = await session.exec(stmt)
    execution = result.first()
    
    if not execution:
        stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.execution_id == run_id)
        result = await session.exec(stmt)
        execution = result.first()
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution with run_id {run_id} not found"
        )
    
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    execution_id_to_query = execution.execution_id if execution else run_id
    
    async def generate_status_stream():
        """Generator that yields SSE events with component status updates."""
        last_known_statuses = {}
        database_service = get_db_service()
        initial_state_sent = False
        
        try:
            while True:
                # Use a new session for each query to avoid connection issues
                async with database_service.with_session() as db_session:
                    # Refresh execution status
                    execution_refreshed = await db_session.get(WorkflowExecutionTable, execution_id_to_query)
                    if not execution_refreshed:
                        # Try by run_id
                        stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.run_id == run_id)
                        result = await db_session.exec(stmt)
                        execution_refreshed = result.first()
                    
                    if not execution_refreshed:
                        yield f"event: error\n"
                        yield f"data: {json.dumps({'error': 'Execution not found'})}\n\n"
                        break
                    
                    # Get current component statuses
                    result = await db_session.exec(
                        select(ComponentExecutionStatusTable).where(
                            ComponentExecutionStatusTable.execution_id == execution_id_to_query
                        ).order_by(ComponentExecutionStatusTable.created_at)
                    )
                    components = result.all()
                    
                    # Send initial state immediately when client connects (if not sent yet)
                    # CRITICAL: Always send initial state, even if job is already completed.
                    # This ensures clients that connect after the job completes still get the data.
                    if not initial_state_sent:
                        status_data = {
                            "run_id": run_id,
                            "components": [
                                {
                                    "component_id": comp.component_id,
                                    "component_name": comp.component_name,
                                    "component_type": comp.component_type,
                                    "status": comp.status,
                                    "started_at": comp.started_at.isoformat() if comp.started_at else None,
                                    "completed_at": comp.completed_at.isoformat() if comp.completed_at else None,
                                    "execution_time": (
                                        (comp.completed_at - comp.started_at).total_seconds()
                                        if comp.started_at and comp.completed_at
                                        else None
                                    ),
                                    "error_message": comp.error_message,
                                }
                                for comp in components
                            ],
                        }
                        yield f"data: {json.dumps(status_data)}\n\n"
                        # Initialize last_known_statuses with current state
                        last_known_statuses = {
                            comp.component_id: {
                                "status": comp.status,
                                "updated_at": comp.updated_at.isoformat() if comp.updated_at else None,
                            }
                            for comp in components
                        }
                        initial_state_sent = True
                    
                    # Check if execution is complete
                    if execution_refreshed.status in ("COMPLETED", "FAILED", "CANCELLED"):
                        # If we just sent the initial state and job is already complete, we can end immediately
                        # Otherwise, send final update with all components to ensure we have the latest state
                        if initial_state_sent and components:
                            # Re-fetch components to get latest state (in case statuses changed)
                            result = await db_session.exec(
                                select(ComponentExecutionStatusTable).where(
                                    ComponentExecutionStatusTable.execution_id == execution_id_to_query
                                ).order_by(ComponentExecutionStatusTable.created_at)
                            )
                            components = result.all()
                            
                            # Only send update if there are changes or if we haven't sent initial state yet
                            # (initial state was already sent above, so this is just to ensure final state)
                            status_data = {
                                "run_id": run_id,
                                "components": [
                                    {
                                        "component_id": comp.component_id,
                                        "component_name": comp.component_name,
                                        "component_type": comp.component_type,
                                        "status": comp.status,
                                        "started_at": comp.started_at.isoformat() if comp.started_at else None,
                                        "completed_at": comp.completed_at.isoformat() if comp.completed_at else None,
                                        "execution_time": (
                                            (comp.completed_at - comp.started_at).total_seconds()
                                            if comp.started_at and comp.completed_at
                                            else None
                                        ),
                                        "error_message": comp.error_message,
                                    }
                                    for comp in components
                                ],
                            }
                            yield f"data: {json.dumps(status_data)}\n\n"
                        
                        yield f"event: end\n"
                        yield f"data: {json.dumps({'status': execution_refreshed.status})}\n\n"
                        break
                    
                    # Get current component statuses (ordered by updated_at for change detection)
                    result = await db_session.exec(
                        select(ComponentExecutionStatusTable).where(
                            ComponentExecutionStatusTable.execution_id == execution_id_to_query
                        ).order_by(ComponentExecutionStatusTable.updated_at.desc())
                    )
                    components = result.all()
                    
                    # Check for changes (only after initial state sent)
                    if initial_state_sent:
                        current_statuses = {
                            comp.component_id: {
                                "status": comp.status,
                                "updated_at": comp.updated_at.isoformat() if comp.updated_at else None,
                            }
                            for comp in components
                        }
                        
                        # Find changed or new components
                        changed_components = []
                        for comp in components:
                            comp_id = comp.component_id
                            comp_status = comp.status
                            
                            # Check if this is a new component or status changed
                            if comp_id not in last_known_statuses:
                                changed_components.append(comp)
                            elif last_known_statuses[comp_id]["status"] != comp_status:
                                changed_components.append(comp)
                        
                        # If there are changes, send update
                        if changed_components:
                            status_data = {
                                "run_id": run_id,
                                "components": [
                                    {
                                        "component_id": comp.component_id,
                                        "component_name": comp.component_name,
                                        "component_type": comp.component_type,
                                        "status": comp.status,
                                        "started_at": comp.started_at.isoformat() if comp.started_at else None,
                                        "completed_at": comp.completed_at.isoformat() if comp.completed_at else None,
                                        "execution_time": (
                                            (comp.completed_at - comp.started_at).total_seconds()
                                            if comp.started_at and comp.completed_at
                                            else None
                                        ),
                                        "error_message": comp.error_message,
                                    }
                                    for comp in changed_components
                                ],
                            }
                            
                            yield f"data: {json.dumps(status_data)}\n\n"
                            # Update last_known_statuses with current state
                            last_known_statuses = current_statuses
                
                # Wait before next check (polling interval)
                await asyncio.sleep(0.5)  # Check every 500ms for real-time updates
                
        except asyncio.CancelledError:
            # Client disconnected
            pass
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Error in status stream for run_id={run_id}: {e}", exc_info=True)
            yield f"event: error\n"
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    
    return StreamingResponse(
        generate_status_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        }
    )


@router.get("/{run_id}/components/{component_id}")
async def get_component_status(
    run_id: str,
    component_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Get status for a specific component in a workflow execution.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID)
        component_id: The component/node ID
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing component status information
    """
    # Verify execution exists - query by run_id first (primary identifier)
    # Then try by execution_id if not found (for backward compatibility)
    execution = None
    stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.run_id == run_id)
    result = await session.exec(stmt)
    execution = result.first()
    
    # If not found by run_id, try by execution_id (backward compatibility with old records)
    if not execution:
        stmt = select(WorkflowExecutionTable).where(WorkflowExecutionTable.execution_id == run_id)
        result = await session.exec(stmt)
        execution = result.first()
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution with run_id {run_id} not found"
        )
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this execution"
        )
    
    # Get component status - use execution's execution_id (may differ from run_id for old records)
    execution_id_to_query = execution.execution_id if execution else run_id
    
    result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == execution_id_to_query,
            ComponentExecutionStatusTable.component_id == component_id,
        )
    )
    component_status = result.first()
    
    if not component_status:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Component {component_id} not found in run {run_id}"
        )
    
    return {
        "run_id": run_id,
        "component_id": component_status.component_id,
        "component_name": component_status.component_name,
        "component_type": component_status.component_type,
        "status": component_status.status,
        "started_at": component_status.started_at.isoformat() if component_status.started_at else None,
        "completed_at": component_status.completed_at.isoformat() if component_status.completed_at else None,
        "execution_time": (
            (component_status.completed_at - component_status.started_at).total_seconds()
            if component_status.started_at and component_status.completed_at
            else None
        ),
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


@router.post("/{run_id}/retroactive-extract")
async def retroactive_extract_component_statuses(
    run_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
) -> dict[str, Any]:
    """
    Retroactively extract and save component statuses from a failed execution's error message.
    
    This endpoint is used for old executions that failed before component status reporting
    was implemented. It extracts component names from the error message and saves them
    as component statuses.
    
    Args:
        run_id: The workflow run identifier (same as Celery job ID)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: The run ID
        - extracted_count: Number of component statuses extracted and saved
        - components: List of extracted component statuses
    """
    import logging
    import re
    from uuid import UUID
    
    logger = logging.getLogger(__name__)
    
    # Verify execution exists - query by execution_id (run_id = execution_id)
    execution = await session.get(WorkflowExecutionTable, run_id)
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution with run_id {run_id} not found"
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
            detail=f"Execution with run_id {run_id} is not in FAILED status (current: {execution.status})"
        )
    
    # Check if component statuses already exist - use execution's execution_id
    execution_id_to_query = execution.execution_id if execution else run_id
    
    existing_result = await session.exec(
        select(ComponentExecutionStatusTable).where(
            ComponentExecutionStatusTable.execution_id == execution_id_to_query
        )
    )
    existing_components = existing_result.all()
    
    if len(existing_components) > 0:
        logger.info(
            f"[RETROACTIVE_EXTRACT] Execution {run_id} already has {len(existing_components)} component statuses, skipping extraction"
        )
        return {
            "run_id": run_id,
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
            f"[RETROACTIVE_EXTRACT] Execution {run_id} has no meaningful error message: {error_msg[:100]}. "
            f"Will attempt to extract all components from flow and mark as failed."
        )
        # Don't return early - continue to extract all components from flow
    
    logger.info(f"[RETROACTIVE_EXTRACT] Extracting component statuses from error message for execution: {run_id}")
    logger.info(f"[RETROACTIVE_EXTRACT] Error message (first 500 chars): {error_msg[:500]}")
    
    # Get flow data to map component names to vertex IDs
    from langflow.services.database.models.flow.model import Flow
    
    flow_result = await session.exec(
        select(Flow).where(Flow.id == execution.flow_id)
    )
    flow = flow_result.first()
    
    if not flow:
        logger.warning(f"[RETROACTIVE_EXTRACT] Flow {execution.flow_id} not found for execution {run_id}")
        return {
            "run_id": run_id,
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
        logger.warning(f"[RETROACTIVE_EXTRACT] No component names found in error message or flow data for execution {run_id}")
        return {
            "run_id": run_id,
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
            
            # Check if component status already exists (shouldn't, but check anyway) - query by execution_id (run_id = execution_id)
            existing = await session.exec(
                select(ComponentExecutionStatusTable).where(
                    ComponentExecutionStatusTable.execution_id == run_id,
                    ComponentExecutionStatusTable.component_id == vertex_id,
                )
            )
            if existing.first():
                logger.debug(f"[RETROACTIVE_EXTRACT] Component status already exists for {component_name} ({vertex_id}), skipping")
                continue
            
            # Create component status
            # Use execution's execution_id (may differ from run_id for old records)
            execution_id_to_use = execution.execution_id if execution else run_id
            now = datetime.now(timezone.utc)
            component_status = ComponentExecutionStatusTable(
                id=uuid4(),
                execution_id=execution_id_to_use,  # Database column (use execution's execution_id)
                run_id=run_id,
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
    
    logger.info(f"[RETROACTIVE_EXTRACT] Saved {saved_count}/{len(failed_components)} component statuses for execution {run_id}")
    
    return {
        "run_id": run_id,
        "extracted_count": saved_count,
        "message": f"Extracted and saved {saved_count} component statuses",
        "components": saved_components,
    }


async def save_workflow_error(
    flow_id: str,
    run_id: str,
    error_message: str,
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
        run_id: Run identifier (same as Celery job ID)
        error_message: Error message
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
            execution_id=run_id,  # Use run_id as execution_id (database schema requirement)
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
