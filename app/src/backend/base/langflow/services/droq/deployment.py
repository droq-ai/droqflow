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
    """
    
    def __init__(self, database_service: Any):
        """Initialize deployment registry.
        
        Args:
            database_service: Database service for session management
        """
        self.database_service = database_service
        logger.debug("DeploymentRegistry initialized")
    
    async def register_deployment(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        workflow_name: str,
        namespace: str,
        user_id: UUID,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DroqDeployment:
        """Register a new deployment.
        
        Args:
            session: Database session
            workflow_id: Flow ID associated with deployment
            workflow_name: Name of the workflow
            namespace: Kubernetes namespace
            user_id: User ID who owns the deployment
            metadata: Optional additional metadata
            
        Returns:
            Created DroqDeployment instance
        """
        deployment = DroqDeployment(
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            namespace=namespace,
            user_id=user_id,
            status=DeploymentStatusEnum.CREATED,
            deployment_metadata=metadata,
        )
        
        session.add(deployment)
        await session.commit()
        await session.refresh(deployment)
        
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
        
        logger.info(
            f"Updated deployment {deployment_id} to status '{status.value}' "
            f"(workflow: {deployment.workflow_name})"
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
        deployment = await self.get_deployment(session, deployment_id, user_id)
        
        if not deployment:
            return False
        
        await session.delete(deployment)
        await session.commit()
        
        logger.info(f"Deleted deployment {deployment_id} (workflow: {deployment.workflow_name})")
        
        return True

