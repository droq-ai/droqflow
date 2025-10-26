#!/usr/bin/env python3
"""
Agent Registry Service

Manages agent registration and lifecycle:
- Register new agents
- Track agent status
- Manage agent streams
- Handle agent authentication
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

class AgentRegistry:
    """Agent registry service"""
    
    def __init__(self, nats_url: str, registry_did: str):
        self.nats_url = nats_url
        self.registry_did = registry_did
        self.bus = None
        self.logger = logging.getLogger("agent-registry")
        self.registered_agents = {}
    
    async def start(self):
        """Start the agent registry service"""
        try:
            # Create stream bus
            self.bus = StreamBus(self.nats_url)
            await self.bus.connect(self.registry_did)
            self.logger.info(f"Agent registry started with DID: {self.registry_did}")
            
            # Subscribe to agent registration events
            await self.bus.subscribe_encrypted(
                "streams.droq.agents.*",
                self.handle_agent_event
            )
            
            self.logger.info("✅ Agent registry service running")
            
            # Keep service running
            while True:
                await asyncio.sleep(1)
                
        except Exception as e:
            self.logger.error(f"❌ Agent registry failed: {e}")
            raise
    
    async def handle_agent_event(self, message):
        """Handle agent registration events"""
        try:
            action = message.get("action")
            agent_did = message.get("agent_did")
            
            if action == "registered":
                await self.register_agent(message)
            elif action == "unregistered":
                await self.unregister_agent(agent_did)
            else:
                self.logger.warning(f"Unknown agent action: {action}")
                
        except Exception as e:
            self.logger.error(f"Error handling agent event: {e}")
    
    async def register_agent(self, agent_data):
        """Register a new agent"""
        agent_did = agent_data["agent_did"]
        agent_name = agent_data.get("agent_name", "unknown")
        public_key = agent_data.get("public_key")
        workflow = agent_data.get("workflow")
        
        # Store agent info
        self.registered_agents[agent_did] = {
            "name": agent_name,
            "public_key": public_key,
            "workflow": workflow,
            "registered_at": time.time(),
            "status": "active"
        }
        
        self.logger.info(f"✅ Registered agent: {agent_name} ({agent_did})")
        
        # Publish registration confirmation
        confirmation = {
            "agent_did": agent_did,
            "agent_name": agent_name,
            "status": "registered",
            "timestamp": time.time()
        }
        
        await self.bus.publish_encrypted(
            f"streams.droq.agents.{agent_did}.status",
            confirmation,
            agent_did
        )
    
    async def unregister_agent(self, agent_did):
        """Unregister an agent"""
        if agent_did in self.registered_agents:
            agent_info = self.registered_agents[agent_did]
            agent_info["status"] = "unregistered"
            agent_info["unregistered_at"] = time.time()
            
            self.logger.info(f"✅ Unregistered agent: {agent_info['name']} ({agent_did})")
            
            # Publish unregistration confirmation
            confirmation = {
                "agent_did": agent_did,
                "status": "unregistered",
                "timestamp": time.time()
            }
            
            await self.bus.publish_encrypted(
                f"streams.droq.agents.{agent_did}.status",
                confirmation,
                agent_did
            )
    
    async def get_agent_info(self, agent_did: str):
        """Get information about a registered agent"""
        return self.registered_agents.get(agent_did)
    
    async def list_agents(self):
        """List all registered agents"""
        return list(self.registered_agents.keys())

async def main():
    """Main agent registry service"""
    logging.basicConfig(level=logging.INFO)
    
    nats_url = os.getenv("NATS_URL", "nats://localhost:4222")
    registry_did = os.getenv("REGISTRY_DID", "did:droq:registry:agents-v1")
    
    registry = AgentRegistry(nats_url, registry_did)
    await registry.start()

if __name__ == "__main__":
    asyncio.run(main())
