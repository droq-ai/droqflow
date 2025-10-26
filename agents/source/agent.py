#!/usr/bin/env python3
"""
Random Source Agent for Stream Workflow Engine

Generates random values and publishes them to output streams.
"""

import asyncio
import json
import logging
import random
import sys
from pathlib import Path
from aiohttp import web
import os

# Add sdk directory to path
sys.path.append(str(Path(__file__).parent.parent.parent / "sdk"))

try:
    from sdk.agent import AgentSDK
except ImportError:
    # Fallback for when running with Dapr
    import os
    os.chdir(str(Path(__file__).parent.parent.parent))
    from sdk.agent import AgentSDK


class RandomSourceAgent:
    """Agent that generates random values"""
    
    def __init__(self):
        self.sdk = None
        self.logger = logging.getLogger("random-source-agent")
        self.running = False
        self.interval_ms = 1000
        self.range_min = 1
        self.range_max = 50
        self.generator_type = "random_integer"
        self.health_status = "starting"
        self.message_count = 0
        self.last_message_time = None
    
    async def initialize(self):
        """Initialize the agent"""
        # Determine metadata file based on container name or environment
        import os
        container_name = os.getenv("DAPR_APP_ID", "source1")
        # Extract just the source number (e.g., "droq-source1" -> "source1")
        if container_name.startswith("droq-"):
            source_name = container_name[5:]  # Remove "droq-" prefix
        else:
            source_name = container_name
        metadata_file = f"metadata-{source_name}.json"
        
        # Check if specific metadata file exists, otherwise use default
        if os.path.exists(metadata_file):
            self.sdk = AgentSDK(metadata_file)
        else:
            self.sdk = AgentSDK("metadata.json")
        
        # Connect to NATS using environment variable
        import os
        nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")
        await self.sdk.connect_to_nats(nats_url, "droq_stream_workflow")
        
        # Load configuration from metadata
        config = self.sdk.config.config
        self.interval_ms = config.get('interval_ms', 1000)
        self.range_min, self.range_max = config.get('range', [1, 50])
        self.generator_type = config.get('generator', 'random_integer')
        
        self.logger.info(f"Random source agent initialized: {self.generator_type}, range=[{self.range_min}, {self.range_max}], interval={self.interval_ms}ms")
        self.health_status = "ready"
    
    async def health_check(self, request):
        """Health check endpoint for Dapr"""
        health_data = {
            "status": self.health_status,
            "message_count": self.message_count,
            "last_message_time": self.last_message_time or "never",
            "generator_type": self.generator_type,
            "range": [self.range_min, self.range_max],
            "interval_ms": self.interval_ms,
            "nats_connected": self.sdk.nats_client.nc.is_connected if self.sdk and self.sdk.nats_client and self.sdk.nats_client.nc else False
        }
        
        status_code = 200 if self.health_status == "ready" else 503
        return web.json_response(health_data, status=status_code)
    
    async def start_health_server(self):
        """Start HTTP health check server"""
        app = web.Application()
        app.router.add_get('/health', self.health_check)
        app.router.add_get('/healthz', self.health_check)  # Kubernetes style
        
        # Get port from environment variable
        port = int(os.getenv("DAPR_APP_PORT", "3001"))
        
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '0.0.0.0', port)
        await site.start()
        
        self.logger.info(f"Health check server started on port {port}")
        return runner
    
    def _generate_value(self):
        """Generate a random value based on configuration"""
        if self.generator_type == "random_integer":
            return random.randint(self.range_min, self.range_max)
        elif self.generator_type == "random_float":
            return random.uniform(self.range_min, self.range_max)
        else:
            return random.randint(self.range_min, self.range_max)
    
    async def _publish_value(self):
        """Generate and publish a random value"""
        value = self._generate_value()
        
        output_data = {
            'value': value,
            'generator': self.generator_type,
            'timestamp': asyncio.get_event_loop().time()
        }
        
        # Publish to the configured output stream
        output_stream = self.sdk.config.streams['publish'][0]
        success = await self.sdk.publish_message(output_stream, output_data)
        
        if success:
            self.message_count += 1
            self.last_message_time = asyncio.get_event_loop().time()
            self.logger.info(f"Published random value: {value}")
        else:
            self.logger.error("Failed to publish random value")
    
    async def _generation_loop(self):
        """Main generation loop"""
        self.running = True
        while self.running:
            try:
                await self._publish_value()
                await asyncio.sleep(self.interval_ms / 1000.0)
            except Exception as e:
                self.logger.error(f"Error in generation loop: {e}")
                await asyncio.sleep(1)
    
    async def start(self):
        """Start the agent"""
        await self.initialize()
        
        # Start health check server
        health_runner = await self.start_health_server()
        
        # Start generation loop
        generation_task = asyncio.create_task(self._generation_loop())
        
        try:
            await generation_task
        except KeyboardInterrupt:
            self.logger.info("Random source agent stopped by user")
        finally:
            self.running = False
            self.health_status = "stopping"
            generation_task.cancel()
            await health_runner.cleanup()


async def main():
    """Main entry point"""
    agent = RandomSourceAgent()
    await agent.start()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Random source agent stopped by user")
    except Exception as e:
        print(f"Random source agent error: {e}")
        sys.exit(1)
