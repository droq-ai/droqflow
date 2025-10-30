"""API router for Droq workflow operations."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from lfx.log import logger

from langflow.api.utils import CurrentActiveUser, DbSession
from langflow.services.database.models.flow.model import Flow, FlowRead
from langflow.services.database.service import DatabaseService
from langflow.services.deps import get_database_service, get_settings_service
from langflow.services.droq.schema import (
    ConvertRequest,
    ConvertResponse,
    DeployRequest,
    DeployResponse,
    ValidateRequest,
    ValidateResponse,
)

# Build router
router = APIRouter(prefix="/droq", tags=["Droq"])


def get_droq_service() -> "DroqService":
    """Get DroqService instance."""
    from langflow.services.droq.service import DroqService
    from langflow.services.droq.factory import DroqServiceFactory
    from langflow.services.schema import ServiceType
    from langflow.services.deps import get_service
    
    return get_service(ServiceType.DROQ_SERVICE, DroqServiceFactory())


@router.post("/convert", response_model=ConvertResponse)
async def convert_workflow(
    request: ConvertRequest,
    session: DbSession,
    current_user: CurrentActiveUser,
    droq_service: Annotated[DroqService, Depends(get_droq_service)],
) -> ConvertResponse:
    """
    Convert Langflow JSON workflow to Droq YAML format.
    
    Args:
        request: Conversion request with workflow metadata
        session: Database session
        current_user: Current active user
        droq_service: Droq service instance
    
    Returns:
        Conversion response with YAML content
    """
    try:
        flow_data = None
        
        # Load flow from database if flow_id provided
        if request.flow_id:
            from sqlmodel import select
            
            stmt = select(Flow).where(Flow.id == request.flow_id)
            result = await session.exec(stmt)
            flow = result.first()
            
            if not flow:
                raise HTTPException(status_code=404, detail=f"Flow {request.flow_id} not found")
            
            # Check access permissions
            if flow.user_id != current_user.id:
                raise HTTPException(status_code=403, detail="Access denied")
            
            # Parse flow data
            if isinstance(flow.data, dict):
                flow_data = flow.data
            elif isinstance(flow.data, str):
                import json
                flow_data = json.loads(flow.data)
            else:
                raise HTTPException(status_code=400, detail="Invalid flow data format")
            
            # Use flow name if not provided
            if not request.workflow_name:
                request.workflow_name = flow.name
        
        # Perform conversion
        response = droq_service.convert_workflow(request, flow_data)
        
        logger.info(
            f"Converted workflow: {response.workflow_name} "
            f"(nodes: {response.nodes_count}, streams: {response.streams_count})"
        )
        
        return response
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error converting workflow: {e}")
        raise HTTPException(status_code=500, detail=f"Conversion error: {str(e)}")


@router.post("/validate", response_model=ValidateResponse)
async def validate_workflow(
    request: ValidateRequest,
    session: DbSession,
    current_user: CurrentActiveUser,
    droq_service: Annotated[DroqService, Depends(get_droq_service)],
) -> ValidateResponse:
    """
    Validate Droq YAML workflow structure.
    
    Args:
        request: Validation request with YAML content or flow_id
        session: Database session
        current_user: Current active user
        droq_service: Droq service instance
    
    Returns:
        Validation response with errors and warnings
    """
    try:
        # If flow_id provided, verify access
        if request.flow_id:
            from sqlmodel import select
            
            stmt = select(Flow).where(Flow.id == request.flow_id)
            result = await session.exec(stmt)
            flow = result.first()
            
            if not flow:
                raise HTTPException(status_code=404, detail=f"Flow {request.flow_id} not found")
            
            if flow.user_id != current_user.id:
                raise HTTPException(status_code=403, detail="Access denied")
        
        # Perform validation
        response = droq_service.validate_workflow(request)
        
        logger.info(
            f"Validated workflow: valid={response.valid}, "
            f"errors={len(response.errors)}, warnings={len(response.warnings)}"
        )
        
        return response
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error validating workflow: {e}")
        raise HTTPException(status_code=500, detail=f"Validation error: {str(e)}")


@router.post("/deploy/{flow_id}", response_model=DeployResponse)
async def deploy_workflow(
    flow_id: str,
    request: DeployRequest,
    session: DbSession,
    current_user: CurrentActiveUser,
    droq_service: Annotated[DroqService, Depends(get_droq_service)],
) -> DeployResponse:
    """
    Deploy Droq workflow to infrastructure.
    
    Args:
        flow_id: Flow ID to deploy
        request: Deployment request
        session: Database session
        current_user: Current active user
        droq_service: Droq service instance
    
    Returns:
        Deployment response with status and artifact paths
    """
    try:
        # Verify flow exists and user has access
        from sqlmodel import select
        
        stmt = select(Flow).where(Flow.id == flow_id)
        result = await session.exec(stmt)
        flow = result.first()
        
        if not flow:
            raise HTTPException(status_code=404, detail=f"Flow {flow_id} not found")
        
        if flow.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Set flow_id in request
        request.flow_id = flow_id
        
        # Deploy workflow
        response = droq_service.deploy_workflow(request)
        
        logger.info(f"Deployed workflow {flow_id}: {response.deployment_id}")
        
        return response
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error deploying workflow: {e}")
        raise HTTPException(status_code=500, detail=f"Deployment error: {str(e)}")


@router.get("/health")
async def health_check() -> dict[str, str]:
    """
    Health check endpoint for Droq service.
    
    Returns:
        Health status
    """
    return {"status": "healthy", "service": "droq"}

