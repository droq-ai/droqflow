#!/usr/bin/env python3
"""
Agent SDK for Individual Agents

This SDK is used by individual agents to:
- Load their metadata.json
- Access their configuration
- Interact with streams
- Handle authentication and permissions
"""

import json
import logging
import asyncio
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass

# Import encryption and NATS modules
try:
    from .encryption import StreamEncryption, StreamSecurityManager
    ENCRYPTION_AVAILABLE = True
except ImportError:
    ENCRYPTION_AVAILABLE = False
    StreamEncryption = None
    StreamSecurityManager = None

try:
    from .stream import NATSClient
    NATS_AVAILABLE = True
except ImportError:
    NATS_AVAILABLE = False
    NATSClient = None

try:
    from .keys import KeyManager
    KEY_MANAGEMENT_AVAILABLE = True
except ImportError:
    KEY_MANAGEMENT_AVAILABLE = False
    KeyManager = None


@dataclass
class StreamConfig:
    """Configuration for a stream connection"""
    name: str
    locality: str  # local, remote
    visibility: str  # public, private
    type: str  # source, agent, sink
    direction: str  # in, out
    encryption: bool = False


@dataclass
class AgentConfig:
    """Agent configuration loaded from metadata.json"""
    did: str
    public_key: str
    private_key: str
    streams: Dict[str, List[str]]
    permissions: Dict[str, List[str]]
    dependencies: Dict[str, List[str]]
    config: Dict[str, Any]
    source_code: Dict[str, str]


class AgentSDK:
    """SDK for individual agents to interact with the system"""
    
    def __init__(self, metadata_file: str = "metadata.json"):
        self.metadata_file = Path(metadata_file)
        self.config = None
        self.logger = logging.getLogger("agent-sdk")
        self.encryption: Optional[StreamEncryption] = None
        self.security_manager: Optional[StreamSecurityManager] = None
        self.nats_client: Optional[NATSClient] = None
        self._load_metadata()
        self._initialize_encryption()
    
    def _load_metadata(self) -> None:
        """Load agent metadata from metadata.json"""
        try:
            with open(self.metadata_file, 'r') as f:
                metadata = json.load(f)
            
            self.config = AgentConfig(
                did=metadata['did'],
                public_key=metadata['publicKey'],
                private_key=metadata['privateKey'],
                streams=metadata['streams'],
                permissions=metadata['permissions'],
                dependencies=metadata['dependencies'],
                config=metadata['config'],
                source_code=metadata.get('source_code', {})
            )
            
            self.logger.info(f"Loaded metadata for agent: {self.config.did}")
            
        except Exception as e:
            self.logger.error(f"Failed to load metadata: {e}")
            raise
    
    def _initialize_encryption(self):
        """Initialize encryption for the agent"""
        if not ENCRYPTION_AVAILABLE:
            self.logger.warning("Encryption not available - PyNaCl not installed")
            return
        
        try:
            if self.config:
                self.encryption = StreamEncryption(
                    did=self.config.did,
                    private_key=self.config.private_key
                )
                self.logger.info(f"Encryption initialized for {self.config.did}")
        except Exception as e:
            self.logger.error(f"Failed to initialize encryption: {e}")
    
    def encrypt_message(self, message: Dict[str, Any], recipient_did: str) -> Dict[str, Any]:
        """Encrypt a message for a specific recipient"""
        if not self.encryption:
            self.logger.warning("Encryption not available - sending unencrypted message")
            return message
        
        try:
            return self.encryption.encrypt_message(message, recipient_did)
        except Exception as e:
            self.logger.error(f"Failed to encrypt message: {e}")
            return message
    
    def decrypt_message(self, encrypted_message: Dict[str, Any]) -> Dict[str, Any]:
        """Decrypt a received message"""
        if not self.encryption:
            return encrypted_message
        
        try:
            return self.encryption.decrypt_message(encrypted_message)
        except Exception as e:
            self.logger.error(f"Failed to decrypt message: {e}")
            return encrypted_message
    
    def verify_message_integrity(self, message: Dict[str, Any]) -> bool:
        """Verify message integrity"""
        if not self.encryption:
            return True
        
        try:
            return self.encryption.verify_message_integrity(message)
        except Exception as e:
            self.logger.error(f"Failed to verify message integrity: {e}")
            return False
    
    def get_did(self) -> str:
        """Get the agent's DID"""
        return self.config.did
    
    def get_public_key(self) -> str:
        """Get the agent's public key"""
        return self.config.public_key
    
    def get_private_key(self) -> str:
        """Get the agent's private key"""
        return self.config.private_key
    
    def get_subscribe_streams(self) -> List[str]:
        """Get streams this agent should subscribe to"""
        return self.config.streams.get('subscribe', [])
    
    def get_publish_streams(self) -> List[str]:
        """Get streams this agent should publish to"""
        return self.config.streams.get('publish', [])
    
    def get_read_permissions(self) -> List[str]:
        """Get streams this agent has read permissions for"""
        return self.config.permissions.get('read', [])
    
    def get_write_permissions(self) -> List[str]:
        """Get streams this agent has write permissions for"""
        return self.config.permissions.get('write', [])
    
    def get_config(self, key: str = None) -> Any:
        """Get agent configuration"""
        if key:
            return self.config.config.get(key)
        return self.config.config
    
    def get_source_code_path(self) -> str:
        """Get the source code path for this agent"""
        return self.config.source_code.get('path', '')
    
    def get_source_code_type(self) -> str:
        """Get the source code type (local/remote)"""
        return self.config.source_code.get('type', 'local')
    
    def parse_stream_name(self, stream_name: str) -> StreamConfig:
        """Parse stream name to extract components"""
        # Format: streams.droq.{locality}.{visibility}.{type}.{name}.{direction}
        parts = stream_name.split('.')
        if len(parts) >= 6 and parts[0] == 'streams' and parts[1] == 'droq':
            return StreamConfig(
                name=stream_name,
                locality=parts[2],
                visibility=parts[3],
                type=parts[4],
                direction=parts[-1],
                encryption=parts[3] == 'private'
            )
        else:
            raise ValueError(f"Invalid stream name format: {stream_name}")
    
    def validate_stream_access(self, stream_name: str, operation: str) -> bool:
        """Validate if agent has access to a stream for the given operation"""
        if operation == 'read':
            return stream_name in self.get_read_permissions()
        elif operation == 'write':
            return stream_name in self.get_write_permissions()
        return False
    
    def get_stream_info(self, stream_name: str) -> Optional[StreamConfig]:
        """Get parsed information about a stream"""
        try:
            return self.parse_stream_name(stream_name)
        except ValueError:
            return None
    
    def log_agent_info(self) -> None:
        """Log agent information for debugging"""
        self.logger.info(f"Agent DID: {self.get_did()}")
        self.logger.info(f"Subscribe streams: {self.get_subscribe_streams()}")
        self.logger.info(f"Publish streams: {self.get_publish_streams()}")
        self.logger.info(f"Read permissions: {self.get_read_permissions()}")
        self.logger.info(f"Write permissions: {self.get_write_permissions()}")
    
    async def connect_to_streams(self) -> Dict[str, Any]:
        """Connect to streams (placeholder for actual implementation)"""
        # This would be implemented with actual stream connection logic
        # For now, just return connection status
        connections = {}
        
        for stream in self.get_subscribe_streams():
            if self.validate_stream_access(stream, 'read'):
                connections[stream] = {'status': 'connected', 'operation': 'read'}
            else:
                connections[stream] = {'status': 'denied', 'operation': 'read'}
        
        for stream in self.get_publish_streams():
            if self.validate_stream_access(stream, 'write'):
                connections[stream] = {'status': 'connected', 'operation': 'write'}
            else:
                connections[stream] = {'status': 'denied', 'operation': 'write'}
        
        return connections
    
    async def disconnect_from_streams(self) -> None:
        """Disconnect from streams (placeholder for actual implementation)"""
        self.logger.info("Disconnected from all streams")
    
    async def publish_message(self, stream_name: str, message: Dict[str, Any], recipient_did: str = None):
        """Publish an encrypted message to an output stream"""
        if self.has_write_permission(stream_name):
            # Use NATS client if available
            if self.nats_client:
                await self.nats_client.publish_encrypted(stream_name, message, recipient_did)
                self.logger.info(f"Agent {self.get_did()} published message to {stream_name}")
                return True
            else:
                # Fallback to local encryption
                if self.encryption and recipient_did:
                    encrypted_message = self.encrypt_message(message, recipient_did)
                    self.logger.info(f"Agent {self.get_did()} publishing encrypted message to {stream_name}")
                else:
                    encrypted_message = message
                    self.logger.info(f"Agent {self.get_did()} publishing unencrypted message to {stream_name}")
                
                self.logger.debug(f"Message: {encrypted_message}")
                return True
        else:
            self.logger.warning(f"Agent {self.get_did()} denied write access to {stream_name}")
            return False

    async def subscribe_to_stream(self, stream_name: str, handler):
        """Subscribe to an input stream with automatic decryption"""
        if self.has_read_permission(stream_name):
            self.logger.info(f"Agent {self.get_did()} subscribing to {stream_name}")
            
            # Use NATS client if available
            if self.nats_client:
                await self.nats_client.subscribe_encrypted(stream_name, handler)
            else:
                self.logger.warning("NATS client not available - using placeholder subscription")
        else:
            self.logger.warning(f"Agent {self.get_did()} denied read access to {stream_name}")
    
    async def connect_to_nats(self, server_url: str = "nats://localhost:4222", workflow_namespace: str = None, flow_yml_path: str = "/app/flow.yml"):
        """Connect to NATS JetStream"""
        if not NATS_AVAILABLE:
            self.logger.warning("NATS not available - install nats-py")
            return False
        
        try:
            self.nats_client = NATSClient(server_url, workflow_namespace, flow_yml_path)
            await self.nats_client.connect(self.get_did(), self.get_private_key())
            self.logger.info(f"Connected to NATS for agent {self.get_did()}")
            return True
        except Exception as e:
            self.logger.error(f"Failed to connect to NATS: {e}")
            return False
    
    async def disconnect_from_nats(self):
        """Disconnect from NATS JetStream"""
        if self.nats_client:
            await self.nats_client.disconnect()
            self.nats_client = None
            self.logger.info("Disconnected from NATS")
    
    def get_nats_status(self) -> Dict[str, Any]:
        """Get NATS connection status"""
        if self.nats_client:
            return self.nats_client.get_encryption_status()
        return {"connected": False, "nats_available": NATS_AVAILABLE}
    
    def has_read_permission(self, stream_name: str) -> bool:
        """Check if agent has read permission for a stream"""
        read_permissions = self.get_read_permissions()
        return stream_name in read_permissions
    
    def has_write_permission(self, stream_name: str) -> bool:
        """Check if agent has write permission for a stream"""
        write_permissions = self.get_write_permissions()
        return stream_name in write_permissions


def main():
    """Example usage of the Agent SDK"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Initialize SDK
    sdk = AgentSDK("metadata.json")
    
    # Log agent information
    sdk.log_agent_info()
    
    # Test stream parsing
    for stream in sdk.get_subscribe_streams():
        stream_info = sdk.get_stream_info(stream)
        if stream_info:
            print(f"Stream: {stream}")
            print(f"  Locality: {stream_info.locality}")
            print(f"  Visibility: {stream_info.visibility}")
            print(f"  Type: {stream_info.type}")
            print(f"  Direction: {stream_info.direction}")
            print(f"  Encryption: {stream_info.encryption}")
            print()


if __name__ == "__main__":
    main()