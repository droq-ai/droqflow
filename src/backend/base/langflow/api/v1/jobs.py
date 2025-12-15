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
            raise
        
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
        error_msg = str(e)
        error_traceback = traceback.format_exc()
        logger.error(
            f"[JOB] Workflow execution failed: job_id={job_id}, run_id={run_id}, "
            f"error={error_msg}, traceback:\n{error_traceback}"
        )
        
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
        raise

