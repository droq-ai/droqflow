#!/usr/bin/env python3
"""
Shared Stream Bus for Droq Workflows

Provides a centralized stream bus infrastructure using NATS JetStream:
- Global stream namespace management
- Workflow-specific stream isolation
- Cross-workflow communication channels
- Stream lifecycle management
- Bus-level encryption and security
"""

import asyncio
import json
import logging
import time
from typing import Dict, Any, Optional, List, Callable
from pathlib import Path

try:
    import nats
    from nats.js import JetStreamContext
    from nats.js.api import StreamConfig, RetentionPolicy, StorageType
    NATS_AVAILABLE = True
except ImportError:
    NATS_AVAILABLE = False
    nats = None
    JetStreamContext = None

# Import encryption and NATS modules
try:
    from .encryption import StreamEncryption
    from .nats_client import NATSClient
    ENCRYPTION_AVAILABLE = True
except ImportError:
    ENCRYPTION_AVAILABLE = False
    StreamEncryption = None
    NATSClient = None


class StreamBus:
    """Shared stream bus for all Droq workflows"""
    
    def __init__(self, server_url: str = "nats://localhost:4222"):
        self.server_url = server_url
        self.nc = None
        self.js = None
        self.logger = logging.getLogger("stream-bus")
        self.workflows = {}
        self.global_streams = {}
        self.bus_encryption = None
        
        if not NATS_AVAILABLE:
            self.logger.warning("NATS not available - install nats-py")
        if not ENCRYPTION_AVAILABLE:
            self.logger.warning("Encryption not available - install PyNaCl")
    
    async def connect(self, bus_did: str = "did:droq:bus:global-v1", private_key: str = None):
        """Connect to NATS and initialize stream bus"""
        if not NATS_AVAILABLE:
            raise RuntimeError("NATS not available - install nats-py")
        
        try:
            # Connect to NATS
            self.nc = await nats.connect(self.server_url)
            self.js = self.nc.jetstream()
            self.logger.info(f"Connected to NATS at {self.server_url}")
            
            # Initialize bus encryption
            if ENCRYPTION_AVAILABLE:
                self.bus_encryption = StreamEncryption(bus_did, private_key)
                self.logger.info(f"Bus encryption initialized for {bus_did}")
            
            # Create global streams
            await self._create_global_streams()
            
        except Exception as e:
            self.logger.error(f"Failed to connect to stream bus: {e}")
            raise
    
    async def _create_global_streams(self):
        """Create global stream infrastructure"""
        try:
            # Global workflow registry stream
            await self._create_stream(
                name="DROQ_WORKFLOWS",
                subjects=["streams.droq.workflows.*"],
                description="Global workflow registry and management"
            )
            
            # Global agent registry stream
            await self._create_stream(
                name="DROQ_AGENTS",
                subjects=["streams.droq.agents.*"],
                description="Global agent registry and communication"
            )
            
            # Global monitoring stream
            await self._create_stream(
                name="DROQ_MONITORING",
                subjects=["streams.droq.monitoring.*"],
                description="Global monitoring and metrics"
            )
            
            # Global security stream
            await self._create_stream(
                name="DROQ_SECURITY",
                subjects=["streams.droq.security.*"],
                description="Global security and authentication"
            )
            
            self.logger.info("Global streams created successfully")
            
        except Exception as e:
            self.logger.error(f"Failed to create global streams: {e}")
            raise
    
    async def _create_stream(self, name: str, subjects: List[str], description: str = ""):
        """Create a NATS JetStream stream"""
        try:
            # Check if stream already exists
            try:
                await self.js.stream_info(name)
                self.logger.debug(f"Stream {name} already exists")
                return
            except:
                pass  # Stream doesn't exist, create it
            
            # Create stream configuration
            stream_config = StreamConfig(
                name=name,
                subjects=subjects,
                retention=RetentionPolicy.WORK_QUEUE,
                max_age=86400 * 30,  # 30 days
                storage=StorageType.FILE,
                description=description
            )
            
            # Create the stream
            await self.js.add_stream(stream_config)
            self.logger.info(f"Created stream {name}")
            
        except Exception as e:
            self.logger.error(f"Failed to create stream {name}: {e}")
            raise
    
    async def register_workflow(self, workflow_name: str, workflow_did: str, metadata: Dict[str, Any]):
        """Register a workflow with the stream bus"""
        try:
            # Create workflow-specific streams
            workflow_namespace = f"streams.droq.{workflow_name}"
            
            # Workflow sources stream
            await self._create_stream(
                name=f"WORKFLOW_{workflow_name.upper()}_SOURCES",
                subjects=[f"{workflow_namespace}.sources.*"],
                description=f"Sources for workflow {workflow_name}"
            )
            
            # Workflow agents stream
            await self._create_stream(
                name=f"WORKFLOW_{workflow_name.upper()}_AGENTS",
                subjects=[f"{workflow_namespace}.agents.*"],
                description=f"Agents for workflow {workflow_name}"
            )
            
            # Workflow sinks stream
            await self._create_stream(
                name=f"WORKFLOW_{workflow_name.upper()}_SINKS",
                subjects=[f"{workflow_namespace}.sinks.*"],
                description=f"Sinks for workflow {workflow_name}"
            )
            
            # Store workflow metadata
            self.workflows[workflow_name] = {
                "did": workflow_did,
                "namespace": workflow_namespace,
                "metadata": metadata,
                "created_at": time.time()
            }
            
            # Publish workflow registration
            registration_message = {
                "workflow_name": workflow_name,
                "workflow_did": workflow_did,
                "namespace": workflow_namespace,
                "metadata": metadata,
                "timestamp": time.time(),
                "action": "registered"
            }
            
            await self.publish_encrypted(
                f"streams.droq.workflows.{workflow_name}",
                registration_message,
                "did:droq:bus:global-v1"
            )
            
            self.logger.info(f"Registered workflow {workflow_name}")
            
        except Exception as e:
            self.logger.error(f"Failed to register workflow {workflow_name}: {e}")
            raise
    
    async def unregister_workflow(self, workflow_name: str):
        """Unregister a workflow from the stream bus"""
        try:
            if workflow_name in self.workflows:
                # Publish workflow unregistration
                unregistration_message = {
                    "workflow_name": workflow_name,
                    "timestamp": time.time(),
                    "action": "unregistered"
                }
                
                await self.publish_encrypted(
                    f"streams.droq.workflows.{workflow_name}",
                    unregistration_message,
                    "did:droq:bus:global-v1"
                )
                
                # Remove from local registry
                del self.workflows[workflow_name]
                
                self.logger.info(f"Unregistered workflow {workflow_name}")
            
        except Exception as e:
            self.logger.error(f"Failed to unregister workflow {workflow_name}: {e}")
            raise
    
    async def publish_encrypted(self, subject: str, message: Dict[str, Any], recipient_did: str = None):
        """Publish encrypted message to stream bus"""
        if not self.nc or not self.js:
            raise RuntimeError("Not connected to stream bus")
        
        try:
            # Encrypt message if encryption is available
            if self.bus_encryption and recipient_did:
                encrypted_message = self.bus_encryption.encrypt_message(message, recipient_did)
                self.logger.debug(f"Published encrypted message to {subject}")
            else:
                encrypted_message = message
                self.logger.debug(f"Published unencrypted message to {subject}")
            
            # Serialize message
            message_data = json.dumps(encrypted_message).encode('utf-8')
            
            # Publish to NATS JetStream
            ack = await self.js.publish(subject, message_data)
            self.logger.info(f"Message published to {subject}, ack: {ack}")
            
            return ack
            
        except Exception as e:
            self.logger.error(f"Failed to publish message to {subject}: {e}")
            raise
    
    async def subscribe_encrypted(self, subject: str, handler: Callable, queue_group: str = None):
        """Subscribe to encrypted messages from stream bus"""
        if not self.nc or not self.js:
            raise RuntimeError("Not connected to stream bus")
        
        try:
            # Create encrypted message handler
            async def encrypted_handler(msg):
                try:
                    # Deserialize message
                    message_data = json.loads(msg.data.decode('utf-8'))
                    
                    # Decrypt message if encryption is available
                    if self.bus_encryption and message_data.get("encrypted", False):
                        decrypted_message = self.bus_encryption.decrypt_message(message_data)
                        if self.bus_encryption.verify_message_integrity(message_data):
                            await handler(decrypted_message)
                        else:
                            self.logger.warning(f"Message integrity verification failed for {subject}")
                    else:
                        await handler(message_data)
                        
                except Exception as e:
                    self.logger.error(f"Error processing message from {subject}: {e}")
            
            # Subscribe to NATS JetStream
            if queue_group:
                subscription = await self.js.pull_subscribe(subject, queue_group)
                
                # Start consuming messages with pull
                async def consume_messages():
                    while True:
                        try:
                            messages = await subscription.fetch(1, timeout=1.0)
                            for msg in messages:
                                await encrypted_handler(msg)
                        except Exception as e:
                            if "timeout" not in str(e).lower():
                                self.logger.error(f"Error consuming messages: {e}")
                            await asyncio.sleep(0.1)
                
                # Start the consumer in the background
                asyncio.create_task(consume_messages())
            else:
                # Use push subscription with callback
                await self.js.subscribe(subject, cb=encrypted_handler)
            
            self.logger.info(f"Subscribed to {subject} with encryption: {self.bus_encryption is not None}")
            
        except Exception as e:
            self.logger.error(f"Failed to subscribe to {subject}: {e}")
            raise
    
    async def get_workflow_info(self, workflow_name: str) -> Optional[Dict[str, Any]]:
        """Get information about a registered workflow"""
        return self.workflows.get(workflow_name)
    
    async def list_workflows(self) -> List[str]:
        """List all registered workflows"""
        return list(self.workflows.keys())
    
    async def get_stream_info(self, stream_name: str) -> Optional[Dict[str, Any]]:
        """Get information about a stream"""
        try:
            info = await self.js.stream_info(stream_name)
            return {
                "name": info.config.name,
                "subjects": info.config.subjects,
                "state": info.state,
                "description": info.config.description
            }
        except Exception as e:
            self.logger.error(f"Failed to get stream info for {stream_name}: {e}")
            return None
    
    async def list_streams(self) -> List[Dict[str, Any]]:
        """List all streams in the bus"""
        try:
            # Use the correct NATS API to list streams
            streams_info = await self.js.streams_info()
            streams = []
            
            for stream_info in streams_info:
                streams.append({
                    "name": stream_info.config.name,
                    "subjects": stream_info.config.subjects,
                    "state": stream_info.state,
                    "description": stream_info.config.description or ""
                })
            
            return streams
        except Exception as e:
            self.logger.error(f"Failed to list streams: {e}")
            return []
    
    async def disconnect(self):
        """Disconnect from stream bus"""
        if self.nc:
            await self.nc.close()
            self.logger.info("Disconnected from stream bus")
    
    def get_bus_status(self) -> Dict[str, Any]:
        """Get stream bus status"""
        return {
            "nats_available": NATS_AVAILABLE,
            "encryption_available": ENCRYPTION_AVAILABLE,
            "encryption_initialized": self.bus_encryption is not None,
            "connected": self.nc is not None,
            "workflows_registered": len(self.workflows),
            "server_url": self.server_url
        }
    
    @property
    def connected(self) -> bool:
        """Check if connected to NATS"""
        return self.nc is not None and not self.nc.is_closed


class WorkflowStreamManager:
    """Manager for workflow-specific streams within the bus"""
    
    def __init__(self, stream_bus: StreamBus, workflow_name: str):
        self.stream_bus = stream_bus
        self.workflow_name = workflow_name
        self.workflow_namespace = f"streams.droq.{workflow_name}"
        self.logger = logging.getLogger(f"workflow-{workflow_name}")
    
    async def create_agent_stream(self, agent_name: str, agent_did: str, stream_type: str = "agent"):
        """Create a stream for a specific agent"""
        try:
            stream_name = f"WORKFLOW_{self.workflow_name.upper()}_{agent_name.upper()}"
            subject = f"{self.workflow_namespace}.{stream_type}.{agent_name}"
            
            # Create agent stream
            await self.stream_bus._create_stream(
                name=stream_name,
                subjects=[f"{subject}.*"],
                description=f"{stream_type.title()} stream for {agent_name} in workflow {self.workflow_name}"
            )
            
            self.logger.info(f"Created {stream_type} stream for {agent_name}")
            return subject
            
        except Exception as e:
            self.logger.error(f"Failed to create {stream_type} stream for {agent_name}: {e}")
            raise
    
    async def publish_to_agent(self, agent_name: str, message: Dict[str, Any], agent_did: str = None):
        """Publish message to a specific agent"""
        subject = f"{self.workflow_namespace}.agent.{agent_name}.in"
        return await self.stream_bus.publish_encrypted(subject, message, agent_did)
    
    async def subscribe_to_agent(self, agent_name: str, handler: Callable, agent_did: str = None):
        """Subscribe to messages from a specific agent"""
        subject = f"{self.workflow_namespace}.agent.{agent_name}.out"
        return await self.stream_bus.subscribe_encrypted(subject, handler)
    
    async def get_workflow_streams(self) -> List[Dict[str, Any]]:
        """Get all streams for this workflow"""
        try:
            all_streams = await self.stream_bus.list_streams()
            workflow_streams = [
                stream for stream in all_streams
                if self.workflow_name.upper() in stream["name"]
            ]
            return workflow_streams
        except Exception as e:
            self.logger.error(f"Failed to get workflow streams: {e}")
            return []


# Example usage
if __name__ == "__main__":
    async def test_stream_bus():
        """Test stream bus functionality"""
        logging.basicConfig(level=logging.INFO)
        
        # Create stream bus
        bus = StreamBus("nats://localhost:4222")
        
        try:
            # Connect to bus
            await bus.connect()
            
            # Register a test workflow
            await bus.register_workflow(
                "test_workflow",
                "did:droq:workflow:test-v1",
                {"description": "Test workflow for stream bus"}
            )
            
            # List workflows
            workflows = await bus.list_workflows()
            print(f"Registered workflows: {workflows}")
            
            # List streams
            streams = await bus.list_streams()
            print(f"Available streams: {len(streams)}")
            
            print("✅ Stream bus test completed")
            
        except Exception as e:
            print(f"❌ Stream bus test failed: {e}")
        finally:
            await bus.disconnect()
    
    # Run test
    asyncio.run(test_stream_bus())
