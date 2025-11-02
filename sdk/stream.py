#!/usr/bin/env python3
"""
NATS JetStream Client Module

Provides NATS JetStream integration with:
- Encrypted message publishing/subscribing
- Agent public key management
- Stream-based routing with encryption
- Real-time encrypted communication
"""

import json
import asyncio
import logging
from typing import Dict, Any, Optional, Callable, List
from pathlib import Path

try:
    import nats
    from nats.js import JetStreamContext
    from nats.js.api import StreamConfig, RetentionPolicy, DiscardPolicy, StorageType
    NATS_AVAILABLE = True
except ImportError:
    NATS_AVAILABLE = False
    nats = None
    JetStreamContext = None

# Import encryption module
try:
    from .encryption import StreamEncryption, StreamSecurityManager
    ENCRYPTION_AVAILABLE = True
except ImportError:
    ENCRYPTION_AVAILABLE = False
    StreamEncryption = None
    StreamSecurityManager = None


class NATSClient:
    """NATS JetStream client with encryption support"""
    
    def __init__(self, server_url: str = "nats://localhost:4222", workflow_namespace: str = None, flow_yml_path: str = None):
        self.server_url = server_url
        self.workflow_namespace = workflow_namespace
        self.flow_yml_path = flow_yml_path
        self.nc = None
        self.js = None
        self.encryption = None
        self.security_manager = None
        self.logger = logging.getLogger("nats-client")
        self.subscriptions = {}
        
        if not NATS_AVAILABLE:
            self.logger.warning("NATS not available - install nats-py")
        if not ENCRYPTION_AVAILABLE:
            self.logger.warning("Encryption not available - install PyNaCl")
    
    async def connect(self, agent_did: str, private_key: str = None):
        """Connect to NATS server and initialize encryption"""
        if not NATS_AVAILABLE:
            raise RuntimeError("NATS not available - install nats-py")
        
        try:
            # Connect to NATS
            self.nc = await nats.connect(self.server_url)
            self.js = self.nc.jetstream()
            self.logger.info(f"Connected to NATS at {self.server_url}")
            
            # Initialize encryption
            if ENCRYPTION_AVAILABLE:
                self.encryption = StreamEncryption(agent_did, private_key)
                self.security_manager = StreamSecurityManager(self.workflow_namespace)
                self.logger.info(f"Encryption initialized for {agent_did}")
            
            # Create individual agent streams if namespace provided
            if self.workflow_namespace:
                await self._create_agent_streams()
            
        except Exception as e:
            self.logger.error(f"Failed to connect to NATS: {e}")
            raise
    
    async def _create_agent_streams(self):
        """Create individual NATS JetStreams for each agent stream"""
        try:
            # Read streams from flow.yml instead of hardcoding
            agent_streams = await self._get_streams_from_flow_yml()
            
            for subject in agent_streams:
                try:
                    # Convert subject to valid stream name
                    stream_name = subject.replace('.', '_').replace(':', '_').upper()
                    
                    # Check if stream already exists
                    try:
                        await self.js.stream_info(stream_name)
                        self.logger.info(f"Stream {stream_name} already exists")
                        continue
                    except:
                        pass  # Stream doesn't exist, create it
                    
                    # Create stream configuration for individual agent stream
                    stream_config = StreamConfig(
                        name=stream_name,
                        subjects=[subject],
                        retention=RetentionPolicy.INTEREST,
                        max_age=3600,  # 1 hour
                        max_msgs=10000,
                        max_bytes=1024*1024,  # 1MB
                        storage=StorageType.MEMORY,
                        discard=DiscardPolicy.OLD
                    )
                    
                    # Create the stream
                    await self.js.add_stream(stream_config)
                    self.logger.info(f"Created agent stream {stream_name} for subject {subject}")
                    
                except Exception as e:
                    self.logger.warning(f"Failed to create stream {subject}: {e}")
                    # Continue with other streams
                    
        except Exception as e:
            self.logger.error(f"Failed to create agent streams: {e}")
            raise
    
    async def _get_streams_from_flow_yml(self):
        """Read stream definitions from flow.yml"""
        try:
            import yaml
            import os
            
            # Use provided flow_yml_path or look for flow.yml in common locations
            if self.flow_yml_path:
                flow_yml_path = self.flow_yml_path
            else:
                flow_paths = [
                    "/app/flow.yml",
                    "./flow.yml", 
                    "../flow.yml",
                    "../../flow.yml"
                ]
                
                flow_yml_path = None
                for path in flow_paths:
                    if os.path.exists(path):
                        flow_yml_path = path
                        break
                
                if not flow_yml_path:
                    raise FileNotFoundError("flow.yml not found. Please provide flow_yml_path parameter or ensure flow.yml exists in /app/flow.yml")
            
            if not os.path.exists(flow_yml_path):
                raise FileNotFoundError(f"flow.yml not found at specified path: {flow_yml_path}")
            
            with open(flow_yml_path, 'r') as f:
                flow_config = yaml.safe_load(f)
            
            streams = []
            workflow = flow_config.get('workflow', {})
            nodes = workflow.get('nodes', [])
            
            # Extract all input and output streams from nodes
            for node in nodes:
                # Add output streams
                if 'output' in node:
                    streams.append(node['output'])
                
                # Add input streams
                if 'inputs' in node:
                    if isinstance(node['inputs'], list):
                        streams.extend(node['inputs'])
                    else:
                        streams.append(node['inputs'])
            
            # Also extract streams from the streams section
            streams_section = workflow.get('streams', {})
            if streams_section:
                # Add sources
                if 'sources' in streams_section:
                    streams.extend(streams_section['sources'])
                
                # Add internal streams
                if 'internal' in streams_section:
                    streams.extend(streams_section['internal'])
                
                # Add sinks
                if 'sinks' in streams_section:
                    streams.extend(streams_section['sinks'])
            
            # Remove duplicates and return
            unique_streams = list(set(streams))
            self.logger.info(f"Found {len(unique_streams)} streams in flow.yml: {unique_streams}")
            return unique_streams
            
        except Exception as e:
            self.logger.error(f"Failed to read flow.yml: {e}")
            raise RuntimeError(f"Cannot proceed without flow.yml configuration: {e}")
    
    async def _create_agent_stream(self, stream_name: str, subject: str):
        """Create NATS JetStream for individual agent"""
        try:
            # Check if stream already exists
            try:
                await self.js.stream_info(stream_name)
                self.logger.info(f"Stream {stream_name} already exists")
                return
            except:
                pass  # Stream doesn't exist, create it
            
            # Create stream configuration
            stream_config = StreamConfig(
                name=stream_name,
                subjects=[subject],
                retention=RetentionPolicy.INTEREST,
                max_age=86400 * 7,  # 7 days
                storage=nats.js.api.StorageType.FILE
            )
            
            # Create the stream
            await self.js.add_stream(stream_config)
            self.logger.info(f"Created stream {stream_name}")
            
        except Exception as e:
            self.logger.error(f"Failed to create agent stream {stream_name}: {e}")
            raise
    
    async def publish_encrypted(self, subject: str, message: Dict[str, Any], recipient_did: str = None):
        """Publish encrypted message to NATS JetStream"""
        if not self.nc or not self.js:
            raise RuntimeError("Not connected to NATS")
        
        try:
            # Encrypt message if encryption is available
            if self.encryption and recipient_did:
                encrypted_message = self.encryption.encrypt_message(message, recipient_did)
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
        """Subscribe to encrypted messages from NATS JetStream"""
        if not self.nc or not self.js:
            raise RuntimeError("Not connected to NATS")
        
        try:
            # Create encrypted message handler
            async def encrypted_handler(msg):
                try:
                    # Deserialize message
                    message_data = json.loads(msg.data.decode('utf-8'))
                    
                    # Decrypt message if encryption is available
                    if self.encryption and message_data.get("encrypted", False):
                        decrypted_message = self.encryption.decrypt_message(message_data)
                        if self.encryption.verify_message_integrity(message_data):
                            await handler(decrypted_message)
                        else:
                            self.logger.warning(f"Message integrity verification failed for {subject}")
                    else:
                        await handler(message_data)
                        
                except Exception as e:
                    self.logger.error(f"Error processing message from {subject}: {e}")
            
            # Subscribe to NATS JetStream (with fallback to create a workflow stream on NotFound)
            try:
                if queue_group:
                    subscription = await self.js.pull_subscribe(subject, queue_group)
                else:
                    subscription = await self.js.subscribe(subject)
            except Exception as e:
                # Try to ensure a stream for this exact subject, then retry once
                await self._ensure_stream_for_subject(subject)
                if queue_group:
                    subscription = await self.js.pull_subscribe(subject, queue_group)
                else:
                    subscription = await self.js.subscribe(subject)
            
            self.subscriptions[subject] = subscription
            self.logger.info(f"Subscribed to {subject} with encryption: {self.encryption is not None}")
            
            # Start consuming messages
            async for msg in subscription.messages:
                await encrypted_handler(msg)
            
        except Exception as e:
            self.logger.error(f"Failed to subscribe to {subject}: {e}")
            raise

    async def _ensure_stream_for_subject(self, subject: str):
        """Ensure a JetStream exists for the specific subject (no WORKFLOW_* naming).
        The stream name is derived from the subject by sanitizing to JS-safe characters.
        """
        try:
            # Derive a deterministic, JS-safe stream name from the subject
            safe_name = subject.replace('.', '_').replace(':', '_').replace('*', 'STAR').replace('>', 'GT')
            stream_name = safe_name.upper()

            try:
                await self.js.stream_info(stream_name)
                self.logger.info(f"Stream {stream_name} already exists for {subject}")
            except Exception:
                cfg = StreamConfig(name=stream_name, subjects=[subject], retention=RetentionPolicy.INTEREST)
                await self.js.add_stream(cfg)
                self.logger.info(f"Created stream {stream_name} for subject {subject}")
        except Exception as e:
            self.logger.warning(f"Could not ensure stream for subject {subject}: {e}")
    
    async def pull_messages(self, subject: str, batch_size: int = 1, timeout: float = 1.0):
        """Pull messages from NATS JetStream (for pull-based consumers)"""
        if not self.nc or not self.js:
            raise RuntimeError("Not connected to NATS")
        
        try:
            # Get subscription
            if subject not in self.subscriptions:
                subscription = await self.js.pull_subscribe(subject, "agent_consumer")
                self.subscriptions[subject] = subscription
            else:
                subscription = self.subscriptions[subject]
            
            # Pull messages
            messages = await subscription.fetch(batch_size, timeout=timeout)
            
            processed_messages = []
            for msg in messages:
                try:
                    # Deserialize message
                    message_data = json.loads(msg.data.decode('utf-8'))
                    
                    # Decrypt message if encryption is available
                    if self.encryption and message_data.get("encrypted", False):
                        decrypted_message = self.encryption.decrypt_message(message_data)
                        if self.encryption.verify_message_integrity(message_data):
                            processed_messages.append(decrypted_message)
                        else:
                            self.logger.warning(f"Message integrity verification failed for {subject}")
                    else:
                        processed_messages.append(message_data)
                    
                    # Acknowledge message
                    await msg.ack()
                    
                except Exception as e:
                    self.logger.error(f"Error processing message: {e}")
                    await msg.nak()  # Negative acknowledge
            
            return processed_messages
            
        except Exception as e:
            self.logger.error(f"Failed to pull messages from {subject}: {e}")
            raise
    
    async def disconnect(self):
        """Disconnect from NATS server"""
        if self.nc:
            await self.nc.close()
            self.logger.info("Disconnected from NATS")
    
    def get_public_key(self) -> Optional[str]:
        """Get agent's public key for encryption"""
        if self.encryption:
            return self.encryption.get_public_key()
        return None
    
    def get_encryption_status(self) -> Dict[str, bool]:
        """Get encryption status"""
        return {
            "nats_available": NATS_AVAILABLE,
            "encryption_available": ENCRYPTION_AVAILABLE,
            "encryption_initialized": self.encryption is not None,
            "connected": self.nc is not None
        }


class NATSManager:
    """Manager for multiple NATS connections in a workflow"""
    
    def __init__(self, workflow_namespace: str):
        self.workflow_namespace = workflow_namespace
        self.clients = {}
        self.logger = logging.getLogger("nats-manager")
    
    async def create_agent_client(self, agent_did: str, private_key: str = None, server_url: str = "nats://localhost:4222"):
        """Create NATS client for an agent"""
        client = NATSClient(server_url, self.workflow_namespace)
        await client.connect(agent_did, private_key)
        self.clients[agent_did] = client
        self.logger.info(f"Created NATS client for {agent_did}")
        return client
    
    async def publish_to_agent(self, from_agent: str, to_agent: str, subject: str, message: Dict[str, Any]):
        """Publish message from one agent to another"""
        if from_agent not in self.clients:
            raise ValueError(f"No client found for agent {from_agent}")
        
        client = self.clients[from_agent]
        await client.publish_encrypted(subject, message, to_agent)
    
    async def disconnect_all(self):
        """Disconnect all clients"""
        for client in self.clients.values():
            await client.disconnect()
        self.clients.clear()
        self.logger.info("Disconnected all NATS clients")


# Example usage
if __name__ == "__main__":
    async def test_nats_encryption():
        """Test NATS with encryption"""
        logging.basicConfig(level=logging.INFO)
        
        # Test agent DIDs
        agent1_did = "did:droq:agent:sum-v1"
        agent2_did = "did:droq:agent:multiply-v1"
        
        # Create NATS manager
        manager = NATSManager("streams.droq.droq_stream_workflow")
        
        try:
            # Create clients for both agents
            client1 = await manager.create_agent_client(agent1_did)
            client2 = await manager.create_agent_client(agent2_did)
            
            # Test message
            test_message = {
                "value": 42,
                "timestamp": 1234567890,
                "source": "test"
            }
            
            # Publish from agent1 to agent2
            subject = "streams.droq.droq_stream_workflow.local.public.agent.sum.out"
            await manager.publish_to_agent(agent1_did, agent2_did, subject, test_message)
            
            print("✅ NATS encryption test completed")
            
        except Exception as e:
            print(f"❌ NATS encryption test failed: {e}")
        finally:
            await manager.disconnect_all()
    
    # Run test
    asyncio.run(test_nats_encryption())
