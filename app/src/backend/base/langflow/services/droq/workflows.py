"""Droq Workflow Status Manager Service.

Manages workflow status per workflow_id using Langflow's JobQueueService and StateService.
Integrates with service monitoring to check availability and track deployment jobs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, Optional
from uuid import UUID

from lfx.log.logger import logger

from langflow.services.droq.state import (
    DroqWorkflowError,
    DroqWorkflowState,
    DroqWorkflowStatus,
)

if TYPE_CHECKING:
    from langflow.services.job_queue.service import JobQueueService
    from langflow.services.state.service import StateService


class DroqWorkflowStatusManager:
    """Manages workflow status per workflow_id using JobQueueService and StateService.
    
    Tracks status separately for each workflow using job queues to distinguish
    between active deployments and completed/failed ones.
    """
    
    def __init__(
        self,
        state_service: StateService,
        job_queue_service: Optional[Any] = None,
    ):
        """Initialize status manager.
        
        Args:
            state_service: Langflow's StateService for state management
            job_queue_service: Langflow's JobQueueService for job tracking
        """
        self.state_service = state_service
        self._job_queue_service = job_queue_service
        logger.debug("DroqWorkflowStatusManager initialized")
    
    @property
    def job_queue_service(self):
        """Get or create job queue service."""
        if self._job_queue_service is None:
            from langflow.services.deps import get_queue_service
            self._job_queue_service = get_queue_service()
        return self._job_queue_service
    
    def _get_status_key(self, workflow_id: str | UUID) -> str:
        """Get state service key for a workflow.
        
        Args:
            workflow_id: Workflow/Flow ID
            
        Returns:
            State service key
        """
        return f"droq_workflow_status_{str(workflow_id)}"
    
    def _get_job_id(self, workflow_id: str | UUID) -> str:
        """Get job ID for a workflow deployment.
        
        Args:
            workflow_id: Workflow/Flow ID
            
        Returns:
            Job ID string
        """
        return f"droq_deploy_{str(workflow_id)}"
    
    def get_job_status(self, workflow_id: str | UUID) -> Optional[Dict[str, Any]]:
        """Get job status from job queue service.
        
        Args:
            workflow_id: Workflow/Flow ID
            
        Returns:
            Dict with job status info (is_running, is_completed, is_failed, task_exception)
        """
        job_id = self._get_job_id(workflow_id)
        
        try:
            queue_data = self.job_queue_service.get_queue_data(job_id)
            _, _, task, _ = queue_data
            
            if task is None:
                return {"is_running": False, "is_completed": False, "is_failed": False}
            
            is_done = task.done()
            is_cancelled = task.cancelled()
            exception = task.exception() if is_done else None
            
            return {
                "is_running": not is_done and not is_cancelled,
                "is_completed": is_done and exception is None and not is_cancelled,
                "is_failed": is_done and (exception is not None or is_cancelled),
                "is_cancelled": is_cancelled,
                "task_exception": str(exception) if exception else None,
            }
        except Exception as e:
            # Job not found or other error
            logger.debug(f"Job {job_id} not found or error: {e}")
            return None
    
    def get_status(self, workflow_id: str | UUID, run_id: str = "current") -> Optional[DroqWorkflowStatus]:
        """Get current status for a workflow.
        
        Checks job queue status first to determine if deployment is actually running.
        If job is completed/failed but status says DEPLOYING, updates status accordingly.
        
        Args:
            workflow_id: Workflow/Flow ID
            run_id: Run ID (default: "current" for active deployment)
            
        Returns:
            DroqWorkflowStatus if found, None otherwise
        """
        key = self._get_status_key(workflow_id)
        status_dict = self.state_service.get_state(key, run_id)
        
        if not status_dict:
            return None
        
        # Reconstruct DroqWorkflowStatus from dict
        try:
            status = self._from_dict(status_dict)
            
            # Check job queue status to verify actual deployment state
            job_status = self.get_job_status(workflow_id)
            
            if job_status:
                # If status says DEPLOYING but job is not running, update status
                if status.state == DroqWorkflowState.DEPLOYING:
                    if job_status.get("is_completed"):
                        # Job completed successfully, check if status should be RUNNING
                        if not status.errors:
                            status.update_state(DroqWorkflowState.RUNNING, "Deployment complete")
                            status.update_progress(1.0, "Running")
                            self.set_status(workflow_id, status, run_id)
                    elif job_status.get("is_failed"):
                        # Job failed, update to ERROR state
                        status.update_state(DroqWorkflowState.ERROR, "Deployment failed")
                        if not status.errors:
                            from langflow.services.droq.state import DroqErrorStage, DroqErrorType
                            status.add_error(
                                DroqErrorStage.DEPLOY,
                                DroqErrorType.K8S_API,
                                job_status.get("task_exception") or "Deployment job failed",
                                {"job_status": job_status},
                            )
                        self.set_status(workflow_id, status, run_id)
                    elif not job_status.get("is_running"):
                        # Job not running and not completed/failed - might be cancelled or stale
                        # Only update if status is very old (stale)
                        if status.updated_at:
                            age_seconds = (datetime.now(timezone.utc) - status.updated_at).total_seconds()
                            if age_seconds > 3600:  # 1 hour old
                                logger.warning(
                                    f"Stale deployment status for workflow {workflow_id} "
                                    f"(age: {age_seconds}s, state: {status.state.value})"
                                )
                                # Update to STOPPED if it's been stuck for too long
                                if status.state in {DroqWorkflowState.DEPLOYING, DroqWorkflowState.BUILDING}:
                                    status.update_state(DroqWorkflowState.STOPPED, "Stale deployment")
                                    self.set_status(workflow_id, status, run_id)
            
            return status
        except Exception as e:
            logger.error(f"Error reconstructing status for workflow {workflow_id}: {e}")
            return None
    
    def set_status(
        self,
        workflow_id: str | UUID,
        status: DroqWorkflowStatus,
        run_id: str = "current",
    ) -> None:
        """Set status for a workflow.
        
        Args:
            workflow_id: Workflow/Flow ID
            status: DroqWorkflowStatus instance
            run_id: Run ID (default: "current")
        """
        key = self._get_status_key(workflow_id)
        status_dict = status.to_dict()
        self.state_service.update_state(key, status_dict, run_id)
        logger.debug(
            f"Updated status for workflow {workflow_id}: {status.state.value} "
            f"(stage: {status.current_stage}, progress: {status.progress:.1%})"
        )
    
    def update_status(
        self,
        workflow_id: str | UUID,
        state: Optional[DroqWorkflowState] = None,
        progress: Optional[float] = None,
        stage: Optional[str] = None,
        add_error: Optional[DroqWorkflowError] = None,
        add_warning: Optional[str] = None,
        deployment_info: Optional[Dict[str, Any]] = None,
        build_artifacts_path: Optional[str] = None,
        namespace: Optional[str] = None,
        run_id: str = "current",
    ) -> DroqWorkflowStatus:
        """Update workflow status with new values.
        
        Args:
            workflow_id: Workflow/Flow ID
            state: Optional new state
            progress: Optional progress (0.0-1.0)
            stage: Optional current stage
            add_error: Optional error to add
            add_warning: Optional warning message to add
            deployment_info: Optional deployment info dict
            build_artifacts_path: Optional build artifacts path
            namespace: Optional namespace
            run_id: Run ID (default: "current")
            
        Returns:
            Updated DroqWorkflowStatus
        """
        # Get current status or create new one
        current_status = self.get_status(workflow_id, run_id)
        
        if not current_status:
            # Create new status - workflow_name and user_id will be set later if needed
            current_status = DroqWorkflowStatus(
                workflow_name="",
                user_id="",
            )
        
        # Update fields
        if state is not None:
            current_status.update_state(state, stage)
        elif stage is not None:
            current_status.current_stage = stage
            current_status.updated_at = datetime.now(timezone.utc)
        
        if progress is not None:
            if stage:
                current_status.update_progress(progress, stage)
            else:
                current_status.progress = max(0.0, min(1.0, progress))
                current_status.updated_at = datetime.now(timezone.utc)
        
        if add_error:
            current_status.add_error(
                add_error.stage,
                add_error.error_type,
                add_error.message,
                add_error.details,
            )
        
        if add_warning:
            current_status.add_warning(add_warning)
        
        if deployment_info is not None:
            current_status.deployment_info = deployment_info
            current_status.updated_at = datetime.now(timezone.utc)
        
        if build_artifacts_path is not None:
            current_status.build_artifacts_path = build_artifacts_path
            current_status.updated_at = datetime.now(timezone.utc)
        
        if namespace is not None:
            current_status.namespace = namespace
            current_status.updated_at = datetime.now(timezone.utc)
        
        # Save updated status
        self.set_status(workflow_id, current_status, run_id)
        
        return current_status
    
    def initialize_status(
        self,
        workflow_id: str | UUID,
        workflow_name: str,
        user_id: str,
        namespace: Optional[str] = None,
        run_id: str = "current",
    ) -> DroqWorkflowStatus:
        """Initialize status for a new workflow deployment.
        
        Args:
            workflow_id: Workflow/Flow ID
            workflow_name: Workflow name
            user_id: User ID
            namespace: Optional namespace
            run_id: Run ID (default: "current")
            
        Returns:
            Initialized DroqWorkflowStatus
        """
        status = DroqWorkflowStatus(
            workflow_name=workflow_name,
            user_id=user_id,
            state=DroqWorkflowState.IDLE,
            namespace=namespace,
        )
        self.set_status(workflow_id, status, run_id)
        logger.info(
            f"Initialized status for workflow {workflow_id} "
            f"({workflow_name}, user: {user_id})"
        )
        return status
    
    def _from_dict(self, data: Dict[str, Any]) -> DroqWorkflowStatus:
        """Reconstruct DroqWorkflowStatus from dictionary.
        
        Args:
            data: Status dictionary
            
        Returns:
            DroqWorkflowStatus instance
        """
        errors = []
        for err_dict in data.get("errors", []):
            errors.append(
                DroqWorkflowError(
                    stage=err_dict["stage"],
                    error_type=err_dict["error_type"],
                    message=err_dict["message"],
                    details=err_dict.get("details", {}),
                    timestamp=datetime.fromisoformat(err_dict["timestamp"])
                    if isinstance(err_dict.get("timestamp"), str)
                    else datetime.now(timezone.utc),
                )
            )
        
        status = DroqWorkflowStatus(
            workflow_name=data["workflow_name"],
            user_id=data["user_id"],
            state=DroqWorkflowState(data["state"]),
            progress=data.get("progress", 0.0),
            current_stage=data.get("current_stage", ""),
            errors=errors,
            warnings=data.get("warnings", []),
            build_artifacts_path=data.get("build_artifacts_path"),
            deployment_info=data.get("deployment_info"),
            namespace=data.get("namespace"),
            created_at=datetime.fromisoformat(data["created_at"])
            if isinstance(data.get("created_at"), str)
            else datetime.now(timezone.utc),
            updated_at=datetime.fromisoformat(data["updated_at"])
            if isinstance(data.get("updated_at"), str)
            else datetime.now(timezone.utc),
        )
        
        return status
    

