#!/usr/bin/env python3
"""
Workflow Registry Service

Manages workflow registration and lifecycle:
- Register new workflows
- Unregister completed workflows
- Track workflow status
- Manage workflow streams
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

class WorkflowRegistry:
    """Workflow registry service"""
    
    def __init__(self, nats_url: str, registry_did: str):
        self.nats_url = nats_url
        self.registry_did = registry_did
        self.bus = None
        self.logger = logging.getLogger("workflow-registry")
        self.registered_workflows = {}
    
    async def start(self):
        """Start the workflow registry service"""
        try:
            # Create stream bus
            self.bus = StreamBus(self.nats_url)
            await self.bus.connect(self.registry_did)
            self.logger.info(f"Workflow registry started with DID: {self.registry_did}")
            
            # Subscribe to workflow registration events
            await self.bus.subscribe_encrypted(
                "streams.droq.workflows.*",
                self.handle_workflow_event
            )
            
            self.logger.info("✅ Workflow registry service running")
            
            # Keep service running
            while True:
                await asyncio.sleep(1)
                
        except Exception as e:
            self.logger.error(f"❌ Workflow registry failed: {e}")
            raise
    
    async def handle_workflow_event(self, message):
        """Handle workflow registration events"""
        try:
            action = message.get("action")
            workflow_name = message.get("workflow_name")
            
            if action == "registered":
                await self.register_workflow(message)
            elif action == "unregistered":
                await self.unregister_workflow(workflow_name)
            else:
                self.logger.warning(f"Unknown workflow action: {action}")
                
        except Exception as e:
            self.logger.error(f"Error handling workflow event: {e}")
    
    async def register_workflow(self, workflow_data):
        """Register a new workflow"""
        workflow_name = workflow_data["workflow_name"]
        workflow_did = workflow_data["workflow_did"]
        namespace = workflow_data["namespace"]
        metadata = workflow_data["metadata"]
        
        # Store workflow info
        self.registered_workflows[workflow_name] = {
            "did": workflow_did,
            "namespace": namespace,
            "metadata": metadata,
            "registered_at": time.time(),
            "status": "active"
        }
        
        self.logger.info(f"✅ Registered workflow: {workflow_name} ({workflow_did})")
        
        # Publish registration confirmation
        confirmation = {
            "workflow_name": workflow_name,
            "workflow_did": workflow_did,
            "namespace": namespace,
            "status": "registered",
            "timestamp": time.time()
        }
        
        await self.bus.publish_encrypted(
            f"streams.droq.workflows.{workflow_name}.status",
            confirmation,
            workflow_did
        )
    
    async def unregister_workflow(self, workflow_name):
        """Unregister a workflow"""
        if workflow_name in self.registered_workflows:
            workflow_info = self.registered_workflows[workflow_name]
            workflow_info["status"] = "unregistered"
            workflow_info["unregistered_at"] = time.time()
            
            self.logger.info(f"✅ Unregistered workflow: {workflow_name}")
            
            # Publish unregistration confirmation
            confirmation = {
                "workflow_name": workflow_name,
                "status": "unregistered",
                "timestamp": time.time()
            }
            
            await self.bus.publish_encrypted(
                f"streams.droq.workflows.{workflow_name}.status",
                confirmation,
                workflow_info["did"]
            )
    
    async def get_workflow_info(self, workflow_name: str):
        """Get information about a registered workflow"""
        return self.registered_workflows.get(workflow_name)
    
    async def list_workflows(self):
        """List all registered workflows"""
        return list(self.registered_workflows.keys())

async def main():
    """Main workflow registry service"""
    logging.basicConfig(level=logging.INFO)
    
    nats_url = os.getenv("NATS_URL", "nats://localhost:4222")
    registry_did = os.getenv("REGISTRY_DID", "did:droq:registry:workflows-v1")
    
    registry = WorkflowRegistry(nats_url, registry_did)
    await registry.start()

if __name__ == "__main__":
    asyncio.run(main())
