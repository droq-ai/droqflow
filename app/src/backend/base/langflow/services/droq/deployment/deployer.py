"""Deployment Registry Service.

Tracks Droq workflow deployments in the database.
Manages deployment lifecycle and metadata.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from uuid import UUID

from lfx.log.logger import logger
from sqlmodel import select

from langflow.services.database.models.droq_deployment.model import (
    DeploymentStatusEnum,
    DroqDeployment,
    DroqDeploymentCreate,
    DroqDeploymentRead,
    DroqDeploymentUpdate,
)

if TYPE_CHECKING:
    from sqlmodel.ext.asyncio.session import AsyncSession


class DeploymentRegistry:
    """Registry for tracking Droq workflow deployments.
    
    Manages deployment lifecycle and stores metadata in the database.
    Integrates with workflow status manager for per-workflow status tracking.
    """
    
    def __init__(self, database_service: Any, workflow_status_manager: Any = None):
        """Initialize deployment registry.
        
        Args:
            database_service: Database service for session management
            workflow_status_manager: Optional workflow status manager instance
        """
        self.database_service = database_service
        self._workflow_status_manager = workflow_status_manager
        logger.debug("DeploymentRegistry initialized")
    
    @property
    def workflow_status_manager(self):
        """Get or create workflow status manager."""
        if self._workflow_status_manager is None:
            from langflow.services.deps import get_state_service, get_queue_service
            from langflow.services.droq.workflows import DroqWorkflowStatusManager
            
            state_service = get_state_service()
            job_queue_service = get_queue_service()
            self._workflow_status_manager = DroqWorkflowStatusManager(
                state_service, job_queue_service
            )
        return self._workflow_status_manager
    
    async def register_deployment(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        workflow_name: str,
        namespace: str,
        user_id: UUID,
        metadata: Optional[Dict[str, Any]] = None,
        status: Optional[DeploymentStatusEnum] = None,
    ) -> DroqDeployment:
        """Register a new deployment.
        
        Args:
            session: Database session
            workflow_id: Flow ID associated with deployment
            workflow_name: Name of the workflow
            namespace: Kubernetes namespace
            user_id: User ID who owns the deployment
            metadata: Optional additional metadata
            status: Optional initial status (defaults to CREATED)
            
        Returns:
            Created DroqDeployment instance
        """
        deployment = DroqDeployment(
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            namespace=namespace,
            user_id=user_id,
            status=status or DeploymentStatusEnum.CREATED,
            deployment_metadata=metadata,
        )
        
        session.add(deployment)
        await session.commit()
        await session.refresh(deployment)
        
        # Initialize workflow status in state service
        self.workflow_status_manager.initialize_status(
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            user_id=str(user_id),
            namespace=namespace,
        )
        
        logger.info(
            f"Registered deployment {deployment.id} for workflow '{workflow_name}' "
            f"(namespace: {namespace}, user: {user_id})"
        )
        
        return deployment
    
    async def get_deployment(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        user_id: Optional[UUID] = None,
    ) -> Optional[DroqDeployment]:
        """Get deployment by ID.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            user_id: Optional user ID to verify ownership
            
        Returns:
            DroqDeployment if found and user has access, None otherwise
        """
        stmt = select(DroqDeployment).where(DroqDeployment.id == deployment_id)
        
        if user_id:
            stmt = stmt.where(DroqDeployment.user_id == user_id)
        
        result = await session.exec(stmt)
        return result.first()
    
    async def list_user_deployments(
        self,
        session: AsyncSession,
        user_id: UUID,
        status: Optional[DeploymentStatusEnum] = None,
        limit: Optional[int] = None,
    ) -> List[DroqDeployment]:
        """List deployments for a user.
        
        Args:
            session: Database session
            user_id: User ID
            status: Optional filter by status
            limit: Optional limit on number of results
            
        Returns:
            List of DroqDeployment instances
        """
        stmt = select(DroqDeployment).where(DroqDeployment.user_id == user_id)
        
        if status:
            stmt = stmt.where(DroqDeployment.status == status)
        
        # Order by created_at descending (newest first)
        stmt = stmt.order_by(DroqDeployment.created_at.desc())  # type: ignore[attr-defined]
        
        if limit:
            stmt = stmt.limit(limit)
        
        result = await session.exec(stmt)
        return list(result.all())
    
    async def update_deployment_status(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        status: DeploymentStatusEnum,
        metadata: Optional[Dict[str, Any]] = None,
        user_id: Optional[UUID] = None,
    ) -> Optional[DroqDeployment]:
        """Update deployment status.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            status: New status
            metadata: Optional metadata updates (merged with existing)
            user_id: Optional user ID to verify ownership
            
        Returns:
            Updated DroqDeployment if found, None otherwise
        """
        deployment = await self.get_deployment(session, deployment_id, user_id)
        
        if not deployment:
            logger.warning(f"Deployment {deployment_id} not found or access denied")
            return None
        
        deployment.status = status
        deployment.updated_at = datetime.now(timezone.utc)
        
        if metadata:
            current_metadata = deployment.deployment_metadata or {}
            deployment.deployment_metadata = {**current_metadata, **metadata}
        
        session.add(deployment)
        await session.commit()
        await session.refresh(deployment)
        
        # Sync status to workflow status manager if workflow_status is in metadata
        if metadata and "workflow_status" in metadata:
            from langflow.services.droq.state import DroqWorkflowState
            
            ws_dict = metadata["workflow_status"]
            # Update state service with current workflow status
            self.workflow_status_manager.update_status(
                workflow_id=deployment.workflow_id,
                state=DroqWorkflowState(ws_dict.get("state", "IDLE")) if ws_dict.get("state") else None,
                progress=ws_dict.get("progress"),
                stage=ws_dict.get("current_stage"),
                deployment_info=ws_dict.get("deployment_info"),
                build_artifacts_path=ws_dict.get("build_artifacts_path"),
                namespace=ws_dict.get("namespace") or deployment.namespace,
            )
        
        logger.info(
            f"Updated deployment {deployment_id} to status '{status.value}' "
            f"(workflow: {deployment.workflow_name})"
        )
        
        return deployment
    
    async def get_workflow_status(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        user_id: Optional[UUID] = None,
    ):
        """Get workflow status from state service, with database fallback.
        
        Args:
            session: Database session
            workflow_id: Workflow/Flow ID
            user_id: Optional user ID to verify ownership
            
        Returns:
            DroqWorkflowStatus if found, None otherwise
        """
        # First try to get from state service (real-time)
        status = self.workflow_status_manager.get_status(workflow_id)
        
        if status:
            return status
        
        # Fallback to database (stored metadata)
        deployment = await self.get_deployment_by_workflow(session, workflow_id, user_id)
        if deployment and deployment.deployment_metadata:
            ws_dict = deployment.deployment_metadata.get("workflow_status")
            if ws_dict:
                try:
                    return self.workflow_status_manager._from_dict(ws_dict)
                except Exception as e:
                    logger.warning(f"Error reconstructing status from database: {e}")
        
        return None
    
    async def sync_status_to_database(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        user_id: Optional[UUID] = None,
    ) -> Optional[DroqDeployment]:
        """Sync workflow status from state service to database.
        
        Args:
            session: Database session
            workflow_id: Workflow/Flow ID
            user_id: Optional user ID to verify ownership
            
        Returns:
            Updated DroqDeployment if found, None otherwise
        """
        deployment = await self.get_deployment_by_workflow(session, workflow_id, user_id)
        if not deployment:
            return None
        
        # Get current status from state service
        status = self.workflow_status_manager.get_status(workflow_id)
        
        if status:
            # Update deployment metadata with current status
            current_metadata = deployment.deployment_metadata or {}
            current_metadata["workflow_status"] = status.to_dict()
            
            return await self.update_deployment_status(
                session=session,
                deployment_id=deployment.id,
                status=deployment.status,  # Keep existing status
                metadata=current_metadata,
                user_id=user_id,
            )
        
        return deployment
    
    async def get_deployment_by_namespace(
        self,
        session: AsyncSession,
        namespace: str,
        user_id: Optional[UUID] = None,
    ) -> Optional[DroqDeployment]:
        """Get deployment by Kubernetes namespace.
        
        Args:
            session: Database session
            namespace: Kubernetes namespace
            user_id: Optional user ID to verify ownership
            
        Returns:
            DroqDeployment if found, None otherwise
        """
        stmt = select(DroqDeployment).where(DroqDeployment.namespace == namespace)
        
        if user_id:
            stmt = stmt.where(DroqDeployment.user_id == user_id)
        
        result = await session.exec(stmt)
        return result.first()
    
    async def get_deployment_by_workflow(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        user_id: Optional[UUID] = None,
    ) -> Optional[DroqDeployment]:
        """Get deployment by workflow ID.
        
        Args:
            session: Database session
            workflow_id: Flow ID
            user_id: Optional user ID to verify ownership
            
        Returns:
            DroqDeployment if found, None otherwise
        """
        stmt = select(DroqDeployment).where(DroqDeployment.workflow_id == workflow_id)
        
        if user_id:
            stmt = stmt.where(DroqDeployment.user_id == user_id)
        
        stmt = stmt.order_by(DroqDeployment.created_at.desc())
        
        result = await session.exec(stmt)
        return result.first()
    
    async def delete_deployment(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        user_id: Optional[UUID] = None,
    ) -> bool:
        """Delete a deployment.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            user_id: Optional user ID to verify ownership
            
        Returns:
            True if deleted, False if not found or access denied
        """
        logger.info(f"[DeleteDeployment] Starting deletion for deployment_id={deployment_id}, user_id={user_id}")
        
        deployment = await self.get_deployment(session, deployment_id, user_id)
        
        if not deployment:
            logger.warning(f"[DeleteDeployment] Deployment {deployment_id} not found or access denied")
            return False
        
        logger.info(f"[DeleteDeployment] Found deployment: id={deployment.id}, workflow_name={deployment.workflow_name}, namespace={deployment.namespace}")
        
        # Store workflow name for logging after deletion
        workflow_name = deployment.workflow_name
        
        # Delete the deployment record using SQLModel async delete
        try:
            # Use SQLModel async delete - this marks the object for deletion
            await session.delete(deployment)
            # Commit the deletion
            await session.commit()
            logger.info(f"[DeleteDeployment] ✅ Committed deletion for deployment {deployment_id}")
            
            # Flush to ensure deletion is processed
            await session.flush()
        except Exception as e:
            logger.error(f"[DeleteDeployment] ❌ Error during deletion: {e}", exc_info=True)
            await session.rollback()
            raise
        
        # Verify deletion by querying again (in a fresh query to ensure we see the committed state)
        try:
            verify_stmt = select(DroqDeployment).where(DroqDeployment.id == deployment_id)
            verify_result = await session.exec(verify_stmt)
            verify_deployment = verify_result.first()
            
            if verify_deployment:
                logger.error(f"[DeleteDeployment] ❌ CRITICAL: Deployment {deployment_id} still exists after deletion and commit!")
                logger.error(f"[DeleteDeployment] Deployment details: id={verify_deployment.id}, workflow_name={verify_deployment.workflow_name}")
                return False
            else:
                logger.info(f"[DeleteDeployment] ✅ Deployment {deployment_id} (workflow: {workflow_name}) deleted and verified - not found in database")
        except Exception as e:
            logger.warning(f"[DeleteDeployment] ⚠️ Could not verify deletion (this is usually OK): {e}")
            # If verification fails, assume deletion succeeded (better to be optimistic)
        
        return True

