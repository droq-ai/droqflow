#!/usr/bin/env python3
"""
Sum Agent for Stream Workflow Engine

Sums values from two input streams and publishes the result.
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

from sdk.agent import AgentSDK


class SumAgent:
    """Agent that sums values from input streams"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("sum-agent")
        self.input1_buffer = []
        self.input2_buffer = []
    
    async def initialize(self):
        """Initialize the agent"""
        self.sdk = AgentSDK("metadata.json")
        
        # Connect to NATS using environment variable
        import os
        nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
        await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
        
        # Register message handlers from metadata with retry logic
        input_streams = self.sdk.config.streams.get("subscribe", [])
        self.logger.info(f"Found {len(input_streams)} input streams: {input_streams}")
        
        # Create concurrent subscription tasks instead of awaiting sequentially
        tasks = []
        for i, stream in enumerate(input_streams):
            self.logger.info(f"Processing stream {i}: {stream}")
            try:
                if i == 0:
                    self.logger.info(f"Subscribing to input1: {stream}")
                    task = asyncio.create_task(self._subscribe_with_retry(stream, self._handle_input1))
                    tasks.append(task)
                elif i == 1:
                    self.logger.info(f"Subscribing to input2: {stream}")
                    task = asyncio.create_task(self._subscribe_with_retry(stream, self._handle_input2))
                    tasks.append(task)
            except Exception as e:
                self.logger.error(f"Failed to subscribe to stream {i} ({stream}): {e}")
                # Continue with the next stream instead of stopping
        
        # Wait a moment for subscriptions to be established
        await asyncio.sleep(2)
        
        self.logger.info("Sum agent initialized")
    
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
    
    async def _handle_input1(self, data):
        """Handle input from stream 1"""
        value = data.get('value', 0)
        self.input1_buffer.append(value)
        self.logger.info(f"Received from input1: {value}")
        await self._try_compute_sum()
    
    async def _handle_input2(self, data):
        """Handle input from stream 2"""
        value = data.get('value', 0)
        self.input2_buffer.append(value)
        self.logger.info(f"Received from input2: {value}")
        await self._try_compute_sum()
    
    async def _try_compute_sum(self):
        """Compute sum if we have values from both inputs"""
        if self.input1_buffer and self.input2_buffer:
            # Take the latest value from each input
            val1 = self.input1_buffer.pop(0)
            val2 = self.input2_buffer.pop(0)
            
            result = val1 + val2
            
            # Publish result
            output_data = {
                'value': result,
                'input1': val1,
                'input2': val2,
                'operation': 'sum',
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
                self.logger.info(f"Published sum result: {result} (from {val1} + {val2})")
            else:
                self.logger.error("Failed to publish sum result")
    
    async def start(self):
        """Start the agent"""
        await self.initialize()
        # AgentSDK auto-starts
        
        # Keep the agent running and listening for messages
        self.logger.info("Sum agent started and listening for messages...")
        try:
            while True:
                await asyncio.sleep(1)  # Keep alive
        except KeyboardInterrupt:
            self.logger.info("Sum agent stopped")
        except Exception as e:
            self.logger.error(f"Sum agent error: {e}")
            raise


async def main():
    """Main entry point"""
    agent = SumAgent()
    await agent.start()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Sum agent stopped by user")
    except Exception as e:
        print(f"Sum agent error: {e}")
        sys.exit(1)
