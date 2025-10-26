#!/usr/bin/env python3
"""
Console Sink Agent for Stream Workflow Engine

Consumes messages from input streams and logs them to console.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

from sdk.agent import AgentSDK


class ConsoleSinkAgent:
    """Agent that logs messages to console"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("console-sink-agent")
        self.output_format = "json"
        self.log_level = "info"
    
    async def initialize(self):
        """Initialize the agent"""
        self.sdk = AgentSDK("metadata.json")
        
        # Connect to NATS using environment variable
        import os
        nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
        await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
        
        # Load configuration from metadata
        config = self.sdk.config.config
        self.output_format = config.get('output_format', 'json')
        self.log_level = config.get('log_level', 'info')
        
        self.logger.info(f"Console sink agent initialized: format={self.output_format}, level={self.log_level}")
    
    async def _handle_message(self, data):
        """Handle incoming message"""
        try:
            if self.output_format == "json":
                print(f"📥 SINK: {json.dumps(data, indent=2)}")
            elif self.output_format == "text":
                value = data.get('value', 'N/A')
                operation = data.get('operation', 'unknown')
                timestamp = data.get('timestamp', 'N/A')
                print(f"📥 SINK: {operation}={value} @ {timestamp}")
            else:
                print(f"📥 SINK: {data}")
            
            self.logger.info(f"Processed message: {data.get('value', 'N/A')}")
            
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    async def start(self):
        """Start the agent"""
        await self.initialize()
        
        # Register message handler for the input stream
        input_streams = self.sdk.config.streams.get("subscribe", [])
        if input_streams:
            await self.sdk.subscribe_to_stream(input_streams[0], self._handle_message)
        
        # Keep the agent running and listening for messages
        self.logger.info("Console sink agent started and listening for messages...")
        try:
            while True:
                await asyncio.sleep(1)  # Keep alive
        except KeyboardInterrupt:
            self.logger.info("Console sink agent stopped")
        except Exception as e:
            self.logger.error(f"Console sink agent error: {e}")
            raise


async def main():
    """Main entry point"""
    agent = ConsoleSinkAgent()
    await agent.start()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Console sink agent stopped by user")
    except Exception as e:
        print(f"Console sink agent error: {e}")
        sys.exit(1)
