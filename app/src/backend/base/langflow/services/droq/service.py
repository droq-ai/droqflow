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

from lfx.log.logger import logger

from langflow.services.base import Service
from langflow.services.droq.converter import LangflowToDroqConverter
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
            
            # Initialize converter
            converter = LangflowToDroqConverter(
                workflow_name=request.workflow_name or flow_data.get("name", "unnamed_workflow"),
                workflow_version=request.workflow_version,
                environment=request.environment,
                description=request.description or flow_data.get("description", ""),
            )
            
            # Perform conversion
            yaml_content = converter.convert(flow_data)
            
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
    
    def deploy_workflow(self, request: DeployRequest) -> DeployResponse:
        """
        Deploy Droq workflow to infrastructure.
        
        Args:
            request: Deployment request
        
        Returns:
            Deployment response with status and artifact paths
        
        Note:
            This method integrates with the Droq SDK to build and deploy workflows.
            Implementation depends on SDK availability.
        """
        # TODO: Implement deployment using Droq SDK
        logger.warning("Workflow deployment not yet implemented")
        
        return DeployResponse(
            deployment_id="deployment_placeholder",
            status="pending",
            artifact_path="",
            yaml_path="",
        )

