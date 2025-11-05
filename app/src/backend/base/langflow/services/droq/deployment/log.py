"""Droq Deployment Log Service.

Handles logging of deployment events and status changes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, List, Optional
from uuid import UUID

from lfx.log.logger import logger
from sqlmodel import select

from langflow.services.database.models.droq.deployment.model import (
    DeploymentStageEnum,
    DroqDeploymentLog,
    DroqDeploymentLogCreate,
    LogLevelEnum,
)

if TYPE_CHECKING:
    from sqlmodel.ext.asyncio.session import AsyncSession

    from langflow.services.database.service import DatabaseService


class DroqDeploymentLogService:
    """Service for managing deployment logs.
    
    Provides methods for logging deployment events and retrieving
    historical logs for deployments and workflows.
    """
    
    def __init__(self, database_service: DatabaseService):
        """Initialize deployment log service.
        
        Args:
            database_service: Database service for session management
        """
        self.database_service = database_service
        logger.debug("DroqDeploymentLogService initialized")
    
    async def log_deployment_event(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        workflow_id: UUID,
        level: LogLevelEnum,
        stage: DeploymentStageEnum,
        message: str,
        details: Optional[dict[str, Any]] = None,
        timestamp: Optional[datetime] = None,
    ) -> DroqDeploymentLog:
        """Log a deployment event.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            workflow_id: Workflow ID
            level: Log level (INFO, WARNING, ERROR, DEBUG)
            stage: Deployment stage (VALIDATING, BUILDING, etc.)
            message: Log message
            details: Optional additional structured data
            timestamp: Optional timestamp (defaults to now)
            
        Returns:
            Created DroqDeploymentLog record
        """
        if timestamp is None:
            timestamp = datetime.now(timezone.utc)
        
        log_entry = DroqDeploymentLog(
            deployment_id=deployment_id,
            workflow_id=workflow_id,
            log_level=level,
            stage=stage,
            message=message,
            details=details,
            timestamp=timestamp,
        )
        
        session.add(log_entry)
        await session.commit()
        await session.refresh(log_entry)
        
        logger.debug(
            f"Logged deployment event: {level.value}/{stage.value} - {message[:50]}"
        )
        
        return log_entry
    
    async def get_deployment_logs(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        since: Optional[datetime] = None,
        limit: int = 100,
    ) -> List[DroqDeploymentLog]:
        """Get deployment logs for a specific deployment.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            since: Optional timestamp to filter logs after
            limit: Maximum number of logs to return
            
        Returns:
            List of DroqDeploymentLog records, ordered by timestamp (newest first)
        """
        statement = select(DroqDeploymentLog).where(
            DroqDeploymentLog.deployment_id == deployment_id
        )
        
        if since:
            statement = statement.where(DroqDeploymentLog.timestamp >= since)
        
        statement = statement.order_by(DroqDeploymentLog.timestamp.desc()).limit(limit)
        
        result = await session.exec(statement)
        return list(result.all())
    
    async def get_workflow_logs(
        self,
        session: AsyncSession,
        workflow_id: UUID,
        since: Optional[datetime] = None,
        limit: int = 100,
    ) -> List[DroqDeploymentLog]:
        """Get logs for a workflow across all deployments.
        
        Args:
            session: Database session
            workflow_id: Workflow ID
            since: Optional timestamp to filter logs after
            limit: Maximum number of logs to return
            
        Returns:
            List of DroqDeploymentLog records, ordered by timestamp (newest first)
        """
        statement = select(DroqDeploymentLog).where(
            DroqDeploymentLog.workflow_id == workflow_id
        )
        
        if since:
            statement = statement.where(DroqDeploymentLog.timestamp >= since)
        
        statement = statement.order_by(DroqDeploymentLog.timestamp.desc()).limit(limit)
        
        result = await session.exec(statement)
        return list(result.all())
    

