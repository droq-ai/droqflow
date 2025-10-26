#!/usr/bin/env python3
"""
Unified Operator Runner

Generic operator runner that can handle all operator types (condition, merge, split).
"""

import asyncio
import json
import logging
import sys
import os
from pathlib import Path
from typing import Dict, Any

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

from sdk.agent import AgentSDK
from condition import ConditionOperator
from merge import MergeOperator
from split import SplitOperator


class UnifiedOperatorRunner:
    """Unified runner for all operator types"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("unified-operator-runner")
        self.operator = None
        self.operator_type = ""
        self.config = {}
    
    async def initialize(self):
        """Initialize the operator runner"""
        try:
            # Get operator type from environment or metadata
            self.operator_type = os.getenv("OPERATOR_TYPE", "condition")
            
            # Load metadata if available
            metadata_path = Path(__file__).parent / "metadata.json"
            if metadata_path.exists():
                with open(metadata_path, 'r') as f:
                    metadata = json.load(f)
            else:
                # Create default metadata
                metadata = {
                    "did": f"did:droq:operator:{self.operator_type}-v1",
                    "streams": {"subscribe": [], "publish": []},
                    "config": {}
                }
            
            # Initialize SDK
            self.sdk = AgentSDK("metadata.json")
            
            # Connect to NATS using environment variable
            nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
            await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
            
            # Initialize appropriate operator
            if self.operator_type == "condition":
                self.operator = ConditionOperator()
            elif self.operator_type == "merge":
                self.operator = MergeOperator()
            elif self.operator_type == "split":
                self.operator = SplitOperator()
            else:
                raise ValueError(f"Unknown operator type: {self.operator_type}")
            
            # Configure operator
            self.config = metadata.get("config", {})
            self.operator.configure(self.config)
            
            # Set streams if available
            if hasattr(self.operator, 'set_streams'):
                input_streams = metadata.get("streams", {}).get("subscribe", [])
                output_streams = metadata.get("streams", {}).get("publish", [])
                if self.operator_type == "merge":
                    self.operator.set_streams(input_streams, output_streams[0] if output_streams else "")
                elif self.operator_type == "split":
                    self.operator.set_streams(input_streams[0] if input_streams else "", output_streams)
            
            self.logger.info(f"Unified operator runner initialized for {self.operator_type}")
            
        except Exception as e:
            self.logger.error(f"Failed to initialize unified operator runner: {e}")
            raise
    
    async def process_message(self, message, stream_path: str = ""):
        """Process incoming message using the appropriate operator"""
        try:
            # Handle both string and dict messages
            if isinstance(message, str):
                data = json.loads(message)
            elif isinstance(message, dict):
                data = message
            else:
                self.logger.error(f"Unexpected message type: {type(message)}")
                return
            
            if self.operator_type == "condition":
                # Condition operator
                result = self.operator.process_message(data)
                if result.get("target"):
                    await self.sdk.publish_message(result["target"], result)
                    self.logger.info(f"Condition routed to {result['target']}")
            
            elif self.operator_type == "merge":
                # Merge operator
                result = self.operator.process_message(stream_path, data)
                if result:
                    # Get output stream from config
                    output_streams = self.sdk.config.streams.get("publish", [])
                    if output_streams:
                        await self.sdk.publish_message(output_streams[0], result)
                        self.logger.info(f"Merge published result")
            
            elif self.operator_type == "split":
                # Split operator
                routing_decisions = self.operator.process_message(data)
                for decision in routing_decisions:
                    target = decision["target"]
                    output_data = decision["data"]
                    await self.sdk.publish_message(target, output_data)
                    self.logger.info(f"Split routed to {target}")
            
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    async def run(self):
        """Main operator loop"""
        try:
            await self.initialize()
            
            # Get input streams from metadata
            input_streams = self.sdk.config.streams.get("subscribe", [])
            self.logger.info(f"Found {len(input_streams)} input streams: {input_streams}")
            
            if not input_streams:
                self.logger.warning("No input streams configured")
                return
            
            # Subscribe to input streams
            if self.operator_type == "merge":
                # Merge operator can have multiple inputs - run subscriptions concurrently
                tasks = []
                for i, stream in enumerate(input_streams):
                    try:
                        # Create a simple handler that captures the stream name
                        async def handler(message, stream_name=stream):
                            await self.process_message(message, stream_name)
                        
                        # Create a task for each subscription
                        task = asyncio.create_task(self.sdk.subscribe_to_stream(stream, handler))
                        tasks.append(task)
                        self.logger.info(f"Created subscription task {i+1}/{len(input_streams)}: {stream}")
                    except Exception as e:
                        self.logger.error(f"Failed to create subscription task {i+1}/{len(input_streams)} ({stream}): {e}")
                
                # Wait for all subscription tasks to complete (they run forever)
                if tasks:
                    self.logger.info(f"Starting {len(tasks)} concurrent subscriptions")
                    await asyncio.gather(*tasks)
            else:
                # Condition and split operators have single input
                await self.sdk.subscribe_to_stream(
                    input_streams[0],
                    self.process_message
                )
            
            self.logger.info(f"Unified operator runner started for {self.operator_type}")
            
            # Keep running
            while True:
                await asyncio.sleep(1)
                
        except KeyboardInterrupt:
            self.logger.info("Unified operator runner stopped by user")
        except Exception as e:
            self.logger.error(f"Unified operator runner error: {e}")
            raise


async def main():
    """Main entry point"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    runner = UnifiedOperatorRunner()
    await runner.run()


if __name__ == "__main__":
    asyncio.run(main())
