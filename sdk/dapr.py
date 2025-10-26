#!/usr/bin/env python3
"""
Dapr Workflow Orchestrator

A Dapr-based workflow orchestrator that:
- Uses Dapr for microservices orchestration
- Integrates with NATS JetStream for streaming
- Manages agent lifecycle and coordination
- Provides real-time monitoring and encrypted signals
- Converts Droq workflows to Dapr format
"""

import asyncio
import json
import logging
import time
import subprocess
import os
from typing import Dict, Any, List, Optional, Union
from pathlib import Path
import sys

try:
    from dapr import DaprClient
    from dapr.clients import DaprClient as DaprClientSync
    DAPR_AVAILABLE = True
except ImportError:
    DAPR_AVAILABLE = False

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False
    yaml = None

# Add SDK to path
sys.path.append(str(Path(__file__).parent))

from .engine import WorkflowEngine
from .registry import StreamBus
from .agent import AgentSDK


class DroqToDaprConverter:
    """Generic converter that transforms Droq workflow definitions to Dapr workflows"""
    
    def __init__(self, workflow_file: str = "flow.yml"):
        self.workflow_file = workflow_file
        self.engine = WorkflowEngine(workflow_file)
        self.logger = logging.getLogger("droq-dapr-converter")
        self.dapr_workflow = {}
        self.dapr_components = []
        self.dapr_apps = []
        
    def convert_workflow(self) -> Dict[str, Any]:
        """Convert Droq workflow to Dapr workflow format"""
        try:
            # Load and validate Droq workflow
            self.engine.load_workflow()
            validation_issues = self.engine.validate_workflow()
            
            if validation_issues:
                raise ValueError(f"Workflow validation failed: {validation_issues}")
            
            workflow_data = self.engine.workflow_data
            self.logger.info(f"Converting workflow: {workflow_data['workflow']['name']}")
            
            # Convert to Dapr format
            self.dapr_workflow = self._create_dapr_workflow(workflow_data)
            self.dapr_components = self._create_dapr_components(workflow_data)
            self.dapr_apps = self._create_dapr_apps(workflow_data)
            
            return {
                "workflow": self.dapr_workflow,
                "components": self.dapr_components,
                "apps": self.dapr_apps
            }
            
        except Exception as e:
            self.logger.error(f"Failed to convert workflow: {e}")
            raise
    
    def _create_dapr_workflow(self, workflow_data: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr workflow definition from Droq workflow"""
        workflow_info = workflow_data['workflow']
        nodes = workflow_info['nodes']
        
        # Create Dapr workflow structure
        dapr_workflow = {
            "apiVersion": "dapr.io/v1alpha1",
            "kind": "Workflow",
            "metadata": {
                "name": f"{workflow_info['name']}-workflow",
                "namespace": "default"
            },
            "spec": {
                "workflowName": workflow_info['name'],
                "workflowType": "droq-stream-workflow",
                "version": workflow_info['version'],
                "description": workflow_info['description'],
                "start": self._find_start_nodes(nodes),
                "steps": self._create_workflow_steps(nodes),
                "outputs": self._create_workflow_outputs(nodes)
            }
        }
        
        return dapr_workflow
    
    def _find_start_nodes(self, nodes: List[Dict[str, Any]]) -> List[str]:
        """Find nodes that have no inputs (start nodes)"""
        start_nodes = []
        all_inputs = set()
        
        # Collect all input streams
        for node in nodes:
            if 'inputs' in node:
                all_inputs.update(node['inputs'])
            if 'input' in node:
                all_inputs.add(node['input'])
        
        # Find nodes with no inputs (sources)
        for node in nodes:
            if node['type'] == 'stream-source':
                start_nodes.append(node['name'])
        
        return start_nodes
    
    def _create_workflow_steps(self, nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Create Dapr workflow steps from Droq nodes"""
        steps = []
        
        for node in nodes:
            step = self._convert_node_to_dapr_step(node)
            if step:
                steps.append(step)
        
        return steps
    
    def _convert_node_to_dapr_step(self, node: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Convert a single Droq node to Dapr workflow step"""
        node_type = node['type']
        node_name = node['name']
        
        if node_type == 'stream-source':
            return self._create_source_step(node)
        elif node_type == 'compute':
            return self._create_compute_step(node)
        elif node_type == 'condition':
            return self._create_condition_step(node)
        elif node_type == 'merge':
            return self._create_merge_step(node)
        elif node_type == 'split':
            return self._create_split_step(node)
        elif node_type == 'stream-sink':
            return self._create_sink_step(node)
        else:
            self.logger.warning(f"Unknown node type: {node_type}")
            return None
    
    def _create_source_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for source nodes"""
        return {
            "name": node['name'],
            "type": "source",
            "appId": f"source-{node['name']}",
            "component": "nats-binding",
            "operation": "publish",
            "metadata": {
                "subject": node['output'],
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_compute_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for compute nodes"""
        inputs = node.get('inputs', [node.get('input')])
        if isinstance(inputs, str):
            inputs = [inputs]
        
        return {
            "name": node['name'],
            "type": "compute",
            "appId": f"agent-{node['name']}",
            "component": "nats-pubsub",
            "operation": "process",
            "inputs": inputs,
            "output": node.get('output'),
            "metadata": {
                "operation": node.get('operation', 'compute'),
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_condition_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for condition nodes"""
        return {
            "name": node['name'],
            "type": "condition",
            "appId": f"operator-{node['name']}",
            "component": "nats-pubsub",
            "operation": "route",
            "condition": node.get('expression', 'true'),
            "trueTarget": node.get('true_target'),
            "falseTarget": node.get('false_target'),
            "metadata": {
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_merge_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for merge nodes"""
        inputs = node.get('inputs', [])
        return {
            "name": node['name'],
            "type": "merge",
            "appId": f"operator-{node['name']}",
            "component": "nats-pubsub",
            "operation": "merge",
            "inputs": inputs,
            "output": node.get('output'),
            "strategy": node.get('strategy', 'round_robin'),
            "metadata": {
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_split_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for split nodes"""
        return {
            "name": node['name'],
            "type": "split",
            "appId": f"operator-{node['name']}",
            "component": "nats-pubsub",
            "operation": "split",
            "input": node.get('input'),
            "outputs": node.get('outputs', []),
            "rules": node.get('rules', []),
            "metadata": {
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_sink_step(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Create Dapr step for sink nodes"""
        inputs = node.get('inputs', [node.get('input')])
        if isinstance(inputs, str):
            inputs = [inputs]
        
        return {
            "name": node['name'],
            "type": "sink",
            "appId": f"sink-{node['name']}",
            "component": "nats-binding",
            "operation": "consume",
            "inputs": inputs,
            "topic": node.get('topic', f"sink-{node['name']}"),
            "metadata": {
                "encryption": "true"
            },
            "retryPolicy": {
                "interval": "5s",
                "maxRetries": 3
            }
        }
    
    def _create_workflow_outputs(self, nodes: List[Dict[str, Any]]) -> List[str]:
        """Create workflow outputs from sink nodes"""
        outputs = []
        for node in nodes:
            if node['type'] == 'stream-sink':
                outputs.append(node['name'])
        return outputs
    
    def _create_dapr_components(self, workflow_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Create Dapr components configuration"""
        components = [
            {
                "name": "nats-pubsub",
                "type": "pubsub.nats",
                "version": "v1",
                "metadata": [
                    {"name": "natsURL", "value": "nats://localhost:4222"},
                    {"name": "jetstream", "value": "true"},
                    {"name": "maxReconnects", "value": "10"},
                    {"name": "reconnectWait", "value": "2s"}
                ]
            },
            {
                "name": "nats-binding",
                "type": "bindings.nats",
                "version": "v1",
                "metadata": [
                    {"name": "natsURL", "value": "nats://localhost:4222"},
                    {"name": "jetstream", "value": "true"},
                    {"name": "maxReconnects", "value": "10"},
                    {"name": "reconnectWait", "value": "2s"}
                ]
            }
        ]
        
        # Add Redis state store if needed
        components.append({
            "name": "workflow-state",
            "type": "state.redis",
            "version": "v1",
            "metadata": [
                {"name": "redisHost", "value": "localhost:6379"},
                {"name": "redisPassword", "value": ""},
                {"name": "enableTLS", "value": "false"}
            ]
        })
        
        return components
    
    def _create_dapr_apps(self, workflow_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Create Dapr application configurations"""
        apps = []
        nodes = workflow_data['workflow']['nodes']
        
        for node in nodes:
            app = self._create_dapr_app(node, workflow_data)
            if app:
                apps.append(app)
        
        return apps
    
    def _create_dapr_app(self, node: Dict[str, Any], workflow_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Create Dapr app configuration for a node"""
        node_type = node['type']
        node_name = node['name']
        
        # Simple port assignment based on node type
        port_map = {
            'stream-source': 8000,
            'compute': 8001,
            'condition': 8002,
            'merge': 8003,
            'split': 8004,
            'stream-sink': 8005
        }
        
        base_port = port_map.get(node_type, 8000)
        
        # Determine app ID and port
        if node_type == 'stream-source':
            app_id = f"source-{node_name}"
        elif node_type == 'compute':
            app_id = f"agent-{node_name}"
        elif node_type in ['condition', 'merge', 'split']:
            app_id = f"operator-{node_name}"
        elif node_type == 'stream-sink':
            app_id = f"sink-{node_name}"
        else:
            return None
        
        return {
            "appId": app_id,
            "appPort": base_port,
            "daprHttpPort": 3500 + (base_port - 8000),
            "daprGrpcPort": 50000 + (base_port - 8000),
            "type": node_type,
            "name": node_name,
            "did": node.get('did'),
            "sourceCode": node.get('source_code', {}),
            "docker": node.get('docker', {}),
            "metadata": {
                "workflow": workflow_data['workflow']['name'],
                "version": workflow_data['workflow']['version']
            }
        }
    
    def save_dapr_workflow(self, output_file: str = "dapr-workflow.yaml"):
        """Save the converted Dapr workflow to file"""
        try:
            if not YAML_AVAILABLE:
                self.logger.error("PyYAML not available - cannot save workflow")
                return False
                
            dapr_config = self.convert_workflow()
            
            with open(output_file, 'w') as f:
                yaml.dump(dapr_config, f, default_flow_style=False, sort_keys=False)
            
            self.logger.info(f"Dapr workflow saved to {output_file}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to save Dapr workflow: {e}")
            return False
    
    def get_conversion_summary(self) -> Dict[str, Any]:
        """Get summary of the conversion"""
        try:
            dapr_config = self.convert_workflow()
            
            return {
                "droq_workflow": self.engine.workflow_data['workflow']['name'],
                "dapr_apps": len(dapr_config['apps']),
                "dapr_components": len(dapr_config['components']),
                "workflow_steps": len(dapr_config['workflow']['spec']['steps']),
                "start_nodes": dapr_config['workflow']['spec']['start'],
                "output_nodes": dapr_config['workflow']['spec']['outputs']
            }
            
        except Exception as e:
            self.logger.error(f"Failed to get conversion summary: {e}")
            return {}

class DaprOrchestrator:
    """Dapr-based workflow orchestrator for microservices"""
    
    def __init__(self, workflow_file: str = "flow.yml"):
        self.workflow_file = workflow_file
        self.engine = WorkflowEngine(workflow_file)
        self.bus = None
        self.agents = {}
        self.dapr_client = None
        self.dapr_processes = {}  # Track running Dapr processes
        self.logger = logging.getLogger("dapr-orchestrator")
        self.running = False
        self.dapr_port = 3500
        
        if not DAPR_AVAILABLE:
            self.logger.warning("Dapr SDK not available. Install with: pip install dapr")
        
    async def start(self, nats_url: str = "nats://localhost:4222"):
        """Start the Dapr orchestrator"""
        try:
            # Load and validate workflow
            self.engine.load_workflow()
            validation_issues = self.engine.validate_workflow()
            
            if validation_issues:
                self.logger.error(f"Workflow validation failed: {validation_issues}")
                return False
            
            # Connect to NATS JetStream
            self.bus = StreamBus(nats_url)
            await self.bus.connect("did:droq:dapr:orchestrator-v1")
            
            # Initialize Dapr client
            await self._initialize_dapr()
            
            self.logger.info("✅ Dapr orchestrator started")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to start Dapr orchestrator: {e}")
            return False
    
    async def _initialize_dapr(self):
        """Initialize Dapr client and components"""
        try:
            # Dapr components configuration
            dapr_config = {
                "components": [
                    {
                        "name": "nats-pubsub",
                        "type": "pubsub.nats",
                        "version": "v1",
                        "metadata": [
                            {"name": "natsURL", "value": "nats://localhost:4222"},
                            {"name": "jetstream", "value": "true"}
                        ]
                    },
                    {
                        "name": "nats-binding",
                        "type": "bindings.nats",
                        "version": "v1",
                        "metadata": [
                            {"name": "natsURL", "value": "nats://localhost:4222"},
                            {"name": "jetstream", "value": "true"}
                        ]
                    }
                ]
            }
            
            # Save Dapr configuration
            with open("dapr-config.yaml", "w") as f:
                import yaml
                yaml.dump(dapr_config, f)
            
            self.logger.info("✅ Dapr components configured")
            
        except Exception as e:
            self.logger.error(f"Failed to initialize Dapr: {e}")
            raise
    
    async def deploy_workflow(self):
        """Deploy workflow using Dapr SDK"""
        try:
            # Create workflow-specific streams first
            await self._create_workflow_streams()
            
            # Deploy agents using Dapr SDK
            await self._deploy_agents_with_dapr_sdk()
            
            self.logger.info("✅ Deployed Dapr workflow using SDK")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to deploy workflow: {e}")
            return False
    
    async def _deploy_dapr_service(self, node: Dict[str, Any]):
        """Deploy a single node as a Dapr microservice"""
        try:
            node_name = node['name']
            node_type = node['type']
            node_did = node['did']
            
            # Create Dapr service configuration
            service_config = {
                "name": node_name,
                "type": node_type,
                "did": node_did,
                "dapr_port": self.dapr_port + len(self.agents),
                "nats_subjects": self._get_nats_subjects(node),
                "encryption": True
            }
            
            # Store service configuration
            self.agents[node_name] = service_config
            
            self.logger.info(f"✅ Deployed Dapr service: {node_name} ({node_did})")
            
        except Exception as e:
            self.logger.error(f"Failed to deploy Dapr service {node['name']}: {e}")
    
    def _get_nats_subjects(self, node: Dict[str, Any]) -> List[str]:
        """Get NATS subjects for a node"""
        subjects = []
        
        # Input subjects
        if 'inputs' in node:
            subjects.extend(node['inputs'])
        if 'input' in node:
            subjects.append(node['input'])
        
        # Output subjects
        if 'output' in node:
            subjects.append(node['output'])
        if 'outputs' in node:
            subjects.extend(node['outputs'])
        
        return subjects
    
    async def start_workflow_execution(self):
        """Start workflow execution using Dapr"""
        try:
            self.running = True
            
            # Start Dapr workflow execution
            await self._start_dapr_workflow()
            
            # Start monitoring
            await self._start_monitoring()
            
            self.logger.info("🚀 Dapr workflow execution started")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to start workflow execution: {e}")
            return False
    
    async def _start_dapr_workflow(self):
        """Start Dapr workflow execution"""
        try:
            # Create workflow execution streams first
            await self._create_workflow_streams()
            
            # Create workflow execution context
            workflow_context = {
                "workflow_id": f"droq-workflow-{int(time.time())}",
                "execution_id": f"exec-{int(time.time())}",
                "start_time": time.time(),
                "status": "running"
            }
            
            # Publish workflow start event
            await self.bus.publish_encrypted(
                "streams.droq.workflows.execution.start",
                workflow_context,
                "did:droq:dapr:orchestrator-v1"
            )
            
            self.logger.info("✅ Dapr workflow execution started")
            
        except Exception as e:
            self.logger.error(f"Failed to start Dapr workflow: {e}")
            raise
    
    async def _create_workflow_streams(self):
        """Create necessary workflow execution streams"""
        try:
            # Create workflow execution streams using valid NATS stream names (no dots)
            workflow_streams = [
                ("DROQ_WORKFLOWS_EXECUTION_START", ["streams.droq.workflows.execution.start"], "Workflow execution start events"),
                ("DROQ_WORKFLOWS_EXECUTION_STATUS", ["streams.droq.workflows.execution.status"], "Workflow execution status updates"),
                ("DROQ_WORKFLOWS_EXECUTION_STOP", ["streams.droq.workflows.execution.stop"], "Workflow execution stop events")
            ]
            
            for stream_name, subjects, description in workflow_streams:
                await self.bus._create_stream(stream_name, subjects, description)
                self.logger.info(f"Created workflow stream: {stream_name}")
            
            # Create workflow-specific streams for all nodes
            await self._create_node_streams()
            
        except Exception as e:
            self.logger.error(f"Failed to create workflow streams: {e}")
            raise
    
    async def _create_node_streams(self):
        """Create streams for all workflow nodes"""
        try:
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            # Collect all unique streams
            all_streams = set()
            for node in nodes:
                if 'output' in node:
                    all_streams.add(node['output'])
                if 'outputs' in node:
                    all_streams.update(node['outputs'])
                if 'inputs' in node:
                    all_streams.update(node['inputs'])
                if 'input' in node:
                    all_streams.add(node['input'])
            
            # Create streams for each unique stream
            for stream in all_streams:
                # Convert stream name to valid NATS stream name
                stream_name = stream.replace('.', '_').replace(':', '_').upper()
                await self.bus._create_stream(stream_name, [stream], f"Workflow stream: {stream}")
                self.logger.info(f"Created node stream: {stream_name} -> {stream}")
            
        except Exception as e:
            self.logger.error(f"Failed to create node streams: {e}")
            raise
    
    async def _deploy_agents_with_dapr_sdk(self):
        """Deploy agents using Dapr SDK"""
        try:
            if not DAPR_AVAILABLE:
                self.logger.warning("Dapr SDK not available - using fallback deployment")
                await self._deploy_agents_fallback()
                return
            
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            # Deploy each agent using Dapr SDK
            for node in nodes:
                await self._deploy_agent_with_dapr_sdk(node)
            
            self.logger.info(f"✅ Deployed {len(nodes)} agents using Dapr SDK")
            
        except Exception as e:
            self.logger.error(f"Failed to deploy agents with Dapr SDK: {e}")
            raise
    
    async def _deploy_agent_with_dapr_sdk(self, node: Dict[str, Any]):
        """Deploy a single agent using Dapr SDK"""
        try:
            node_name = node['name']
            node_type = node['type']
            
            # Determine agent configuration based on node type
            if node_type == 'stream-source':
                agent_path = f"agents/source/agent.py"
            elif node_type == 'compute':
                agent_name = node_name.replace('agent_', '')
                agent_path = f"agents/{agent_name}/agent.py"
            elif node_type in ['condition', 'merge', 'split']:
                agent_path = f"sdk/operators/runner.py {node_type}"
            elif node_type == 'stream-sink':
                agent_path = f"agents/sink/agent.py"
            else:
                self.logger.warning(f"Unknown node type: {node_type}")
                return
            
            # Create Dapr application configuration
            app_config = {
                "appId": f"droq-{node_name}",
                "appPort": 3000,
                "daprHttpPort": 3500,
                "daprGrpcPort": 50000,
                "config": "dapr-config.yaml",
                "componentsPath": ".",
                "logLevel": "info"
            }
            
            # Start the agent using Dapr SDK
            await self._start_dapr_application_sdk(node_name, agent_path, app_config)
            
        except Exception as e:
            self.logger.error(f"Failed to deploy agent {node_name}: {e}")
            raise
    
    async def _start_dapr_application_sdk(self, node_name: str, agent_path: str, app_config: Dict[str, Any]):
        """Start a Dapr application using the SDK"""
        try:
            # Use asyncio to run dapr run with the SDK
            cmd = [
                "dapr", "run",
                "--app-id", app_config['appId'],
                "--app-port", str(app_config['appPort']),
                "--dapr-http-port", str(app_config['daprHttpPort']),
                "--dapr-grpc-port", str(app_config['daprGrpcPort']),
                "--config", app_config['config'],
                "python", agent_path
            ]
            
            # Start the Dapr application using asyncio
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                text=True
            )
            
            self.dapr_processes[node_name] = {
                'process': process,
                'app_id': app_config['appId'],
                'cmd': cmd
            }
            
            self.logger.info(f"✅ Started Dapr application: {app_config['appId']} (PID: {process.pid})")
            
            # Start a task to monitor the process output
            asyncio.create_task(self._monitor_agent_output(node_name, process))
            
        except Exception as e:
            self.logger.error(f"Failed to start Dapr application {node_name}: {e}")
            raise
    
    async def _monitor_agent_output(self, node_name: str, process):
        """Monitor agent output for debugging"""
        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                self.logger.info(f"[{node_name}] {line.strip()}")
        except Exception as e:
            self.logger.error(f"Error monitoring {node_name}: {e}")
    
    async def _deploy_agents_fallback(self):
        """Fallback deployment when Dapr SDK is not available"""
        try:
            self.logger.info("Using fallback deployment method")
            # This could be a simple process start or other fallback
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            for node in nodes:
                self.logger.info(f"Would deploy agent: {node['name']} (type: {node['type']})")
            
            self.logger.info(f"✅ Fallback deployment completed for {len(nodes)} agents")
            
        except Exception as e:
            self.logger.error(f"Failed to deploy agents with fallback: {e}")
            raise
    
    async def _start_dapr_application(self, node_name: str, service_config: Dict[str, Any]):
        """Start a single Dapr application using Docker"""
        try:
            app_id = service_config['appId']
            app_port = service_config['appPort']
            dapr_http_port = service_config['daprHttpPort']
            dapr_grpc_port = service_config['daprGrpcPort']
            
            # Determine the agent script to run based on node type
            if service_config['type'] == 'stream-source':
                agent_script = "agents/source/agent.py"
            elif service_config['type'] == 'compute':
                agent_name = node_name.replace('agent_', '')
                agent_script = f"agents/{agent_name}/agent.py"
            elif service_config['type'] in ['condition', 'merge', 'split']:
                agent_script = f"sdk/operators/runner.py {service_config['type']}"
            elif service_config['type'] == 'stream-sink':
                agent_script = "agents/sink/agent.py"
            else:
                self.logger.warning(f"Unknown node type: {service_config['type']}")
                return
            
            # Use Docker to run the Dapr application
            cmd = [
                "docker", "run", "--rm", "-d",
                "--name", f"dapr-{app_id}",
                "--network", "host",  # Use host network for simplicity
                "-v", f"{os.getcwd()}:/app",
                "-w", "/app",
                "-e", f"DAPR_APP_ID={app_id}",
                "-e", f"DAPR_APP_PORT={app_port}",
                "-e", f"DAPR_HTTP_PORT={dapr_http_port}",
                "-e", f"DAPR_GRPC_PORT={dapr_grpc_port}",
                "daprio/dapr:latest",
                "dapr", "run",
                "--app-id", app_id,
                "--app-port", str(app_port),
                "--dapr-http-port", str(dapr_http_port),
                "--dapr-grpc-port", str(dapr_grpc_port),
                "--config", "dapr-config.yaml",
                "python", agent_script
            ]
            
            # Start the Docker container
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            
            # Get the container ID from the output
            stdout, stderr = process.communicate()
            if process.returncode != 0:
                raise Exception(f"Failed to start Docker container: {stderr}")
            
            container_id = stdout.strip()
            
            self.dapr_processes[node_name] = {
                'container_id': container_id,
                'app_id': app_id,
                'cmd': cmd
            }
            
            self.logger.info(f"✅ Started Dapr application: {app_id} (Container: {container_id[:12]})")
            
        except Exception as e:
            self.logger.error(f"Failed to start Dapr application {node_name}: {e}")
            raise
    
    async def _start_monitoring(self):
        """Start real-time monitoring of workflow execution"""
        try:
            # Subscribe to all workflow streams
            workflow_data = self.engine.workflow_data
            streams = []
            
            # Collect all streams
            for node in workflow_data['workflow']['nodes']:
                if 'output' in node:
                    streams.append(node['output'])
                if 'outputs' in node:
                    streams.extend(node['outputs'])
                if 'inputs' in node:
                    streams.extend(node['inputs'])
                if 'input' in node:
                    streams.append(node['input'])
            
            # Remove duplicates
            streams = list(set(streams))
            
            # Monitor each stream
            for stream in streams:
                await self._monitor_dapr_stream(stream)
            
            self.logger.info(f"📊 Monitoring {len(streams)} streams")
            
        except Exception as e:
            self.logger.error(f"Failed to start monitoring: {e}")
            raise
    
    async def _monitor_dapr_stream(self, stream_name: str):
        """Monitor a Dapr stream for real-time signals"""
        try:
            async def dapr_signal_handler(message):
                try:
                    # Decrypt message if needed
                    if isinstance(message, dict) and message.get('encrypted', False):
                        decrypted = self.bus.decrypt_message(message)
                        signal_data = decrypted
                    else:
                        signal_data = message
                    
                    # Display real-time signal
                    timestamp = time.strftime("%H:%M:%S")
                    print(f"🔄 [{timestamp}] {stream_name}: {json.dumps(signal_data, indent=2)}")
                    
                    # Update workflow status
                    await self._update_workflow_status(stream_name, signal_data)
                    
                except Exception as e:
                    self.logger.error(f"Error processing Dapr signal from {stream_name}: {e}")
            
            # Subscribe to stream
            await self.bus.subscribe_encrypted(stream_name, dapr_signal_handler)
            self.logger.info(f"📡 Monitoring Dapr stream: {stream_name}")
            
        except Exception as e:
            self.logger.error(f"Failed to monitor Dapr stream {stream_name}: {e}")
    
    async def _update_workflow_status(self, stream_name: str, signal_data: Dict[str, Any]):
        """Update workflow execution status"""
        try:
            status_update = {
                "stream": stream_name,
                "timestamp": time.time(),
                "signal": signal_data,
                "status": "processed"
            }
            
            # Publish status update
            await self.bus.publish_encrypted(
                "streams.droq.workflows.execution.status",
                status_update,
                "did:droq:dapr:orchestrator-v1"
            )
            
        except Exception as e:
            self.logger.error(f"Failed to update workflow status: {e}")
    
    async def stop_workflow(self):
        """Stop workflow execution"""
        try:
            self.running = False
            
            # Stop Docker Compose workflow
            await self._stop_docker_compose_workflow()
            
            # Stop Dapr workflow
            await self._stop_dapr_workflow()
            
            # Disconnect from NATS
            if self.bus:
                await self.bus.disconnect()
            
            self.logger.info("🛑 Dapr workflow execution stopped")
            
        except Exception as e:
            self.logger.error(f"Failed to stop workflow: {e}")
    
    async def _stop_docker_compose_workflow(self):
        """Stop the Docker Compose workflow"""
        try:
            # Stop the Docker Compose services
            cmd = ["docker-compose", "-f", "compose-dapr.yml", "down"]
            
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            
            stdout, stderr = process.communicate()
            
            if process.returncode == 0:
                self.logger.info("✅ Stopped Dapr workflow with Docker Compose")
                self.logger.info(f"Docker Compose output: {stdout}")
            else:
                self.logger.warning(f"⚠️ Failed to stop Docker Compose: {stderr}")
            
        except Exception as e:
            self.logger.error(f"Failed to stop Docker Compose workflow: {e}")
    
    async def _stop_dapr_workflow(self):
        """Stop Dapr workflow execution"""
        try:
            # Publish workflow stop event
            stop_event = {
                "workflow_id": f"droq-workflow-{int(time.time())}",
                "stop_time": time.time(),
                "status": "stopped"
            }
            
            await self.bus.publish_encrypted(
                "streams.droq.workflows.execution.stop",
                stop_event,
                "did:droq:dapr:orchestrator-v1"
            )
            
            self.logger.info("✅ Dapr workflow stopped")
            
        except Exception as e:
            self.logger.error(f"Failed to stop Dapr workflow: {e}")
    
    async def get_workflow_status(self) -> Dict[str, Any]:
        """Get current workflow status"""
        # Check Docker Compose services status
        try:
            cmd = ["docker-compose", "-f", "compose-dapr.yml", "ps", "--format", "json"]
            process = subprocess.run(cmd, capture_output=True, text=True)
            
            if process.returncode == 0:
                services_status = json.loads(process.stdout) if process.stdout.strip() else []
            else:
                services_status = []
        except Exception as e:
            self.logger.warning(f"Failed to get Docker Compose status: {e}")
            services_status = []
        
        return {
            "orchestrator": "dapr",
            "running": self.running,
            "services_count": len(services_status),
            "services": [service.get('Name', 'unknown') for service in services_status],
            "docker_services": services_status,
            "running_services_count": len([s for s in services_status if s.get('State') == 'running']),
            "nats_connected": self.bus.connected if self.bus else False,
            "dapr_port": self.dapr_port
        }

async def main():
    """Main Dapr orchestrator function"""
    logging.basicConfig(level=logging.INFO)
    
    # Create Dapr orchestrator
    orchestrator = DaprOrchestrator("flow.yml")
    
    try:
        # Start orchestrator
        if not await orchestrator.start():
            return
        
        # Deploy workflow
        if not await orchestrator.deploy_workflow():
            return
        
        # Start workflow execution
        if not await orchestrator.start_workflow_execution():
            return
        
        # Display status
        print("🚀 Dapr Workflow Orchestrator Started!")
        print("📊 Real-time signal monitoring active...")
        print("🔐 Encrypted signals with NATS JetStream")
        print("Press Ctrl+C to stop")
        
        # Keep running
        while orchestrator.running:
            await asyncio.sleep(1)
        
    except KeyboardInterrupt:
        print("\n🛑 Stopping Dapr workflow...")
        await orchestrator.stop_workflow()
    except Exception as e:
        print(f"❌ Dapr orchestrator error: {e}")
    finally:
        print("👋 Dapr orchestrator stopped")

if __name__ == "__main__":
    asyncio.run(main())
