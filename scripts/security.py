#!/usr/bin/env python3
"""
Security Service

Manages security and authentication:
- Agent authentication
- Key management
- Security events
- Access control
"""

import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path

# Add SDK to path
sys.path.append(str(Path(__file__).parent.parent / "sdk"))

from sdk.registry import StreamBus

class SecurityService:
    """Security service for authentication and access control"""
    
    def __init__(self, nats_url: str, security_did: str):
        self.nats_url = nats_url
        self.security_did = security_did
        self.bus = None
        self.logger = logging.getLogger("security-service")
        self.authenticated_agents = {}
    
    async def start(self):
        """Start the security service"""
        try:
            # Create stream bus
            self.bus = StreamBus(self.nats_url)
            await self.bus.connect(self.security_did)
            self.logger.info(f"Security service started with DID: {self.security_did}")
            
            # Subscribe to security events
            await self.bus.subscribe_encrypted(
                "streams.droq.security.*",
                self.handle_security_event
            )
            
            self.logger.info("✅ Security service running")
            
            # Keep service running
            while True:
                await asyncio.sleep(1)
                
        except Exception as e:
            self.logger.error(f"❌ Security service failed: {e}")
            raise
    
    async def handle_security_event(self, message):
        """Handle security events"""
        try:
            event_type = message.get("event_type")
            agent_did = message.get("agent_did")
            
            if event_type == "authentication_request":
                await self.handle_authentication(message)
            elif event_type == "key_rotation":
                await self.handle_key_rotation(message)
            else:
                self.logger.warning(f"Unknown security event: {event_type}")
                
        except Exception as e:
            self.logger.error(f"Error handling security event: {e}")
    
    async def handle_authentication(self, auth_data):
        """Handle agent authentication"""
        agent_did = auth_data["agent_did"]
        public_key = auth_data.get("public_key")
        
        # Simple authentication (in production, use proper key verification)
        if public_key:
            self.authenticated_agents[agent_did] = {
                "public_key": public_key,
                "authenticated_at": time.time(),
                "status": "authenticated"
            }
            
            self.logger.info(f"✅ Authenticated agent: {agent_did}")
            
            # Publish authentication confirmation
            confirmation = {
                "agent_did": agent_did,
                "status": "authenticated",
                "timestamp": time.time()
            }
            
            await self.bus.publish_encrypted(
                f"streams.droq.security.{agent_did}.auth",
                confirmation,
                agent_did
            )
        else:
            self.logger.warning(f"❌ Authentication failed for agent: {agent_did}")
    
    async def handle_key_rotation(self, key_data):
        """Handle key rotation events"""
        agent_did = key_data["agent_did"]
        new_public_key = key_data.get("new_public_key")
        
        if agent_did in self.authenticated_agents:
            self.authenticated_agents[agent_did]["public_key"] = new_public_key
            self.authenticated_agents[agent_did]["key_rotated_at"] = time.time()
            
            self.logger.info(f"✅ Key rotated for agent: {agent_did}")
            
            # Publish key rotation confirmation
            confirmation = {
                "agent_did": agent_did,
                "status": "key_rotated",
                "timestamp": time.time()
            }
            
            await self.bus.publish_encrypted(
                f"streams.droq.security.{agent_did}.key_rotation",
                confirmation,
                agent_did
            )
    
    async def is_agent_authenticated(self, agent_did: str) -> bool:
        """Check if agent is authenticated"""
        return agent_did in self.authenticated_agents and \
               self.authenticated_agents[agent_did]["status"] == "authenticated"
    
    async def get_agent_public_key(self, agent_did: str) -> str:
        """Get agent's public key"""
        if agent_did in self.authenticated_agents:
            return self.authenticated_agents[agent_did]["public_key"]
        return None

async def main():
    """Main security service"""
    logging.basicConfig(level=logging.INFO)
    
    nats_url = os.getenv("NATS_URL", "nats://localhost:4222")
    security_did = os.getenv("SECURITY_DID", "did:droq:security:global-v1")
    
    security = SecurityService(nats_url, security_did)
    await security.start()

if __name__ == "__main__":
    asyncio.run(main())
