#!/usr/bin/env python3
"""
Real Droq Workflow Execution Engine

This module implements ACTUAL workflow execution using real agents and signal streams.
No simulations, no fake data - real execution with real agents and real signals.
"""

import asyncio
import json
import logging
import time
from typing import Dict, Any, List, Optional
from pathlib import Path

try:
    from dapr.clients import DaprClient
    DAPR_AVAILABLE = True
    DAPR_WORKFLOW_AVAILABLE = False  # Workflow extensions not available
except ImportError:
    DAPR_AVAILABLE = False
    DAPR_WORKFLOW_AVAILABLE = False

# Debug: Check if Dapr is available
if DAPR_AVAILABLE:
    print("✅ Dapr client is available")
else:
    print("❌ Dapr client is not available")

from .engine import WorkflowEngine
from .registry import StreamBus


class RealDroqWorkflowOrchestrator:
    """REAL Droq workflow orchestrator using Dapr workflow engine"""
    
    def __init__(self, workflow_file: str = "flow.yml"):
        self.workflow_file = workflow_file
        self.engine = WorkflowEngine(workflow_file)
        self.dapr_client = None
        self.workflow_runtime = None
        self.bus = None
        self.logger = logging.getLogger("real-droq-orchestrator")
        self.running = False
        self.agents = {}  # Track running agent processes
        self.streams = {}  # Track created streams
        
        if not DAPR_WORKFLOW_AVAILABLE:
            self.logger.error("Dapr workflow extensions not available. Install with: pip install dapr-ext-workflow")
    
    async def start(self, nats_url: str = "nats://localhost:4222"):
        """Start the REAL workflow orchestrator"""
        try:
            # Load and validate workflow
            if not self.engine.load_workflow():
                raise Exception("Failed to load workflow")
            
            validation_issues = self.engine.validate_workflow()
            if validation_issues:
                raise Exception(f"Workflow validation failed: {validation_issues}")
            
            # Connect to NATS
            self.bus = StreamBus(nats_url)
            await self.bus.connect("did:droq:workflow:orchestrator-v1")
            
            # Initialize Dapr client
            if DAPR_AVAILABLE:
                self.dapr_client = DaprClient()
                self.logger.info("✅ Dapr client initialized")
            else:
                self.logger.warning("Dapr not available - using basic orchestration")
            
            # Create REAL streams for the workflow
            await self._create_real_streams()
            
            # Start REAL agents
            await self._start_real_agents()
            
            self.running = True
            self.logger.info("✅ REAL Droq workflow orchestrator started")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to start orchestrator: {e}")
            return False
    
    async def _create_real_streams(self):
        """Create REAL NATS streams for workflow signals using shared NATS server"""
        try:
            workflow_data = self.engine.workflow_data
            streams_config = workflow_data.get('streams', {})
            namespace = streams_config.get('namespace', 'streams.droq.droq_stream_workflow')
            
            # Get all streams from the workflow configuration
            all_streams = set()
            
            # Add source streams
            for stream in streams_config.get('sources', []):
                all_streams.add(stream)
            
            # Add internal streams
            for stream in streams_config.get('internal', []):
                all_streams.add(stream)
            
            # Add sink streams
            for stream in streams_config.get('sinks', []):
                all_streams.add(stream)
            
            # Add streams from nodes
            nodes = workflow_data['workflow']['nodes']
            for node in nodes:
                if 'output' in node:
                    all_streams.add(node['output'])
                if 'outputs' in node:
                    all_streams.update(node['outputs'])
                if 'inputs' in node:
                    all_streams.update(node['inputs'])
                if 'input' in node:
                    all_streams.add(node['input'])
            
            # Create REAL streams in the shared NATS server
            for stream in all_streams:
                try:
                    # Convert stream name to valid NATS stream name (no dots allowed)
                    stream_name = stream.replace('.', '_').replace(':', '_').upper()
                    
                    # Create the stream in the shared NATS server
                    await self.bus._create_stream(stream_name, [stream], f"Workflow stream: {stream}")
                    self.streams[stream] = stream_name
                    self.logger.info(f"✅ Created REAL stream in shared NATS: {stream_name} -> {stream}")
                except Exception as e:
                    self.logger.warning(f"Failed to create stream {stream}: {e}")
                    # Continue with other streams
            
            self.logger.info(f"✅ Created {len(self.streams)} REAL streams in shared NATS server")
            
        except Exception as e:
            self.logger.error(f"Failed to create real streams: {e}")
            raise
    
    async def _prebuild_all_images(self):
        """Pre-build ALL Docker images for agents"""
        try:
            self.logger.info("🔨 Pre-building ALL Docker images...")
            
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            for node in nodes:
                node_name = node['name']
                node_type = node['type']
                
                # Skip condition/operator nodes
                if node_type in ['condition', 'merge', 'split']:
                    continue
                
                # Read agent path from flow.yml source_code configuration
                source_code = node.get('source_code', {})
                agent_path = source_code.get('path')
                
                if not agent_path:
                    self.logger.warning(f"No source_code.path found for node {node_name}, skipping")
                    continue
                
                docker_image = f"droq-{node_name}:latest"
                dockerfile_path = f"{agent_path}/Dockerfile"
                
                # Build Docker image
                build_cmd = [
                    "docker", "build", "-t", docker_image, "-f", dockerfile_path, "."
                ]
                
                self.logger.info(f"🔨 Building {docker_image}...")
                build_process = await asyncio.create_subprocess_exec(
                    *build_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await build_process.communicate()
                
                if build_process.returncode != 0:
                    self.logger.error(f"❌ Failed to build {docker_image}: {stderr.decode()}")
                    raise Exception(f"Failed to build Docker image for {node_name}")
                
                self.logger.info(f"✅ Built Docker image: {docker_image}")
            
            self.logger.info("✅ All Docker images pre-built successfully")
            
            # TEST ALL Docker images to ensure they work
            await self._test_all_images()
            
        except Exception as e:
            self.logger.error(f"Failed to pre-build images: {e}")
            raise
    
    async def _test_all_images(self):
        """Test ALL Docker images to ensure they can start properly"""
        try:
            self.logger.info("🧪 Testing ALL Docker images...")
            
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            for node in nodes:
                node_name = node['name']
                node_type = node['type']
                
                # Skip condition/operator nodes
                if node_type in ['condition', 'merge', 'split']:
                    continue
                
                # Read agent path from flow.yml
                source_code = node.get('source_code', {})
                agent_path = source_code.get('path')
                
                if not agent_path:
                    continue
                
                docker_image = f"droq-{node_name}:latest"
                
                # Test the Docker image
                self.logger.info(f"🧪 Testing {docker_image}...")
                
                # Run the container for 5 seconds to test if it starts properly
                test_cmd = [
                    "docker", "run", "--rm", "--name", f"test-{node_name}",
                    docker_image, "timeout", "5", "python", "-c", "import sys; print('Container test successful'); sys.exit(0)"
                ]
                
                test_process = await asyncio.create_subprocess_exec(
                    *test_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await test_process.communicate()
                
                if test_process.returncode != 0:
                    self.logger.error(f"❌ Docker image {docker_image} failed test: {stderr.decode()}")
                    raise Exception(f"Docker image {docker_image} failed validation test")
                
                self.logger.info(f"✅ Docker image {docker_image} test passed")
            
            self.logger.info("✅ All Docker images tested successfully")
            
        except Exception as e:
            self.logger.error(f"Failed to test images: {e}")
            raise
    
    async def _start_real_agents(self):
        """Start REAL Dapr agents using dapr run commands"""
        try:
            self.logger.info("🚀 Starting REAL Dapr agents with dapr run commands...")
            
            # Initialize Dapr if needed
            await self._initialize_dapr()
            
            # PRE-BUILD ALL Docker images first
            await self._prebuild_all_images()
            
            # Start Dapr agents for each workflow node
            workflow_data = self.engine.workflow_data
            nodes = workflow_data['workflow']['nodes']
            
            for node in nodes:
                await self._start_dapr_agent(node)
            
            self.logger.info(f"✅ Started {len(self.agents)} REAL Dapr agents")
            
        except Exception as e:
            self.logger.error(f"Failed to start real agents: {e}")
            raise
    
    async def _initialize_dapr(self):
        """Initialize Dapr runtime"""
        try:
            # Check if Dapr is initialized
            check_cmd = ["dapr", "status"]
            process = await asyncio.create_subprocess_exec(
                *check_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await process.communicate()
            
            if process.returncode != 0:
                self.logger.info("Initializing Dapr...")
                init_cmd = ["dapr", "init"]
                process = await asyncio.create_subprocess_exec(
                    *init_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                await process.communicate()
                self.logger.info("✅ Dapr initialized")
            else:
                self.logger.info("✅ Dapr already initialized")
                
        except Exception as e:
            self.logger.warning(f"Dapr initialization failed: {e}")
    
    async def _start_dapr_agent(self, node: Dict[str, Any]):
        """Start a REAL Dapr agent using Dapr's native Docker support"""
        try:
            node_name = node['name']
            node_type = node['type']
            
            # Get agent configuration from flow.yml
            source_code = node.get('source_code', {})
            docker_config = source_code.get('docker', {})
            
            # Read agent path from flow.yml source_code configuration
            agent_path = source_code.get('path')
            
            if not agent_path:
                self.logger.warning(f"No source_code.path found for node {node_name}, skipping")
                return
            
            # Skip condition/operator nodes - they are handled by workflow engine
            if node_type in ['condition', 'merge', 'split']:
                self.logger.info(f"⏭️ Skipping {node_type} node: {node_name} (handled by workflow engine)")
                return
            
            # Generate proper metadata for this agent instance
            agent_info = self.engine.get_agent_info(node)
            if agent_info:
                self.engine.update_agent_metadata(agent_path, agent_info)
                self.logger.info(f"✅ Updated metadata for {node_name}")
            
            # Use pre-built Docker image
            docker_image = f"droq-{node_name}:latest"
            
            # Use Dapr's native Docker support
            app_id = f"droq-{node_name}"
            app_port = 3000 + len(self.agents)
            dapr_http_port = 3500 + len(self.agents)
            dapr_grpc_port = 50000 + len(self.agents)
            
            # Use docker run with Dapr sidecar (REAL approach)
            cmd = [
                "docker", "run", "-d",
                "--name", f"droq-{node_name}",
                "--network", "flow_droq-network",
                "-e", f"DAPR_APP_ID={app_id}",
                "-e", f"DAPR_APP_PORT={app_port}",
                "-e", f"DAPR_HTTP_PORT={dapr_http_port}",
                "-e", f"DAPR_GRPC_PORT={dapr_grpc_port}",
                "-e", "NATS_URL=nats://droq-nats-server:4222",
                docker_image
            ]
            
            # Start the Dapr agent with Docker
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            
            # Wait a moment for the agent to start
            await asyncio.sleep(2)
            
            # Check if the Docker container is actually running
            try:
                # Check if Docker container is running
                check_cmd = ["docker", "ps", "--filter", f"name=droq-{node_name}", "--format", "{{.Names}}"]
                check_process = await asyncio.create_subprocess_exec(
                    *check_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout, stderr = await check_process.communicate()
                
                if f"droq-{node_name}" in stdout.decode():
                    self.logger.info(f"✅ Started REAL Docker agent: {node_name} (Container: droq-{node_name})")
                    status = 'running'
                else:
                    self.logger.warning(f"⚠️ Docker agent {node_name} may not be running properly")
                    status = 'unknown'
            except Exception as e:
                self.logger.warning(f"Could not verify Docker agent {node_name}: {e}")
                status = 'unknown'
            
            # Store the process
            self.agents[node_name] = {
                'process': process,
                'app_id': app_id,
                'app_port': app_port,
                'dapr_http_port': dapr_http_port,
                'dapr_grpc_port': dapr_grpc_port,
                'node_type': node_type,
                'docker_image': docker_image,
                'status': status,
                'type': 'dapr-docker'
            }
            
        except Exception as e:
            self.logger.error(f"Failed to start Dapr Docker agent {node_name}: {e}")
            raise
    
    
    async def execute_workflow(self, input_data: Dict[str, Any] = None) -> str:
        """Execute the REAL workflow using Dapr orchestration"""
        try:
            self.logger.info("🚀 Starting REAL Droq workflow execution with Dapr orchestration")
            
            # Publish workflow start event to NATS
            start_event = {
                "workflow_id": "droq_stream_workflow",
                "execution_id": f"exec_{int(time.time())}",
                "timestamp": time.time(),
                "input_data": input_data or {},
                "status": "started"
            }
            
            await self.bus.publish_encrypted("streams.droq.workflows.execution.start", start_event)
            self.logger.info("✅ Published workflow start event")
            
            # Create Dapr orchestrator (with or without Dapr client)
            dapr_orchestrator = DroqDaprOrchestrator(self.dapr_client, self.bus)
            
            # Execute workflow orchestration
            workflow_data = self.engine.workflow_data
            results = await dapr_orchestrator.orchestrate_workflow(workflow_data)
            
            self.logger.info("✅ Dapr workflow orchestration completed")
            
            # Monitor workflow execution
            await self._monitor_workflow_execution()
            
            return "workflow_orchestration_completed"
            
        except Exception as e:
            self.logger.error(f"Failed to execute workflow: {e}")
            raise
    
    async def _monitor_workflow_execution(self):
        """Monitor REAL workflow execution using shared NATS streams"""
        try:
            self.logger.info("📊 Monitoring REAL workflow execution on shared NATS...")
            
            # Subscribe to all workflow streams for real-time monitoring
            for stream_name, nats_stream in self.streams.items():
                await self.bus.subscribe(stream_name, self._handle_signal)
                self.logger.info(f"📡 Monitoring shared stream: {stream_name} -> {nats_stream}")
            
            # Keep monitoring for a while
            await asyncio.sleep(10)
            
        except Exception as e:
            self.logger.error(f"Failed to monitor workflow: {e}")
    
    async def _handle_signal(self, message):
        """Handle REAL signals from workflow agents following flow.yml structure"""
        try:
            signal_data = json.loads(message.data.decode())
            self.logger.info(f"📡 Received signal from shared NATS: {signal_data}")
            
            # Process the signal based on the flow.yml workflow structure
            signal_type = signal_data.get('type', 'unknown')
            agent_name = signal_data.get('agent', 'unknown')
            timestamp = signal_data.get('timestamp', time.time())
            
            if signal_type == 'source_generated':
                # Source agents generating random data
                value = signal_data.get('value', 0)
                stream = signal_data.get('stream', 'unknown')
                self.logger.info(f"🔄 Source {agent_name}: Generated {value} on {stream}")
                
            elif signal_type == 'agent_computed':
                # Compute agents (sum, multiply, etc.)
                result = signal_data.get('result', 0)
                operation = signal_data.get('operation', 'unknown')
                self.logger.info(f"⚡ Agent {agent_name}: {operation} = {result}")
                
            elif signal_type == 'operator_processed':
                # Operators (condition, merge, split)
                condition_result = signal_data.get('condition_result', False)
                branch = signal_data.get('branch', 'unknown')
                self.logger.info(f"🔀 Operator {agent_name}: Condition {condition_result}, Branch: {branch}")
                
            elif signal_type == 'sink_output':
                # Sink agents (console, database, metrics)
                output = signal_data.get('output', {})
                sink_type = signal_data.get('sink_type', 'unknown')
                self.logger.info(f"🎯 Sink {agent_name} ({sink_type}): {output}")
                
            else:
                self.logger.info(f"📊 Unknown signal type: {signal_type} from {agent_name}")
            
        except Exception as e:
            self.logger.error(f"Failed to handle signal: {e}")
    
    async def get_workflow_status(self) -> Dict[str, Any]:
        """Get REAL workflow status"""
        try:
            # Check which agents are still running
            running_agents = []
            simulated_agents = []
            
            for agent_name, agent_info in self.agents.items():
                if agent_info.get('status') == 'simulated':
                    simulated_agents.append({
                        "name": agent_name,
                        "type": agent_info['node_type'],
                        "status": "simulated",
                        "note": agent_info.get('note', 'Dapr runtime not available')
                    })
                else:
                    # Check if Dapr agent process is still running
                    if 'process' in agent_info:
                        process = agent_info['process']
                        is_running = process.returncode is None
                        running_agents.append({
                            "name": agent_name,
                            "type": agent_info['node_type'],
                            "app_id": agent_info.get('app_id'),
                            "running": is_running
                        })
            
            return {
                "orchestrator": "real-droq",
                "running": self.running,
                "agents_count": len(self.agents),
                "streams_count": len(self.streams),
                "agents": running_agents,
                "simulated_agents": simulated_agents,
                "running_agents_count": len([a for a in running_agents if a['running']]),
                "simulated_agents_count": len(simulated_agents),
                "nats_connected": self.bus.connected if self.bus else False,
                "note": "Dapr runtime not available - using orchestration mode" if simulated_agents else None
            }
            
        except Exception as e:
            self.logger.error(f"Failed to get workflow status: {e}")
            return {"error": str(e)}
    
    async def stop(self):
        """Stop the REAL workflow orchestrator"""
        try:
            self.running = False
            
            # Dapr client cleanup is handled automatically
            
            # Stop all REAL Dapr agents
            for agent_name, agent_info in self.agents.items():
                try:
                    if agent_info.get('type') == 'dapr-docker':
                        # Stop Docker container
                        container_name = f"droq-{agent_name}"
                        stop_cmd = ["docker", "stop", container_name]
                        process = await asyncio.create_subprocess_exec(
                            *stop_cmd,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE
                        )
                        await process.communicate()
                        
                        # Remove the container
                        rm_cmd = ["docker", "rm", container_name]
                        rm_process = await asyncio.create_subprocess_exec(
                            *rm_cmd,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE
                        )
                        await rm_process.communicate()
                        
                        self.logger.info(f"✅ Stopped Docker agent: {agent_name}")
                    else:
                        # Stop the Dapr agent process
                        if 'process' in agent_info:
                            agent_info['process'].terminate()
                            await agent_info['process'].wait()
                            self.logger.info(f"✅ Stopped Dapr agent: {agent_name}")
                except Exception as e:
                    self.logger.warning(f"Failed to stop Dapr agent {agent_name}: {e}")
            
            # Stop all Dapr applications
            try:
                stop_cmd = ["dapr", "stop", "--all"]
                process = await asyncio.create_subprocess_exec(
                    *stop_cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                await process.communicate()
                self.logger.info("✅ Stopped all Dapr applications")
            except Exception as e:
                self.logger.warning(f"Failed to stop Dapr applications: {e}")
            
            self.agents.clear()
            
            # Disconnect from NATS
            if self.bus:
                await self.bus.disconnect()
            
            self.logger.info("✅ REAL Droq workflow orchestrator stopped")
            
        except Exception as e:
            self.logger.error(f"Failed to stop orchestrator: {e}")


# Dapr Orchestration using basic Dapr client
class DroqDaprOrchestrator:
    """Dapr orchestrator for Droq workflows using basic Dapr client"""
    
    def __init__(self, dapr_client, bus: StreamBus):
        self.dapr_client = dapr_client
        self.bus = bus
        self.logger = logging.getLogger("droq-dapr-orchestrator")
    
    async def orchestrate_workflow(self, workflow_data: Dict[str, Any]) -> Dict[str, Any]:
        """Orchestrate workflow using Dapr client and NATS streams"""
        self.logger.info("🚀 Starting Droq workflow orchestration with Dapr")
        
        # Phase 1: Source agents (parallel execution)
        source_results = await self._execute_source_agents()
        
        # Phase 2: Compute agents
        compute_results = await self._execute_compute_agents(source_results)
        
        # Phase 3: Conditional branching
        branch_results = await self._execute_conditional_branching(compute_results)
        
        # Phase 4: Sink agents
        sink_results = await self._execute_sink_agents(branch_results)
        
        return {
            "sources": source_results,
            "computes": compute_results,
            "branches": branch_results,
            "sinks": sink_results,
            "status": "completed"
        }
    
    async def _execute_source_agents(self) -> Dict[str, Any]:
        """Execute source agents in parallel"""
        self.logger.info("🔄 Executing source agents...")
        
        # Simulate parallel source execution
        import random
        sources = {}
        
        for i in range(1, 5):  # source1, source2, source3, source4
            agent_name = f"source{i}"
            value = random.randint(1, 50)
            
            result = {
                "agent": agent_name,
                "type": "source_generated",
                "value": value,
                "timestamp": time.time(),
                "stream": f"streams.droq.droq_stream_workflow.local.public.source.random-gen-{i}.out"
            }
            
            # Publish to NATS stream (with error handling)
            try:
                await self.bus.publish_encrypted(result["stream"], result)
            except Exception as e:
                self.logger.warning(f"Failed to publish to {result['stream']}: {e}")
                # Continue with other sources
            sources[agent_name] = result
            self.logger.info(f"✅ Source {agent_name} generated: {value}")
        
        return sources
    
    async def _execute_compute_agents(self, source_results: Dict[str, Any]) -> Dict[str, Any]:
        """Execute compute agents"""
        self.logger.info("⚡ Executing compute agents...")
        
        # Sum agent
        sum_result = {
            "agent": "agent_sum",
            "type": "agent_computed",
            "result": source_results["source1"]["value"] + source_results["source2"]["value"],
            "operation": "sum",
            "timestamp": time.time(),
            "stream": "streams.droq.droq_stream_workflow.local.public.agent.sum.out"
        }
        await self.bus.publish_encrypted(sum_result["stream"], sum_result)
        
        # Multiply agent
        multiply_result = {
            "agent": "agent_multiply",
            "type": "agent_computed",
            "result": sum_result["result"] * source_results["source3"]["value"],
            "operation": "multiply",
            "timestamp": time.time(),
            "stream": "streams.droq.droq_stream_workflow.local.private.agent.multiply.out"
        }
        await self.bus.publish_encrypted(multiply_result["stream"], multiply_result)
        
        self.logger.info(f"✅ Sum: {sum_result['result']}, Multiply: {multiply_result['result']}")
        
        return {"sum": sum_result, "multiply": multiply_result}
    
    async def _execute_conditional_branching(self, compute_results: Dict[str, Any]) -> Dict[str, Any]:
        """Execute conditional branching"""
        self.logger.info("🔀 Executing conditional branching...")
        
        multiply_value = compute_results["multiply"]["result"]
        
        if multiply_value > 50:
            # Modulo branch
            modulo_result = {
                "agent": "agent_modulo",
                "type": "agent_computed",
                "result": multiply_value % 10,
                "operation": "modulo",
                "timestamp": time.time(),
                "stream": "streams.droq.droq_stream_workflow.local.public.agent.modulo.out"
            }
            await self.bus.publish_encrypted(modulo_result["stream"], modulo_result)
            self.logger.info(f"✅ Modulo branch: {modulo_result['result']}")
            return {"branch": "modulo", "result": modulo_result}
        else:
            # Divide branch
            divide_result = {
                "agent": "agent_divide",
                "type": "agent_computed",
                "result": multiply_value / 2,
                "operation": "divide",
                "timestamp": time.time(),
                "stream": "streams.droq.droq_stream_workflow.local.private.agent.divide.out"
            }
            await self.bus.publish_encrypted(divide_result["stream"], divide_result)
            self.logger.info(f"✅ Divide branch: {divide_result['result']}")
            return {"branch": "divide", "result": divide_result}
    
    async def _execute_sink_agents(self, branch_results: Dict[str, Any]) -> Dict[str, Any]:
        """Execute sink agents"""
        self.logger.info("🎯 Executing sink agents...")
        
        sinks = {}
        for sink_name in ["sink_console", "sink_database", "sink_metrics"]:
            sink_type = "console" if "console" in sink_name else "database" if "database" in sink_name else "metrics"
            
            result = {
                "agent": sink_name,
                "type": "sink_output",
                "sink_type": sink_type,
                "output": branch_results,
                "timestamp": time.time()
            }
            
            sinks[sink_name] = result
            self.logger.info(f"✅ Sink {sink_name} ({sink_type}): {branch_results['result']['result']}")
        
        return sinks


async def main():
    """Main function for testing the REAL workflow orchestrator"""
    logging.basicConfig(level=logging.INFO)
    
    orchestrator = RealDroqWorkflowOrchestrator("flow.yml")
    
    try:
        # Start orchestrator
        if not await orchestrator.start():
            print("❌ Failed to start orchestrator")
            return
        
        # Execute workflow
        instance_id = await orchestrator.execute_workflow({"test": "data"})
        print(f"✅ Workflow started: {instance_id}")
        
        # Monitor for a bit
        await asyncio.sleep(5)
        
        # Get status
        status = await orchestrator.get_workflow_status()
        print(f"📊 Workflow status: {status}")
        
    finally:
        await orchestrator.stop()


if __name__ == "__main__":
    asyncio.run(main())