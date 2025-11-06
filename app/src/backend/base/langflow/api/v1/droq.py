"""API router for Droq workflow operations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional
from uuid import UUID
import os
import sys

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from lfx.log import logger

# Add SDK to path for imports
from langflow.services.droq.utils import setup_sdk_path

setup_sdk_path()

from langflow.api.utils import CurrentActiveUser, DbSession
from langflow.services.database.models.flow.model import Flow, FlowRead
from langflow.services.database.service import DatabaseService
from langflow.services.droq.deployment import DeploymentRegistry
from langflow.services.droq.service import DroqService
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


def get_droq_service() -> DroqService:
    """Get DroqService instance."""
    from langflow.services.droq.factory import DroqServiceFactory
    from langflow.services.schema import ServiceType
    from langflow.services.deps import get_service
    
    return get_service(ServiceType.DROQ_SERVICE, DroqServiceFactory())


def get_deployment_registry() -> DeploymentRegistry:
    """Get DeploymentRegistry instance."""
    from langflow.services.deps import get_db_service
    
    database_service = get_db_service()
    return DeploymentRegistry(database_service)


def get_pod_registry() -> "DroqPodRegistry":
    """Get DroqPodRegistry instance for pod image management."""
    from langflow.services.droq.pods import DroqPodRegistry
    
    # Try to detect project root from SDK path
    # Check the paths that were added by setup_sdk_path()
    project_root = None
    for path_str in sys.path[:3]:  # Check first few paths (where SDK would be)
        path_obj = Path(path_str)
        if (path_obj / "agents").exists() and (path_obj / "sdk").exists():
            project_root = path_obj
            break
    
    return DroqPodRegistry(project_root=project_root)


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
        
        # Save converted YAML back to flow data for future use
        if request.flow_id and response.yaml_content:
            # Save YAML to local file in artifacts directory
            try:
                # Determine project root
                project_root = None
                if os.path.exists("/app"):
                    project_root = Path("/app")
                else:
                    # Try to detect from current file location
                    try:
                        current_file = Path(__file__).resolve()
                        # Look for app directory in the path
                        for parent in current_file.parents:
                            if (parent / "app").exists():
                                project_root = parent / "app"
                                break
                        if project_root is None:
                            # Fallback: use current working directory if app/artifacts exists
                            if os.path.exists("app/artifacts"):
                                project_root = Path("app")
                    except Exception:
                        pass
                
                if project_root:
                    # Create artifacts directory structure: app/artifacts/{user_id}/{workflow_name}/
                    user_id_str = str(current_user.id)
                    workflow_name = response.workflow_name or "unnamed_workflow"
                    yaml_dir = project_root / "artifacts" / user_id_str / workflow_name
                    yaml_dir.mkdir(parents=True, exist_ok=True)
                    
                    # Save YAML file
                    yaml_file = yaml_dir / "droqflow.yaml"
                    yaml_file.write_text(response.yaml_content, encoding="utf-8")
                    logger.info(f"[Convert] Saved YAML to local file: {yaml_file}")
                else:
                    logger.warning(f"[Convert] Could not determine project root, skipping local file save")
            except Exception as file_error:
                logger.warning(f"[Convert] Failed to save YAML to local file: {file_error}")
                # Continue anyway - conversion succeeded, just file saving failed
        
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
    droq_service: DroqService = Depends(get_droq_service),
) -> DeployResponse:
    """
    Deploy Droq workflow to infrastructure.
    
    This endpoint:
    - Pre-registers deployment in database (for logging during execution)
    - Executes workflow deployment using executor
    - Updates deployment status after completion
    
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
        from uuid import UUID as UUIDType
        from langflow.services.droq.executor.droq import DroqWorkflowExecutor
        from langflow.services.droq.deployment.deployer import DeploymentRegistry
        from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
        from langflow.services.droq.state import DroqWorkflowState
        from langflow.services.deps import get_db_service, get_state_service, get_queue_service
        from langflow.services.droq.workflows import DroqWorkflowStatusManager
        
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
        
        # Update flow data in request if we have it (for executor to use)
        if not request.yaml_content and flow.data:
            if isinstance(flow.data, dict) and "_droq_metadata" in flow.data:
                droq_meta = flow.data.get("_droq_metadata", {})
                if isinstance(droq_meta, dict) and droq_meta.get("droq_yaml"):
                    request.yaml_content = droq_meta.get("droq_yaml")
        
        # Get database service early for conversion save
        database_service = get_db_service()
        
        # Auto-convert workflow if YAML is missing
        if not request.yaml_content:
            logger.info(f"[Deploy] No YAML found in flow data, auto-converting workflow {flow_id}")
            try:
                # Convert workflow on-the-fly
                from langflow.services.droq.schema import ConvertRequest
                convert_request = ConvertRequest(
                    workflow_name=flow.name,
                    workflow_version=request.workflow_version or "1.0.0",
                    flow_id=flow_id,
                )
                convert_response = droq_service.convert_workflow(convert_request, flow.data)
                
                if not convert_response.yaml_content:
                    raise HTTPException(
                        status_code=400,
                        detail="Workflow conversion failed or returned empty YAML. Please check your workflow configuration."
                    )
                
                request.yaml_content = convert_response.yaml_content
                logger.info(f"[Deploy] Auto-converted workflow, YAML length: {len(request.yaml_content)} characters")
                
                # Optionally save converted YAML back to flow data for future use
                if isinstance(flow.data, dict):
                    if "_droq_metadata" not in flow.data:
                        flow.data["_droq_metadata"] = {}
                    flow.data["_droq_metadata"]["droq_yaml"] = request.yaml_content
                    # workflow_type is not in ConvertResponse, skip it
                    # Save updated flow data (async update)
                    try:
                        async with database_service.with_session() as update_session:
                            update_stmt = select(Flow).where(Flow.id == flow_id)
                            update_result = await update_session.exec(update_stmt)
                            update_flow = update_result.first()
                            if update_flow:
                                update_flow.data = flow.data
                                update_session.add(update_flow)
                                await update_session.commit()
                                logger.info(f"[Deploy] Saved converted YAML back to flow {flow_id}")
                    except Exception as save_error:
                        logger.warning(f"[Deploy] Failed to save converted YAML back to flow: {save_error}")
                        # Continue anyway - deployment can proceed
            except Exception as convert_error:
                logger.exception(f"[Deploy] Auto-conversion failed: {convert_error}")
                raise HTTPException(
                    status_code=400,
                    detail=f"Failed to convert workflow to Droq YAML: {str(convert_error)}"
                )
        
        # Pre-register deployment BEFORE execution (so we have deployment_id for logging)
        # database_service already set above
        registry = DeploymentRegistry(database_service)
        deployment_id = None
        
        try:
            async with database_service.with_session() as session:
                # Generate namespace
                namespace = _generate_namespace(str(current_user.id), flow.name)
                
                # Register deployment with DEPLOYING status (deployment is starting)
                deployment = await registry.register_deployment(
                    session=session,
                    workflow_id=UUIDType(flow_id),
                    workflow_name=flow.name,
                    namespace=namespace,
                    user_id=current_user.id,
                    metadata={},
                    status=DeploymentStatusEnum.DEPLOYING,
                )
                await session.commit()
                deployment_id = deployment.id
                logger.info(f"[Deploy] Pre-registered deployment {deployment_id} for workflow {flow_id} with DEPLOYING status")
        except Exception as reg_error:
            logger.warning(f"[Deploy] Failed to pre-register deployment: {reg_error}")
            # Continue without deployment_id - executor will handle it
        
        # Initialize workflow status manager
        state_service = get_state_service()
        queue_service = get_queue_service()
        status_manager = DroqWorkflowStatusManager(state_service, queue_service)
        
        # Initialize status
        status_manager.initialize_status(
            workflow_id=UUIDType(flow_id),
            workflow_name=flow.name,
            user_id=str(current_user.id),
            namespace=_generate_namespace(str(current_user.id), flow.name),
        )
        
        # Create executor
        executor = DroqWorkflowExecutor(
            database_service=database_service,
            user_id=current_user.id,
        )
        
        # Execute deployment (synchronous call in async context)
        import asyncio
        loop = asyncio.get_event_loop()
        deploy_response, workflow_status = await loop.run_in_executor(
            None,
            lambda: executor.execute_droq_workflow(
                flow=flow,
                yaml_content=request.yaml_content,
                workflow_version=request.workflow_version,
                deployment_id=deployment_id,
            ),
        )
        
        # Update deployment status after execution
        if deployment_id:
            try:
                async with database_service.with_session() as session:
                    # Determine deployment status from workflow status
                    # Keep DEPLOYING if still deploying/building/validating - don't set to RUNNING until pods are verified
                    deployment_status = DeploymentStatusEnum.DEPLOYING
                    if workflow_status.state == DroqWorkflowState.RUNNING:
                        # Only set to RUNNING if we can verify pods are actually running
                        # For now, keep as DEPLOYING - status endpoint will transition to RUNNING when pods are ready
                        deployment_status = DeploymentStatusEnum.DEPLOYING
                    elif workflow_status.state == DroqWorkflowState.ERROR:
                        deployment_status = DeploymentStatusEnum.ERROR
                    elif workflow_status.state == DroqWorkflowState.STOPPED:
                        deployment_status = DeploymentStatusEnum.STOPPED
                    elif workflow_status.state in (DroqWorkflowState.DEPLOYING, DroqWorkflowState.BUILDING, DroqWorkflowState.VALIDATING):
                        deployment_status = DeploymentStatusEnum.DEPLOYING
                    
                    await registry.update_deployment_status(
                        session=session,
                        deployment_id=deployment_id,
                        status=deployment_status,
                        metadata={
                            "artifact_path": deploy_response.artifact_path,
                            "yaml_path": deploy_response.yaml_path,
                            "workflow_status": workflow_status.to_dict(),
                        },
                        user_id=current_user.id,
                    )
                    await session.commit()
                    logger.info(f"[Deploy] Updated deployment {deployment_id} status to {deployment_status.value}")
            except Exception as update_error:
                logger.warning(f"[Deploy] Failed to update deployment status: {update_error}")
        
        logger.info(f"[Deploy] Deployed workflow {flow_id}: {deploy_response.deployment_id}")
        
        return deploy_response
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Deploy] Error deploying workflow: {e}")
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
    
    Matches the SDK's namespace generation logic exactly:
    - If user_id is provided: droq-{sanitized_user_id}-{sanitized_workflow_name}
    - If tenant_id is provided: droq-{sanitized_tenant_id}-{sanitized_workflow_name}
    - Otherwise: droq-{sanitized_workflow_name}
    
    Since we always have user_id in the backend, we use: droq-{user_id}-{workflow_name}
    """
    def _sanitize_name(name: str) -> str:
        """Sanitize name for Kubernetes compatibility (replace _ with -)"""
        return name.replace('_', '-')
    
    # Sanitize workflow name and user_id
    sanitized_workflow = _sanitize_name(workflow_name.lower())
    sanitized_user = _sanitize_name(user_id.lower())
    
    # SDK logic: droq-{user_id}-{workflow_name}
    return f"droq-{sanitized_user}-{sanitized_workflow}"


def _get_logs_client(namespace: str):
    """Get Loki logs client instance.
    
    Args:
        namespace: Kubernetes namespace for the workflow
    """
    # Setup SDK path using utility
    from langflow.services.droq.utils import setup_sdk_path
    setup_sdk_path()
    
    from sdk.api.loki import LokiLogsClient
    
    loki_url = os.getenv("LOKI_URL", "http://localhost:3100")
    return LokiLogsClient(base_url=loki_url, namespace=namespace)


def _get_health_client(namespace: str):
    """Get Kubernetes health client instance.
    
    Args:
        namespace: Kubernetes namespace for the workflow
    """
    # Setup SDK path using utility
    from langflow.services.droq.utils import setup_sdk_path
    setup_sdk_path()
    
    from sdk.api.k8s import K8sHealthClient
    return K8sHealthClient(namespace=namespace)


@router.get("/workflows/{workflow_name}/runtime-logs")
async def get_runtime_logs(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
    limit: Annotated[int, Query(description="Number of log entries per agent", ge=1, le=100)] = 50,
    since: Annotated[str, Query(description="Time range for logs (e.g., '15m', '1h')")] = "30m",
    agent_name: Optional[str] = Query(None, description="Filter by specific agent name"),
    container: Optional[str] = Query(None, description="Filter by container name"),
) -> dict:
    """
    Get runtime logs from running pods/agents in a deployed workflow.
    
    This endpoint returns logs from the actual running pods, distinct from deployment logs.
    Use this for viewing logs from agents that are currently executing the workflow.
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID (should match current_user.id)
        current_user: Current authenticated user
        limit: Number of latest log entries per agent
        since: Time range for logs (e.g., '15m', '1h', '2h')
        agent_name: Optional filter by specific agent name
        container: Optional filter by container name
    
    Returns:
        Runtime logs from pods/containers in the workflow
    """
    try:
        # Verify user access
        if str(current_user.id) != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Generate namespace from user_id and workflow_name (matches SDK logic)
        namespace = _generate_namespace(user_id, workflow_name)
        
        # Check if namespace exists first
        namespace_exists = False
        try:
            from kubernetes import client as k8s_client
            from sdk.api.k8s import _load_kube_config
            _load_kube_config()
            core_v1 = k8s_client.CoreV1Api()
            try:
                core_v1.read_namespace(namespace)
                namespace_exists = True
                logger.info(f"[Runtime Logs] Namespace {namespace} exists")
            except k8s_client.rest.ApiException as ns_err:
                if ns_err.status == 404:
                    namespace_exists = False
                    logger.info(f"[Runtime Logs] Namespace {namespace} does not exist (404)")
                else:
                    logger.warning(f"[Runtime Logs] Could not check namespace: {ns_err.status}")
        except Exception as ns_check_err:
            logger.warning(f"[Runtime Logs] Could not check namespace existence: {ns_check_err}")
        
        # Initialize clients with correct namespace
        logs_client = _get_logs_client(namespace)
        
        # Get logs for each agent
        result = {
            "workflow_name": workflow_name,
            "user_id": user_id,
            "namespace": namespace,
            "logs": {},
        }
        
        # Setup SDK path using utility
        from langflow.services.droq.utils import setup_sdk_path
        setup_sdk_path()
        
        from sdk.api.interfaces import LogsQuery
        
        # Get health to know which agents exist - use Kubernetes API directly if namespace exists
        workflow_health = {}
        if namespace_exists:
            try:
                health_client = _get_health_client(namespace)
                workflow_health = health_client.get_workflow_health(user_id, workflow_name)
                logger.info(f"[Runtime Logs] Found {len(workflow_health)} agents via health client in namespace {namespace}")
            except Exception as e:
                logger.warning(f"[Runtime Logs] Failed to get workflow health: {e}")
                # Fallback: query pods directly from Kubernetes
                try:
                    from kubernetes import client as k8s_client
                    from sdk.api.k8s import _load_kube_config
                    _load_kube_config()
                    core_v1 = k8s_client.CoreV1Api()
                    
                    # Get all pods in namespace
                    pods = core_v1.list_namespaced_pod(namespace=namespace)
                    agent_names = set()
                    for pod in pods.items:
                        pod_name = pod.metadata.name
                        if pod_name.startswith("droq-"):
                            # Extract agent name from pod name
                            base_name = pod_name.replace("droq-", "", 1)
                            # Remove deployment hash suffix
                            parts = base_name.split("-")
                            if len(parts) >= 2:
                                # Check if last 2 parts are hashes
                                if (len(parts[-1]) == 5 and parts[-1].isalnum() and 
                                    len(parts[-2]) >= 8 and len(parts[-2]) <= 10 and parts[-2].isalnum()):
                                    agent_name = "-".join(parts[:-2])
                                elif len(parts[-1]) >= 5 and parts[-1].isalnum():
                                    agent_name = "-".join(parts[:-1])
                                else:
                                    agent_name = base_name
                            else:
                                agent_name = base_name
                            
                            # Skip infrastructure
                            if agent_name not in ["nats-server", "redis", "zipkin", "grafana", "loki", "dapr-dashboard", "alloy"]:
                                agent_names.add(agent_name)
                    
                    workflow_health = {agent: None for agent in agent_names}
                    logger.info(f"[Runtime Logs] Found {len(workflow_health)} agents via direct pod query")
                except Exception as pod_error:
                    logger.warning(f"[Runtime Logs] Failed to query pods directly: {pod_error}")
        
        # If no agents found via health, try listing agents directly from logs client
        if not workflow_health:
            try:
                agents_list = logs_client.list_agents(user_id, workflow_name)
                logger.info(f"[Runtime Logs] Found {len(agents_list)} agents via logs client")
                workflow_health = {agent: None for agent in agents_list}
            except Exception as e:
                logger.warning(f"[Runtime Logs] Failed to list agents from Loki: {e}")
                # If Loki is not accessible, return empty result with metadata
                result["metadata"] = {
                    "agents_found": 0,
                    "agents_with_logs": 0,
                    "namespace": namespace,
                    "loki_accessible": False,
                    "error": "Loki not accessible or namespace does not exist",
                }
                return JSONResponse(content=result)
        
        # Filter agents if agent_name is provided
        agents_to_query = list(workflow_health.keys())
        if agent_name:
            agents_to_query = [a for a in agents_to_query if a == agent_name]
        
        logger.info(f"[Runtime Logs] Querying logs for {len(agents_to_query)} agents: {agents_to_query}")
        
        for agent_name_item in agents_to_query:
            agent_logs = {}
            
            # Get logs for each container in this agent
            try:
                containers = logs_client.list_containers(user_id, workflow_name, agent_name_item)
            except Exception as e:
                logger.warning(f"Failed to list containers for {agent_name_item}: {e}")
                # Fallback: use default container names
                containers = ["main", "daprd"]
            
            # If no containers found, try to get logs anyway (agent might have logs)
            if not containers:
                containers = [None]  # None means query all containers for this agent
            
            # Filter containers if container is provided
            if container:
                containers = [c for c in containers if c == container or c is None]
            
            for container_item in containers:
                try:
                    query = LogsQuery(
                        user_id=user_id,
                        workflow_name=workflow_name,
                        agent_name=agent_name_item,
                        container=container_item,
                        since=since,
                        limit=limit
                    )
                    logs = logs_client.query(query)
                    
                    container_name = container_item or "main"
                    log_entries = [
                        {
                            "timestamp": entry.ts,
                            "line": entry.line,
                            "pod": entry.pod,
                            "container": entry.container or container_name,
                        }
                        for entry in logs
                    ]
                    logger.info(f"[Runtime Logs] Got {len(log_entries)} log entries for {agent_name_item}/{container_name}")
                    
                    # If no logs found, try to get pod status for better error message
                    if len(log_entries) == 0:
                        try:
                            from kubernetes import client
                            from sdk.api.k8s import _load_kube_config
                            _load_kube_config()
                            core_v1 = client.CoreV1Api()
                            
                            # Try to find pods for this agent
                            pods = core_v1.list_namespaced_pod(
                                namespace=namespace,
                                label_selector=f"app={agent_name_item}" if not agent_name_item.startswith("droq-") else f"app=droq-{agent_name_item}"
                            )
                            
                            # Also try with droq.agents/name label
                            if not pods.items:
                                pods = core_v1.list_namespaced_pod(
                                    namespace=namespace,
                                    label_selector=f"droq.agents/name={agent_name_item}"
                                )
                            
                            # If still no pods, try matching pod name pattern
                            if not pods.items:
                                all_pods = core_v1.list_namespaced_pod(namespace=namespace)
                                for pod in all_pods.items:
                                    pod_name = pod.metadata.name
                                    if agent_name_item in pod_name or pod_name.startswith(f"droq-{agent_name_item}"):
                                        pods.items.append(pod)
                                        break
                            
                            # Log pod status for debugging
                            if pods.items:
                                pod = pods.items[0]
                                pod_status = pod.status.phase
                                container_statuses = pod.status.container_statuses or []
                                status_info = []
                                for cs in container_statuses:
                                    if cs.state.waiting:
                                        status_info.append(f"{cs.name}: {cs.state.waiting.reason} - {cs.state.waiting.message or 'N/A'}")
                                    elif cs.state.running:
                                        status_info.append(f"{cs.name}: Running")
                                    elif cs.state.terminated:
                                        status_info.append(f"{cs.name}: Terminated - {cs.state.terminated.reason}")
                                
                                logger.info(f"[Runtime Logs] Pod {pod.metadata.name} status: {pod_status}, containers: {', '.join(status_info) if status_info else 'N/A'}")
                            else:
                                logger.info(f"[Runtime Logs] No pods found for agent {agent_name_item}")
                        except Exception as pod_check_error:
                            logger.debug(f"[Runtime Logs] Could not check pod status: {pod_check_error}")
                    
                    agent_logs[container_name] = log_entries
                except Exception as e:
                    logger.warning(f"[Runtime Logs] Failed to get logs for {agent_name_item}/{container_item}: {e}", exc_info=True)
                    container_name = container_item or "main"
                    agent_logs[container_name] = []
            
            # Always include agent in result, even if no logs (so frontend can show agent exists but no logs)
            if agent_logs:
                result["logs"][agent_name_item] = agent_logs
            else:
                # Include agent with empty logs so frontend knows it exists
                result["logs"][agent_name_item] = {
                    "main": [],
                    "daprd": []
                }
        
        # Add metadata about agents found vs logs available
        agents_with_logs = 0
        for agent_name, agent_logs in result["logs"].items():
            if isinstance(agent_logs, dict):
                for container_name, log_entries in agent_logs.items():
                    if isinstance(log_entries, list) and len(log_entries) > 0:
                        agents_with_logs += 1
                        break  # Count agent once if any container has logs
        
        result["metadata"] = {
            "agents_found": len(agents_to_query),
            "agents_with_logs": agents_with_logs,
            "namespace": namespace,
            "namespace_exists": namespace_exists,
            "loki_accessible": True,  # If we got here, Loki query didn't fail
        }
        
        logger.info(f"[Runtime Logs] Returning {len(result['logs'])} agents (found {result['metadata']['agents_with_logs']} with logs)")
        return JSONResponse(content=result)
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Runtime Logs] Error getting runtime logs: {e}", exc_info=True)
        # Return empty result instead of raising error to prevent frontend crashes
        return JSONResponse(content={
            "workflow_name": workflow_name,
            "user_id": user_id,
            "namespace": namespace,
            "logs": {},
            "error": str(e),
        })


@router.get("/workflows/{workflow_name}/status")
async def get_workflow_status_with_logs(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
    workflow_id: Optional[str] = Query(None, description="Workflow ID for state service lookup"),
    limit: Annotated[int, Query(description="Number of log entries per agent", ge=1, le=100)] = 10,
    since: Annotated[str, Query(description="Time range for logs (e.g., '15m', '1h')")] = "30m",
) -> dict:
    """
    Get health status and latest logs for all pods in a workflow.
    
    Returns both health and logs in a single response for efficiency.
    Also includes workflow_status from state service if workflow_id is provided.
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID (should match current_user.id)
        current_user: Current authenticated user
        workflow_id: Optional workflow ID for state service lookup
        limit: Number of latest log entries per agent
        since: Time range for logs (e.g., '15m', '1h', '2h')
    
    Returns:
        Combined health and logs data for all agents, plus workflow_status if available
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
        
        # Check if namespace exists first - if it doesn't, workflow is definitely stopped
        namespace_exists = False
        try:
            from kubernetes import client as k8s_client
            from sdk.api.k8s import _load_kube_config
            _load_kube_config()
            core_v1 = k8s_client.CoreV1Api()
            try:
                namespace_obj = core_v1.read_namespace(namespace)
                namespace_exists = namespace_obj is not None
                logger.info(f"[Status] Namespace {namespace} exists: {namespace_exists}")
            except k8s_client.rest.ApiException as ns_err:
                if ns_err.status == 404:
                    namespace_exists = False
                    logger.info(f"[Status] Namespace {namespace} does not exist (404)")
                else:
                    # Other error - assume namespace exists for now
                    namespace_exists = True
                    logger.warning(f"[Status] Could not check namespace existence: {ns_err.status}")
        except Exception as ns_check_err:
            logger.warning(f"[Status] Could not check namespace existence: {ns_check_err}")
            # If we can't check, assume it exists (better to be conservative)
            namespace_exists = True
        
        # Get workflow status from state service if workflow_id is provided
        # DO THIS BEFORE getting health to allow early correction
        workflow_status_data = None
        workflow_health = {}
        
        if workflow_id:
            try:
                from langflow.services.deps import get_state_service, get_queue_service, get_db_service
                from langflow.services.droq.workflows import DroqWorkflowStatusManager
                from langflow.services.droq.deployment.deployer import DeploymentRegistry
                from langflow.services.droq.state import DroqWorkflowState
                from uuid import UUID
                
                state_service = get_state_service()
                queue_service = get_queue_service()
                status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                
                workflow_uuid = UUID(workflow_id)
                status = status_manager.get_status(workflow_uuid)
                
                if status:
                    logger.info(f"[Status] Current state from state service: {status.state.value}")
                    
                    # CRITICAL: If namespace doesn't exist, workflow is definitely stopped
                    # ALWAYS check this FIRST before getting health
                    if not namespace_exists:
                        logger.info(f"[Status] ⚠️ Namespace doesn't exist - overriding state service status to STOPPED")
                        status.update_state(DroqWorkflowState.STOPPED, "Namespace deleted")
                        status.update_progress(0.0, "Stopped")
                        status.errors = []
                        status.warnings = []
                        status_manager.set_status(workflow_uuid, status)
                        workflow_status_data = status.to_dict()
                        logger.info(f"[Status] ✅ Status corrected to STOPPED (namespace deleted)")
                        # Don't try to get health if namespace doesn't exist
                        workflow_health = {}
                    else:
                        # Namespace exists - get health status
                        workflow_health = health_client.get_workflow_health(user_id, workflow_name)
                        
                        # Transition from DEPLOYING to RUNNING if pods are actually running
                        # Check if we have running pods and update database status accordingly
                        # This works even if state service status is None or missing
                        if len(workflow_health) > 0:
                            # Count running and ready pods
                            total_pods = 0
                            running_pods = 0
                            ready_pods = 0
                            
                            for agent_health in workflow_health.values():
                                for pod in agent_health.pods:
                                    total_pods += 1
                                    if pod.phase == "Running":
                                        running_pods += 1
                                        if pod.ready:
                                            ready_pods += 1
                            
                            # Check if we should transition to RUNNING based on pod status
                            # This works regardless of state service status
                            should_update_db = False
                            
                            if running_pods > 0:
                                # Check if we have a reasonable number of pods running
                                min_ready_ratio = 0.3  # At least 30% of pods should be ready
                                min_ready_count = max(1, int(total_pods * min_ready_ratio)) if total_pods > 0 else 1
                                
                                # If we have enough ready pods, or if we have running pods and total is small (early deployment)
                                should_transition = (
                                    ready_pods >= min_ready_count or
                                    (running_pods >= 2 and total_pods <= 5) or  # Early deployment: 2+ running out of small total
                                    (running_pods >= 3)  # At least 3 pods running
                                )
                                
                                if should_transition:
                                    # Update state service if status exists
                                    if status and status.state in (DroqWorkflowState.DEPLOYING, DroqWorkflowState.BUILDING):
                                        logger.info(f"[Status] ✅ Pods are running ({running_pods}/{total_pods} running, {ready_pods} ready) - transitioning from {status.state.value} to RUNNING")
                                        status.update_state(DroqWorkflowState.RUNNING, "Pods are running")
                                        status.update_progress(1.0, "Running")
                                        status_manager.set_status(workflow_uuid, status)
                                        should_update_db = True
                                    elif not status:
                                        # Status doesn't exist in state service, but pods are running - update DB anyway
                                        logger.info(f"[Status] ✅ Pods are running ({running_pods}/{total_pods} running, {ready_pods} ready) but no state service status - updating DB to RUNNING")
                                        should_update_db = True
                            
                            # Update database deployment status - CRITICAL for frontend
                            # This should happen even if state service status is None
                            if should_update_db or (running_pods >= 3 and total_pods > 0):
                                try:
                                    from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
                                    database_service = get_db_service()
                                    deployment_registry = DeploymentRegistry(database_service)
                                    async with database_service.with_session() as db_session:
                                        # Try to find deployment by workflow_id
                                        deployment = await deployment_registry.get_deployment_by_workflow(
                                            db_session, workflow_uuid, user_id=user_id
                                        )
                                        if deployment:
                                            # Update if status is DEPLOYING (or if we have many running pods)
                                            if deployment.status == DeploymentStatusEnum.DEPLOYING:
                                                await deployment_registry.update_deployment_status(
                                                    db_session,
                                                    deployment.id,
                                                    DeploymentStatusEnum.RUNNING,
                                                    user_id=None,
                                                )
                                                await db_session.commit()
                                                logger.info(f"[Status] ✅ Updated deployment {deployment.id} status from DEPLOYING to RUNNING in database ({running_pods}/{total_pods} pods running)")
                                            elif deployment.status != DeploymentStatusEnum.RUNNING and running_pods >= 5:
                                                # Force update if we have many running pods (likely deployment completed)
                                                await deployment_registry.update_deployment_status(
                                                    db_session,
                                                    deployment.id,
                                                    DeploymentStatusEnum.RUNNING,
                                                    user_id=None,
                                                )
                                                await db_session.commit()
                                                logger.info(f"[Status] ✅ Force updated deployment {deployment.id} status to RUNNING ({running_pods} pods running)")
                                            else:
                                                logger.debug(f"[Status] Deployment {deployment.id} status is {deployment.status.value}, not updating")
                                except Exception as db_update_err:
                                    logger.warning(f"[Status] Failed to update deployment status in DB: {db_update_err}", exc_info=True)
                        
                        workflow_status_data = status.to_dict()
                        
                        # Additional check: If status is RUNNING but no pods exist, it might be stopped
                        if status.state.value == "RUNNING" and len(workflow_health) == 0:
                            logger.info(f"[Status] ⚠️ Status is RUNNING but no pods found - checking namespace...")
                            # Double-check namespace (might have been deleted between checks)
                            try:
                                namespace_obj = core_v1.read_namespace(namespace)
                                if namespace_obj is None:
                                    raise Exception("Namespace not found")
                            except Exception:
                                logger.info(f"[Status] ✅ Namespace confirmed deleted - correcting RUNNING to STOPPED")
                                status.update_state(DroqWorkflowState.STOPPED, "Namespace deleted")
                                status.update_progress(0.0, "Stopped")
                                status.errors = []
                                status.warnings = []
                                status_manager.set_status(workflow_uuid, status)
                                workflow_status_data = status.to_dict()
                                logger.info(f"[Status] ✅ Status corrected to STOPPED (no pods, namespace deleted)")
                else:
                    logger.warning(f"[Status] No status found in state service for workflow {workflow_id}")
                    # Still try to get health even if no status in state service
                    if namespace_exists:
                        workflow_health = health_client.get_workflow_health(user_id, workflow_name)
            except Exception as e:
                logger.warning(f"[Status] Could not get workflow status from state service: {e}", exc_info=True)
                # Fallback: try to get health if namespace exists
                if namespace_exists:
                    try:
                        workflow_health = health_client.get_workflow_health(user_id, workflow_name)
                    except Exception:
                        workflow_health = {}
        else:
            # No workflow_id - just get health
            if namespace_exists:
                workflow_health = health_client.get_workflow_health(user_id, workflow_name)
            else:
                workflow_health = {}
        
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
        
        # Add workflow_status if available
        if workflow_status_data:
            result["workflow_status"] = workflow_status_data
        
        # Combine health and logs for each agent
        # Setup SDK path using utility
        from langflow.services.droq.utils import setup_sdk_path
        setup_sdk_path()
        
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
    include_logs: bool = Query(False, description="Include deployment logs in response"),
    include_artifacts: bool = Query(False, description="Include artifact metadata in response"),
    log_limit: int = Query(50, description="Number of log entries to include", ge=1, le=500),
) -> Dict[str, Any]:
    """
    Get deployment by ID.
    
    Args:
        deployment_id: Deployment ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
        include_logs: If True, include deployment logs in response
        include_artifacts: If True, include artifact metadata in response
        log_limit: Number of log entries to include (if include_logs=True)
    
    Returns:
        Deployment information with optional logs and artifacts
    """
    try:
        from uuid import UUID
        from datetime import datetime, timedelta
        
        deployment_uuid = UUID(deployment_id)
        deployment = await registry.get_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        result = {
            "id": str(deployment.id),
            "workflow_id": str(deployment.workflow_id),
            "workflow_name": deployment.workflow_name,
            "namespace": deployment.namespace,
            "status": deployment.status.value,
            "metadata": deployment.deployment_metadata or {},
            "created_at": deployment.created_at.isoformat(),
            "updated_at": deployment.updated_at.isoformat(),
        }
        
        # Include logs if requested
        if include_logs:
            try:
                from langflow.services.droq.deployment.log import DroqDeploymentLogService
                from langflow.services.deps import get_db_service
                
                log_service = DroqDeploymentLogService(database_service=get_db_service())
                since = datetime.now(timezone.utc) - timedelta(hours=24)  # Last 24 hours
                
                logs = await log_service.get_deployment_logs(
                    session=session,
                    deployment_id=deployment_uuid,
                    since=since,
                    limit=log_limit,
                )
                
                result["logs"] = [
                    {
                        "id": str(log.id),
                        "log_level": log.log_level.value,
                        "stage": log.stage.value,
                        "message": log.message,
                        "details": log.details or {},
                        "timestamp": log.timestamp.isoformat(),
                    }
                    for log in logs
                ]
            except Exception as e:
                logger.warning(f"Failed to retrieve deployment logs: {e}")
                result["logs"] = []
        
        # Include artifact metadata if requested
        if include_artifacts:
            try:
                from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
                from langflow.services.deps import get_db_service, get_storage_service
                
                artifact_service = DroqArtifactStorageService(
                    database_service=get_db_service(),
                    storage_service=get_storage_service(),
                )
                
                # Get artifact manifests (includes metadata)
                artifacts = await artifact_service.retrieve_artifacts(
                    session=session,
                    deployment_id=deployment_uuid,
                )
                
                # Return artifact metadata (file paths, types, sizes, etc.)
                from langflow.services.database.models.droq.artifacts.model import DroqArtifact
                from sqlmodel import select
                
                artifact_stmt = select(DroqArtifact).where(
                    DroqArtifact.deployment_id == deployment_uuid
                )
                artifact_result = await session.exec(artifact_stmt)
                artifact_records = artifact_result.all()
                
                result["artifacts"] = {
                    "count": len(artifact_records),
                    "files": [
                        {
                            "file_path": artifact.file_path,
                            "artifact_type": artifact.artifact_type.value,
                            "storage_backend": artifact.storage_backend.value,
                            "size": artifact.size,
                            "checksum": artifact.checksum,
                            "created_at": artifact.created_at.isoformat(),
                        }
                        for artifact in artifact_records
                    ],
                    "manifests_count": len(artifacts.manifests),
                    "scripts_count": len(artifacts.scripts),
                    "metadata_count": len(artifacts.metadata),
                }
            except Exception as e:
                logger.warning(f"Failed to retrieve artifact metadata: {e}")
                result["artifacts"] = {"count": 0, "files": []}
        
        return result
    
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


@router.get("/deployments/{deployment_id}/logs", response_model=List[Dict[str, Any]])
async def get_deployment_logs(
    deployment_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
    since: Optional[str] = Query(None, description="ISO timestamp or duration (e.g., '1h', '30m')"),
    limit: int = Query(100, description="Maximum number of logs to return", ge=1, le=1000),
    level: Optional[str] = Query(None, description="Filter by log level (INFO, WARNING, ERROR, DEBUG)"),
    stage: Optional[str] = Query(None, description="Filter by deployment stage"),
) -> List[Dict[str, Any]]:
    """
    Get deployment logs for a specific deployment.
    
    Args:
        deployment_id: Deployment ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
        since: Optional time filter (ISO timestamp or duration like '1h', '30m')
        limit: Maximum number of logs to return
        level: Optional filter by log level
        stage: Optional filter by deployment stage
    
    Returns:
        List of deployment log entries
    """
    try:
        deployment_uuid = UUID(deployment_id)
        
        # Verify deployment exists and user has access
        deployment = await registry.get_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        from langflow.services.droq.deployment.log import DroqDeploymentLogService
        from langflow.services.database.models.droq.deployment.model import LogLevelEnum, DeploymentStageEnum
        from langflow.services.deps import get_db_service
        
        log_service = DroqDeploymentLogService(database_service=get_db_service())
        
        # Parse since parameter
        since_datetime = None
        if since:
            try:
                # Try parsing as ISO timestamp first
                since_datetime = datetime.fromisoformat(since.replace('Z', '+00:00'))
            except ValueError:
                # Try parsing as duration (e.g., '1h', '30m')
                try:
                    duration_map = {'h': 3600, 'm': 60, 'd': 86400, 's': 1}
                    duration_str = since.lower().strip()
                    for unit, seconds in duration_map.items():
                        if duration_str.endswith(unit):
                            value = int(duration_str[:-1])
                            since_datetime = datetime.now(timezone.utc) - timedelta(seconds=value * seconds)
                            break
                    if since_datetime is None:
                        raise ValueError(f"Invalid duration format: {since}")
                except (ValueError, KeyError):
                    raise HTTPException(status_code=400, detail=f"Invalid 'since' parameter: {since}")
        
        # Parse level and stage filters
        level_enum = None
        if level:
            try:
                level_enum = LogLevelEnum(level.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid log level: {level}")
        
        stage_enum = None
        if stage:
            try:
                stage_enum = DeploymentStageEnum(stage.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid deployment stage: {stage}")
        
        # Get logs
        logs = await log_service.get_deployment_logs(
            session=session,
            deployment_id=deployment_uuid,
            since=since_datetime,
            limit=limit,
        )
        
        # Filter by level and stage if provided
        if level_enum:
            logs = [log for log in logs if log.log_level == level_enum]
        if stage_enum:
            logs = [log for log in logs if log.stage == stage_enum]
        
        return [
            {
                "id": str(log.id),
                "log_level": log.log_level.value,
                "stage": log.stage.value,
                "message": log.message,
                "details": log.details or {},
                "timestamp": log.timestamp.isoformat(),
            }
            for log in logs
        ]
    
    except ValueError as e:
        if "Invalid" in str(e):
            raise HTTPException(status_code=400, detail=str(e))
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting deployment logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting deployment logs: {str(e)}")


@router.get("/deployments/{deployment_id}/artifacts", response_model=Dict[str, Any])
async def get_deployment_artifacts(
    deployment_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
    include_content: bool = Query(False, description="Include artifact content in response"),
) -> Dict[str, Any]:
    """
    Get artifacts for a deployment.
    
    Args:
        deployment_id: Deployment ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
        include_content: If True, include full artifact content (may be large)
    
    Returns:
        Artifact information with optional content
    """
    try:
        deployment_uuid = UUID(deployment_id)
        
        # Verify deployment exists and user has access
        deployment = await registry.get_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
        from langflow.services.deps import get_db_service, get_storage_service
        
        artifact_service = DroqArtifactStorageService(
            database_service=get_db_service(),
            storage_service=get_storage_service(),
        )
        
        if include_content:
            # Get full artifacts with content
            artifacts = await artifact_service.retrieve_artifacts(
                session=session,
                deployment_id=deployment_uuid,
            )
            
            return {
                "deployment_id": deployment_id,
                "manifests": artifacts.manifests,
                "scripts": artifacts.scripts,
                "metadata": artifacts.metadata,
            }
        else:
            # Get only metadata
            from langflow.services.database.models.droq.artifacts.model import DroqArtifact
            from sqlmodel import select
            
            artifact_stmt = select(DroqArtifact).where(
                DroqArtifact.deployment_id == deployment_uuid
            )
            artifact_result = await session.exec(artifact_stmt)
            artifact_records = artifact_result.all()
            
            return {
                "deployment_id": deployment_id,
                "count": len(artifact_records),
                "files": [
                    {
                        "file_path": artifact.file_path,
                        "artifact_type": artifact.artifact_type.value,
                        "storage_backend": artifact.storage_backend.value,
                        "size": artifact.size,
                        "checksum": artifact.checksum,
                        "created_at": artifact.created_at.isoformat(),
                    }
                    for artifact in artifact_records
                ],
            }
    
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting deployment artifacts: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting deployment artifacts: {str(e)}")


@router.get("/deployments/{deployment_id}/artifacts/{file_path:path}", response_model=Dict[str, Any])
async def get_deployment_artifact_file(
    deployment_id: str,
    file_path: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
) -> Dict[str, Any]:
    """
    Get a specific artifact file by path.
    
    Args:
        deployment_id: Deployment ID
        file_path: Relative path within artifacts (e.g., 'k8s/namespace.yaml')
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
    
    Returns:
        Artifact file content and metadata
    """
    try:
        deployment_uuid = UUID(deployment_id)
        
        # Verify deployment exists and user has access
        deployment = await registry.get_deployment(
            session=session,
            deployment_id=deployment_uuid,
            user_id=current_user.id,
        )
        
        if not deployment:
            raise HTTPException(status_code=404, detail=f"Deployment {deployment_id} not found")
        
        from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
        from langflow.services.deps import get_db_service, get_storage_service
        
        artifact_service = DroqArtifactStorageService(
            database_service=get_db_service(),
            storage_service=get_storage_service(),
        )
        
        try:
            content = await artifact_service.retrieve_artifact(
                session=session,
                deployment_id=deployment_uuid,
                file_path=file_path,
            )
            
            # Get artifact metadata
            from langflow.services.database.models.droq.artifacts.model import DroqArtifact
            from sqlmodel import select
            
            artifact_stmt = select(DroqArtifact).where(
                DroqArtifact.deployment_id == deployment_uuid,
                DroqArtifact.file_path == file_path,
            )
            artifact_result = await session.exec(artifact_stmt)
            artifact = artifact_result.first()
            
            return {
                "deployment_id": deployment_id,
                "file_path": file_path,
                "content": content,
                "artifact_type": artifact.artifact_type.value if artifact else None,
                "storage_backend": artifact.storage_backend.value if artifact else None,
                "size": artifact.size if artifact else len(content.encode('utf-8')),
                "checksum": artifact.checksum if artifact else None,
            }
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
    
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid deployment_id: {deployment_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting artifact file: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting artifact file: {str(e)}")


@router.get("/workflows/{workflow_id}/logs", response_model=List[Dict[str, Any]])
async def get_workflow_logs(
    workflow_id: str,
    session: DbSession,
    current_user: CurrentActiveUser,
    registry: Annotated[DeploymentRegistry, Depends(get_deployment_registry)],
    since: Optional[str] = Query(None, description="ISO timestamp or duration (e.g., '1h', '30m')"),
    limit: int = Query(100, description="Maximum number of logs to return", ge=1, le=1000),
    level: Optional[str] = Query(None, description="Filter by log level (INFO, WARNING, ERROR, DEBUG)"),
    stage: Optional[str] = Query(None, description="Filter by deployment stage"),
) -> List[Dict[str, Any]]:
    """
    Get deployment logs for a workflow across all deployments.
    
    Args:
        workflow_id: Workflow/Flow ID
        session: Database session
        current_user: Current active user
        registry: Deployment registry instance
        since: Optional time filter (ISO timestamp or duration like '1h', '30m')
        limit: Maximum number of logs to return
        level: Optional filter by log level
        stage: Optional filter by deployment stage
    
    Returns:
        List of deployment log entries for the workflow
    """
    try:
        workflow_uuid = UUID(workflow_id)
        
        # Verify workflow exists and user has access
        from sqlmodel import select
        from langflow.services.database.models.flow.model import Flow
        
        flow_stmt = select(Flow).where(Flow.id == workflow_uuid)
        flow_result = await session.exec(flow_stmt)
        flow = flow_result.first()
        
        if not flow:
            raise HTTPException(status_code=404, detail=f"Workflow {workflow_id} not found")
        
        if flow.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        from langflow.services.droq.deployment.log import DroqDeploymentLogService
        from langflow.services.database.models.droq.deployment.model import LogLevelEnum, DeploymentStageEnum
        from langflow.services.deps import get_db_service
        
        log_service = DroqDeploymentLogService(database_service=get_db_service())
        
        # Parse since parameter
        since_datetime = None
        if since:
            try:
                # Try parsing as ISO timestamp first
                since_datetime = datetime.fromisoformat(since.replace('Z', '+00:00'))
            except ValueError:
                # Try parsing as duration (e.g., '1h', '30m')
                try:
                    duration_map = {'h': 3600, 'm': 60, 'd': 86400, 's': 1}
                    duration_str = since.lower().strip()
                    for unit, seconds in duration_map.items():
                        if duration_str.endswith(unit):
                            value = int(duration_str[:-1])
                            since_datetime = datetime.now(timezone.utc) - timedelta(seconds=value * seconds)
                            break
                    if since_datetime is None:
                        raise ValueError(f"Invalid duration format: {since}")
                except (ValueError, KeyError):
                    raise HTTPException(status_code=400, detail=f"Invalid 'since' parameter: {since}")
        
        # Parse level and stage filters
        level_enum = None
        if level:
            try:
                level_enum = LogLevelEnum(level.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid log level: {level}")
        
        stage_enum = None
        if stage:
            try:
                stage_enum = DeploymentStageEnum(stage.upper())
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid deployment stage: {stage}")
        
        # Get logs
        logs = await log_service.get_workflow_logs(
            session=session,
            workflow_id=workflow_uuid,
            since=since_datetime,
            limit=limit,
        )
        
        # Filter by level and stage if provided
        if level_enum:
            logs = [log for log in logs if log.log_level == level_enum]
        if stage_enum:
            logs = [log for log in logs if log.stage == stage_enum]
        
        return [
            {
                "id": str(log.id),
                "deployment_id": str(log.deployment_id),
                "log_level": log.log_level.value,
                "stage": log.stage.value,
                "message": log.message,
                "details": log.details or {},
                "timestamp": log.timestamp.isoformat(),
            }
            for log in logs
        ]
    
    except ValueError as e:
        if "Invalid" in str(e):
            raise HTTPException(status_code=400, detail=str(e))
        raise HTTPException(status_code=400, detail=f"Invalid workflow_id: {workflow_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting workflow logs: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting workflow logs: {str(e)}")


@router.get("/images", response_model=List[Dict[str, Any]])
async def list_docker_images(
    agent_type: Optional[str] = Query(None, description="Filter by agent type (source, compute, sink, operator)"),
    include_existence_check: bool = Query(False, description="Check if images exist locally"),
    pod_registry: Annotated["DroqPodRegistry", Depends(get_pod_registry)] = Depends(get_pod_registry),
) -> List[Dict[str, Any]]:
    """
    List available Docker images for Droq workflow pods.
    
    Args:
        agent_type: Optional filter by agent type
        include_existence_check: If True, check if images exist locally
        pod_registry: Droq pod registry instance
    
    Returns:
        List of pod image metadata dictionaries
    """
    try:
        images = pod_registry.list_images(
            agent_type=agent_type,
            include_existence_check=include_existence_check,
        )
        
        return [img.to_dict() for img in images]
    
    except Exception as e:
        logger.exception(f"Error listing pod images: {e}")
        raise HTTPException(status_code=500, detail=f"Error listing images: {str(e)}")


@router.get("/images/{image_name}", response_model=Dict[str, Any])
async def get_docker_image(
    image_name: str,
    tag: str = Query("latest", description="Image tag"),
    pod_registry: Annotated["DroqPodRegistry", Depends(get_pod_registry)] = Depends(get_pod_registry),
) -> Dict[str, Any]:
    """
    Get details for a specific Droq pod Docker image.
    
    Args:
        image_name: Image name (e.g., "droq-source", "droq-sum")
        tag: Image tag (default: "latest")
        pod_registry: Droq pod registry instance
    
    Returns:
        Pod image metadata dictionary
    """
    try:
        image = pod_registry.get_image(image_name, tag)
        
        if not image:
            raise HTTPException(
                status_code=404,
                detail=f"Image {image_name}:{tag} not found in registry"
            )
        
        # Check if image exists locally
        exists = pod_registry.check_image_exists(image_name, tag, local_only=True)
        
        result = image.to_dict()
        result["exists_locally"] = exists
        
        return result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting pod image: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting image: {str(e)}")


@router.post("/workflows/{workflow_name}/stop")
async def stop_workflow(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
    cleanup: bool = Query(False, description="If True, completely clean up deployment (delete namespace and artifacts). Default: False (only scale down pods)"),
) -> Dict[str, Any]:
    """
    Stop a Droq workflow deployment (scale down pods only).
    
    This endpoint:
    - Scales down all workflow deployments to 0 replicas (pods stopped, namespace preserved)
    - Updates deployment status to STOPPED
    - Updates workflow status in state service to STOPPED
    - Preserves logs and artifacts for later restart
    
    Can only be called when workflow is RUNNING (not while DEPLOYING).
    
    For full cleanup (delete namespace, artifacts, logs), use the /clean endpoint instead.
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID
        current_user: Current authenticated user
        cleanup: If True, perform full cleanup (same as /clean endpoint). Default: False (only stop pods)
    
    Returns:
        Success message with scaling details
    """
    logger.info(f"[Stop] ========== STOP REQUEST RECEIVED ==========")
    logger.info(f"[Stop] workflow_name={workflow_name}, user_id={user_id}, cleanup={cleanup}, current_user.id={current_user.id}")
    
    try:
        # Verify user access
        if str(current_user.id) != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Generate namespace
        logger.info(f"[Stop] Generating namespace for user_id={user_id}, workflow_name={workflow_name}")
        namespace = _generate_namespace(user_id, workflow_name)
        logger.info(f"[Stop] Generated namespace: {namespace}")
        
        # Get deployment from database first (optional - if DB fails, continue with Kubernetes cleanup)
        logger.info(f"[Stop] Getting deployment registry...")
        registry = None
        database_service = None
        deployment = None
        deployment_id = None
        workflow_id = None
        
        try:
            registry = get_deployment_registry()
            from sqlmodel import select
            from langflow.services.database.models.droq_deployment.model import DroqDeployment
            from langflow.services.deps import get_db_service
            
            logger.info(f"[Stop] Getting database service...")
            database_service = get_db_service()
            
            logger.info(f"[Stop] Querying database for deployment with namespace={namespace}, user_id={current_user.id}")
            async with database_service.with_session() as session:
                stmt = select(DroqDeployment).where(
                    DroqDeployment.namespace == namespace,
                    DroqDeployment.user_id == current_user.id,
                )
                result = await session.exec(stmt)
                deployment = result.first()
                if deployment:
                    deployment_id = deployment.id
                    workflow_id = deployment.workflow_id
                    logger.info(f"[Stop] ✅ Found deployment: id={deployment_id}, workflow_id={workflow_id}, status={deployment.status}")
                else:
                    logger.warning(f"[Stop] ⚠️ No deployment found for namespace {namespace}, user_id={current_user.id}")
        except Exception as db_error:
            logger.warning(f"[Stop] ⚠️ Database lookup failed (will continue with Kubernetes cleanup): {db_error}")
            logger.info(f"[Stop] Continuing with Kubernetes cleanup even though database lookup failed")
        
        logger.info(f"[Stop] Deployment lookup complete: deployment_id={deployment_id}, workflow_id={workflow_id}, cleanup={cleanup}")
        
        # Check current status - can only stop when RUNNING (not DEPLOYING)
        if workflow_id:
            try:
                from langflow.services.deps import get_state_service, get_queue_service
                from langflow.services.droq.workflows import DroqWorkflowStatusManager
                from langflow.services.droq.state import DroqWorkflowState
                
                state_service = get_state_service()
                queue_service = get_queue_service()
                status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                
                current_status = status_manager.get_status(workflow_id)
                if current_status:
                    current_state = current_status.state
                    logger.info(f"[Stop] Current workflow status: {current_state.value}")
                    
                    # Only allow stop when RUNNING or STOPPED (can re-stop if already stopped)
                    if current_state == DroqWorkflowState.DEPLOYING or current_state == DroqWorkflowState.BUILDING or current_state == DroqWorkflowState.VALIDATING:
                        raise HTTPException(
                            status_code=400,
                            detail=f"Cannot stop workflow while it is {current_state.value.lower()}. Please wait for deployment to complete."
                        )
                else:
                    # If no status found, check deployment status from DB
                    if deployment and deployment.status:
                        db_status = deployment.status.value
                        if db_status in ["DEPLOYING", "CREATED"]:
                            raise HTTPException(
                                status_code=400,
                                detail=f"Cannot stop workflow while it is {db_status.lower()}. Please wait for deployment to complete."
                            )
            except HTTPException:
                raise
            except Exception as status_check_error:
                logger.warning(f"[Stop] Could not check workflow status: {status_check_error}")
                # Continue anyway - might be a transient error
        
        if cleanup:
            # Full cleanup: Delete namespace and clean up artifacts
            logger.info(f"[Stop] ========== STARTING FULL CLEANUP ==========")
            logger.info(f"[Stop] Workflow: {workflow_name}")
            logger.info(f"[Stop] Namespace: {namespace}")
            logger.info(f"[Stop] Deployment ID: {deployment_id}")
            logger.info(f"[Stop] Workflow ID: {workflow_id}")
            logger.info(f"[Stop] ===========================================")
            
            cleanup_result = {
                "message": f"Workflow '{workflow_name}' stopped and cleaned up",
                "status": "stopped",
                "namespace": namespace,
                "cleanup": {},
            }
            
            # Step 1: Use SDK deployer to stop workflow (scale down pods, then delete namespace)
            logger.info(f"[Stop] ========== STEP 1: Stopping Workflow (Scale Down + Cleanup) ==========")
            try:
                logger.info(f"[Stop] Setting up SDK path...")
                from langflow.services.droq.utils import setup_sdk_path
                setup_sdk_path()
                
                logger.info(f"[Stop] Importing SDK deployer...")
                from sdk.deploy import DroqWorkflowDeployer
                
                # Create deployer instance with namespace only (no artifacts_dir needed for stop/clean)
                logger.info(f"[Stop] Creating deployer with namespace: {namespace}")
                deployer = DroqWorkflowDeployer(namespace=namespace)
                
                # Step 1a: Stop workflow (scale down all deployments to 0)
                logger.info(f"[Stop] Calling deployer.stop() to scale down pods for namespace: {namespace}")
                stop_result = deployer.stop(namespace=namespace, wait_for_termination=True, timeout=300)
                cleanup_result["cleanup"]["stop"] = stop_result
                logger.info(f"[Stop] Stop result: scaled={len(stop_result.get('scaled_deployments', []))}, pods_terminated={stop_result.get('pods_terminated', False)}")
                
                if stop_result.get("failed_scales"):
                    logger.warning(f"[Stop] ⚠️ Some deployments failed to scale down: {stop_result.get('failed_scales')}")
                
                # Step 1b: Clean up namespace (delete namespace after pods are stopped)
                logger.info(f"[Stop] Calling deployer.clean() to delete namespace: {namespace}")
                clean_result = deployer.clean(namespace=namespace)
                cleanup_result["cleanup"]["namespace"] = clean_result
                logger.info(f"[Stop] Namespace cleanup result: {clean_result}")
                
                if clean_result.get("status") == "deleted":
                    logger.info(f"[Stop] ✅ Successfully stopped and deleted namespace: {namespace}")
                elif clean_result.get("status") == "not_found":
                    logger.info(f"[Stop] ⚠️ Namespace {namespace} not found (may already be deleted)")
                else:
                    logger.warning(f"[Stop] ⚠️ Unexpected cleanup result: {clean_result}")
                
                logger.info(f"[Stop] ========== STEP 1 COMPLETE ==========")
            except Exception as e:
                logger.error(f"[Stop] ❌ Failed to stop workflow via SDK: {e}", exc_info=True)
                cleanup_result["cleanup"]["namespace"] = {"namespace": namespace, "status": "error", "error": str(e)}
            
            # Step 2: Delete artifacts from database/storage AND filesystem
            # Only if we have database access and deployment_id
            if deployment_id and database_service:
                try:
                    logger.info(f"[Stop] Step 2: Deleting artifacts for deployment {deployment_id}")
                    from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
                    from langflow.services.deps import get_storage_service
                    import shutil
                    from pathlib import Path as PathLib
                    import os
                    
                    # Step 2a: Delete from database/storage
                    async with database_service.with_session() as session:
                        artifact_service = DroqArtifactStorageService(
                            database_service=database_service,
                            storage_service=get_storage_service(),
                        )
                        logger.info(f"[Stop] Calling artifact_service.delete_artifacts()...")
                        await artifact_service.delete_artifacts(
                            session=session,
                            deployment_id=deployment_id,
                        )
                        await session.commit()
                        logger.info(f"[Stop] ✅ Deleted artifacts from database/storage for deployment {deployment_id}")
                    
                    # Step 2b: Delete artifacts directory from filesystem
                    artifacts_dir = None
                    if deployment and deployment_id:
                        # Construct artifacts path: app/artifacts/{user_id}/{workflow_name}/
                        # Use same project root detection logic as above
                        project_root = None
                        # Try Docker container path first
                        if os.path.exists("/app"):
                            project_root = PathLib("/app")
                            # In Docker, artifacts are at /app/artifacts
                            artifacts_dir = project_root / "artifacts" / user_id / workflow_name
                        else:
                            # Try to detect from current file location
                            try:
                                current_file = PathLib(__file__).resolve()
                                # Go up from: app/src/backend/base/langflow/api/v1/droq.py
                                # to project root (go up 8 levels: droq.py -> v1 -> api -> langflow -> base -> backend -> src -> app -> project_root)
                                candidate = current_file.parent.parent.parent.parent.parent.parent.parent.parent
                                if (candidate / "sdk").exists() or (candidate / "agents").exists():
                                    project_root = candidate
                                    # In local dev, artifacts are at project_root/app/artifacts
                                    artifacts_dir = project_root / "app" / "artifacts" / user_id / workflow_name
                                else:
                                    # Try app/ level (7 levels up)
                                    app_level = current_file.parent.parent.parent.parent.parent.parent.parent
                                    if (app_level / "src").exists():
                                        # We're at app/ level, so artifacts are at app/artifacts
                                        artifacts_dir = app_level / "artifacts" / user_id / workflow_name
                                    else:
                                        # Fallback: assume current working directory is project root
                                        project_root = PathLib(os.getcwd())
                                        artifacts_dir = project_root / "app" / "artifacts" / user_id / workflow_name
                            except Exception as e:
                                logger.warning(f"[Stop] Could not detect project root from file location: {e}")
                                # Fallback to current working directory
                                project_root = PathLib(os.getcwd())
                                artifacts_dir = project_root / "app" / "artifacts" / user_id / workflow_name
                        
                        # Final fallback if detection failed
                        if artifacts_dir is None:
                            project_root = project_root or PathLib(os.getcwd())
                            artifacts_dir = project_root / "app" / "artifacts" / user_id / workflow_name
                        logger.info(f"[Stop] Deleting artifacts directory from filesystem: {artifacts_dir} (project_root: {project_root})")
                        
                        if artifacts_dir.exists():
                            try:
                                shutil.rmtree(artifacts_dir)
                                logger.info(f"[Stop] ✅ Deleted artifacts directory: {artifacts_dir}")
                                cleanup_result["cleanup"]["artifacts"] = {
                                    "status": "deleted",
                                    "database": "deleted",
                                    "filesystem": "deleted",
                                    "path": str(artifacts_dir)
                                }
                            except Exception as fs_error:
                                logger.error(f"[Stop] ❌ Failed to delete artifacts directory: {fs_error}", exc_info=True)
                                cleanup_result["cleanup"]["artifacts"] = {
                                    "status": "partial",
                                    "database": "deleted",
                                    "filesystem": "error",
                                    "error": str(fs_error),
                                    "path": str(artifacts_dir)
                                }
                        else:
                            logger.info(f"[Stop] Artifacts directory doesn't exist: {artifacts_dir}")
                            cleanup_result["cleanup"]["artifacts"] = {
                                "status": "deleted",
                                "database": "deleted",
                                "filesystem": "not_found",
                                "path": str(artifacts_dir)
                            }
                    else:
                        cleanup_result["cleanup"]["artifacts"] = {"status": "deleted", "database": "deleted"}
                        
                except Exception as e:
                    logger.error(f"[Stop] ❌ Failed to delete artifacts: {e}", exc_info=True)
                    cleanup_result["cleanup"]["artifacts"] = {"status": "error", "error": str(e)}
            else:
                logger.warning(f"[Stop] Skipping artifact deletion - no deployment_id")
            
            # Step 3: Delete deployment logs
            # Only if we have database access and deployment_id
            if deployment_id and database_service:
                try:
                    logger.info(f"[Stop] Step 3: Deleting deployment logs for deployment {deployment_id}")
                    from langflow.services.droq.deployment.log import DroqDeploymentLogService
                    from sqlmodel import select
                    from langflow.services.database.models.droq.deployment.model import DroqDeploymentLog
                    
                    async with database_service.with_session() as session:
                        log_service = DroqDeploymentLogService(database_service=database_service)
                        # Delete all logs for this deployment
                        stmt = select(DroqDeploymentLog).where(
                            DroqDeploymentLog.deployment_id == deployment_id
                        )
                        result = await session.exec(stmt)
                        logs = result.all()
                        
                        logger.info(f"[Stop] Found {len(logs)} logs to delete")
                        for log in logs:
                            await session.delete(log)
                        
                        await session.commit()
                        cleanup_result["cleanup"]["logs"] = {"status": "deleted", "count": len(logs)}
                        logger.info(f"[Stop] ✅ Deleted {len(logs)} deployment logs for deployment {deployment_id}")
                except Exception as e:
                    logger.error(f"[Stop] ❌ Failed to delete deployment logs: {e}", exc_info=True)
                    cleanup_result["cleanup"]["logs"] = {"status": "error", "error": str(e)}
            else:
                logger.warning(f"[Stop] Skipping log deletion - no deployment_id")
            
            # Step 4: Update deployment status and workflow status
            # Only if we have database access and deployment_id
            if deployment_id and database_service and registry:
                try:
                    logger.info(f"[Stop] Step 4: Updating deployment and workflow status")
                    async with database_service.with_session() as session:
                        from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
                        
                        logger.info(f"[Stop] Updating deployment status to STOPPED for deployment {deployment_id}")
                        await registry.update_deployment_status(
                            session=session,
                            deployment_id=deployment_id,
                            status=DeploymentStatusEnum.STOPPED,
                            user_id=current_user.id,
                        )
                        logger.info(f"[Stop] ✅ Deployment status updated to STOPPED")
                        
                        # Also update workflow status in state service
                        if workflow_id:
                            logger.info(f"[Stop] Updating workflow status in state service for workflow {workflow_id}")
                            from langflow.services.deps import get_state_service, get_queue_service
                            from langflow.services.droq.workflows import DroqWorkflowStatusManager
                            from langflow.services.droq.state import DroqWorkflowState
                            
                            state_service = get_state_service()
                            queue_service = get_queue_service()
                            status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                            
                            # Get current status and update to STOPPED
                            current_status = status_manager.get_status(workflow_id)
                            if current_status:
                                logger.info(f"[Stop] Current workflow status: {current_status.state.value}")
                                current_status.update_state(DroqWorkflowState.STOPPED, "Workflow stopped and cleaned up")
                                current_status.update_progress(0.0, "Stopped")
                                # Also clear any errors/warnings
                                current_status.errors = []
                                current_status.warnings = []
                                status_manager.set_status(workflow_id, current_status)
                                logger.info(f"[Stop] ✅ Updated workflow status to STOPPED for workflow {workflow_id}")
                            else:
                                # Create a new STOPPED status if none exists
                                logger.info(f"[Stop] No existing status found, creating new STOPPED status")
                                status = status_manager.initialize_status(
                                    workflow_id=workflow_id,
                                    workflow_name=workflow_name,
                                    user_id=user_id,
                                    namespace=namespace,
                                )
                                status.update_state(DroqWorkflowState.STOPPED, "Workflow stopped and cleaned up")
                                status.update_progress(0.0, "Stopped")
                                status_manager.set_status(workflow_id, status)
                                logger.info(f"[Stop] ✅ Created STOPPED status for workflow {workflow_id}")
                            
                            # Force immediate status sync to ensure it's visible
                            try:
                                logger.info(f"[Stop] Syncing status to database...")
                                await registry.sync_status_to_database(
                                    session=session,
                                    workflow_id=workflow_id,
                                    user_id=current_user.id,
                                )
                                logger.info(f"[Stop] ✅ Synced workflow status to database for {workflow_id}")
                            except Exception as sync_e:
                                logger.error(f"[Stop] ❌ Failed to sync status to database: {sync_e}", exc_info=True)
                        else:
                            logger.warning(f"[Stop] No workflow_id available, skipping state service update")
                        
                        await session.commit()
                        cleanup_result["cleanup"]["database"] = {"status": "updated"}
                        logger.info(f"[Stop] ✅ All cleanup steps completed successfully")
                except Exception as e:
                    logger.error(f"[Stop] ❌ Failed to update deployment status: {e}", exc_info=True)
                    cleanup_result["cleanup"]["database"] = {"status": "error", "error": str(e)}
            else:
                logger.warning(f"[Stop] Skipping status update - no deployment_id")
            
            logger.info(f"[Stop] ========== CLEANUP SUMMARY ==========")
            logger.info(f"[Stop] Namespace: {cleanup_result.get('cleanup', {}).get('namespace', {}).get('status', 'unknown')}")
            logger.info(f"[Stop] Artifacts: {cleanup_result.get('cleanup', {}).get('artifacts', {}).get('status', 'unknown')}")
            logger.info(f"[Stop] Logs: {cleanup_result.get('cleanup', {}).get('logs', {}).get('status', 'unknown')} ({cleanup_result.get('cleanup', {}).get('logs', {}).get('count', 0)} deleted)")
            logger.info(f"[Stop] Database: {cleanup_result.get('cleanup', {}).get('database', {}).get('status', 'unknown')}")
            logger.info(f"[Stop] ========== CLEANUP COMPLETE ==========")
            logger.info(f"[Stop] Returning cleanup result: {cleanup_result}")
            
            # Ensure status is updated in state service even if some cleanup steps failed
            # Only if we have workflow_id (from database or state service)
            if workflow_id:
                try:
                    from langflow.services.deps import get_state_service, get_queue_service
                    from langflow.services.droq.workflows import DroqWorkflowStatusManager
                    from langflow.services.droq.state import DroqWorkflowState
                    
                    state_service = get_state_service()
                    queue_service = get_queue_service()
                    status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                    
                    # Force update status to STOPPED
                    current_status = status_manager.get_status(workflow_id)
                    if current_status:
                        current_status.update_state(DroqWorkflowState.STOPPED, "Workflow stopped")
                        current_status.update_progress(0.0, "Stopped")
                        current_status.errors = []
                        current_status.warnings = []
                        status_manager.set_status(workflow_id, current_status)
                        logger.info(f"[Stop] ✅ Force-updated workflow status to STOPPED in state service for workflow {workflow_id}")
                    else:
                        # Create new STOPPED status
                        status = status_manager.initialize_status(
                            workflow_id=workflow_id,
                            workflow_name=workflow_name,
                            user_id=user_id,
                            namespace=namespace,
                        )
                        status.update_state(DroqWorkflowState.STOPPED, "Workflow stopped")
                        status.update_progress(0.0, "Stopped")
                        status_manager.set_status(workflow_id, status)
                        logger.info(f"[Stop] ✅ Created STOPPED status in state service for workflow {workflow_id}")
                except Exception as state_error:
                    logger.error(f"[Stop] ❌ Failed to update state service: {state_error}", exc_info=True)
            
            return cleanup_result
        
        else:
            # Stop workflow: Only scale down deployments (without cleanup) - preserves logs and artifacts
            try:
                from langflow.services.droq.utils import setup_sdk_path
                setup_sdk_path()
                
                from sdk.deploy import DroqWorkflowDeployer
                
                # Create deployer instance with namespace only (no artifacts_dir needed)
                logger.info(f"[Stop] Creating deployer with namespace: {namespace}")
                deployer = DroqWorkflowDeployer(namespace=namespace)
                
                # Stop workflow (scale down only, no cleanup)
                logger.info(f"[Stop] Calling deployer.stop() to scale down pods for namespace: {namespace}")
                stop_result = deployer.stop(namespace=namespace, wait_for_termination=True, timeout=300)
                
                scaled = stop_result.get("scaled_deployments", [])
                failed_scales = stop_result.get("failed_scales", [])
                failed = [f["deployment"] for f in failed_scales] if failed_scales else []
                all_scaled = stop_result.get("pods_terminated", False)
                elapsed = 0  # SDK handles timing internally
                
                logger.info(f"[Stop] Stop result: scaled={len(scaled)}, pods_terminated={all_scaled}")
                
                if failed_scales:
                    logger.warning(f"[Stop] ⚠️ Some deployments failed to scale down: {failed_scales}")
                
                # Update deployment registry and workflow status
                if deployment_id and database_service and registry:
                    try:
                        async with database_service.with_session() as session:
                            from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
                            
                            await registry.update_deployment_status(
                                session=session,
                                deployment_id=deployment_id,
                                status=DeploymentStatusEnum.STOPPED,
                                user_id=current_user.id,
                            )
                            
                            # Update workflow status in state service
                            if workflow_id:
                                from langflow.services.deps import get_state_service, get_queue_service
                                from langflow.services.droq.workflows import DroqWorkflowStatusManager
                                from langflow.services.droq.state import DroqWorkflowState
                                
                                state_service = get_state_service()
                                queue_service = get_queue_service()
                                status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                                
                                current_status = status_manager.get_status(workflow_id)
                                if current_status:
                                    current_status.update_state(DroqWorkflowState.STOPPED, "Workflow stopped")
                                    current_status.update_progress(0.0, "Stopped")
                                    status_manager.set_status(workflow_id, current_status)
                                    logger.info(f"[Stop] ✅ Updated workflow status to STOPPED for workflow {workflow_id}")
                            
                            await session.commit()
                            logger.info(f"[Stop] ✅ Updated deployment {deployment_id} status to STOPPED")
                    except Exception as update_error:
                        logger.warning(f"[Stop] Failed to update deployment status: {update_error}")
                
                return {
                    "message": f"Workflow '{workflow_name}' stopped (pods scaled down, logs and artifacts preserved)",
                    "status": "stopped",
                    "namespace": namespace,
                    "scaled_down": scaled,
                    "failed": failed if failed else None,
                    "verified": all_scaled,
                    "verification_time": elapsed,
                }
            
            except Exception as e:
                logger.exception(f"[Stop] Error stopping workflow (legacy mode): {e}")
                raise HTTPException(status_code=500, detail=f"Failed to stop workflow: {str(e)}")
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Stop] ❌ CRITICAL ERROR stopping workflow: {e}", exc_info=True)
        # Even if cleanup fails, try to update status to STOPPED
        try:
            if deployment_id and workflow_id:
                async with database_service.with_session() as session:
                    from langflow.services.database.models.droq_deployment.model import DeploymentStatusEnum
                    await registry.update_deployment_status(
                        session=session,
                        deployment_id=deployment_id,
                        status=DeploymentStatusEnum.STOPPED,
                        user_id=current_user.id,
                    )
                    await session.commit()
                    logger.info(f"[Stop] Updated deployment status to STOPPED despite error")
        except Exception as status_error:
            logger.error(f"[Stop] Failed to update status after error: {status_error}")
        raise HTTPException(status_code=500, detail=f"Error stopping workflow: {str(e)}")


@router.post("/workflows/{workflow_name}/start")
async def start_workflow(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
) -> Dict[str, Any]:
    """
    Start a stopped Droq workflow deployment (scale up deployments).
    
    This endpoint:
    - Checks if namespace exists
    - Scales up all deployments to their original replica counts
    - Updates deployment status to RUNNING
    - Updates workflow status in state service
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID
        current_user: Current authenticated user
    
    Returns:
        Success message with scaling details
    """
    logger.info(f"[Start] ========== START REQUEST RECEIVED ==========")
    logger.info(f"[Start] workflow_name={workflow_name}, user_id={user_id}, current_user.id={current_user.id}")
    
    try:
        # Verify user access
        if str(current_user.id) != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Generate namespace
        namespace = _generate_namespace(user_id, workflow_name)
        logger.info(f"[Start] Generated namespace: {namespace}")
        
        # Get deployment from database
        registry = get_deployment_registry()
        from langflow.services.deps import get_db_service
        from sqlmodel import select
        from langflow.services.database.models.droq_deployment.model import DroqDeployment, DeploymentStatusEnum
        from langflow.services.droq.state import DroqWorkflowState
        from langflow.services.deps import get_state_service, get_queue_service
        from langflow.services.droq.workflows import DroqWorkflowStatusManager
        
        database_service = get_db_service()
        deployment = None
        deployment_id = None
        workflow_id = None
        
        try:
            async with database_service.with_session() as session:
                stmt = select(DroqDeployment).where(
                    DroqDeployment.namespace == namespace,
                    DroqDeployment.user_id == current_user.id,
                )
                result = await session.exec(stmt)
                deployment = result.first()
                if deployment:
                    deployment_id = deployment.id
                    workflow_id = deployment.workflow_id
                    logger.info(f"[Start] ✅ Found deployment: id={deployment_id}, workflow_id={workflow_id}")
                else:
                    logger.warning(f"[Start] ⚠️ No deployment found for namespace {namespace}")
        except Exception as db_error:
            logger.warning(f"[Start] ⚠️ Database lookup failed: {db_error}")
        
        # EDGE CASE: Check if namespace exists before attempting to start
        # If namespace doesn't exist, this is a valid edge case (deployment in DB but namespace cleaned up)
        # We should handle this gracefully by updating the deployment status to STOPPED
        namespace_exists = False
        try:
            from kubernetes import client as k8s_client
            from sdk.api.k8s import _load_kube_config
            _load_kube_config()
            core_v1 = k8s_client.CoreV1Api()
            try:
                core_v1.read_namespace(namespace)
                namespace_exists = True
                logger.info(f"[Start] Namespace {namespace} exists")
            except k8s_client.rest.ApiException as ns_err:
                if ns_err.status == 404:
                    namespace_exists = False
                    logger.warning(f"[Start] ⚠️ EDGE CASE: Namespace {namespace} does not exist (404) - deployment exists in DB but namespace was cleaned up")
                    
                    # EDGE CASE HANDLING: Update deployment status to STOPPED since namespace doesn't exist
                    if deployment_id and database_service:
                        try:
                            async with database_service.with_session() as session:
                                await registry.update_deployment_status(
                                    session=session,
                                    deployment_id=deployment_id,
                                    status=DeploymentStatusEnum.STOPPED,
                                    metadata={"reason": "Namespace not found - workflow was cleaned up"},
                                    user_id=current_user.id,
                                )
                                
                                # Also update state service
                                if workflow_id:
                                    status_manager = DroqWorkflowStatusManager(
                                        get_state_service(),
                                        get_queue_service()
                                    )
                                    current_status = status_manager.get_status(workflow_id)
                                    if current_status:
                                        current_status.update_state(DroqWorkflowState.STOPPED, "Namespace deleted")
                                        current_status.update_progress(0.0, "Stopped")
                                        status_manager.set_status(workflow_id, current_status)
                                
                                await session.commit()
                                logger.info(f"[Start] ✅ Updated deployment {deployment_id} status to STOPPED (namespace missing)")
                        except Exception as update_err:
                            logger.warning(f"[Start] Failed to update deployment status: {update_err}")
                    
                    raise HTTPException(
                        status_code=404,
                        detail=f"Namespace {namespace} not found. The workflow deployment exists in the database but the Kubernetes namespace was cleaned up. Please deploy the workflow again."
                    )
                else:
                    logger.warning(f"[Start] Could not check namespace: {ns_err.status}")
        except HTTPException:
            raise
        except Exception as ns_check_err:
            logger.warning(f"[Start] Could not check namespace existence: {ns_check_err}")
            # Continue anyway - SDK will handle the error
        
        # Use SDK deployer to scale up deployments
        try:
            from langflow.services.droq.utils import setup_sdk_path
            setup_sdk_path()
            
            from sdk.deploy import DroqWorkflowDeployer
            
            # Create deployer instance with namespace only (no artifacts_dir needed)
            logger.info(f"[Start] Creating deployer with namespace: {namespace}")
            deployer = DroqWorkflowDeployer(namespace=namespace)
            
            # Start workflow (scale up deployments to 1 replica)
            logger.info(f"[Start] Calling deployer.start() to scale up pods for namespace: {namespace}")
            start_result = deployer.start(namespace=namespace, replica_count=1)
            
            scaled = start_result.get("scaled_deployments", [])
            failed_scales = start_result.get("failed_scales", [])
            failed = failed_scales if failed_scales else None
            all_scaled = len(failed_scales) == 0 and len(scaled) > 0
            elapsed = 0  # SDK handles timing internally
            
            logger.info(f"[Start] Start result: scaled={len(scaled)}, failed={len(failed_scales) if failed_scales else 0}")
            
            if not scaled:
                logger.warning(f"[Start] No deployments found to scale up in namespace {namespace}")
            
            if failed_scales:
                logger.warning(f"[Start] ⚠️ Some deployments failed to scale up: {failed_scales}")
            
            # Update deployment status and workflow status
            if deployment_id:
                try:
                    async with database_service.with_session() as session:
                        await registry.update_deployment_status(
                            session=session,
                            deployment_id=deployment_id,
                            status=DeploymentStatusEnum.RUNNING,
                            user_id=current_user.id,
                        )
                        
                        # Update workflow status in state service
                        if workflow_id:
                            state_service = get_state_service()
                            queue_service = get_queue_service()
                            status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                            
                            current_status = status_manager.get_status(workflow_id)
                            if current_status:
                                current_status.update_state(DroqWorkflowState.RUNNING, "Workflow started")
                                current_status.update_progress(1.0, "Running")
                                status_manager.set_status(workflow_id, current_status)
                                logger.info(f"[Start] ✅ Updated workflow status to RUNNING for workflow {workflow_id}")
                        
                        await session.commit()
                        logger.info(f"[Start] ✅ Updated deployment {deployment_id} status to RUNNING")
                except Exception as update_error:
                    logger.warning(f"[Start] ⚠️ Failed to update status: {update_error}")
            
            return {
                "message": f"Workflow '{workflow_name}' started",
                "status": "running",
                "namespace": namespace,
                "scaled_deployments": scaled,
                "failed": failed if failed else None,
                "verified": all_scaled,
                "verification_time": elapsed,
            }
        
        except HTTPException:
            raise
        except Exception as e:
            logger.exception(f"[Start] Error starting workflow: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to start workflow: {str(e)}")
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Start] Error starting workflow: {e}")
        raise HTTPException(status_code=500, detail=f"Error starting workflow: {str(e)}")


@router.post("/workflows/{workflow_name}/clean")
async def clean_workflow(
    workflow_name: str,
    user_id: Annotated[str, Query(description="User ID")],
    current_user: CurrentActiveUser,
) -> Dict[str, Any]:
    """
    Clean a Droq workflow deployment (Kubernetes resources and artifacts).
    
    This endpoint:
    - Deletes Kubernetes namespace and all resources
    - Deletes artifacts from database/storage
    - Deletes deployment logs from database
    - **DELETES the deployment record from the database** (removes it completely)
    - Updates workflow status in state service to STOPPED
    
    After clean, the deployment is completely removed and Deploy button will appear again.
    
    Args:
        workflow_name: Name of the workflow
        user_id: User ID
        current_user: Current authenticated user
    
    Returns:
        Success message with cleanup details
    """
    logger.info(f"[Clean] ========== CLEAN REQUEST RECEIVED ==========")
    logger.info(f"[Clean] workflow_name={workflow_name}, user_id={user_id}, current_user.id={current_user.id}")
    
    # Use the same logic as stop_workflow with cleanup=True
    # But we'll explicitly keep the deployment record
    try:
        # Verify user access
        if str(current_user.id) != user_id:
            raise HTTPException(status_code=403, detail="Access denied")
        
        # Generate namespace
        namespace = _generate_namespace(user_id, workflow_name)
        logger.info(f"[Clean] Generated namespace: {namespace}")
        
        # Get deployment from database
        registry = get_deployment_registry()
        from langflow.services.deps import get_db_service
        from sqlmodel import select
        from langflow.services.database.models.droq_deployment.model import DroqDeployment, DeploymentStatusEnum
        from langflow.services.droq.state import DroqWorkflowState
        from langflow.services.deps import get_state_service, get_queue_service
        from langflow.services.droq.workflows import DroqWorkflowStatusManager
        
        database_service = get_db_service()
        deployment = None
        deployment_id = None
        workflow_id = None
        
        try:
            async with database_service.with_session() as session:
                stmt = select(DroqDeployment).where(
                    DroqDeployment.namespace == namespace,
                    DroqDeployment.user_id == current_user.id,
                )
                result = await session.exec(stmt)
                deployment = result.first()
                if deployment:
                    deployment_id = deployment.id
                    workflow_id = deployment.workflow_id
                    logger.info(f"[Clean] ✅ Found deployment: id={deployment_id}, workflow_id={workflow_id}")
                else:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Deployment not found for workflow '{workflow_name}'. Nothing to clean."
                    )
        except HTTPException:
            raise
        except Exception as db_error:
            logger.warning(f"[Clean] ⚠️ Database lookup failed: {db_error}")
            raise HTTPException(
                status_code=500,
                detail=f"Failed to find deployment: {str(db_error)}"
            )
        
        # Perform cleanup (same as stop with cleanup=True)
        cleanup_result = {
            "message": f"Workflow '{workflow_name}' cleaned up",
            "status": "cleaned",
            "namespace": namespace,
            "deployment_id": str(deployment_id),
            "cleanup": {},
        }
        
        # Step 1: Use SDK deployer to stop and clean namespace
        logger.info(f"[Clean] ========== STEP 1: Cleaning Kubernetes Resources ==========")
        try:
            from langflow.services.droq.utils import setup_sdk_path
            setup_sdk_path()
            
            from sdk.deploy import DroqWorkflowDeployer
            
            # Create deployer instance with namespace only (no artifacts_dir needed)
            logger.info(f"[Clean] Creating deployer with namespace: {namespace}")
            deployer = DroqWorkflowDeployer(namespace=namespace)
            
            # Stop workflow (scale down) - NON-BLOCKING to prevent blocking other requests
            logger.info(f"[Clean] Stopping workflow (scaling down pods - non-blocking)...")
            stop_result = deployer.stop(namespace=namespace, wait_for_termination=False, timeout=60)
            cleanup_result["cleanup"]["stop"] = stop_result
            logger.info(f"[Clean] ✅ Pods scaling down (initiated, will complete in background): {stop_result.get('scaled_deployments', [])}")
            
            # Clean namespace - NON-BLOCKING to prevent blocking other requests
            logger.info(f"[Clean] Deleting namespace (non-blocking - will complete in background)...")
            clean_result = deployer.clean(namespace=namespace, wait_for_deletion=False, timeout=60)
            cleanup_result["cleanup"]["namespace"] = clean_result
            if clean_result.get("status") == "deleted":
                logger.info(f"[Clean] ✅ Namespace fully deleted")
            elif clean_result.get("status") == "deleting" and clean_result.get("timeout"):
                logger.warning(f"[Clean] ⚠️ Namespace deletion timed out, but pods were force-deleted. Continuing with database cleanup...")
                # Continue with database cleanup even if namespace deletion timed out
                # The SDK has already force-deleted all pods, so the namespace should finish deleting eventually
            elif clean_result.get("status") == "not_found":
                logger.info(f"[Clean] ✅ Namespace already deleted (not found)")
            else:
                logger.warning(f"[Clean] ⚠️ Namespace status: {clean_result.get('status')}, continuing with database cleanup...")
            
            logger.info(f"[Clean] ========== STEP 1 COMPLETE ==========")
        except Exception as e:
            logger.error(f"[Clean] ❌ Failed to clean Kubernetes resources: {e}", exc_info=True)
            cleanup_result["cleanup"]["kubernetes"] = {"status": "error", "error": str(e)}
        
        # Steps 2-4: Delete artifacts, logs, and deployment record in a SINGLE transaction
        # This ensures all deletions are committed together and foreign key constraints are satisfied
        if deployment_id and database_service:
            try:
                logger.info(f"[Clean] Steps 2-4: Deleting artifacts, logs, and deployment record in single transaction")
                
                async with database_service.with_session() as session:
                    # Step 2: Delete artifacts from database/storage
                    try:
                        logger.info(f"[Clean] Step 2: Deleting artifacts for deployment {deployment_id}")
                        from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
                        from langflow.services.deps import get_storage_service
                        
                        artifact_service = DroqArtifactStorageService(
                            database_service=database_service,
                            storage_service=get_storage_service(),
                        )
                        await artifact_service.delete_artifacts(
                            session=session,
                            deployment_id=deployment_id,
                        )
                        logger.info(f"[Clean] ✅ Deleted artifacts from database/storage")
                        cleanup_result["cleanup"]["artifacts"] = {"status": "deleted", "database": "deleted"}
                    except Exception as e:
                        logger.error(f"[Clean] ❌ Failed to delete artifacts: {e}", exc_info=True)
                        cleanup_result["cleanup"]["artifacts"] = {"status": "error", "error": str(e)}
                    
                    # Step 3: Delete deployment logs
                    try:
                        logger.info(f"[Clean] Step 3: Deleting deployment logs for deployment {deployment_id}")
                        from langflow.services.database.models.droq.deployment.model import DroqDeploymentLog
                        from sqlalchemy import delete
                        
                        # Use SQLAlchemy delete statement for reliable deletion
                        delete_logs_stmt = delete(DroqDeploymentLog).where(
                            DroqDeploymentLog.deployment_id == deployment_id
                        )
                        result = await session.exec(delete_logs_stmt)
                        deleted_count = getattr(result, 'rowcount', 0) if result else 0
                        
                        cleanup_result["cleanup"]["logs"] = {"status": "deleted", "count": deleted_count}
                        logger.info(f"[Clean] ✅ Deleted {deleted_count} deployment logs")
                    except Exception as e:
                        logger.error(f"[Clean] ❌ Failed to delete deployment logs: {e}", exc_info=True)
                        cleanup_result["cleanup"]["logs"] = {"status": "error", "error": str(e)}
                    
                    # Step 4: Update workflow status in state service first
                    if workflow_id:
                        try:
                            state_service = get_state_service()
                            queue_service = get_queue_service()
                            status_manager = DroqWorkflowStatusManager(state_service, queue_service)
                            
                            current_status = status_manager.get_status(workflow_id)
                            if current_status:
                                current_status.update_state(DroqWorkflowState.STOPPED, "Workflow cleaned up")
                                current_status.update_progress(0.0, "Stopped")
                                current_status.errors = []
                                current_status.warnings = []
                                status_manager.set_status(workflow_id, current_status)
                                logger.info(f"[Clean] ✅ Updated workflow status to STOPPED")
                        except Exception as e:
                            logger.warning(f"[Clean] ⚠️ Failed to update workflow status: {e}")
                    
                    # Step 5: DELETE the deployment record completely
                    try:
                        logger.info(f"[Clean] Step 5: Deleting deployment record completely")
                        from sqlalchemy import delete
                        
                        # First verify the deployment exists
                        check_stmt = select(DroqDeployment).where(
                            DroqDeployment.id == deployment_id,
                            DroqDeployment.user_id == current_user.id,
                        )
                        check_result = await session.exec(check_stmt)
                        deployment_to_delete = check_result.first()
                        
                        if deployment_to_delete:
                            logger.info(f"[Clean] Found deployment to delete: id={deployment_to_delete.id}, workflow_name={deployment_to_delete.workflow_name}, status={deployment_to_delete.status}")
                            
                            # Use SQLAlchemy delete statement for reliable deletion
                            delete_stmt = delete(DroqDeployment).where(
                                DroqDeployment.id == deployment_id,
                                DroqDeployment.user_id == current_user.id,
                            )
                            delete_result = await session.exec(delete_stmt)
                            deleted_rows = getattr(delete_result, 'rowcount', 1) if delete_result is not None else 0
                            
                            logger.info(f"[Clean] SQL delete executed, affected rows: {deleted_rows}")
                            
                            # Commit ALL deletions together (artifacts, logs, deployment) in single transaction
                            await session.commit()
                            logger.info(f"[Clean] ✅ Committed all deletions (artifacts, logs, deployment) in single transaction")
                            
                            if deleted_rows == 0:
                                logger.error(f"[Clean] ❌ CRITICAL: No rows deleted for deployment {deployment_id}!")
                                cleanup_result["cleanup"]["database"] = {"status": "error", "deployment_record": "deletion_failed", "error": "No rows deleted"}
                            else:
                                # Verify deletion with a fresh query (expire session to force fresh read)
                                await session.expire_all()
                                verify_stmt = select(DroqDeployment).where(DroqDeployment.id == deployment_id)
                                verify_result = await session.exec(verify_stmt)
                                verify_deployment = verify_result.first()
                                
                                if verify_deployment:
                                    logger.error(f"[Clean] ❌ CRITICAL: Deployment {deployment_id} STILL EXISTS after deletion!")
                                    logger.error(f"[Clean] Deployment: id={verify_deployment.id}, status={verify_deployment.status}, namespace={verify_deployment.namespace}")
                                    cleanup_result["cleanup"]["database"] = {"status": "error", "deployment_record": "deletion_failed", "error": "Deployment still exists after deletion"}
                                else:
                                    cleanup_result["cleanup"]["database"] = {"status": "deleted", "deployment_record": "removed", "rows_deleted": deleted_rows}
                                    logger.info(f"[Clean] ✅ Verified: Deployment {deployment_id} is gone from database")
                        else:
                            cleanup_result["cleanup"]["database"] = {"status": "error", "deployment_record": "not_found"}
                            logger.warning(f"[Clean] ⚠️ Deployment record not found for deletion")
                    except Exception as e:
                        logger.error(f"[Clean] ❌ Failed to delete deployment record: {e}", exc_info=True)
                        cleanup_result["cleanup"]["database"] = {"status": "error", "error": str(e)}
                        await session.rollback()
                        raise
            except Exception as e:
                logger.error(f"[Clean] ❌ Failed to delete artifacts/logs/deployment: {e}", exc_info=True)
                cleanup_result["cleanup"]["database"] = {"status": "error", "error": str(e)}
        
        logger.info(f"[Clean] ========== CLEANUP COMPLETE ==========")
        return cleanup_result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"[Clean] ❌ CRITICAL ERROR cleaning workflow: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error cleaning workflow: {str(e)}")

