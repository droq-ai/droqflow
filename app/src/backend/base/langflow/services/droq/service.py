"""
Droq Service for workflow conversion, deployment, and orchestration.

This service handles:
- Converting Langflow JSON workflows to Droq YAML format
- Validating converted workflows
- Deploying workflows to Droq infrastructure
- Orchestrating hybrid workflows (Langflow + Droq components)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional
from uuid import UUID

from lfx.log.logger import logger

from langflow.services.base import Service
from langflow.services.droq.converter import LangflowToDroqConverter
from langflow.services.droq.detection import detect_workflow_type
from langflow.services.droq.registry import DroqComponentRegistry
from langflow.services.droq.schema import (
    ConvertRequest,
    ConvertResponse,
    DeployRequest,
    DeployResponse,
    ValidateRequest,
    ValidateResponse,
)

if TYPE_CHECKING:
    from langflow.services.database.service import DatabaseService
    from langflow.services.store.service import StoreService
    from lfx.services.settings.service import SettingsService


class DroqService(Service):
    """Service for Droq workflow operations."""
    
    name = "droq_service"
    
    def __init__(
        self,
        settings_service: SettingsService,
        database_service: DatabaseService,
    ):
        """
        Initialize Droq service.
        
        Args:
            settings_service: Settings service for configuration
            database_service: Database service for flow access
        """
        self.settings_service = settings_service
        self.database_service = database_service
        
        # Initialize registry with settings service - it will load component cache from Langflow
        self.registry = DroqComponentRegistry(
            component_cache=None,  # Will load from Langflow's cache
            settings_service=settings_service
        )
        logger.info("DroqService initialized")
    
    def convert_workflow(
        self,
        request: ConvertRequest,
        flow_data: Optional[Dict[str, Any]] = None,
    ) -> ConvertResponse:
        """
        Convert Langflow JSON workflow to Droq YAML.
        
        Args:
            request: Conversion request with workflow metadata
            flow_data: Optional flow JSON data (if not loading from DB)
        
        Returns:
            Conversion response with YAML content and metadata
        """
        try:
            # Load flow data if not provided
            if flow_data is None and request.flow_id:
                flow_data = self._load_flow_from_db(request.flow_id)
            
            if flow_data is None:
                raise ValueError("Flow data or flow_id must be provided")
            
            # Initialize converter with error handling for malformed templates
            try:
                converter = LangflowToDroqConverter(
                    workflow_name=request.workflow_name or flow_data.get("name", "unnamed_workflow"),
                    workflow_version=request.workflow_version,
                    environment=request.environment,
                    description=request.description or flow_data.get("description", ""),
                    settings_service=self.settings_service,  # Pass settings_service for component cache
                )
            except Exception as conv_init_error:
                logger.exception(f"Error initializing converter: {conv_init_error}")
                raise ValueError(f"Failed to initialize workflow converter: {str(conv_init_error)}") from conv_init_error
            
            # Perform conversion with comprehensive error handling
            import traceback
            import sys
            
            try:
                logger.debug("[DROQ SERVICE] Calling converter.convert()...")
                yaml_content = converter.convert(flow_data)
                logger.debug("[DROQ SERVICE] Conversion successful")
            except KeyError as ke:
                error_tb = traceback.format_exc()
                error_key = str(ke) if ke.args else "unknown"
                logger.exception(f"[DROQ SERVICE] KeyError during conversion (missing key: '{error_key}'): {ke}")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[DROQ SERVICE] KEYERROR IN converter.convert(): Missing key '{error_key}'", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                # Provide helpful error message
                if error_key == "'_type'":
                    raise ValueError(
                        "Template field missing required '_type' key. This usually means a component template "
                        "is malformed. Please check that all components have properly structured templates."
                    ) from ke
                raise ValueError(f"Conversion failed: Missing required key '{error_key}'") from ke
            except Exception as conv_error:
                error_tb = traceback.format_exc()
                logger.exception(f"[DROQ SERVICE] Error converting workflow: {conv_error}")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[DROQ SERVICE] ERROR IN converter.convert(): {type(conv_error).__name__}: {conv_error}", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                raise ValueError(f"Failed to convert workflow to Droq YAML: {str(conv_error)}") from conv_error
            
            # Count nodes and streams
            nodes = converter._extract_nodes(flow_data)  # pylint: disable=protected-access
            edges = converter._extract_edges(flow_data)  # pylint: disable=protected-access
            stream_graph = converter._build_stream_graph(nodes, edges)  # pylint: disable=protected-access
            
            # Count streams
            all_streams = set()
            for node_streams in stream_graph.values():
                all_streams.update(node_streams.get("inputs", []))
                all_streams.update(node_streams.get("outputs", []))
            
            return ConvertResponse(
                yaml_content=yaml_content,
                workflow_name=converter.workflow_name,
                workflow_version=converter.workflow_version,
                environment=converter.environment,
                nodes_count=len(nodes),
                streams_count=len(all_streams),
            )
        
        except Exception as e:
            logger.exception(f"Error converting workflow: {e}")
            raise
    
    def validate_workflow(self, request: ValidateRequest) -> ValidateResponse:
        """
        Validate Droq YAML workflow structure.
        
        Args:
            request: Validation request with YAML content or flow_id
        
        Returns:
            Validation response with errors and warnings
        """
        errors = []
        warnings = []
        
        try:
            import yaml
            
            # Load YAML content
            if request.yaml_content:
                yaml_data = yaml.safe_load(request.yaml_content)
            elif request.flow_id:
                # Convert first, then validate
                flow_data = self._load_flow_from_db(request.flow_id)
                convert_request = ConvertRequest(
                    flow_id=request.flow_id,
                    workflow_version="1.0.0",
                    environment="local",
                )
                convert_response = self.convert_workflow(convert_request, flow_data)
                yaml_data = yaml.safe_load(convert_response.yaml_content)
            else:
                errors.append("Either yaml_content or flow_id must be provided")
                return ValidateResponse(valid=False, errors=errors, warnings=warnings)
            
            # Validate structure
            if "workflow" not in yaml_data:
                errors.append("Missing 'workflow' key in YAML")
                return ValidateResponse(valid=False, errors=errors, warnings=warnings)
            
            workflow = yaml_data["workflow"]
            
            # Required fields
            required_fields = ["name", "version", "nodes"]
            for field in required_fields:
                if field not in workflow:
                    errors.append(f"Missing required field: {field}")
            
            # Validate nodes
            if "nodes" in workflow:
                for i, node in enumerate(workflow["nodes"]):
                    node_errors = self._validate_node(node, i)
                    errors.extend(node_errors)
            
            # Validate streams
            if "streams" in workflow:
                stream_errors = self._validate_streams(workflow["streams"])
                warnings.extend(stream_errors)  # Stream issues are warnings, not errors
            
            valid = len(errors) == 0
            
            return ValidateResponse(valid=valid, errors=errors, warnings=warnings)
        
        except Exception as e:
            logger.exception(f"Error validating workflow: {e}")
            errors.append(f"Validation error: {str(e)}")
            return ValidateResponse(valid=False, errors=errors, warnings=warnings)
    
    def _validate_node(self, node: Dict[str, Any], index: int) -> list[str]:
        """Validate a single node structure."""
        errors = []
        
        required_fields = ["name", "type", "did"]
        for field in required_fields:
            if field not in node:
                errors.append(f"Node {index}: Missing required field '{field}'")
        
        # Validate type
        valid_types = ["stream-source", "compute", "condition", "split", "merge", "stream-sink"]
        if "type" in node and node["type"] not in valid_types:
            errors.append(f"Node {index}: Invalid type '{node['type']}'")
        
        # Type-specific validations
        node_type = node.get("type")
        if node_type == "stream-source":
            if "output" not in node:
                errors.append(f"Node {index}: Source nodes must have 'output' field")
        elif node_type == "stream-sink":
            if "inputs" not in node:
                errors.append(f"Node {index}: Sink nodes must have 'inputs' field")
        elif node_type == "compute":
            if "inputs" not in node or "output" not in node:
                errors.append(f"Node {index}: Compute nodes must have 'inputs' and 'output' fields")
        
        return errors
    
    def _validate_streams(self, streams: Dict[str, Any]) -> list[str]:
        """Validate streams structure."""
        warnings = []
        
        if "namespace" not in streams:
            warnings.append("Streams missing 'namespace' field")
        
        return warnings
    
    def _load_flow_from_db(self, flow_id: str) -> Dict[str, Any]:
        """
        Load flow data from database.
        
        Args:
            flow_id: Flow ID from database
        
        Returns:
            Flow JSON data
        
        Note:
            This is a placeholder. Flow loading should be done via API endpoint
            using database session, not directly from service.
        """
        logger.warning(
            "Direct flow loading from service not implemented. "
            "Use API endpoint with database session instead."
        )
        return None
    
    def deploy_workflow(
        self,
        request: DeployRequest,
        user_id: Optional[UUID] = None,
        flow_name: Optional[str] = None,
    ) -> DeployResponse:
        """
        Deploy Droq workflow to infrastructure using executor for proper lifecycle handling.
        
        This method uses DroqWorkflowExecutor which provides:
        - Artifact storage in database/blob storage
        - Deployment event logging
        - Workflow status tracking
        - Proper error handling
        
        Args:
            request: Deployment request
            user_id: Optional user ID for deployment tracking (required for full lifecycle)
            flow_name: Optional flow name (if available from endpoint)
        
        Returns:
            Deployment response with status and artifact paths
        
        Note:
            This method delegates to DroqWorkflowExecutor for proper workflow lifecycle management.
            If user_id is not provided, falls back to simple SDK deployment (for backward compatibility).
        """
        try:
            # Get YAML content from request or convert workflow
            yaml_content = request.yaml_content
            if not yaml_content and request.flow_id:
                # Convert workflow to YAML first
                convert_request = ConvertRequest(
                    flow_id=request.flow_id,
                    workflow_version=request.workflow_version or "1.0.0",
                    environment=request.environment or "local",
                )
                convert_response = self.convert_workflow(convert_request)
                yaml_content = convert_response.yaml_content
            
            if not yaml_content:
                raise ValueError("YAML content or flow_id must be provided")
            
            # If user_id is provided, use executor for full lifecycle management
            if user_id and request.flow_id:
                from uuid import UUID as UUIDType
                from langflow.services.droq.executor.droq import DroqWorkflowExecutor
                from langflow.services.database.models.flow.model import Flow
                
                try:
                    # Note: This is a synchronous method, but the executor needs a Flow object
                    # The endpoint should handle flow loading before calling this method
                    # For now, we'll create a minimal Flow object - the executor will work with it
                    # The actual flow data should be loaded by the endpoint before calling this
                    executor = DroqWorkflowExecutor(
                        database_service=self.database_service,
                        user_id=UUIDType(user_id) if isinstance(user_id, str) else user_id,
                    )
                    
                    # Create Flow object - name will be extracted from YAML by executor if not provided
                    flow_id = UUIDType(request.flow_id) if isinstance(request.flow_id, str) else request.flow_id
                    user_uuid = UUIDType(user_id) if isinstance(user_id, str) else user_id
                    
                    # Create Flow object - the executor will use the YAML content primarily
                    # Use flow_name if provided, otherwise executor will extract from YAML
                    flow = Flow(
                        id=flow_id,
                        name=flow_name or "",  # Will be set from workflow config if empty
                        data={},  # Not needed since we have YAML content
                        user_id=user_uuid,
                    )
                    
                    # Execute using executor (synchronous call, but executor handles async internally)
                    deploy_response, workflow_status = executor.execute_droq_workflow(
                        flow=flow,
                        yaml_content=yaml_content,
                        workflow_version=request.workflow_version,
                    )
                    
                    return deploy_response
                    
                except Exception as executor_error:
                    logger.warning(
                        f"Executor deployment failed, falling back to simple SDK deployment: {executor_error}"
                    )
                    # Fall through to simple SDK deployment
            
            # Fallback: Simple SDK deployment (for backward compatibility or when user_id not provided)
            from langflow.services.droq.utils import setup_sdk_path
            
            # Add SDK to path
            setup_sdk_path()
            
            from sdk.build import DroqWorkflowBuilder
            
            # Build workflow artifacts using SDK (in-memory YAML support)
            builder = DroqWorkflowBuilder(yaml_content=yaml_content)
            workflow_config = builder.load_workflow()
            builder.generate_artifacts()
            
            # Deploy using SDK deployer (builder provides configured deployer)
            deployer = builder.get_deployer()
            deployment_result = deployer.deploy()
            
            # Return deployment response
            return DeployResponse(
                deployment_id=f"{workflow_config.name}-{deployment_result.namespace}",
                status="running" if deployment_result.is_success else "failed",
                artifact_path=str(builder.artifacts_dir) if builder.artifacts_dir else "",
                yaml_path="",  # YAML was passed as string, not file path
            )
        
        except Exception as e:
            logger.exception(f"Error deploying workflow: {e}")
            return DeployResponse(
                deployment_id="deployment_failed",
                status="failed",
                artifact_path="",
                yaml_path="",
            )
    
    def detect_and_convert_workflow(
        self,
        flow_data: Dict[str, Any],
        workflow_name: Optional[str] = None,
        workflow_version: str = "1.0.0",
        environment: str = "local",
    ) -> tuple[str, Optional[str]]:
        """
        Detect workflow type and convert to Droq YAML if needed.
        
        Args:
            flow_data: Langflow workflow JSON structure
            workflow_name: Optional workflow name (extracted from flow_data if not provided)
            workflow_version: Workflow version
            environment: Environment name
        
        Returns:
            Tuple of (workflow_type, yaml_content):
            - workflow_type: "langflow", "droq", or "hybrid"
            - yaml_content: Droq YAML string if workflow contains Droq components, None otherwise
        """
        try:
            # Detect workflow type
            workflow_type = detect_workflow_type(flow_data, self.registry)
            
            # Only convert if workflow contains Droq components
            if workflow_type == "langflow":
                return "langflow", None
            
            # Extract workflow name if not provided
            if not workflow_name:
                workflow_name = flow_data.get("name", "unnamed_workflow")
            
            # Convert to Droq YAML
            converter = LangflowToDroqConverter(
                workflow_name=workflow_name,
                workflow_version=workflow_version,
                environment=environment,
                description=flow_data.get("description", f"Droq workflow: {workflow_name}"),
            )
            
            yaml_content = converter.convert(flow_data)
            
            logger.info(
                f"Detected workflow type: {workflow_type}, "
                f"converted to Droq YAML ({len(yaml_content)} bytes)"
            )
            
            return workflow_type, yaml_content
        
        except Exception as e:
            logger.exception(f"Error in detect_and_convert_workflow: {e}")
            # On error, default to langflow type with no conversion
            return "langflow", None

