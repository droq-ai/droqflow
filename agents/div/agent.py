#!/usr/bin/env python3
"""
Divide Agent for Stream Workflow Engine

Applies division operation to input values.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

from sdk.agent import AgentSDK


class DivideAgent:
    """Agent that applies division operation to input values"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("divide-agent")
        self.divisor = 2  # Default divisor from config
    
    async def initialize(self):
        """Initialize the agent"""
        try:
            # Load metadata
            metadata_path = Path(__file__).parent / "metadata.json"
            with open(metadata_path, 'r') as f:
                metadata = json.load(f)
            
            # Initialize SDK
            self.sdk = AgentSDK("metadata.json")
            
            # Connect to NATS using environment variable
            import os
            nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
            await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
            
            # Get divisor from config
            self.divisor = metadata.get("config", {}).get("parameters", {}).get("divisor", 2)
            
            self.logger.info(f"Divide agent initialized with divisor: {self.divisor}")
            
        except Exception as e:
            self.logger.error(f"Failed to initialize divide agent: {e}")
            raise
    
    async def process_message(self, message):
        """Process incoming message and apply division operation"""
        try:
            # Handle both string and dict messages
            if isinstance(message, str):
                data = json.loads(message)
            elif isinstance(message, dict):
                data = message
            else:
                self.logger.error(f"Unexpected message type: {type(message)}")
                return
                
            value = data.get("value", 0)
            
            # Apply division operation
            result = value / self.divisor
            
            # Create output message
            output_data = {
                "value": result,
                "original_value": value,
                "divisor": self.divisor,
                "timestamp": data.get("timestamp"),
                "source": "divide-agent"
            }
            
            # Get output stream from metadata
            output_streams = self.sdk.config.streams.get("publish", [])
            if output_streams:
                await self.sdk.publish_message(output_streams[0], output_data)
            else:
                self.logger.error("No output stream configured")
                return
            
            self.logger.info(f"Division operation: {value} / {self.divisor} = {result}")
            
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    async def run(self):
        """Main agent loop"""
        try:
            await self.initialize()
            
            # Subscribe to input streams from metadata
            input_streams = self.sdk.config.streams.get("subscribe", [])
            for stream in input_streams:
                await self.sdk.subscribe_to_stream(stream, self.process_message)
            
            self.logger.info("Divide agent started, waiting for messages...")
            
            # Keep running
            while True:
                await asyncio.sleep(1)
                
        except KeyboardInterrupt:
            self.logger.info("Divide agent stopped by user")
        except Exception as e:
            self.logger.error(f"Divide agent error: {e}")
            raise


async def main():
    """Main entry point"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    agent = DivideAgent()
    await agent.run()


if __name__ == "__main__":
    asyncio.run(main())
