#!/usr/bin/env python3
"""
Droq Workflow Builder SDK

This module parses flow.yml files and generates all necessary artifacts:
- Agent metadata files
- Kubernetes manifests
- Build scripts
- Deployment configurations

Usage:
    python build.py flow.yml
"""

import yaml
import json
import os
import sys
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Union, Callable, Tuple
from dataclasses import dataclass
from .exceptions import (
    DroqWorkflowError,
    YAMLParseError,
    WorkflowValidationError,
    ArtifactGenerationError,
    ManifestValidationError
)
from .models import ArtifactManifests
from io import StringIO


@dataclass
class AgentConfig:
    """Configuration for a single agent"""
    name: str
    type: str  # source, compute, sink, condition, merge, split
    did: str
    inputs: List[str]
    outputs: List[str]
    operation: Optional[str] = None
    source_code: Dict[str, Any] = None
    config: Dict[str, Any] = None
    dependencies: Dict[str, Any] = None
    permissions: Dict[str, Any] = None
    resources: Dict[str, Any] = None


@dataclass
class WorkflowConfig:
    """Complete workflow configuration"""
    name: str
    version: str
    description: str
    namespace: str
    agents: List[AgentConfig]
    streams: List[str]
    permissions: List[Dict[str, Any]]
    dependencies: Dict[str, Any]


class DroqWorkflowBuilder:
    """Main builder class for Droq workflows"""
    
    def __init__(
        self,
        flow_file: Optional[Union[str, Path]] = None,
        yaml_content: Optional[str] = None,
        user_id: Optional[str] = None,
        tenant_id: Optional[str] = None
    ):
        """Initialize builder with either file path or YAML string.
        
        Args:
            flow_file: Path to flow.yml file (mutually exclusive with yaml_content)
            yaml_content: YAML content as string (mutually exclusive with flow_file)
            user_id: User ID for multi-tenant namespace scoping
            tenant_id: Tenant ID for namespace scoping (alternative to user_id)
        
        Raises:
            ValueError: If both flow_file and yaml_content provided, or neither
        """
        if flow_file and yaml_content:
            raise WorkflowValidationError(
                "Cannot provide both flow_file and yaml_content",
                context={"flow_file": str(flow_file) if flow_file else None, "yaml_content_provided": yaml_content is not None}
            )
        if not flow_file and not yaml_content:
            raise WorkflowValidationError(
                "Must provide either flow_file or yaml_content",
                context={}
            )
        
        self.flow_file = flow_file
        self.yaml_content = yaml_content
        self.user_id = user_id
        self.tenant_id = tenant_id
        self._source = "file" if flow_file else "string"
        self.workflow_config = None
        self.artifacts_dir = None
        self.logger = logging.getLogger(__name__)
        self._file_handler = None  # Track file handler for cleanup
        
    def load_workflow(self) -> WorkflowConfig:
        """Load and parse the workflow YAML (from file or string).
        
        Returns:
            WorkflowConfig: Parsed workflow configuration
        
        Raises:
            YAMLParseError: If YAML parsing fails
            WorkflowValidationError: If workflow structure is invalid
        """
        try:
            if self.yaml_content:
                flow_data = yaml.safe_load(self.yaml_content)
            elif self.flow_file:
                with open(self.flow_file, 'r') as f:
                    flow_data = yaml.safe_load(f)
            else:
                raise YAMLParseError(
                    "Neither yaml_content nor flow_file provided",
                    context={"source": self._source}
                )
        except yaml.YAMLError as e:
            raise YAMLParseError(
                f"Failed to parse YAML: {e}",
                context={"source": self._source},
                details=str(e)
            ) from e
        except DroqWorkflowError:
            # Re-raise any Droq workflow exceptions
            raise
        except Exception as e:
            raise YAMLParseError(
                f"Unexpected error reading workflow: {e}",
                context={"source": self._source, "file": str(self.flow_file) if self.flow_file else None},
                details=str(e)
            ) from e
        
        # Validate workflow structure
        if not isinstance(flow_data, dict):
            raise WorkflowValidationError(
                "Invalid workflow structure: root must be a dictionary",
                context={"source": self._source}
            )
        
        if 'workflow' not in flow_data:
            raise WorkflowValidationError(
                "Invalid workflow structure: missing 'workflow' key",
                context={"source": self._source}
            )
        
        workflow_info = flow_data['workflow']
        
        if not isinstance(workflow_info, dict):
            raise WorkflowValidationError(
                "Invalid workflow structure: 'workflow' must be a dictionary",
                context={"source": self._source}
            )
        
        # Validate required fields
        required_fields = ['name', 'version', 'description']
        missing_fields = [f for f in required_fields if f not in workflow_info]
        if missing_fields:
            raise WorkflowValidationError(
                f"Missing required workflow fields: {', '.join(missing_fields)}",
                context={"source": self._source, "missing_fields": missing_fields}
            )
        
        nodes = workflow_info.get('nodes', [])
        permissions = flow_data.get('permissions', [])
        streams = workflow_info.get('streams', {})
        
        # Extract workflow info
        workflow_name = workflow_info['name']
        workflow_version = workflow_info['version']
        workflow_description = workflow_info['description']
        
        # Create namespace from workflow name, user_id, or tenant_id
        namespace = self._generate_namespace(workflow_name)
        
        # Parse agents from nodes
        agents = []
        for node in nodes:
            agent = self._parse_agent_node(node)
            agents.append(agent)
        
        # Extract all streams
        all_streams = []
        if 'sources' in streams:
            all_streams.extend(streams['sources'])
        if 'internal' in streams:
            all_streams.extend(streams['internal'])
        if 'sinks' in streams:
            all_streams.extend(streams['sinks'])
        
        self.workflow_config = WorkflowConfig(
            name=workflow_name,
            version=workflow_version,
            description=workflow_description,
            namespace=namespace,
            agents=agents,
            streams=all_streams,
            permissions=permissions,
            dependencies=flow_data.get('dependencies', {})
        )
        
        return self.workflow_config
    
    def _sanitize_name(self, name: str) -> str:
        """Sanitize agent name for Kubernetes compatibility"""
        return name.replace('_', '-')
    
    def _generate_namespace(self, workflow_name: str) -> str:
        """Generate namespace string for multi-tenant isolation.
        
        Args:
            workflow_name: Base workflow name
            
        Returns:
            Namespace string: droq-{user_id}-{workflow_name} or droq-{tenant_id}-{workflow_name}
                or droq-{workflow_name} if no user/tenant ID provided
        """
        # Sanitize workflow name for K8s compatibility
        sanitized_workflow = self._sanitize_name(workflow_name)
        
        if self.user_id:
            sanitized_user = self._sanitize_name(self.user_id)
            return f"droq-{sanitized_user}-{sanitized_workflow}"
        elif self.tenant_id:
            sanitized_tenant = self._sanitize_name(self.tenant_id)
            return f"droq-{sanitized_tenant}-{sanitized_workflow}"
        else:
            return f"droq-{sanitized_workflow}"
    
    def _resolve_agent_directory(self, agent_dir_name: str) -> str:
        """Dynamically resolve the actual agent directory name.
        
        Tries multiple strategies:
        1. Exact match with directory name
        2. Check filesystem for existing directories
        3. Common abbreviation patterns
        4. Fallback to sanitized name
        """
        agents_base = Path("agents")
        
        # Strategy 1: Check if exact name exists
        if (agents_base / agent_dir_name).exists():
            return agent_dir_name
        
        # Strategy 2: Search for matching directories in agents/
        if agents_base.exists():
            # Try to find directory that matches agent name patterns
            for candidate_dir in agents_base.iterdir():
                if not candidate_dir.is_dir():
                    continue
                dir_name = candidate_dir.name.lower()
                # Check if agent name starts with directory name or vice versa
                # This catches cases like "multiply" -> "mul", "modulo" -> "mod"
                if (dir_name.startswith(agent_dir_name[:3]) or 
                    agent_dir_name.startswith(dir_name[:3])):
                    # Verify it's a compute agent directory (has Dockerfile)
                    if (candidate_dir / "Dockerfile").exists():
                        return candidate_dir.name
        
        # Strategy 3: Try common abbreviation patterns (first 3 chars)
        if len(agent_dir_name) > 3:
            abbrev = agent_dir_name[:3]
            if (agents_base / abbrev).exists() and (agents_base / abbrev / "Dockerfile").exists():
                return abbrev
        
        # Strategy 4: Fallback - sanitize and return (let build fail if wrong)
        return agent_dir_name.replace('_', '-')
    
    def _parse_agent_node(self, node: Dict[str, Any]) -> AgentConfig:
        """Parse a single agent node from flow.yml"""
        name = node['name']
        agent_type = node['type']
        did = node['did']
        
        # Extract inputs and outputs based on agent type
        inputs = []
        outputs = []
        
        if agent_type in ['stream-source']:
            # Source agents have only outputs
            outputs = [node['output']]
        elif agent_type in ['stream-sink']:
            # Sink agents have only inputs
            inputs = node.get('inputs', [])
        elif agent_type in ['compute']:
            # Compute agents have both inputs and outputs
            inputs = node.get('inputs', [])
            outputs = [node['output']]
        elif agent_type in ['condition']:
            # Condition operators have inputs but no direct outputs (they route)
            inputs = [node['input']]
            outputs = []  # Routes to other agents
        elif agent_type in ['merge']:
            # Merge operators have multiple inputs and one output
            inputs = node.get('inputs', [])
            outputs = [node['output']]
        elif agent_type in ['split']:
            # Split operators have one input and multiple outputs (defined in rules)
            inputs = [node['input']]
            outputs = []  # Outputs are defined in rules
        
        # Extract operation for compute agents
        operation = node.get('operation') if agent_type == 'compute' else None
        
        # Extract other configurations
        source_code = node.get('source_code', {})
        
        # Fix source_code paths dynamically based on agent type
        if source_code:
            source_path = source_code.get('path', '')
            dockerfile = source_code.get('docker', {}).get('dockerfile', '')
            
            # Fix compute agents - resolve from placeholder to actual directory
            if agent_type == 'compute':
                if 'compute' in source_path or 'compute' in dockerfile:
                    # Derive directory name from agent operation or name
                    agent_dir_name = operation.lower() if operation else name.lower()
                    agent_dir = self._resolve_agent_directory(agent_dir_name)
                    
                    source_code = {
                        "path": f"./agents/{agent_dir}",
                        "type": "local",
                        "docker": {
                            "type": "file",
                            "dockerfile": f"./agents/{agent_dir}/Dockerfile"
                        }
                    }
            
            # Fix operators - ensure they all resolve to sdk/operators
            elif agent_type in ['condition', 'merge', 'split']:
                # Check if path is missing, incorrect, or doesn't point to sdk/operators
                # Normalize path for comparison (remove ./ and /)
                normalized_path = source_path.replace('./', '').replace('/', '')
                is_correct_path = (normalized_path == 'sdkoperators' or 
                                 source_path.endswith('sdk/operators') or
                                 source_path == 'sdk/operators')
                
                if not source_path or not is_correct_path:
                    # Verify sdk/operators exists
                    operators_path = Path("sdk/operators/Dockerfile")
                    if operators_path.exists():
                        source_code = {
                            "path": "./sdk/operators",
                            "type": "local",
                            "docker": {
                                "type": "file",
                                "dockerfile": "./sdk/operators/Dockerfile"
                            }
                        }
        
        config = node.get('config', {})
        dependencies = node.get('dependencies', {})
        
        # Generate default resources if not specified
        resources = self._generate_default_resources(agent_type)
        
        return AgentConfig(
            name=name,
            type=agent_type,
            did=did,
            inputs=inputs,
            outputs=outputs,
            operation=operation,
            source_code=source_code,
            config=config,
            dependencies=dependencies,
            resources=resources
        )
    
    def _setup_file_logging(self, artifacts_dir: Path) -> None:
        """Set up file logging to write logs to artifacts directory.
        
        Args:
            artifacts_dir: Path to artifacts directory where log file will be created
        """
        # Remove existing file handler if any
        if self._file_handler:
            self.logger.removeHandler(self._file_handler)
            self._file_handler.close()
        
        # Create log file in artifacts directory
        log_file = artifacts_dir / "build.log"
        
        # Create file handler
        file_handler = logging.FileHandler(log_file, mode='a', encoding='utf-8')
        file_handler.setLevel(logging.DEBUG)
        
        # Create formatter
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(formatter)
        
        # Add handler to logger
        self.logger.addHandler(file_handler)
        self.logger.setLevel(logging.DEBUG)  # Ensure we capture all levels
        
        # Store handler for cleanup
        self._file_handler = file_handler
        
        # Log that file logging is set up
        self.logger.info(f"File logging initialized: {log_file}")
    
    def _generate_default_resources(self, agent_type: str) -> Dict[str, Any]:
        """Generate default resource specifications based on agent type"""
        if agent_type in ['stream-source']:
            return {
                "requests": {"memory": "128Mi", "cpu": "100m"},
                "limits": {"memory": "256Mi", "cpu": "200m"}
            }
        elif agent_type in ['compute']:
            return {
                "requests": {"memory": "256Mi", "cpu": "200m"},
                "limits": {"memory": "512Mi", "cpu": "500m"}
            }
        elif agent_type in ['stream-sink']:
            return {
                "requests": {"memory": "128Mi", "cpu": "100m"},
                "limits": {"memory": "256Mi", "cpu": "200m"}
            }
        elif agent_type in ['condition', 'merge', 'split']:
            return {
                "requests": {"memory": "128Mi", "cpu": "100m"},
                "limits": {"memory": "256Mi", "cpu": "200m"}
            }
        else:
            return {
                "requests": {"memory": "128Mi", "cpu": "100m"},
                "limits": {"memory": "256Mi", "cpu": "200m"}
            }
    
    def generate_artifacts(
        self, 
        output_dir: str = "artifacts", 
        on_progress: Optional[Callable[[float, str], None]] = None,
        store_locally: bool = True,
        return_in_memory: bool = True
    ) -> Tuple[ArtifactManifests, Optional[Path]]:
        """Generate all artifacts for the workflow
        
        Args:
            output_dir: Directory to generate artifacts in (only used if store_locally=True)
            on_progress: Optional callback for progress updates (progress: float, stage: str)
            store_locally: If True, write artifacts to filesystem (default: True for backward compatibility)
            return_in_memory: If True, return ArtifactManifests object (default: True)
        
        Returns:
            Tuple of (ArtifactManifests, Path | None):
            - ArtifactManifests: In-memory artifacts (if return_in_memory=True)
            - Path: Path to artifacts directory (if store_locally=True), None otherwise
        
        Raises:
            WorkflowValidationError: If workflow not loaded
            ArtifactGenerationError: If artifact generation fails
        """
        if not self.workflow_config:
            raise WorkflowValidationError(
                "Workflow not loaded. Call load_workflow() first.",
                context={"source": self._source}
            )
        
        artifacts_dir = None
        
        try:
            # If store_locally=True, create artifacts directory and set up logging FIRST
            if store_locally:
                # Create artifacts directory structure with user_id if available
                if self.user_id:
                    self.artifacts_dir = Path(output_dir) / self.user_id / self.workflow_config.name
                else:
                    self.artifacts_dir = Path(output_dir) / self.workflow_config.name
                self.artifacts_dir.mkdir(parents=True, exist_ok=True)
                artifacts_dir = self.artifacts_dir
                
                # Set up file logging to artifacts directory BEFORE generating artifacts
                self._setup_file_logging(artifacts_dir)
            
            # Generate artifacts in-memory (logging is now set up if store_locally=True)
            if on_progress:
                on_progress(0.0, "Starting artifact generation...")
            
            # Use the in-memory generation method
            artifact_manifests = self.generate_artifacts_in_memory(on_progress)
            
            # If store_locally=True, write to filesystem
            if store_locally:
                
                # Create subdirectories
                metadata_dir = artifacts_dir / "metadata"
                k8s_dir = artifacts_dir / "k8s"
                scripts_dir = artifacts_dir / "scripts"
                
                metadata_dir.mkdir(exist_ok=True)
                k8s_dir.mkdir(exist_ok=True)
                scripts_dir.mkdir(exist_ok=True)
                
                print(f"🎯 Generating artifacts for workflow: {self.workflow_config.name}")
                print(f"📁 Output directory: {self.artifacts_dir}")
                
                # Write metadata files
                for file_path, content in artifact_manifests.metadata.items():
                    full_path = artifacts_dir / file_path
                    full_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(full_path, 'w') as f:
                        import json
                        json.dump(content, f, indent=2)
                    print(f"📄 Generated metadata: {full_path}")
                
                # Write Kubernetes manifests
                for file_path, content in artifact_manifests.manifests.items():
                    full_path = artifacts_dir / file_path
                    full_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(full_path, 'w') as f:
                        f.write(content)
                    print(f"📦 Generated manifest: {full_path}")
                
                # Write scripts
                for file_path, content in artifact_manifests.scripts.items():
                    full_path = self.artifacts_dir / file_path
                    full_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(full_path, 'w') as f:
                        f.write(content)
                    # Make scripts executable
                    import os
                    os.chmod(full_path, 0o755)
                    print(f"🔧 Generated script: {full_path}")
                
                print(f"✅ Artifacts generated successfully!")
                print(f"📊 Generated {len(self.workflow_config.agents)} agent metadata files")
                print(f"📦 Generated Kubernetes manifests")
                print(f"🔧 Generated build and deployment scripts")
            else:
                print(f"✅ Artifacts generated in memory (not written to disk)")
            
        except DroqWorkflowError:
            # Re-raise any Droq workflow exceptions (YAMLParseError, WorkflowValidationError, etc.)
            raise
        except Exception as e:
            # Wrap any other unexpected errors
            raise ArtifactGenerationError(
                f"Unexpected error during artifact generation: {e}",
                context={"workflow": self.workflow_config.name if self.workflow_config else None, "output_dir": output_dir},
                details=str(e)
            ) from e
        
        # Return tuple: (ArtifactManifests, Path | None)
        if return_in_memory:
            return (artifact_manifests, artifacts_dir)
        else:
            return (ArtifactManifests(manifests={}, scripts={}, metadata={}), artifacts_dir)
    
    def get_deployer(self):
        """Get a DroqWorkflowDeployer instance for programmatic deployment.
        
        Returns:
            DroqWorkflowDeployer instance configured for this workflow
            
        Raises:
            WorkflowValidationError: If artifacts not generated
        """
        if not self.artifacts_dir:
            raise WorkflowValidationError(
                "Artifacts not generated. Call generate_artifacts() first.",
                context={"workflow": self.workflow_config.name if self.workflow_config else None}
            )
        
        from .deploy import DroqWorkflowDeployer
        return DroqWorkflowDeployer(self.artifacts_dir)
    
    def generate_artifacts_in_memory(self, on_progress: Optional[Callable[[float, str], None]] = None) -> ArtifactManifests:
        """Generate artifacts in memory without writing to disk.
        
        Args:
            on_progress: Optional callback for progress updates (progress: float, stage: str)
        
        Returns:
            ArtifactManifests with all generated artifacts in memory
            
        Raises:
            WorkflowValidationError: If workflow not loaded
            ArtifactGenerationError: If artifact generation fails
        """
        if not self.workflow_config:
            raise WorkflowValidationError(
                "Workflow not loaded. Call load_workflow() first.",
                context={"source": self._source}
            )
        
        manifests = {}
        scripts = {}
        metadata = {}
        
        try:
            if on_progress:
                on_progress(0.0, "Starting in-memory artifact generation...")
            
            # Generate metadata files (0.0 - 0.2)
            if on_progress:
                on_progress(0.0, "Generating metadata files...")
            for agent in self.workflow_config.agents:
                agent_metadata = self._create_agent_metadata(agent)
                filename = f"metadata-{agent.name}.json"
                metadata[f"metadata/{filename}"] = agent_metadata
            if on_progress:
                on_progress(0.2, "Generated metadata files")
            
            # Generate Kubernetes manifests (0.2 - 0.6)
            if on_progress:
                on_progress(0.2, "Generating Kubernetes manifests...")
            manifests.update(self._generate_k8s_manifests_in_memory())
            if on_progress:
                on_progress(0.6, "Generated Kubernetes manifests")
            
            # Generate build and deployment scripts (0.6 - 0.8)
            if on_progress:
                on_progress(0.6, "Generating build and deployment scripts...")
            scripts.update(self._generate_scripts_in_memory())
            if on_progress:
                on_progress(0.8, "Generated build and deployment scripts")
            
            # Generate workflow scripts (0.8 - 1.0)
            if on_progress:
                on_progress(0.8, "Generating workflow management scripts...")
            scripts.update(self._generate_workflow_scripts_in_memory())
            if on_progress:
                on_progress(1.0, "In-memory artifact generation complete")
            
            return ArtifactManifests(
                manifests=manifests,
                scripts=scripts,
                metadata=metadata
            )
            
        except DroqWorkflowError:
            raise
        except Exception as e:
            raise ArtifactGenerationError(
                f"Unexpected error during in-memory artifact generation: {e}",
                context={"workflow": self.workflow_config.name if self.workflow_config else None},
                details=str(e)
            ) from e
    
    def _generate_metadata_files(self, metadata_dir: Path):
        """Generate metadata.json files for each agent"""
        for agent in self.workflow_config.agents:
            metadata = self._create_agent_metadata(agent)
            
            # Determine metadata filename based on agent type and name
            if agent.type == 'stream-source':
                filename = f"metadata-{agent.name}.json"
            elif agent.type == 'stream-sink':
                filename = f"metadata-{agent.name}.json"
            elif agent.type in ['condition', 'merge', 'split']:
                filename = f"metadata-{agent.name}.json"
            else:
                filename = f"metadata-{agent.name}.json"
            
            metadata_file = metadata_dir / filename
            with open(metadata_file, 'w') as f:
                json.dump(metadata, f, indent=2)
            
            print(f"📄 Generated metadata: {metadata_file}")
    
    def _create_agent_metadata(self, agent: AgentConfig) -> Dict[str, Any]:
        """Create metadata dictionary for an agent"""
        # Generate encryption keys using KeyManager (consolidated from keys.py)
        from .keys import KeyManager
        key_manager = KeyManager()
        private_key, public_key = key_manager.generate_key_pair()
        
        # Extract dependencies from agent configuration
        dependencies = agent.dependencies or {}
        external_deps = dependencies.get('external', [])
        
        # Create base metadata structure matching existing format
        metadata = {
            "did": agent.did,
            "publicKey": public_key,
            "privateKey": private_key,
            "streams": {
                "subscribe": agent.inputs,
                "publish": agent.outputs
            },
            "permissions": {
                "read": agent.inputs,
                "write": agent.outputs
            },
            "dependencies": {
                "external": external_deps
            },
            "config": agent.config or {},
            "source_code": agent.source_code or {}
        }
        
        # Add agent-specific configurations
        if agent.type == 'stream-source':
            metadata["config"].update({
                "description": f"Random data generator source {agent.name}",
                "docker_image": f"droq/{agent.name}:v1",
                "generator": "random_integer",
                "range": [1, 50],
                "interval_ms": 1000,
                "locality": "local",
                "remote_endpoint": "nats://droq-nats-server:4222"
            })
        elif agent.type == 'stream-sink':
            metadata["config"].update({
                "description": f"Sink agent {agent.name}",
                "docker_image": f"droq/{agent.name}:v1",
                "output_format": "json",
                "log_level": "info"
            })
        elif agent.type == 'compute' and agent.operation:
            metadata["config"].update({
                "description": f"Compute agent {agent.name}",
                "docker_image": f"droq/{agent.name}:v1",
                "operation": agent.operation
            })
        
        if agent.type in ['condition', 'merge', 'split']:
            if "config" not in metadata:
                metadata["config"] = {}
            metadata["config"]["operator_type"] = agent.type
        
        return metadata
    
    def _generate_k8s_manifests(self, k8s_dir: Path):
        """Generate Kubernetes manifests"""
        # Generate namespace
        self._generate_namespace_manifest(k8s_dir)
        
        # Generate Dapr config first (for mTLS)
        self._generate_dapr_config(k8s_dir)
        
        # Generate infrastructure manifests
        self._generate_infrastructure(k8s_dir)
        
        # Generate NATS configuration
        self._generate_nats_config(k8s_dir)
        
        # Generate agent manifests
        self._generate_agent_manifests(k8s_dir)
        
        # Generate workflow orchestrator
        self._generate_orchestrator(k8s_dir)
        
        # Generate Dapr components
        self._generate_dapr_components(k8s_dir)
    
    def _generate_namespace_manifest(self, k8s_dir: Path):
        """Generate namespace.yaml manifest file"""
        namespace_manifest = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.workflow_config.namespace,
                "labels": {
                    "app": self.workflow_config.name,
                    "version": self.workflow_config.version,
                    "dapr.io/enabled": "true"  # Enable Dapr sidecar injection for this namespace
                }
            }
        }
        
        with open(k8s_dir / "namespace.yaml", 'w') as f:
            yaml.dump(namespace_manifest, f, default_flow_style=False)
    
    def _generate_infrastructure(self, k8s_dir: Path):
        """Generate infrastructure manifests (NATS, Redis, Zipkin, Dapr Dashboard, Loki, Alloy, Grafana)"""
        manifests = []
        
        # Dapr Dashboard ServiceAccount and RBAC (cluster-wide read)
        dashboard_serviceaccount = {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace
            }
        }
        # ClusterRole with read across namespaces for core, apps, and Dapr CRDs
        dashboard_clusterrole = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": {"name": "dapr-dashboard-reader"},
            "rules": [
                {"apiGroups": [""], "resources": ["pods", "services", "endpoints", "namespaces"], "verbs": ["get", "list", "watch"]},
                {"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": ["get", "list", "watch"]},
                {"apiGroups": ["dapr.io"], "resources": ["components", "configurations", "subscriptions"], "verbs": ["get", "list", "watch"]}
            ]
        }
        dashboard_clusterrolebinding = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": f"dapr-dashboard-reader-{self.workflow_config.namespace}"},
            "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "dapr-dashboard-reader"},
            "subjects": [{"kind": "ServiceAccount", "name": "dapr-dashboard", "namespace": self.workflow_config.namespace}]
        }
        
        # NATS Server
        nats_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-nats-server",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-nats-server"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-nats-server"}},
                    "spec": {
                        "containers": [{
                            "name": "nats",
                            "image": "nats:2.10-alpine",
                            "ports": [
                                {"containerPort": 4222},
                                {"containerPort": 8222},
                                {"containerPort": 6222}
                            ],
                            "command": ["nats-server", "--jetstream", "--config", "/etc/nats/nats.conf"],
                            "volumeMounts": [{"name": "nats-config", "mountPath": "/etc/nats"}],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [{"name": "nats-config", "configMap": {"name": "nats-config"}}]
                    }
                }
            }
        }
        
        nats_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-nats-server",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-nats-server"},
                "ports": [
                    {"name": "client", "port": 4222, "targetPort": 4222},
                    {"name": "monitor", "port": 8222, "targetPort": 8222},
                    {"name": "cluster", "port": 6222, "targetPort": 6222}
                ]
            }
        }
        
        # Redis Server
        redis_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-redis",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-redis"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-redis"}},
                    "spec": {
                        "containers": [{
                            "name": "redis",
                            "image": "redis:7-alpine",
                            "ports": [{"containerPort": 6379}],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }]
                    }
                }
            }
        }
        
        redis_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-redis",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-redis"},
                "ports": [{"port": 6379, "targetPort": 6379}]
            }
        }
        
        # Zipkin Server
        zipkin_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-zipkin",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-zipkin"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-zipkin"}},
                    "spec": {
                        "containers": [{
                            "name": "zipkin",
                            "image": "openzipkin/zipkin:latest",
                            "ports": [{"containerPort": 9411}],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }]
                    }
                }
            }
        }
        
        zipkin_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-zipkin",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-zipkin"},
                "ports": [{"port": 9411, "targetPort": 9411}]
            }
        }
        
        # Dapr Dashboard
        dapr_dashboard_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace,
                "labels": {"app": "dapr-dashboard"}
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "dapr-dashboard"}},
                "template": {
                    "metadata": {"labels": {"app": "dapr-dashboard"}},
                    "spec": {
                        "containers": [{
                            "name": "dapr-dashboard",
                            "image": "daprio/dashboard:latest",
                            "ports": [{"containerPort": 8080}],
                            "env": [
                                {"name": "KUBERNETES_NAMESPACE", "value": self.workflow_config.namespace},
                                {"name": "DAPR_CONTROLPLANE_NAMESPACE", "value": "dapr-system"}
                            ],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }],
                        "serviceAccountName": "dapr-dashboard"
                    }
                }
            }
        }
        
        dapr_dashboard_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "dapr-dashboard"},
                "ports": [{
                    "port": 8080,
                    "targetPort": 8080,
                    "nodePort": 30808
                }]
            }
        }
        
        # Loki (Log Aggregation)
        loki_configmap = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "loki-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "loki.yml": """auth_enabled: false
server:
  http_listen_port: 3100
common:
  path_prefix: /loki
  storage:
    filesystem:
      chunks_directory: /loki/chunks
      rules_directory: /loki/rules
  replication_factor: 1
  ring:
    kvstore:
      store: inmemory
schema_config:
  configs:
  - from: 2020-10-24
    store: tsdb
    object_store: filesystem
    schema: v13
    index:
      prefix: index_
      period: 24h
limits_config:
  reject_old_samples: false
  reject_old_samples_max_age: 0
  max_streams_per_user: 0
  max_line_size: 256000
"""
            }
        }
        
        loki_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "loki",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "loki"}},
                "template": {
                    "metadata": {"labels": {"app": "loki"}},
                    "spec": {
                        "containers": [{
                            "name": "loki",
                            "image": "grafana/loki:latest",
                            "ports": [{"containerPort": 3100}],
                            "args": ["-config.file=/etc/loki/loki.yml", "-config.expand-env=true"],
                            "volumeMounts": [
                                {"name": "loki-config", "mountPath": "/etc/loki"},
                                {"name": "loki-storage", "mountPath": "/loki"}
                            ],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [
                            {"name": "loki-config", "configMap": {"name": "loki-config"}},
                            {"name": "loki-storage", "emptyDir": {}}
                        ]
                    }
                }
            }
        }
        
        loki_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "loki",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "loki"},
                "ports": [{
                    "port": 3100,
                    "targetPort": 3100,
                    "nodePort": 30310
                }]
            }
        }
        
        # Grafana Alloy (Modern Log Collector - Replaces Promtail)
        alloy_serviceaccount = {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }
        }
        
        alloy_clusterrole = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": {"name": "alloy"},
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["nodes", "nodes/proxy", "services", "endpoints", "pods"],
                    "verbs": ["get", "list", "watch"]
                },
                {
                    "apiGroups": ["apps"],
                    "resources": ["replicasets"],
                    "verbs": ["get", "list", "watch"]
                }
            ]
        }
        
        alloy_clusterrolebinding = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": "alloy"},
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "alloy"
            },
            "subjects": [{
                "kind": "ServiceAccount",
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }]
        }
        
        # Alloy ConfigMap for log collection
        alloy_configmap = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "alloy-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "config.river": f"""logging {{
  level = "info"
}}

loki.write "writelogs" {{
  endpoint {{
    url = "http://loki:3100/loki/api/v1/push"
  }}
}}

local.file_match "podlogs" {{
  targets = []
}}

loki.source.file "podlogs" {{
  targets = local.file_match.podlogs.targets
  forward_to = [loki.write.writelogs.receiver]
}}
"""
            }
        }
        
        alloy_daemonset = {
            "apiVersion": "apps/v1",
            "kind": "DaemonSet",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"matchLabels": {"app": "alloy"}},
                "template": {
                    "metadata": {"labels": {"app": "alloy"}},
                    "spec": {
                        "containers": [{
                            "name": "alloy",
                            "image": "grafana/alloy:latest",
                            "ports": [{"containerPort": 9080}],
                            "args": ["run", "--server.http.listen-addr=0.0.0.0:9080", "--storage.path=/var/lib/alloy/data", "/etc/alloy/config.river"],
                            "volumeMounts": [
                                {"name": "alloy-config", "mountPath": "/etc/alloy"},
                                {"name": "varlibdockercontainers", "mountPath": "/var/lib/docker/containers", "readOnly": True},
                                {"name": "varlog", "mountPath": "/var/log", "readOnly": True}
                            ],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }],
                        "volumes": [
                            {"name": "alloy-config", "configMap": {"name": "alloy-config"}},
                            {"name": "varlibdockercontainers", "hostPath": {"path": "/var/lib/docker/containers"}},
                            {"name": "varlog", "hostPath": {"path": "/var/log"}}
                        ],
                        "tolerations": [{"operator": "Exists"}]
                    }
                }
            }
        }
        
        # Grafana (Log Viewer)
        grafana_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "grafana",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "grafana"}},
                "template": {
                    "metadata": {"labels": {"app": "grafana"}},
                    "spec": {
                        "containers": [{
                            "name": "grafana",
                            "image": "grafana/grafana:latest",
                            "ports": [{"containerPort": 3000}],
                            "env": [
                                {"name": "GF_SECURITY_ADMIN_PASSWORD", "value": "admin"}
                            ],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }]
                    }
                }
            }
        }
        
        grafana_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "grafana",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "grafana"},
                "ports": [{
                    "port": 3000,
                    "targetPort": 3000,
                    "nodePort": 30140
                }]
            }
        }
        
        # Grafana Alloy (Modern Log Collector - Replaces Promtail)
        alloy_serviceaccount = {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }
        }
        
        alloy_clusterrole = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": {"name": "alloy"},
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["nodes", "nodes/proxy", "services", "endpoints", "pods"],
                    "verbs": ["get", "list", "watch"]
                },
                {
                    "apiGroups": [""],
                    "resources": ["pods/log"],
                    "verbs": ["get", "list"]
                },
                {
                    "apiGroups": ["apps"],
                    "resources": ["replicasets"],
                    "verbs": ["get", "list", "watch"]
                }
            ]
        }
        
        alloy_clusterrolebinding = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": "alloy"},
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "alloy"
            },
            "subjects": [{
                "kind": "ServiceAccount",
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }]
        }
        
        alloy_configmap = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "alloy-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "config.river": f"""logging {{
  level = "info"
}}

loki.write "local" {{
  endpoint {{
    url = "http://loki:3100/loki/api/v1/push"
  }}
}}

discovery.kubernetes "pods" {{
  role = "pod"
  namespaces {{
    names = ["{self.workflow_config.namespace}"]
  }}
}}

loki.source.kubernetes "pods" {{
  targets = discovery.kubernetes.pods.targets
  forward_to = [loki.write.local.receiver]
}}
"""
            }
        }
        
        alloy_daemonset = {
            "apiVersion": "apps/v1",
            "kind": "DaemonSet",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"matchLabels": {"app": "alloy"}},
                "template": {
                    "metadata": {"labels": {"app": "alloy"}},
                    "spec": {
                        "serviceAccountName": "alloy",
                        "containers": [{
                            "name": "alloy",
                            "image": "grafana/alloy:latest",
                            "args": [
                                "run",
                                "--server.http.listen-addr=0.0.0.0:8080",
                                "--storage.path=/var/lib/alloy/data",
                                "/etc/alloy/config.river"
                            ],
                            "ports": [{"containerPort": 8080}],
                            "volumeMounts": [
                                {"name": "config", "mountPath": "/etc/alloy"},
                                {"name": "varlib", "mountPath": "/var/lib/alloy"},
                                {"name": "varlog", "mountPath": "/var/log", "readOnly": True}
                            ],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }],
                        "volumes": [
                            {"name": "config", "configMap": {"name": "alloy-config"}},
                            {"name": "varlib", "emptyDir": {}},
                            {"name": "varlog", "hostPath": {"path": "/var/log"}}
                        ],
                        "tolerations": [{"effect": "NoSchedule", "operator": "Exists"}]
                    }
                }
            }
        }
        
        manifests.extend([
            dashboard_serviceaccount, dashboard_clusterrole, dashboard_clusterrolebinding,
            alloy_serviceaccount, alloy_clusterrole, alloy_clusterrolebinding,
            nats_deployment, nats_service, 
            redis_deployment, redis_service, 
            zipkin_deployment, zipkin_service, 
            dapr_dashboard_deployment, dapr_dashboard_service,
            loki_configmap, loki_deployment, loki_service,
            alloy_configmap, alloy_daemonset,
            grafana_deployment, grafana_service
        ])
        
        with open(k8s_dir / "infrastructure.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_nats_config(self, k8s_dir: Path):
        """Generate NATS configuration ConfigMap"""
        nats_config = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "nats-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "nats.conf": f"""# NATS Configuration for {self.workflow_config.name} workflow
# Generated by Droq Workflow Builder SDK

# Server configuration
port: 4222
http_port: 8222

# JetStream configuration
jetstream {{
    store_dir: /data
}}

# Logging
log_file: "/dev/stdout"
logtime: true
debug: false
trace: false

# Monitoring
monitor_port: 8222
"""
            }
        }
        
        with open(k8s_dir / "nats-config.yaml", 'w') as f:
            yaml.dump(nats_config, f, default_flow_style=False)
    
    def _generate_dapr_config(self, k8s_dir: Path):
        """Generate Dapr Configuration to disable mTLS"""
        dapr_config = {
            "apiVersion": "dapr.io/v1alpha1",
            "kind": "Configuration",
            "metadata": {
                "name": "dapr-config",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "accessControl": {
                    "defaultAction": "allow",
                    "trustDomain": "public"
                }
            }
        }
        
        with open(k8s_dir / "dapr-config.yaml", 'w') as f:
            yaml.dump(dapr_config, f, default_flow_style=False)
    
    def _generate_metadata_configmaps(self, k8s_dir: Path):
        """Generate ConfigMaps for all agent metadata"""
        manifests = []
        
        for agent in self.workflow_config.agents:
            metadata = self._create_agent_metadata(agent)
            
            # Determine ConfigMap name based on agent type and name
            sanitized_name = self._sanitize_name(agent.name)
            if agent.type == 'stream-source':
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = f"metadata-{sanitized_name}.json"
            elif agent.type == 'stream-sink':
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            elif agent.type in ['condition', 'merge', 'split']:
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            else:
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            
            configmap = {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {
                    "name": configmap_name,
                    "namespace": self.workflow_config.namespace
                },
                "data": {
                    metadata_key: json.dumps(metadata, indent=2)
                }
            }
            
            manifests.append(configmap)
        
        # Write all ConfigMaps to a single file
        with open(k8s_dir / "metadata-configmaps.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_agent_manifests(self, k8s_dir: Path):
        """Generate Kubernetes manifests for all agents"""
        # Group agents by type
        sources = [a for a in self.workflow_config.agents if a.type == 'stream-source']
        computes = [a for a in self.workflow_config.agents if a.type == 'compute']
        sinks = [a for a in self.workflow_config.agents if a.type == 'stream-sink']
        operators = [a for a in self.workflow_config.agents if a.type in ['condition', 'merge', 'split']]
        
        # Generate ConfigMaps for all agents first
        self._generate_metadata_configmaps(k8s_dir)
        
        # Generate manifests for each group
        if sources:
            self._generate_source_manifests(k8s_dir, sources)
        if computes:
            self._generate_compute_manifests(k8s_dir, computes)
        if sinks:
            self._generate_sink_manifests(k8s_dir, sinks)
        if operators:
            self._generate_operator_manifests(k8s_dir, operators)
    
    def _generate_source_manifests(self, k8s_dir: Path, sources: List[AgentConfig]):
        """Generate manifests for source agents"""
        manifests = []
        
        for i, source in enumerate(sources, 1):
            sanitized_name = self._sanitize_name(source.name)
            # Deployment
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                        "labels": {
                            "app": f"droq-{sanitized_name}",
                            "droq.workflows/name": self.workflow_config.name,
                            "droq.agents/name": sanitized_name,
                            "droq.agents/type": source.type,
                        },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",  # No HTTP server, NATS only
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-source:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": f"/app/metadata-{sanitized_name}.json",
                                    "subPath": f"metadata-{sanitized_name}.json"
                                }],
                                "resources": source.resources
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            # Service
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        # Write to file
        with open(k8s_dir / "source-agents.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_compute_manifests(self, k8s_dir: Path, computes: List[AgentConfig]):
        """Generate manifests for compute agents"""
        manifests = []
        
        for i, compute in enumerate(computes, 1):
            sanitized_name = self._sanitize_name(compute.name)
            # Get image name directly from config.docker_image (no fallbacks, no defaults)
            self.logger.debug(f"[_generate_compute_manifests] Processing compute: name={compute.name}, config={compute.config}")
            try:
                image_name = self._get_compute_image_name(compute)
                self.logger.info(f"[_generate_compute_manifests] Extracted image_name: '{image_name}' for compute agent '{compute.name}'")
                if not image_name:
                    raise ValueError(f"Compute agent '{compute.name}' docker_image is empty")
            except (ValueError, AttributeError, KeyError) as e:
                error_msg = (
                    f"Failed to get docker_image for compute agent '{compute.name}': {e}. "
                    f"Config: {compute.config if compute.config else 'None'}"
                )
                self.logger.error(f"[_generate_compute_manifests] {error_msg}")
                raise ValueError(error_msg) from e
            
            # Similar structure to sources but for compute agents
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                        "labels": {
                            "app": f"droq-{sanitized_name}",
                            "droq.workflows/name": self.workflow_config.name,
                            "droq.agents/name": sanitized_name,
                            "droq.agents/type": compute.type,
                        },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",  # No HTTP server, NATS only
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": image_name,
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": compute.resources
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        with open(k8s_dir / "compute-agents.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_sink_manifests(self, k8s_dir: Path, sinks: List[AgentConfig]):
        """Generate manifests for sink agents"""
        manifests = []
        
        for i, sink in enumerate(sinks, 1):
            sanitized_name = self._sanitize_name(sink.name)
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                        "labels": {
                            "app": f"droq-{sanitized_name}",
                            "droq.workflows/name": self.workflow_config.name,
                            "droq.agents/name": sanitized_name,
                            "droq.agents/type": sink.type,
                        },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",  # No HTTP server, NATS only
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-sink:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": sink.resources
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        with open(k8s_dir / "sink-agents.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_operator_manifests(self, k8s_dir: Path, operators: List[AgentConfig]):
        """Generate manifests for operator agents"""
        manifests = []
        
        for i, operator in enumerate(operators, 1):
            sanitized_name = self._sanitize_name(operator.name)
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                        "labels": {
                            "app": f"droq-{sanitized_name}",
                            "droq.workflows/name": self.workflow_config.name,
                            "droq.agents/name": sanitized_name,
                            "droq.agents/type": operator.type,
                        },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",  # No HTTP server, NATS only
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-operators:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"},
                                    {"name": "OPERATOR_TYPE", "value": operator.type}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": operator.resources
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        with open(k8s_dir / "operator-agents.yaml", 'w') as f:
            yaml.dump_all(manifests, f, default_flow_style=False)
    
    def _generate_orchestrator(self, k8s_dir: Path):
        """Generate workflow orchestrator manifest"""
        # Create ConfigMap with the full converted workflow YAML content
        try:
            if self.yaml_content:
                workflow_yaml_content = self.yaml_content
            elif self.flow_file:
                with open(self.flow_file, 'r') as f:
                    workflow_yaml_content = f.read()
            else:
                workflow_yaml_content = ""
        except Exception:
            workflow_yaml_content = ""

        # Ensure multiline content is emitted as literal block (no \n escapes)
        class _LiteralString(str):
            pass
        def _literal_representer(dumper, data):
            return dumper.represent_scalar('tag:yaml.org,2002:str', data, style='|')
        try:
            yaml.add_representer(_LiteralString, _literal_representer)
        except Exception:
            pass
        literal_workflow = _LiteralString(workflow_yaml_content)

        workflow_config_cm = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": f"{self.workflow_config.name}-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "workflow": literal_workflow
            }
        }
        orchestrator = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-workflow-orchestrator",
                "namespace": self.workflow_config.namespace,
                "labels": {"app": "droq-workflow-orchestrator"}
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-workflow-orchestrator"}},
                "template": {
                    "metadata": {
                        "labels": {"app": "droq-workflow-orchestrator"},
                        "annotations": {
                            "dapr.io/enabled": "true",
                            "dapr.io/app-id": "droq-workflow-orchestrator",
                            "dapr.io/app-port": "8000",
                            "dapr.io/config": "dapr-config",
                            "dapr.io/log-level": "info",
                            "dapr.io/enable-app-health-check": "true",
                            "dapr.io/app-health-check-path": "/healthz",
                            "dapr.io/app-health-probe-interval-seconds": "5",
                            "dapr.io/app-health-probe-timeout-seconds": "2",
                            "dapr.io/app-health-threshold": "3"
                        }
                    },
                    "spec": {
                        "containers": [{
                            "name": "workflow-orchestrator",
                            "image": self._get_orchestrator_image_name(),
                            "imagePullPolicy": "Never",
                            "command": ["python", "-m", "sdk.orchestrator"],
                            "ports": [{"containerPort": 8000}],
                            "env": [
                                {"name": "DAPR_APP_ID", "value": "droq-workflow-orchestrator"},
                                {"name": "DAPR_APP_PORT", "value": "8000"},
                                {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"},
                                {"name": "FLOW_YAML_DIR", "value": "/app/workflow"}
                            ],
                            "volumeMounts": [{
                                "name": "workflow-config",
                                "mountPath": "/app/workflow"
                            }],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [{
                            "name": "workflow-config",
                            "configMap": {"name": f"{self.workflow_config.name}-config"}
                        }]
                    }
                }
            }
        }
        
        service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-workflow-orchestrator",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-workflow-orchestrator"},
                "ports": [{"port": 8000, "targetPort": 8000}]
            }
        }
        
        with open(k8s_dir / "workflow-orchestrator.yaml", 'w') as f:
            yaml.dump_all([workflow_config_cm, orchestrator, service], f, default_flow_style=False)
    
    def _generate_dapr_components(self, k8s_dir: Path):
        """Generate Dapr components configuration"""
        dapr_components = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "dapr-components",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "dapr-components.yml": f"""apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: jetstream-pubsub
  namespace: {self.workflow_config.namespace}
spec:
  type: pubsub.jetstream
  version: v1
  metadata:
    - name: natsURL
      value: "nats://droq-nats-server:4222"
    - name: streamName
      value: "DROQ_STREAM"
    - name: durableName
      value: "droq-durable"
    - name: queueGroupName
      value: "droq-queue"
---
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: redis-state
  namespace: {self.workflow_config.namespace}
spec:
  type: state.redis
  version: v1
  metadata:
    - name: redisHost
      value: "droq-redis:6379"
    - name: redisPassword
      value: ""
---
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: redis-pubsub
  namespace: {self.workflow_config.namespace}
spec:
  type: pubsub.redis
  version: v1
  metadata:
    - name: redisHost
      value: "droq-redis:6379"
    - name: redisPassword
      value: ""
"""
            }
        }
        
        with open(k8s_dir / "dapr-components.yaml", 'w') as f:
            yaml.dump(dapr_components, f, default_flow_style=False)
    
    def _generate_k8s_manifests_in_memory(self) -> Dict[str, str]:
        """Generate Kubernetes manifests in memory, returning dict of filename -> YAML content"""
        manifests = {}
        
        # Generate namespace
        namespace_manifest = {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": self.workflow_config.namespace,
                "labels": {
                    "app": self.workflow_config.name,
                    "version": self.workflow_config.version,
                    "dapr.io/enabled": "true"
                }
            }
        }
        stream = StringIO()
        yaml.dump(namespace_manifest, stream, default_flow_style=False)
        manifests["k8s/namespace.yaml"] = stream.getvalue()
        
        # Generate Dapr config
        dapr_config = {
            "apiVersion": "dapr.io/v1alpha1",
            "kind": "Configuration",
            "metadata": {
                "name": "dapr-config",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "accessControl": {
                    "defaultAction": "allow",
                    "trustDomain": "public"
                }
            }
        }
        stream = StringIO()
        yaml.dump(dapr_config, stream, default_flow_style=False)
        manifests["k8s/dapr-config.yaml"] = stream.getvalue()
        
        # Generate infrastructure (combines multiple resources)
        infra_manifests = self._build_infrastructure_manifests()
        stream = StringIO()
        yaml.dump_all(infra_manifests, stream, default_flow_style=False)
        manifests["k8s/infrastructure.yaml"] = stream.getvalue()
        
        # Generate NATS config
        nats_manifests = self._build_nats_config_manifests()
        stream = StringIO()
        yaml.dump_all(nats_manifests, stream, default_flow_style=False)
        manifests["k8s/nats-config.yaml"] = stream.getvalue()
        
        # Generate agent manifests
        source_manifests = self._build_source_agent_manifests()
        if source_manifests:
            stream = StringIO()
            yaml.dump_all(source_manifests, stream, default_flow_style=False)
            manifests["k8s/source-agents.yaml"] = stream.getvalue()
        
        compute_manifests = self._build_compute_agent_manifests()
        if compute_manifests:
            stream = StringIO()
            yaml.dump_all(compute_manifests, stream, default_flow_style=False)
            manifests["k8s/compute-agents.yaml"] = stream.getvalue()
        
        sink_manifests = self._build_sink_agent_manifests()
        if sink_manifests:
            stream = StringIO()
            yaml.dump_all(sink_manifests, stream, default_flow_style=False)
            manifests["k8s/sink-agents.yaml"] = stream.getvalue()
        
        operator_manifests = self._build_operator_agent_manifests()
        if operator_manifests:
            stream = StringIO()
            yaml.dump_all(operator_manifests, stream, default_flow_style=False)
            manifests["k8s/operator-agents.yaml"] = stream.getvalue()
        
        # Generate orchestrator
        orchestrator_manifests = self._build_orchestrator_manifests()
        stream = StringIO()
        yaml.dump_all(orchestrator_manifests, stream, default_flow_style=False)
        manifests["k8s/workflow-orchestrator.yaml"] = stream.getvalue()
        
        # Generate Dapr components
        dapr_components = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "dapr-components",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "dapr-components.yml": self._build_dapr_components_content()
            }
        }
        stream = StringIO()
        yaml.dump(dapr_components, stream, default_flow_style=False)
        manifests["k8s/dapr-components.yaml"] = stream.getvalue()
        
        # Generate metadata configmaps
        metadata_manifests = self._build_metadata_configmaps()
        if metadata_manifests:
            stream = StringIO()
            yaml.dump_all(metadata_manifests, stream, default_flow_style=False)
            manifests["k8s/metadata-configmaps.yaml"] = stream.getvalue()
        
        return manifests
    
    def _generate_scripts_in_memory(self) -> Dict[str, str]:
        """Generate build and deployment scripts in memory"""
        scripts = {}
        
        # Build script
        build_script = self._build_build_script_content()
        scripts["scripts/build.sh"] = build_script
        
        # Deploy script
        deploy_script = self._build_deploy_script_content()
        scripts["scripts/deploy.sh"] = deploy_script
        
        return scripts
    
    def _generate_workflow_scripts_in_memory(self) -> Dict[str, str]:
        """Generate workflow management scripts in memory"""
        scripts = {}
        
        # Stream init script
        stream_init_script = self._build_stream_init_script_content()
        scripts["scripts/stream-init.sh"] = stream_init_script
        
        # Monitoring script
        monitoring_script = self._build_monitoring_script_content()
        scripts["scripts/monitoring.sh"] = monitoring_script
        
        # Workflow management script
        manage_script = self._build_workflow_management_script_content()
        scripts["scripts/manage.sh"] = manage_script
        
        return scripts
    
    def _build_infrastructure_manifests(self) -> List[Dict[str, Any]]:
        """Build infrastructure manifest list (reused by in-memory generation)"""
        manifests = []
        
        # Dapr Dashboard ServiceAccount and RBAC
        dashboard_serviceaccount = {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace
            }
        }
        manifests.append(dashboard_serviceaccount)
        
        dashboard_clusterrole = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": {"name": "dapr-dashboard-reader"},
            "rules": [
                {"apiGroups": [""], "resources": ["pods", "services", "endpoints", "namespaces"], "verbs": ["get", "list", "watch"]},
                {"apiGroups": ["apps"], "resources": ["deployments", "replicasets"], "verbs": ["get", "list", "watch"]},
                {"apiGroups": ["dapr.io"], "resources": ["components", "configurations", "subscriptions"], "verbs": ["get", "list", "watch"]}
            ]
        }
        manifests.append(dashboard_clusterrole)
        
        dashboard_clusterrolebinding = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": f"dapr-dashboard-reader-{self.workflow_config.namespace}"},
            "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "dapr-dashboard-reader"},
            "subjects": [{"kind": "ServiceAccount", "name": "dapr-dashboard", "namespace": self.workflow_config.namespace}]
        }
        manifests.append(dashboard_clusterrolebinding)
        
        # NATS Server
        nats_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-nats-server",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-nats-server"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-nats-server"}},
                    "spec": {
                        "containers": [{
                            "name": "nats",
                            "image": "nats:2.10-alpine",
                            "ports": [
                                {"containerPort": 4222},
                                {"containerPort": 8222},
                                {"containerPort": 6222}
                            ],
                            "command": ["nats-server", "--jetstream", "--config", "/etc/nats/nats.conf"],
                            "volumeMounts": [{"name": "nats-config", "mountPath": "/etc/nats"}],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [{"name": "nats-config", "configMap": {"name": "nats-config"}}]
                    }
                }
            }
        }
        
        nats_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-nats-server",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-nats-server"},
                "ports": [
                    {"name": "client", "port": 4222, "targetPort": 4222},
                    {"name": "monitor", "port": 8222, "targetPort": 8222},
                    {"name": "cluster", "port": 6222, "targetPort": 6222}
                ]
            }
        }
        
        # Redis Server
        redis_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-redis",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-redis"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-redis"}},
                    "spec": {
                        "containers": [{
                            "name": "redis",
                            "image": "redis:7-alpine",
                            "ports": [{"containerPort": 6379}],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }]
                    }
                }
            }
        }
        
        redis_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-redis",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-redis"},
                "ports": [{"port": 6379, "targetPort": 6379}]
            }
        }
        
        # Zipkin Server
        zipkin_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-zipkin",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-zipkin"}},
                "template": {
                    "metadata": {"labels": {"app": "droq-zipkin"}},
                    "spec": {
                        "containers": [{
                            "name": "zipkin",
                            "image": "openzipkin/zipkin:latest",
                            "ports": [{"containerPort": 9411}],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }]
                    }
                }
            }
        }
        
        zipkin_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-zipkin",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-zipkin"},
                "ports": [{"port": 9411, "targetPort": 9411}]
            }
        }
        
        # Dapr Dashboard
        dapr_dashboard_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace,
                "labels": {"app": "dapr-dashboard"}
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "dapr-dashboard"}},
                "template": {
                    "metadata": {"labels": {"app": "dapr-dashboard"}},
                    "spec": {
                        "containers": [{
                            "name": "dapr-dashboard",
                            "image": "daprio/dashboard:latest",
                            "ports": [{"containerPort": 8080}],
                            "env": [
                                {"name": "KUBERNETES_NAMESPACE", "value": self.workflow_config.namespace},
                                {"name": "DAPR_CONTROLPLANE_NAMESPACE", "value": "dapr-system"}
                            ],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }],
                        "serviceAccountName": "dapr-dashboard"
                    }
                }
            }
        }
        
        dapr_dashboard_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "dapr-dashboard",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "dapr-dashboard"},
                "ports": [{
                    "port": 8080,
                    "targetPort": 8080,
                    "nodePort": 30808
                }]
            }
        }
        
        # Loki (Log Aggregation)
        loki_configmap = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "loki-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "loki.yml": """auth_enabled: false
server:
  http_listen_port: 3100
common:
  path_prefix: /loki
  storage:
    filesystem:
      chunks_directory: /loki/chunks
      rules_directory: /loki/rules
  replication_factor: 1
  ring:
    kvstore:
      store: inmemory
schema_config:
  configs:
  - from: 2020-10-24
    store: tsdb
    object_store: filesystem
    schema: v13
    index:
      prefix: index_
      period: 24h
limits_config:
  reject_old_samples: false
  reject_old_samples_max_age: 0
  max_streams_per_user: 0
  max_line_size: 256000
"""
            }
        }
        
        loki_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "loki",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "loki"}},
                "template": {
                    "metadata": {"labels": {"app": "loki"}},
                    "spec": {
                        "containers": [{
                            "name": "loki",
                            "image": "grafana/loki:latest",
                            "ports": [{"containerPort": 3100}],
                            "args": ["-config.file=/etc/loki/loki.yml", "-config.expand-env=true"],
                            "volumeMounts": [
                                {"name": "loki-config", "mountPath": "/etc/loki"},
                                {"name": "loki-storage", "mountPath": "/loki"}
                            ],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [
                            {"name": "loki-config", "configMap": {"name": "loki-config"}},
                            {"name": "loki-storage", "emptyDir": {}}
                        ]
                    }
                }
            }
        }
        
        loki_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "loki",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "loki"},
                "ports": [{
                    "port": 3100,
                    "targetPort": 3100,
                    "nodePort": 30310
                }]
            }
        }
        
        # Grafana Alloy (Modern Log Collector)
        alloy_serviceaccount = {
            "apiVersion": "v1",
            "kind": "ServiceAccount",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }
        }
        
        alloy_clusterrole = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRole",
            "metadata": {"name": "alloy"},
            "rules": [
                {
                    "apiGroups": [""],
                    "resources": ["nodes", "nodes/proxy", "services", "endpoints", "pods"],
                    "verbs": ["get", "list", "watch"]
                },
                {
                    "apiGroups": [""],
                    "resources": ["pods/log"],
                    "verbs": ["get", "list"]
                },
                {
                    "apiGroups": ["apps"],
                    "resources": ["replicasets"],
                    "verbs": ["get", "list", "watch"]
                }
            ]
        }
        
        alloy_clusterrolebinding = {
            "apiVersion": "rbac.authorization.k8s.io/v1",
            "kind": "ClusterRoleBinding",
            "metadata": {"name": "alloy"},
            "roleRef": {
                "apiGroup": "rbac.authorization.k8s.io",
                "kind": "ClusterRole",
                "name": "alloy"
            },
            "subjects": [{
                "kind": "ServiceAccount",
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            }]
        }
        
        alloy_configmap = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "alloy-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "config.river": f"""logging {{
  level = "info"
}}

loki.write "local" {{
  endpoint {{
    url = "http://loki:3100/loki/api/v1/push"
  }}
}}

discovery.kubernetes "pods" {{
  role = "pod"
  namespaces {{
    names = ["{self.workflow_config.namespace}"]
  }}
}}

loki.source.kubernetes "pods" {{
  targets = discovery.kubernetes.pods.targets
  forward_to = [loki.write.local.receiver]
}}
"""
            }
        }
        
        alloy_daemonset = {
            "apiVersion": "apps/v1",
            "kind": "DaemonSet",
            "metadata": {
                "name": "alloy",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"matchLabels": {"app": "alloy"}},
                "template": {
                    "metadata": {"labels": {"app": "alloy"}},
                    "spec": {
                        "serviceAccountName": "alloy",
                        "containers": [{
                            "name": "alloy",
                            "image": "grafana/alloy:latest",
                            "args": [
                                "run",
                                "--server.http.listen-addr=0.0.0.0:8080",
                                "--storage.path=/var/lib/alloy/data",
                                "/etc/alloy/config.river"
                            ],
                            "ports": [{"containerPort": 8080}],
                            "volumeMounts": [
                                {"name": "config", "mountPath": "/etc/alloy"},
                                {"name": "varlib", "mountPath": "/var/lib/alloy"},
                                {"name": "varlog", "mountPath": "/var/log", "readOnly": True}
                            ],
                            "resources": {
                                "requests": {"memory": "128Mi", "cpu": "100m"},
                                "limits": {"memory": "256Mi", "cpu": "200m"}
                            }
                        }],
                        "volumes": [
                            {"name": "config", "configMap": {"name": "alloy-config"}},
                            {"name": "varlib", "emptyDir": {}},
                            {"name": "varlog", "hostPath": {"path": "/var/log"}}
                        ],
                        "tolerations": [{"effect": "NoSchedule", "operator": "Exists"}]
                    }
                }
            }
        }
        
        # Grafana (Log Viewer)
        grafana_deployment = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "grafana",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "grafana"}},
                "template": {
                    "metadata": {"labels": {"app": "grafana"}},
                    "spec": {
                        "containers": [{
                            "name": "grafana",
                            "image": "grafana/grafana:latest",
                            "ports": [{"containerPort": 3000}],
                            "env": [
                                {"name": "GF_SECURITY_ADMIN_PASSWORD", "value": "admin"}
                            ],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }]
                    }
                }
            }
        }
        
        grafana_service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "grafana",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "type": "NodePort",
                "selector": {"app": "grafana"},
                "ports": [{
                    "port": 3000,
                    "targetPort": 3000,
                    "nodePort": 30140
                }]
            }
        }
        
        manifests.extend([
            dashboard_clusterrole, dashboard_clusterrolebinding,  # ServiceAccount already added above
            alloy_serviceaccount, alloy_clusterrole, alloy_clusterrolebinding,
            nats_deployment, nats_service,
            redis_deployment, redis_service,
            zipkin_deployment, zipkin_service,
            dapr_dashboard_deployment, dapr_dashboard_service,
            loki_configmap, loki_deployment, loki_service,
            alloy_configmap, alloy_daemonset,
            grafana_deployment, grafana_service
        ])
        
        return manifests
    
    def _build_nats_config_manifests(self) -> List[Dict[str, Any]]:
        """Build NATS config manifests"""
        nats_config = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "nats-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "nats.conf": f"""# NATS Configuration for {self.workflow_config.name} workflow
# Generated by Droq Workflow Builder SDK

# Server configuration
port: 4222
http_port: 8222

# JetStream configuration
jetstream {{
    store_dir: /data
}}

# Logging
log_file: "/dev/stdout"
logtime: true
debug: false
trace: false

# Monitoring
monitor_port: 8222
"""
            }
        }
        return [nats_config]
    
    def _build_source_agent_manifests(self) -> List[Dict[str, Any]]:
        """Build source agent manifests"""
        sources = [a for a in self.workflow_config.agents if a.type == 'stream-source']
        if not sources:
            return []
        
        manifests = []
        
        for i, source in enumerate(sources, 1):
            sanitized_name = self._sanitize_name(source.name)
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                            "labels": {
                                "app": f"droq-{sanitized_name}",
                                "droq.workflows/name": self.workflow_config.name,
                                "droq.agents/name": sanitized_name,
                                "droq.agents/type": source.type,
                            },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-source:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": f"/app/metadata-{sanitized_name}.json",
                                    "subPath": f"metadata-{sanitized_name}.json"
                                }],
                                "resources": source.resources or {
                                    "requests": {"memory": "128Mi", "cpu": "100m"},
                                    "limits": {"memory": "256Mi", "cpu": "200m"}
                                }
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        return manifests
    
    def _get_docker_image_from_config(self, config: Dict[str, Any]) -> Optional[str]:
        """Extract docker_image from config dict.
        
        Args:
            config: Config dictionary
            
        Returns:
            Docker image name string or None if not found
        """
        if not config or not isinstance(config, dict):
            return None
        docker_image = config.get('docker_image', '')
        if docker_image and isinstance(docker_image, str) and docker_image.strip():
            return docker_image.strip()
        return None
    
    def _get_compute_image_name(self, compute: AgentConfig) -> str:
        """Get the Docker image name for a compute agent from config.docker_image.
        
        Returns the docker_image value directly from config without any transformation.
        NO FALLBACKS, NO DEFAULTS - must exist in config.
        
        Args:
            compute: Compute agent configuration
            
        Returns:
            Docker image name as specified in config.docker_image (e.g., "droq-sum:latest")
            
        Raises:
            ValueError: If config is missing or docker_image is not found/empty
        """
        docker_image = self._get_docker_image_from_config(compute.config)
        if not docker_image:
            raise ValueError(
                f"Compute agent '{compute.name}' missing or empty docker_image in config. "
                f"Config: {compute.config if compute.config else 'None'}"
            )
        
        # Return the image name as-is from config (no transformation, no fallback)
        return docker_image
    
    def _get_orchestrator_image_name(self) -> str:
        """Get the Docker image name for the workflow orchestrator.
        
        Returns:
            Docker image name (e.g., "droq-flow-2-orchestrator:latest")
        """
        if not self.workflow_config:
            raise ValueError("Workflow not loaded. Call load_workflow() first.")
        
        # Use workflow name directly from config (no sanitization needed for Docker)
        # Docker allows hyphens, which are common in workflow names
        return f"droq-{self.workflow_config.name}-orchestrator:latest"
    
    def _build_compute_agent_manifests(self) -> List[Dict[str, Any]]:
        """Build compute agent manifests"""
        computes = [a for a in self.workflow_config.agents if a.type == 'compute']
        if not computes:
            return []
        
        manifests = []
        
        for i, compute in enumerate(computes, 1):
            sanitized_name = self._sanitize_name(compute.name)
            # Get image name directly from config.docker_image (no fallbacks, no defaults)
            self.logger.debug(f"[_build_compute_agent_manifests] Processing compute: name={compute.name}, config={compute.config}")
            try:
                image_name = self._get_compute_image_name(compute)
                self.logger.info(f"[_build_compute_agent_manifests] Extracted image_name: '{image_name}' for compute agent '{compute.name}'")
                if not image_name:
                    raise ValueError(f"Compute agent '{compute.name}' docker_image is empty")
            except (ValueError, AttributeError, KeyError) as e:
                error_msg = (
                    f"Failed to get docker_image for compute agent '{compute.name}': {e}. "
                    f"Config: {compute.config if compute.config else 'None'}"
                )
                self.logger.error(f"[_build_compute_agent_manifests] {error_msg}")
                raise ValueError(error_msg) from e
            
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                            "labels": {
                                "app": f"droq-{sanitized_name}",
                                "droq.workflows/name": self.workflow_config.name,
                                "droq.agents/name": sanitized_name,
                                "droq.agents/type": compute.type,
                            },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": image_name,
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": compute.resources or {
                                    "requests": {"memory": "256Mi", "cpu": "200m"},
                                    "limits": {"memory": "512Mi", "cpu": "500m"}
                                }
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        return manifests
    
    def _build_sink_agent_manifests(self) -> List[Dict[str, Any]]:
        """Build sink agent manifests"""
        sinks = [a for a in self.workflow_config.agents if a.type == 'stream-sink']
        if not sinks:
            return []
        
        manifests = []
        
        for i, sink in enumerate(sinks, 1):
            sanitized_name = self._sanitize_name(sink.name)
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                            "labels": {
                                "app": f"droq-{sanitized_name}",
                                "droq.workflows/name": self.workflow_config.name,
                                "droq.agents/name": sanitized_name,
                                "droq.agents/type": sink.type,
                            },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-sink:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": sink.resources or {
                                    "requests": {"memory": "128Mi", "cpu": "100m"},
                                    "limits": {"memory": "256Mi", "cpu": "200m"}
                                }
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        return manifests
    
    def _build_operator_agent_manifests(self) -> List[Dict[str, Any]]:
        """Build operator agent manifests"""
        operators = [a for a in self.workflow_config.agents if a.type in ['condition', 'merge', 'split']]
        if not operators:
            return []
        
        manifests = []
        
        for i, operator in enumerate(operators, 1):
            sanitized_name = self._sanitize_name(operator.name)
            deployment = {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace,
                    "labels": {"app": f"droq-{sanitized_name}"}
                },
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app": f"droq-{sanitized_name}"}},
                    "template": {
                        "metadata": {
                            "labels": {
                                "app": f"droq-{sanitized_name}",
                                "droq.workflows/name": self.workflow_config.name,
                                "droq.agents/name": sanitized_name,
                                "droq.agents/type": operator.type,
                            },
                            "annotations": {
                                "dapr.io/enabled": "true",
                                "dapr.io/app-id": f"droq-{sanitized_name}",
                                "dapr.io/app-port": "0",
                                "dapr.io/config": "dapr-config",
                                "dapr.io/log-level": "info"
                            }
                        },
                        "spec": {
                            "containers": [{
                                "name": sanitized_name,
                                "image": "droq-operators:latest",
                                "imagePullPolicy": "Never",
                                "ports": [{"containerPort": 8000 + i}],
                                "env": [
                                    {"name": "DAPR_APP_ID", "value": f"droq-{sanitized_name}"},
                                    {"name": "DAPR_APP_PORT", "value": str(8000 + i)},
                                    {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"},
                                    {"name": "OPERATOR_TYPE", "value": operator.type}
                                ],
                                "volumeMounts": [{
                                    "name": f"{sanitized_name}-metadata",
                                    "mountPath": "/app/metadata.json",
                                    "subPath": "metadata.json"
                                }],
                                "resources": operator.resources or {
                                    "requests": {"memory": "128Mi", "cpu": "100m"},
                                    "limits": {"memory": "256Mi", "cpu": "200m"}
                                }
                            }],
                            "volumes": [{
                                "name": f"{sanitized_name}-metadata",
                                "configMap": {"name": f"{sanitized_name}-metadata"}
                            }]
                        }
                    }
                }
            }
            
            service = {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {
                    "name": f"droq-{sanitized_name}",
                    "namespace": self.workflow_config.namespace
                },
                "spec": {
                    "selector": {"app": f"droq-{sanitized_name}"},
                    "ports": [{"port": 8000 + i, "targetPort": 8000 + i}]
                }
            }
            
            manifests.extend([deployment, service])
        
        return manifests
    
    def _build_orchestrator_manifests(self) -> List[Dict[str, Any]]:
        """Build orchestrator manifests"""
        # Get workflow YAML content
        try:
            if self.yaml_content:
                workflow_yaml_content = self.yaml_content
            elif self.flow_file:
                with open(self.flow_file, 'r') as f:
                    workflow_yaml_content = f.read()
            else:
                workflow_yaml_content = ""
        except Exception:
            workflow_yaml_content = ""
        
        workflow_config_cm = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": f"{self.workflow_config.name}-config",
                "namespace": self.workflow_config.namespace
            },
            "data": {
                "workflow": workflow_yaml_content
            }
        }
        
        orchestrator = {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": "droq-workflow-orchestrator",
                "namespace": self.workflow_config.namespace,
                "labels": {"app": "droq-workflow-orchestrator"}
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": {"app": "droq-workflow-orchestrator"}},
                "template": {
                    "metadata": {
                        "labels": {"app": "droq-workflow-orchestrator"},
                        "annotations": {
                            "dapr.io/enabled": "true",
                            "dapr.io/app-id": "droq-workflow-orchestrator",
                            "dapr.io/app-port": "8000",
                            "dapr.io/config": "dapr-config",
                            "dapr.io/log-level": "info",
                            "dapr.io/enable-app-health-check": "true",
                            "dapr.io/app-health-check-path": "/healthz",
                            "dapr.io/app-health-probe-interval-seconds": "5",
                            "dapr.io/app-health-probe-timeout-seconds": "2",
                            "dapr.io/app-health-threshold": "3"
                        }
                    },
                    "spec": {
                        "containers": [{
                            "name": "workflow-orchestrator",
                            "image": self._get_orchestrator_image_name(),
                            "imagePullPolicy": "Never",
                            "command": ["python", "-m", "sdk.orchestrator"],
                            "ports": [{"containerPort": 8000}],
                            "env": [
                                {"name": "DAPR_APP_ID", "value": "droq-workflow-orchestrator"},
                                {"name": "DAPR_APP_PORT", "value": "8000"},
                                {"name": "NATS_URL", "value": "nats://droq-nats-server:4222"},
                                {"name": "FLOW_YAML_DIR", "value": "/app/workflow"}
                            ],
                            "volumeMounts": [{
                                "name": "workflow-config",
                                "mountPath": "/app/workflow"
                            }],
                            "resources": {
                                "requests": {"memory": "256Mi", "cpu": "200m"},
                                "limits": {"memory": "512Mi", "cpu": "500m"}
                            }
                        }],
                        "volumes": [{
                            "name": "workflow-config",
                            "configMap": {"name": f"{self.workflow_config.name}-config"}
                        }]
                    }
                }
            }
        }
        
        service = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": "droq-workflow-orchestrator",
                "namespace": self.workflow_config.namespace
            },
            "spec": {
                "selector": {"app": "droq-workflow-orchestrator"},
                "ports": [{"port": 8000}]
            }
        }
        
        return [workflow_config_cm, orchestrator, service]
    
    def _build_dapr_components_content(self) -> str:
        """Build Dapr components YAML content as string"""
        return f"""apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: jetstream-pubsub
  namespace: {self.workflow_config.namespace}
spec:
  type: pubsub.jetstream
  version: v1
  metadata:
    - name: natsURL
      value: "nats://droq-nats-server:4222"
---
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: redis-state
  namespace: {self.workflow_config.namespace}
spec:
  type: state.redis
  version: v1
  metadata:
    - name: redisHost
      value: "droq-redis:6379"
"""
    
    def _build_metadata_configmaps(self) -> List[Dict[str, Any]]:
        """Build metadata ConfigMaps for all agents (in-memory version)"""
        manifests = []
        
        for agent in self.workflow_config.agents:
            metadata = self._create_agent_metadata(agent)
            
            # Determine ConfigMap name based on agent type and name
            sanitized_name = self._sanitize_name(agent.name)
            if agent.type == 'stream-source':
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = f"metadata-{sanitized_name}.json"
            elif agent.type == 'stream-sink':
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            elif agent.type in ['condition', 'merge', 'split']:
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            else:
                configmap_name = f"{sanitized_name}-metadata"
                metadata_key = "metadata.json"
            
            configmap = {
                "apiVersion": "v1",
                "kind": "ConfigMap",
                "metadata": {
                    "name": configmap_name,
                    "namespace": self.workflow_config.namespace
                },
                "data": {
                    metadata_key: json.dumps(metadata, indent=2)
                }
            }
            
            manifests.append(configmap)
        
        return manifests
    
    def _build_build_script_content(self) -> str:
        """Build build script content"""
        script = f"""#!/bin/bash
# Build script for {self.workflow_config.name} workflow

echo "🐳 Building Docker Images for {self.workflow_config.name} Workflow..."

# Build source agents
"""
        
        sources = [a for a in self.workflow_config.agents if a.type == 'stream-source']
        for source in sources:
            sanitized_name = self._sanitize_name(source.name)
            source_path = source.source_code.get('path', '') if source.source_code else ''
            dockerfile = source.source_code.get('docker', {}).get('dockerfile', '') if source.source_code else ''
            if dockerfile:
                script += f"""
if docker image inspect droq-source:latest >/dev/null 2>&1; then
    echo "✓ droq-source:latest already exists, skipping build"
else
echo "📡 Building {source.name} agent image..."
    docker build --no-cache -t droq-source:latest -f {dockerfile} {source_path or '.'}
fi
"""
        
        computes = [a for a in self.workflow_config.agents if a.type == 'compute']
        for compute in computes:
            image_name = self._get_compute_image_name(compute)
            source_path = compute.source_code.get('path', '') if compute.source_code else ''
            dockerfile = compute.source_code.get('docker', {}).get('dockerfile', '') if compute.source_code else ''
            if dockerfile:
                script += f"""
if docker image inspect {image_name} >/dev/null 2>&1; then
    echo "✓ {image_name} already exists, skipping build"
else
echo "🧮 Building {compute.name} agent image..."
    docker build --no-cache -t {image_name} -f {dockerfile} {source_path or '.'}
fi
"""
        
        sinks = [a for a in self.workflow_config.agents if a.type == 'stream-sink']
        for sink in sinks:
            sanitized_name = self._sanitize_name(sink.name)
            source_path = sink.source_code.get('path', '') if sink.source_code else ''
            dockerfile = sink.source_code.get('docker', {}).get('dockerfile', '') if sink.source_code else ''
            if dockerfile:
                script += f"""
if docker image inspect droq-sink:latest >/dev/null 2>&1; then
    echo "✓ droq-sink:latest already exists, skipping build"
else
echo "📤 Building {sink.name} agent image..."
    docker build --no-cache -t droq-sink:latest -f {dockerfile} {source_path or '.'}
fi
"""
        
        script += f"""
if docker image inspect droq-operators:latest >/dev/null 2>&1; then
    echo "✓ droq-operators:latest already exists, skipping build"
else
echo "⚙️ Building operators image..."
    docker build --no-cache -t droq-operators:latest -f sdk/operators/Dockerfile sdk/operators
fi

if docker image inspect {self._get_orchestrator_image_name()} >/dev/null 2>&1; then
    echo "✓ {self._get_orchestrator_image_name()} already exists, skipping build"
else
echo "🎯 Building workflow orchestrator image..."
    docker build --no-cache -t {self._get_orchestrator_image_name()} -f docker/Dockerfile.workflow-orchestrator .
fi

echo "✅ All Docker images built successfully!"
"""
        
        return script
    
    def _build_deploy_script_content(self) -> str:
        """Build deploy script content"""
        orchestrator_image = self._get_orchestrator_image_name()
        script = f"""#!/bin/bash
# Deploy script for {self.workflow_config.name} workflow

echo "🚀 Deploying {self.workflow_config.name} Workflow to Kubernetes..."

# Ensure required images exist before deploying
echo "🔍 Checking required Docker images..."

# Check and wait for orchestrator image
if ! docker image inspect {orchestrator_image} >/dev/null 2>&1; then
    echo "⚠️  Orchestrator image {orchestrator_image} not found. Building it now..."
    # Try to find and run build script
    SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" &> /dev/null && pwd)"
    if [ -f "$SCRIPT_DIR/build.sh" ]; then
        echo "📦 Running build script to create missing images..."
        bash "$SCRIPT_DIR/build.sh"
    else
        echo "❌ Build script not found at $SCRIPT_DIR/build.sh"
        echo "   Please run build.sh first or ensure images are built manually"
        exit 1
    fi
    
    # Wait for orchestrator image to be available (with timeout)
    echo "⏳ Waiting for orchestrator image to be built..."
    MAX_WAIT=300  # 5 minutes
    ELAPSED=0
    while ! docker image inspect {orchestrator_image} >/dev/null 2>&1; do
        if [ $ELAPSED -ge $MAX_WAIT ]; then
            echo "❌ Timeout waiting for orchestrator image {orchestrator_image}"
            exit 1
        fi
        sleep 2
        ELAPSED=$((ELAPSED + 2))
        echo "   Still waiting... ($ELAPSED/$MAX_WAIT seconds)"
    done
    echo "✅ Orchestrator image {orchestrator_image} is now available"
fi

# Check common agent images
for img in droq-source:latest droq-sink:latest droq-operators:latest; do
    if ! docker image inspect "$img" >/dev/null 2>&1; then
        echo "⚠️  Image $img not found. Please ensure all images are built before deploying."
    fi
done

# Apply manifests
echo "📋 Applying Kubernetes manifests..."
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/infrastructure.yaml
kubectl apply -f k8s/source-agents.yaml
kubectl apply -f k8s/compute-agents.yaml
kubectl apply -f k8s/sink-agents.yaml
kubectl apply -f k8s/operator-agents.yaml
kubectl apply -f k8s/workflow-orchestrator.yaml

echo "✅ {self.workflow_config.name} workflow deployed successfully!"
"""
        return script
    
    def _build_stream_init_script_content(self) -> str:
        """Build stream init script content"""
        return f"""#!/usr/bin/env python3
\"\"\"
Script to initialize NATS streams for the {self.workflow_config.name} workflow
Generated by Droq Workflow Builder SDK
\"\"\"
import asyncio
import nats
import os
import sys

async def main():
    # Connect to NATS
    try:
        nc = await nats.connect("nats://droq-nats-server:4222")
        js = nc.jetstream()
        
        # Define all streams needed for the workflow
        streams = [
            {{
                "name": "WORKFLOW_{self.workflow_config.name}",
                "subjects": ["streams.droq.{self.workflow_config.name}.local.public.*"],
                "retention": "workqueue",
                "storage": "memory",
                "replicas": 1,
                "max_age": 3600,  # 1 hour
                "max_msgs": 10000,
                "max_bytes": 1024 * 1024,  # 1MB
                "discard": "old"
            }}
        ]
        
        print("🚀 Initializing NATS streams for {self.workflow_config.name} workflow...")
        
        for stream_config in streams:
            try:
                # Check if stream already exists
                try:
                    stream_info = await js.stream_info(stream_config["name"])
                    print(f"✅ Stream {{stream_config['name']}} already exists")
                except nats.js.errors.NotFoundError:
                    # Create the stream
                    await js.add_stream(**stream_config)
                    print(f"✅ Created stream: {{stream_config['name']}}")
                    
            except Exception as e:
                print(f"❌ Error creating stream {{stream_config['name']}}: {{e}}")
        
        print("🎉 Stream initialization complete!")
        await nc.close()
        
    except Exception as e:
        print(f"❌ Failed to connect to NATS: {{e}}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
"""
    
    def _build_monitoring_script_content(self) -> str:
        """Build monitoring script content"""
        namespace = self.workflow_config.namespace
        script = f"""#!/bin/bash
# Monitoring script for {self.workflow_config.name} workflow
# Generated by Droq Workflow Builder SDK

NAMESPACE="{namespace}"

echo "🔍 Monitoring {self.workflow_config.name} Workflow"
echo "================================================"

# Check pod status
echo "📊 Pod Status:"
kubectl get pods -n $NAMESPACE

echo ""
echo "🔗 Services:"
kubectl get svc -n $NAMESPACE

echo ""
echo "📋 ConfigMaps:"
kubectl get configmap -n $NAMESPACE

echo ""
echo "🌐 Dapr Components:"
kubectl get component -n $NAMESPACE

echo ""
echo "⚙️ Dapr Configuration:"
kubectl get configuration -n $NAMESPACE

echo ""
echo "📈 NATS Stream Info:"
kubectl run nats-monitor --image=curlimages/curl --rm --restart=Never -n $NAMESPACE -- curl -s http://droq-nats-server:8222/jsz | jq '.' || echo "NATS monitoring not available"

echo ""
echo "🎯 Agent Logs (last 5 lines each):"
"""
        
        # Add agent log checking for each agent
        for agent in self.workflow_config.agents:
            sanitized_name = self._sanitize_name(agent.name)
            script += f"""
echo "--- {agent.name} ({agent.type}) ---"
kubectl logs -n $NAMESPACE deployment/droq-{sanitized_name} --tail=5 2>/dev/null || echo "No logs available"
"""
        
        return script
    
    def _build_workflow_management_script_content(self) -> str:
        """Build workflow management script content"""
        namespace = self.workflow_config.namespace
        workflow_name = self.workflow_config.name
        
        return f"""#!/bin/bash
# Workflow management script for {workflow_name}
# Generated by Droq Workflow Builder SDK

WORKFLOW_NAME="{workflow_name}"
NAMESPACE="{namespace}"

# Determine script dir for pid storage
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" &> /dev/null && pwd)"
PF_DIR="$SCRIPT_DIR/.pf"
K8S_DIR="$SCRIPT_DIR/../k8s"

case "$1" in
    "start")
        echo "🚀 Starting {workflow_name} workflow..."
        echo "✅ Using namespace: $NAMESPACE"
        echo "📁 K8s directory: $K8S_DIR"
        kubectl apply -f $K8S_DIR/ || echo "⚠️  Failed to apply manifests"
        ;;
    "stop")
        echo "🛑 Stopping {workflow_name} workflow..."
        kubectl scale deployment --all --replicas=0 -n $NAMESPACE || echo "⚠️  Failed to scale down"
        ;;
    "status")
        echo "📊 Status for {workflow_name} workflow:"
        kubectl get pods -n $NAMESPACE
        kubectl get svc -n $NAMESPACE
        ;;
    "clean")
        echo "🧹 Cleaning up {workflow_name} workflow..."
        kubectl delete namespace $NAMESPACE || echo "⚠️  Namespace already deleted"
        ;;
    *)
        echo "Usage: $0 {{start|stop|status|clean}}"
        echo "  start  - Deploy workflow to Kubernetes"
        echo "  stop   - Scale down all deployments"
        echo "  status - Show workflow status"
        echo "  clean  - Delete namespace and all resources"
        exit 1
        ;;
esac
"""
    
    def _generate_scripts(self, scripts_dir: Path):
        """Generate build and deployment scripts"""
        # Generate build script
        build_script = f"""#!/bin/bash
# Build script for {self.workflow_config.name} workflow

echo "🐳 Building Docker Images for {self.workflow_config.name} Workflow..."

# Build source agents
"""
        
        sources = [a for a in self.workflow_config.agents if a.type == 'stream-source']
        for source in sources:
            sanitized_name = self._sanitize_name(source.name)
            build_script += f"""
if docker image inspect droq-source:latest >/dev/null 2>&1; then
    echo "✓ droq-source:latest already exists, skipping build"
else
echo "📡 Building {source.name} agent image..."
    docker build --no-cache -t droq-source:latest -f {source.source_code['docker']['dockerfile']} .
fi
"""
        
        computes = [a for a in self.workflow_config.agents if a.type == 'compute']
        for compute in computes:
            image_name = self._get_compute_image_name(compute)
            build_script += f"""
if docker image inspect {image_name} >/dev/null 2>&1; then
    echo "✓ {image_name} already exists, skipping build"
else
echo "🧮 Building {compute.name} agent image..."
    docker build --no-cache -t {image_name} -f {compute.source_code['docker']['dockerfile']} .
fi
"""
        
        sinks = [a for a in self.workflow_config.agents if a.type == 'stream-sink']
        for sink in sinks:
            sanitized_name = self._sanitize_name(sink.name)
            build_script += f"""
if docker image inspect droq-sink:latest >/dev/null 2>&1; then
    echo "✓ droq-sink:latest already exists, skipping build"
else
echo "📤 Building {sink.name} agent image..."
    docker build --no-cache -t droq-sink:latest -f {sink.source_code['docker']['dockerfile']} .
fi
"""
        
        build_script += f"""
if docker image inspect droq-operators:latest >/dev/null 2>&1; then
    echo "✓ droq-operators:latest already exists, skipping build"
else
echo "⚙️ Building operators image..."
    docker build --no-cache -t droq-operators:latest -f sdk/operators/Dockerfile .
fi

if docker image inspect {self._get_orchestrator_image_name()} >/dev/null 2>&1; then
    echo "✓ {self._get_orchestrator_image_name()} already exists, skipping build"
else
echo "🎯 Building workflow orchestrator image..."
    docker build --no-cache -t {self._get_orchestrator_image_name()} -f docker/Dockerfile.workflow-orchestrator .
fi

echo "✅ All Docker images built successfully!"
"""
        
        with open(scripts_dir / "build.sh", 'w') as f:
            f.write(build_script)
        
        # Generate deploy script
        deploy_script = f"""#!/bin/bash
# Deploy script for {self.workflow_config.name} workflow

echo "🚀 Deploying {self.workflow_config.name} Workflow to Kubernetes..."

# Apply manifests
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/infrastructure.yaml
kubectl apply -f k8s/source-agents.yaml
kubectl apply -f k8s/compute-agents.yaml
kubectl apply -f k8s/sink-agents.yaml
kubectl apply -f k8s/operator-agents.yaml
kubectl apply -f k8s/workflow-orchestrator.yaml

echo "✅ {self.workflow_config.name} workflow deployed successfully!"
"""
        
        with open(scripts_dir / "deploy.sh", 'w') as f:
            f.write(deploy_script)
        
        # Make scripts executable
        os.chmod(scripts_dir / "build.sh", 0o755)
        os.chmod(scripts_dir / "deploy.sh", 0o755)
    
    def _generate_workflow_scripts(self, scripts_dir: Path):
        """Generate additional workflow-specific scripts"""
        # Generate stream initialization script
        self._generate_stream_init_script(scripts_dir)
        
        # Generate monitoring script
        self._generate_monitoring_script(scripts_dir)
        
        # Generate workflow management script
        self._generate_workflow_management_script(scripts_dir)
    
    def _generate_stream_init_script(self, scripts_dir: Path):
        """Generate NATS stream initialization script"""
        stream_init_script = f"""#!/usr/bin/env python3
\"\"\"
Script to initialize NATS streams for the {self.workflow_config.name} workflow
Generated by Droq Workflow Builder SDK
\"\"\"
import asyncio
import nats
import os
import sys

async def main():
    # Connect to NATS
    try:
        nc = await nats.connect("nats://droq-nats-server:4222")
        js = nc.jetstream()
        
        # Define all streams needed for the workflow
        streams = [
            {{
                "name": "WORKFLOW_{self.workflow_config.name}",
                "subjects": ["streams.droq.{self.workflow_config.name}.local.public.*"],
                "retention": "workqueue",
                "storage": "memory",
                "replicas": 1,
                "max_age": 3600,  # 1 hour
                "max_msgs": 10000,
                "max_bytes": 1024 * 1024,  # 1MB
                "discard": "old"
            }}
        ]
        
        print("🚀 Initializing NATS streams for {self.workflow_config.name} workflow...")
        
        for stream_config in streams:
            try:
                # Check if stream already exists
                try:
                    stream_info = await js.stream_info(stream_config["name"])
                    print(f"✅ Stream {{stream_config['name']}} already exists")
                except nats.js.errors.NotFoundError:
                    # Create the stream
                    await js.add_stream(**stream_config)
                    print(f"✅ Created stream: {{stream_config['name']}}")
                    
            except Exception as e:
                print(f"❌ Error creating stream {{stream_config['name']}}: {{e}}")
        
        print("🎉 Stream initialization complete!")
        await nc.close()
        
    except Exception as e:
        print(f"❌ Failed to connect to NATS: {{e}}")
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
"""
        
        with open(scripts_dir / "init-streams.py", 'w') as f:
            f.write(stream_init_script)
        os.chmod(scripts_dir / "init-streams.py", 0o755)
    
    def _generate_monitoring_script(self, scripts_dir: Path):
        """Generate monitoring script for the workflow"""
        monitoring_script = f"""#!/bin/bash
# Monitoring script for {self.workflow_config.name} workflow
# Generated by Droq Workflow Builder SDK

echo "🔍 Monitoring {self.workflow_config.name} Workflow"
echo "================================================"

# Check pod status
echo "📊 Pod Status:"
kubectl get pods -n $NAMESPACE

echo ""
echo "🔗 Services:"
kubectl get svc -n $NAMESPACE

echo ""
echo "📋 ConfigMaps:"
kubectl get configmap -n $NAMESPACE

echo ""
echo "🌐 Dapr Components:"
kubectl get component -n $NAMESPACE

echo ""
echo "⚙️ Dapr Configuration:"
kubectl get configuration -n $NAMESPACE

echo ""
echo "📈 NATS Stream Info:"
kubectl run nats-monitor --image=curlimages/curl --rm --restart=Never -n $NAMESPACE -- curl -s http://droq-nats-server:8222/jsz | jq '.'

echo ""
echo "🎯 Agent Logs (last 5 lines each):"
"""
        
        # Add agent log checking for each agent
        for agent in self.workflow_config.agents:
            sanitized_name = self._sanitize_name(agent.name)
            monitoring_script += f"""
echo "--- {agent.name} ({agent.type}) ---"
kubectl logs -n $NAMESPACE deployment/droq-{sanitized_name} --tail=5 2>/dev/null || echo "No logs available"
"""
        
        with open(scripts_dir / "monitor.sh", 'w') as f:
            f.write(monitoring_script)
        os.chmod(scripts_dir / "monitor.sh", 0o755)
    
    def _generate_workflow_management_script(self, scripts_dir: Path):
        """Generate workflow management script"""
        # Use generated namespace from workflow config
        ns_line = f"NAMESPACE=\"{self.workflow_config.namespace}\""
        # Precompute compute images for kind load
        compute_images = []
        try:
            for a in self.workflow_config.agents:
                if a.type == 'compute':
                    image_name = self._get_compute_image_name(a)
                    compute_images.append(image_name)
        except Exception:
            compute_images = []
        compute_kind_load_snippet = "".join([f"            kind load docker-image {img} --name \"$CL\" || true\n" for img in compute_images])
        management_script = f"""#!/bin/bash
# Workflow management script for {self.workflow_config.name}
# Generated by Droq Workflow Builder SDK

WORKFLOW_NAME="{self.workflow_config.name}"
# Namespace: allow override via env var, default to workflow-scoped
{ns_line}

# Determine script dir for pid storage
SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" &> /dev/null && pwd)"
PF_DIR="$SCRIPT_DIR/.pf"

case "$1" in
    "start")
        echo "🚀 Starting {self.workflow_config.name} workflow..."
        
        # Check kubectl connectivity and fix context if needed
        echo "🔍 Checking Kubernetes connectivity..."
        if ! kubectl cluster-info &>/dev/null; then
            echo "⚠️  Current kubectl context is not accessible. Trying to find available cluster..."
            # Try docker-desktop first (most common)
            if kubectl --context=docker-desktop cluster-info &>/dev/null 2>&1; then
                echo "✅ Switching to docker-desktop context..."
                kubectl config use-context docker-desktop
            # Try other kind clusters
            elif command -v kind >/dev/null 2>&1; then
                KIND_CLUSTERS=$(kind get clusters 2>/dev/null || echo "")
                if [ -n "$KIND_CLUSTERS" ]; then
                    FIRST_CLUSTER=$(echo "$KIND_CLUSTERS" | head -n1)
                    KIND_CONTEXT="kind-$FIRST_CLUSTER"
                    if kubectl --context="$KIND_CONTEXT" cluster-info &>/dev/null 2>&1; then
                        echo "✅ Switching to kind cluster context: $KIND_CONTEXT"
                        kubectl config use-context "$KIND_CONTEXT"
                    fi
                fi
            fi
            
            # Final check - if still can't connect, error out
            if ! kubectl cluster-info &>/dev/null 2>&1; then
                echo "❌ ERROR: Cannot connect to any Kubernetes cluster!" >&2
                echo "   Available contexts:" >&2
                kubectl config get-contexts >&2
                echo "" >&2
                echo "   Please:" >&2
                echo "   1. Ensure Docker Desktop is running (for docker-desktop context), OR" >&2
                echo "   2. Create a kind cluster: kind create cluster --name droq-workflow" >&2
                echo "   3. Or switch to a valid context: kubectl config use-context <context-name>" >&2
                exit 1
            fi
        fi
        echo "✅ Kubernetes cluster is accessible"
        
        echo "🐳 Ensuring orchestrator image exists locally..."
        # Check if orchestrator image already exists
        if docker image inspect {self._get_orchestrator_image_name()} >/dev/null 2>&1; then
          echo "✓ Orchestrator image {self._get_orchestrator_image_name()} already exists, skipping build"
        else
          # Build orchestrator image with the expected tag from the repo root
          # scripts dir => artifacts/<wf>/scripts; go three levels up to repo root
          REPO_ROOT="$(cd -- "$(dirname -- "$0")"/../../.. && pwd)"
          SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" &> /dev/null && pwd)"
          echo "📁 Orchestrator build context: $REPO_ROOT"
          # Use buildx --load to ensure the image is available to the node runtime
          docker buildx create --use >/dev/null 2>&1 || true
          docker buildx build --load -t {self._get_orchestrator_image_name()} -f "$REPO_ROOT/docker/Dockerfile.workflow-orchestrator" "$REPO_ROOT"
          # Verify image exists locally; fail fast if not
          if ! docker image inspect {self._get_orchestrator_image_name()} >/dev/null 2>&1; then
            echo "❌ Orchestrator image {self._get_orchestrator_image_name()} not found locally after build" >&2
            exit 1
          fi
        fi
        # Load the image into kind clusters (so nodes can pull it without a registry)
        if command -v kind >/dev/null 2>&1; then
          echo "🐳 Detected kind. Loading orchestrator image into kind clusters..."
          for CL in $(kind get clusters 2>/dev/null); do
            echo "➡️  Loading image into kind cluster: $CL"
            kind load docker-image {self._get_orchestrator_image_name()} --name "$CL" || true
          done
        fi

        echo "🛠️ Building agent images..."
        bash "$SCRIPT_DIR/build.sh"

        # Load common agent images into kind clusters
        if command -v kind >/dev/null 2>&1; then
          for CL in $(kind get clusters 2>/dev/null); do
            echo "➡️  Loading agent images into kind cluster: $CL"
            for IMG in droq-source:latest droq-sink:latest droq-operators:latest; do
              kind load docker-image "$IMG" --name "$CL" || true
            done
          done
        fi

        # Load compute images (one per compute) into kind clusters
        if command -v kind >/dev/null 2>&1; then
          for CL in $(kind get clusters 2>/dev/null); do
{compute_kind_load_snippet}          done
        fi
        # Check if Dapr is installed, install if not
        if ! kubectl get namespace dapr-system >/dev/null 2>&1; then
          echo "📦 Dapr not found. Installing Dapr..."
          if command -v dapr >/dev/null 2>&1; then
            dapr init -k --runtime-version 1.13.0 || dapr init -k || echo "⚠️  Failed to install Dapr via CLI"
          else
            echo "⚠️  Dapr CLI not found. Please install Dapr manually: https://docs.dapr.io/getting-started/install-dapr-cli/"
            echo "   Or use Helm: helm repo add dapr https://dapr.github.io/helm-charts/ && helm upgrade --install dapr dapr/dapr --namespace dapr-system --create-namespace"
          fi
          echo "⏳ Waiting for Dapr sidecar injector to be ready..."
          for i in {{1..60}}; do
            if kubectl get pods -n dapr-system -l app=dapr-sidecar-injector --field-selector=status.phase=Running 2>/dev/null | grep -q Running; then
              echo "✅ Dapr sidecar injector is ready"
              break
            fi
            sleep 2
          done
        fi
        
        # Create namespace first (idempotent) and wait until it's ready
        kubectl get namespace $NAMESPACE >/dev/null 2>&1 || kubectl create namespace $NAMESPACE || true
        # Ensure namespace has Dapr injection label (required for sidecar injection)
        kubectl label namespace $NAMESPACE dapr.io/enabled=true --overwrite 2>/dev/null || true
        echo "⏳ Waiting for namespace $NAMESPACE to be Active..."
        for i in {{1..60}}; do
          PHASE=$(kubectl get ns $NAMESPACE -o jsonpath='{{.status.phase}}' 2>/dev/null || echo "Pending")
          if [ "$PHASE" = "Active" ]; then echo "✅ Namespace $NAMESPACE is Active"; break; fi
          sleep 2
        done
        # Locate repo root and k8s directory
        # Use generated manifests under artifacts workflow directory
        K8S_DIR="$SCRIPT_DIR/../k8s"
        kubectl apply -f $K8S_DIR/dapr-config.yaml
        kubectl apply -f $K8S_DIR/nats-config.yaml
        kubectl apply -f $K8S_DIR/infrastructure.yaml
        kubectl apply -f $K8S_DIR/dapr-components.yaml
        # Nuke any stale orchestrator resources to clear old imagePullPolicy/RS
        kubectl delete deploy -n $NAMESPACE droq-workflow-orchestrator --ignore-not-found
        kubectl delete rs -n $NAMESPACE -l app=droq-workflow-orchestrator --ignore-not-found
        kubectl delete pod -n $NAMESPACE -l app=droq-workflow-orchestrator --ignore-not-found
        # Apply orchestrator deployment and wait for rollout
        kubectl apply -f $K8S_DIR/workflow-orchestrator.yaml
        echo "⏳ Waiting for orchestrator rollout..."
        if ! kubectl rollout status -n $NAMESPACE deploy/droq-workflow-orchestrator --timeout=180s; then
          echo "❌ Orchestrator failed to roll out. Showing describe and recent events:"
          kubectl describe -n $NAMESPACE deploy/droq-workflow-orchestrator || true
          P=$(kubectl get pods -n $NAMESPACE -l app=droq-workflow-orchestrator -o jsonpath='{{.items[0].metadata.name}}' 2>/dev/null || echo "")
          if [ -n "$P" ]; then
            kubectl describe -n $NAMESPACE pod "$P" | tail -n 200 || true
          fi
        fi
        
        echo "⏳ Waiting for NATS to become ready..."
        kubectl rollout status -n $NAMESPACE deployment/droq-nats-server --timeout=180s || true

        echo "🌊 Initializing NATS streams inside the cluster..."
        kubectl delete pod stream-init -n $NAMESPACE --ignore-not-found
        kubectl run stream-init -n $NAMESPACE --image=python:3.12-alpine --restart=Never -- /bin/sh -c "pip install --no-cache-dir nats-py >/dev/null 2>&1 && python - <<'PY'
import asyncio
import nats

WORKFLOW = "{self.workflow_config.name}"
SUBJECT_PREFIX = "streams.droq.{self.workflow_config.name}.local.public."
STREAM_NAME = "WORKFLOW_{self.workflow_config.name}"

async def main():
    try:
        nc = await nats.connect('nats://droq-nats-server:4222')
        js = nc.jetstream()
        subjects = [SUBJECT_PREFIX + '*>']
        async def ensure(name, subs):
            try:
                await js.stream_info(name)
                print('✅ Stream ' + name + ' already exists')
            except Exception:
                await js.add_stream(name=name, subjects=subs)
                print('✅ Created stream: ' + name + ' with subjects ' + str(subs))

        # Ensure only current workflow stream exists (no hardcoded legacy names)
        await ensure(STREAM_NAME, subjects)
        await nc.close()
    except Exception as e:
        print('❌ Failed to init streams: ' + str(e))
        raise

asyncio.run(main())
PY"
        # Show init logs and cleanup
        kubectl logs -n $NAMESPACE pod/stream-init --tail=200 2>/dev/null || true
        kubectl delete pod stream-init -n $NAMESPACE --ignore-not-found

        # Now apply metadata and agent manifests
        kubectl apply -f $K8S_DIR/metadata-configmaps.yaml
        kubectl apply -f $K8S_DIR/source-agents.yaml
        kubectl apply -f $K8S_DIR/compute-agents.yaml
        kubectl apply -f $K8S_DIR/operator-agents.yaml
        kubectl apply -f $K8S_DIR/sink-agents.yaml
        echo "✅ Workflow started!"
        echo ""
        # Start port-forwards in background if not running
        mkdir -p "$PF_DIR"
        # Dapr Dashboard → localhost:8080
        if [ ! -f "$PF_DIR/dapr-dashboard.pid" ] || ! kill -0 $(cat "$PF_DIR/dapr-dashboard.pid") 2>/dev/null; then
          (nohup kubectl -n $NAMESPACE port-forward svc/dapr-dashboard 8080:8080 >/dev/null 2>&1 & echo $! > "$PF_DIR/dapr-dashboard.pid") || true
        fi
        # Grafana → localhost:3000
        if [ ! -f "$PF_DIR/grafana.pid" ] || ! kill -0 $(cat "$PF_DIR/grafana.pid") 2>/dev/null; then
          (nohup kubectl -n $NAMESPACE port-forward svc/grafana 3000:3000 >/dev/null 2>&1 & echo $! > "$PF_DIR/grafana.pid") || true
        fi
        echo "🌐 Dashboards available:"
        echo "   - Dapr Dashboard: http://localhost:8080"
        echo "   - Grafana: http://localhost:3000"
        echo ""
        ;;
    "stop")
        echo "🛑 Stopping {self.workflow_config.name} workflow..."
        # Stop port-forwards
        if [ -d "$PF_DIR" ]; then
          [ -f "$PF_DIR/dapr-dashboard.pid" ] && kill $(cat "$PF_DIR/dapr-dashboard.pid") 2>/dev/null || true
          [ -f "$PF_DIR/grafana.pid" ] && kill $(cat "$PF_DIR/grafana.pid") 2>/dev/null || true
          rm -rf "$PF_DIR" 2>/dev/null || true
        fi
        kubectl delete namespace $NAMESPACE
        echo "✅ Workflow stopped!"
        ;;
    "restart")
        echo "🔄 Restarting {self.workflow_config.name} workflow..."
        $0 stop
        sleep 5
        $0 start
        ;;
    "status")
        # Check kubectl connectivity and fix context if needed
        if ! kubectl cluster-info &>/dev/null 2>&1; then
            echo "⚠️  Current kubectl context is not accessible. Trying to find available cluster..."
            if kubectl --context=docker-desktop cluster-info &>/dev/null 2>&1; then
                kubectl config use-context docker-desktop
            elif command -v kind >/dev/null 2>&1; then
                KIND_CLUSTERS=$(kind get clusters 2>/dev/null || echo "")
                if [ -n "$KIND_CLUSTERS" ]; then
                    FIRST_CLUSTER=$(echo "$KIND_CLUSTERS" | head -n1)
                    KIND_CONTEXT="kind-$FIRST_CLUSTER"
                    if kubectl --context="$KIND_CONTEXT" cluster-info &>/dev/null 2>&1; then
                        kubectl config use-context "$KIND_CONTEXT"
                    fi
                fi
            fi
            if ! kubectl cluster-info &>/dev/null 2>&1; then
                echo "❌ ERROR: Cannot connect to any Kubernetes cluster!" >&2
                exit 1
            fi
        fi
        
        echo "📊 {self.workflow_config.name} workflow status:"
        kubectl get pods -n $NAMESPACE
        echo ""
        echo "🌐 Dashboards:"
        echo "   - Dapr Dashboard: http://localhost:8080"
        echo "   - Grafana: http://localhost:3000"
        ;;
    "logs")
        echo "📋 {self.workflow_config.name} workflow logs:"
        echo "Last 20 lines from each agent:"
        echo ""
        # List all deployments with droq- prefix
        for deploy in $(kubectl get deployments -n $NAMESPACE -o name | grep droq- | sed 's|deployment.apps/||'); do
            echo "--- $deploy ---"
            kubectl logs -n $NAMESPACE deployment/$deploy --tail=20 --all-containers=true 2>/dev/null || echo "No logs available"
            echo ""
        done
        ;;
    "init-streams")
        echo "🌊 Initializing NATS streams..."
        ./init-streams.py
        ;;
    *)
        echo "Usage: $0 {{start|stop|restart|status|logs|init-streams}}"
        echo ""
        echo "Commands:"
        echo "  start        - Start the workflow"
        echo "  stop         - Stop the workflow"
        echo "  restart      - Restart the workflow"
        echo "  status       - Show workflow status"
        echo "  logs         - Show workflow logs"
        echo "  monitor      - Real-time log monitoring"
        echo "  init-streams - Initialize NATS streams"
        exit 1
        ;;
    "monitor")
        echo "📊 Real-time Log Monitoring for {self.workflow_config.name}:"
        echo "Press Ctrl+C to stop monitoring"
        echo "Monitoring: Source, Compute, Sink, Condition, Merge agents..."
        
        # Start monitoring logs from key agents
        kubectl logs -n droq-workflow -f deployment/droq-source1 -c source1 --tail=20 &
        kubectl logs -n droq-workflow -f deployment/droq-agent-sum -c agent-sum --tail=20 &
        kubectl logs -n droq-workflow -f deployment/droq-sink-console -c sink-console --tail=20 &
        kubectl logs -n droq-workflow -f deployment/droq-branch-product-gt-50 --tail=20 &
        kubectl logs -n droq-workflow -f deployment/droq-merge-agent-outputs --tail=20 &
        
        # Wait for all background processes
        wait
        ;;
esac
"""
        
        with open(scripts_dir / "manage.sh", 'w') as f:
            f.write(management_script)
        os.chmod(scripts_dir / "manage.sh", 0o755)


def main():
    """Main entry point"""
    if len(sys.argv) != 2:
        print("Usage: python build.py <flow.yml>")
        sys.exit(1)
    
    flow_file = sys.argv[1]
    
    if not os.path.exists(flow_file):
        print(f"Error: Flow file '{flow_file}' not found")
        sys.exit(1)
    
    # Create builder and generate artifacts
    builder = DroqWorkflowBuilder(flow_file=flow_file)
    
    try:
        # Load workflow configuration
        workflow_config = builder.load_workflow()
        print(f"📋 Loaded workflow: {workflow_config.name} v{workflow_config.version}")
        print(f"🔢 Found {len(workflow_config.agents)} agents")
        
        # Generate all artifacts
        builder.generate_artifacts()
        
    except Exception as e:
        print(f"❌ Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
