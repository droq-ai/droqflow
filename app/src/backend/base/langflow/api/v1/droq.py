"""API router for Droq workflow operations."""

from __future__ import annotations

import os
import sys
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from lfx.log import logger

# Add SDK to path for imports
# Container: SDK is at /app/sdk, backend is at /app/src/backend/base/langflow/api/v1/droq.py
# Local dev: SDK is at project_root/sdk, backend is at app/src/backend/base/langflow/api/v1/droq.py
# We need to add the parent directory containing 'sdk' to sys.path so 'import sdk' works
_sdk_paths = []

# Container path: /app contains /app/sdk
if os.path.exists("/app/sdk"):
    _sdk_paths.append("/app")  # Add /app so we can import sdk

# Local dev: Calculate project root (go up 7 levels from api/v1)
_file_dir = os.path.dirname(os.path.abspath(__file__))
_project_root = os.path.abspath(os.path.join(_file_dir, "../../../../../../../"))
if os.path.exists(os.path.join(_project_root, "sdk")):
    _sdk_paths.append(_project_root)  # Add project root so we can import sdk

# Try each path
for _sdk_path in _sdk_paths:
    _sdk_path = os.path.abspath(_sdk_path)
    if _sdk_path not in sys.path:
        sys.path.insert(0, _sdk_path)
        break

from langflow.api.utils import CurrentActiveUser, DbSession
from langflow.services.database.models.flow.model import Flow, FlowRead
from langflow.services.database.service import DatabaseService
from langflow.services.droq.deployment import DeploymentRegistry
from langflow.services.droq.schema import (
    ConvertRequest,
    ConvertResponse,
    DeployRequest,
    DeployResponse,
    DeploymentListResponse,
    DeploymentRegisterRequest,
    DeploymentUpdateRequest,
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


def get_deployment_registry() -> DeploymentRegistry:
    """Get DeploymentRegistry instance."""
    from langflow.services.deps import get_db_service
    
    database_service = get_db_service()
    return DeploymentRegistry(database_service)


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
        
        # Set flow_id in request if not already set
        if not request.flow_id:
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


def _generate_namespace(user_id: str, workflow_name: str) -> str:
    """Generate namespace from user_id and workflow_name.
    
    Matches the SDK's namespace generation logic:
    - If workflow_name starts with "droq-" and contains another "droq-", 
      it was likely built with user_id/tenant_id="droq", resulting in "droq-droq-{name}"
    - Otherwise: droq-{sanitized_user_id}-{sanitized_workflow_name}
    
    For backward compatibility, if the workflow name is "droq-flow-101" and the namespace
    "droq-droq-flow-101" exists, we should use that pattern.
    """
    import re
    
    def _sanitize_name(name: str) -> str:
        """Sanitize name for Kubernetes compatibility (replace _ with -)"""
        return name.replace('_', '-')
    
    # Sanitize workflow name
    sanitized_workflow = _sanitize_name(workflow_name.lower())
    
    # Check if namespace "droq-droq-{workflow}" exists (backward compatibility)
    # This handles workflows built with user_id/tenant_id="droq"
    base_workflow = sanitized_workflow.replace("droq-", "", 1) if sanitized_workflow.startswith("droq-") else sanitized_workflow
    potential_ns = f"droq-droq-{base_workflow}"
    
    # Try to detect the pattern: if workflow_name already has "droq-" prefix,
    # and we're looking for a namespace, try the "droq-droq-{name}" pattern first
    # This matches common deployment pattern where tenant_id="droq" was used
    if sanitized_workflow.startswith("droq-") and len(sanitized_workflow.split("-")) >= 3:
        # Likely pattern: droq-droq-{name}
        return potential_ns
    
    # Otherwise, use standard SDK logic: droq-{user_id}-{workflow_name}
    sanitized_user = _sanitize_name(user_id.lower())
    sanitized = re.sub(r'[^a-z0-9-]', '-', sanitized_workflow)
    sanitized = re.sub(r'-+', '-', sanitized).strip('-')
    return f"droq-{sanitized_user}-{sanitized}"


def _get_logs_client(namespace: str):
    """Get Loki logs client instance.
    
    Args:
        namespace: Kubernetes namespace for the workflow
    """
    # Ensure SDK path is in sys.path (defensive check)
    _sdk_paths = [
        "/app/sdk",  # Container path
    ]
    # Same logic as top-level: add parent directory containing sdk
    _sdk_paths_local = []
    if os.path.exists("/app/sdk"):
        _sdk_paths_local.append("/app")
    _file_dir = os.path.dirname(os.path.abspath(__file__))
    _project_root = os.path.abspath(os.path.join(_file_dir, "../../../../../../../"))
    if os.path.exists(os.path.join(_project_root, "sdk")):
        _sdk_paths_local.append(_project_root)
    for _sdk_path in _sdk_paths_local:
        _sdk_path = os.path.abspath(_sdk_path)
        if _sdk_path not in sys.path:
            sys.path.insert(0, _sdk_path)
            break
    
    from sdk.api.loki import LokiLogsClient
    
    loki_url = os.getenv("LOKI_URL", "http://localhost:3100")
    return LokiLogsClient(base_url=loki_url, namespace=namespace)


def _get_health_client(namespace: str):
    """Get Kubernetes health client instance.
    
    Args:
        namespace: Kubernetes namespace for the workflow
    """
    # Ensure SDK path is in sys.path (defensive check)
    _sdk_paths = [
        "/app/sdk",  # Container path
    ]
    # Same logic as top-level: add parent directory containing sdk
    _sdk_paths_local = []
    if os.path.exists("/app/sdk"):
        _sdk_paths_local.append("/app")
    _file_dir = os.path.dirname(os.path.abspath(__file__))
    _project_root = os.path.abspath(os.path.join(_file_dir, "../../../../../../../"))
    if os.path.exists(os.path.join(_project_root, "sdk")):
        _sdk_paths_local.append(_project_root)
    for _sdk_path in _sdk_paths_local:
        _sdk_path = os.path.abspath(_sdk_path)
        if _sdk_path not in sys.path:
            sys.path.insert(0, _sdk_path)
            break
    
    from sdk.api.k8s import K8sHealthClient
    return K8sHealthClient(namespace=namespace)


@router.get("/workflows/{workflow_name}/status")
async def get_workflow_status_with_logs(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
    limit: Annotated[int, Query(description="Number of log entries per agent", ge=1, le=100)] = 10,
    since: Annotated[str, Query(description="Time range for logs (e.g., '15m', '1h')")] = "30m",
) -> dict:
    """
    Get health status and latest logs for all pods in a workflow.
    
    Returns both health and logs in a single response for efficiency.
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID (should match current_user.id)
        current_user: Current authenticated user
        limit: Number of latest log entries per agent
        since: Time range for logs (e.g., '15m', '1h', '2h')
    
    Returns:
        Combined health and logs data for all agents
    """
    try:
        # Verify user access
        if str(current_user.id) != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Generate namespace from user_id and workflow_name (matches SDK logic)
        namespace = _generate_namespace(user_id, workflow_name)
        
        # Initialize clients with correct namespace
        logs_client = _get_logs_client(namespace)
        health_client = _get_health_client(namespace)
        
        # Get health status for all agents
        workflow_health = health_client.get_workflow_health(user_id, workflow_name)
        
        # Get logs for each agent
        result = {
            "workflow_name": workflow_name,
            "user_id": user_id,
            "agents": {},
            "summary": {
                "total_agents": len(workflow_health),
                "healthy": sum(1 for h in workflow_health.values() if h.overall_status == "healthy"),
                "degraded": sum(1 for h in workflow_health.values() if h.overall_status == "degraded"),
                "unhealthy": sum(1 for h in workflow_health.values() if h.overall_status == "unhealthy"),
            }
        }
        
        # Combine health and logs for each agent
        # Ensure SDK path is in sys.path (defensive check)
        _sdk_path = "/app/sdk"
        if os.path.exists(_sdk_path) and _sdk_path not in sys.path:
            sys.path.insert(0, _sdk_path)
        
        from sdk.api.interfaces import LogsQuery
        
        for agent_name, agent_health in workflow_health.items():
            agent_data = {
                "health": {
                    "status": agent_health.overall_status,
                    "pods": [
                        {
                            "name": pod.pod_name,
                            "phase": pod.phase,
                            "ready": pod.ready,
                            "ready_containers": pod.ready_containers,
                            "total_containers": pod.total_containers,
                            "restarts": pod.restarts,
                            "age_seconds": pod.age_seconds,
                        }
                        for pod in agent_health.pods
                    ]
                },
                "logs": {}
            }
            
            # Get logs for each container in this agent
            # If logs client can't find agents, use health client's agent list
            try:
                containers = logs_client.list_containers(user_id, workflow_name, agent_name)
            except Exception as e:
                logger.warning(f"Failed to list containers for {agent_name}: {e}")
                # Fallback: use default container names
                containers = ["main", "daprd"]
            
            # If no containers found, try to get logs anyway (agent might have logs)
            if not containers:
                containers = [None]  # None means query all containers for this agent
            
            for container in containers:
                try:
                    query = LogsQuery(
                        user_id=user_id,
                        workflow_name=workflow_name,
                        agent_name=agent_name,
                        container=container,
                        since=since,
                        limit=limit
                    )
                    logs = logs_client.query(query)
                    
                    container_name = container or "main"
                    agent_data["logs"][container_name] = [
                        {
                            "timestamp": entry.ts,
                            "line": entry.line,
                            "pod": entry.pod,
                            "container": entry.container or container_name,
                        }
                        for entry in logs
                    ]
                except Exception as e:
                    logger.warning(f"Failed to get logs for {agent_name}/{container}: {e}")
                    # Still add empty logs array so frontend knows this container exists
                    container_name = container or "main"
                    agent_data["logs"][container_name] = []
            
            result["agents"][agent_name] = agent_data
        
        return JSONResponse(content=result)
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting workflow status with logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error retrieving workflow status: {str(e)}")


# Deployment Registry Endpoints

@router.post("/deployments", response_model=Dict[str, Any], status_code=201)
async def register_deployment(
    request: DeploymentRegisterRequest,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
) -> Dict[str, Any]:
    """
    Register a new Droq deployment.
    
    Args:
        request: Deployment registration request
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
    
    Returns:
        Deployment information
    """
    try:
        from uuid import UUID
        
        workflow_id = UUID(request.workflow_id)
        
        deployment = await registry.register_deployment(
            session=session,
            workflow_id=workflow_id,
            workflow_name=request.workflow_name,
            namespace=request.namespace,
            user_id=current_user.id,
            metadata=request.metadata,
        )
        
        return {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "workflow_name": deployment.workflow_name,
            "namespace": deployment.namespace,
            "status": deployment.status.value,
            "metadata": deployment.deployment_metadata or {},
            "created_at": deployment.created_at.isoformat(),
            "updated_at": deployment.updated_at.isoformat(),
        }
    
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid workflow_id: {e}")
    except Exception as e:
        logger.exception(f"Error registering deployment: {e}")
        raise HTTPException(status_code=500, detail=f"Deployment registration error: {str(e)}")


@router.get("/deployments", response_model=DeploymentListResponse)
async def list_deployments(
    session: DbSession,
    current_user: CurrentActiveUser,
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: Optional[int] = Query(None, description="Limit number of results"),
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)] = None,
) -> DeploymentListResponse:
    """
    List deployments for the current user.
    
    Args:
        session: Database session
        current_user: Current active user
        status: Optional status filter
        limit: Optional limit on results
        registry: Deployment registry instance
    
    Returns:
        List of deployments
    """
    try:
        from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
        
        status_enum = None
        if status:
            try:
                status_enum = DeploymentStatusEnum(status.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid status: {status}")
        
        if registry is None:
            registry = get_deployment_registry()
        
        deployments = await registry.list_user_deployments(
            session=session,
            user_id=current_user.id,
            status=status_enum,
            limit=limit,
        )
        
        return DeploymentListResponse(
            deployments=[
                {
                    "id": str(d.id),
                    "workflow_id": str(d.workflow_id),
                    "workflow_name": d.workflow_name,
                    "namespace": d.namespace,
                    "status": d.status.value,
                    "metadata": d.deployment_metadata or {},
                    "created_at": d.created_at.isoformat(),
                    "updated_at": d.updated_at.isoformat(),
                }
                for d in deployments
            ],
            total=len(deployments),
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error listing deployments: {e}")
        raise HTTPException(status_code=500, detail=f"Error listing deployments: {str(e)}")


@router.get("/deployments/{deployment_id}", response_model=Dict[str, Any])
async def get_deployment(
    deployment_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
) -> Dict[str, Any]:
    """
    Get deployment by ID.
    
    Args:
        deployment_id: Deployment ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
    
    Returns:
        Deployment information
    """
    try:
        from uuid import UUID
        
        deployment_uuid = UUID(deployment_id)
        deployment = await registry.get_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        return {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "workflow_name": deployment.workflow_name,
            "namespace": deployment.namespace,
            "status": deployment.status.value,
            "metadata": deployment.deployment_metadata or {},
            "created_at": deployment.created_at.isoformat(),
            "updated_at": deployment.updated_at.isoformat(),
        }
    
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting deployment: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting deployment: {str(e)}")


@router.patch("/deployments/{deployment_id}", response_model=Dict[str, Any])
async def update_deployment(
    deployment_id: str,
    request: DeploymentUpdateRequest,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
) -> Dict[str, Any]:
    """
    Update deployment status and metadata.
    
    Args:
        deployment_id: Deployment ID
        request: Update request
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
    
    Returns:
        Updated deployment information
    """
    try:
        from uuid import UUID
        from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
        
        deployment_uuid = UUID(deployment_id)
        
        status_enum = None
        if request.status:
            try:
                status_enum = DeploymentStatusEnum(request.status.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid status: {request.status}")
        
        deployment = await registry.update_deployment_status(
            session=session,
            deployment_id=deployment_uuid,
            status=status_enum,
            metadata=request.deployment_metadata,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        return {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "workflow_name": deployment.workflow_name,
            "namespace": deployment.namespace,
            "status": deployment.status.value,
            "metadata": deployment.deployment_metadata or {},
            "created_at": deployment.created_at.isoformat(),
            "updated_at": deployment.updated_at.isoformat(),
        }
    
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error updating deployment: {e}")
        raise HTTPException(status_code=500, detail=f"Error updating deployment: {str(e)}")


@router.delete("/deployments/{deployment_id}", status_code=200)
async def delete_deployment(
    deployment_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
) -> Dict[str, str]:
    """
    Delete a deployment.
    
    Args:
        deployment_id: Deployment ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
    
    Returns:
        Success message
    """
    try:
        from uuid import UUID
        
        deployment_uuid = UUID(deployment_id)
        deleted = await registry.delete_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        return {"message": f"Deployment {deployment_id} deleted successfully"}
    
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error deleting deployment: {e}")
        raise HTTPException(status_code=500, detail=f"Error deleting deployment: {str(e)}")

