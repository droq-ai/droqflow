#!/usr/bin/env python3
"""
Multiply Agent for Stream Workflow Engine

Multiplies values from input streams and publishes the result.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

from sdk.agent import AgentSDK


class MultiplyAgent:
    """Agent that multiplies values from input streams"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("multiply-agent")
        self.sum_buffer = []
        self.source3_buffer = []
    
    async def initialize(self):
        """Initialize the agent"""
        self.sdk = AgentSDK("metadata.json")
        # AgentSDK auto-initializes in constructor
        
        # Connect to NATS using environment variable
        import os
        nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
        await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
        
        # Register message handlers from metadata with retry logic
        # Use concurrent subscriptions to avoid blocking
        input_streams = self.sdk.config.streams.get("subscribe", [])
        self.logger.info(f"Found {len(input_streams)} input streams: {input_streams}")
        
        tasks = []
        for i, stream in enumerate(input_streams):
            self.logger.info(f"Processing stream {i}: {stream}")
            if i == 0:
                self.logger.info(f"Subscribing to sum stream: {stream}")
                task = asyncio.create_task(self._subscribe_with_retry(stream, self._handle_sum))
                tasks.append(task)
            elif i == 1:
                self.logger.info(f"Subscribing to source3 stream: {stream}")
                task = asyncio.create_task(self._subscribe_with_retry(stream, self._handle_source3))
                tasks.append(task)
        
        # Wait a moment for subscriptions to be established
        await asyncio.sleep(2)
        
        self.logger.info("Multiply agent initialized")
    
    async def _subscribe_with_retry(self, stream, handler, max_retries=10, delay=2):
        """Subscribe to stream with retry logic"""
        for attempt in range(max_retries):
            try:
                await self.sdk.subscribe_to_stream(stream, handler)
                self.logger.info(f"Successfully subscribed to {stream}")
                return
            except Exception as e:
                self.logger.warning(f"Failed to subscribe to {stream} (attempt {attempt + 1}/{max_retries}): {e}")
                if attempt < max_retries - 1:
                    await asyncio.sleep(delay)
                else:
                    self.logger.error(f"Failed to subscribe to {stream} after {max_retries} attempts")
                    raise
    
    async def _handle_sum(self, data):
        """Handle input from sum stream"""
        value = data.get('value', 0)
        self.sum_buffer.append(value)
        self.logger.info(f"Received from sum: {value}")
        await self._try_compute_multiply()
    
    async def _handle_source3(self, data):
        """Handle input from source3 stream"""
        value = data.get('value', 0)
        self.source3_buffer.append(value)
        self.logger.info(f"Received from source3: {value}")
        await self._try_compute_multiply()
    
    async def _try_compute_multiply(self):
        """Compute multiplication if we have values from both inputs"""
        if self.sum_buffer and self.source3_buffer:
            # Take the latest value from each input
            sum_val = self.sum_buffer.pop(0)
            source3_val = self.source3_buffer.pop(0)
            
            result = sum_val * source3_val
            
            # Publish result
            output_data = {
                'value': result,
                'sum_input': sum_val,
                'source3_input': source3_val,
                'operation': 'multiply',
                'timestamp': asyncio.get_event_loop().time()
            }
            
            # Get output stream from metadata
            output_streams = self.sdk.config.streams.get("publish", [])
            if output_streams:
                success = await self.sdk.publish_message(
                    output_streams[0],
                    output_data
                )
            else:
                self.logger.error("No output stream configured")
                return
            
            if success:
                self.logger.info(f"Published multiply result: {result} (from {sum_val} * {source3_val})")
            else:
                self.logger.error("Failed to publish multiply result")
    
    async def start(self):
        """Start the agent"""
        await self.initialize()
        # AgentSDK auto-starts
        
        # Keep the agent running and listening for messages
        self.logger.info("Multiply agent started and listening for messages...")
        try:
            while True:
                await asyncio.sleep(1)  # Keep alive
        except KeyboardInterrupt:
            self.logger.info("Multiply agent stopped")
        except Exception as e:
            self.logger.error(f"Multiply agent error: {e}")
            raise


async def main():
    """Main entry point"""
    agent = MultiplyAgent()
    await agent.start()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Multiply agent stopped by user")
    except Exception as e:
        print(f"Multiply agent error: {e}")
        sys.exit(1)
