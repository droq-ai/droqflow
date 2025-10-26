#!/usr/bin/env python3
"""
Stream Bus Initializer

Initializes the shared stream bus infrastructure:
- Global workflow registry streams
- Global agent registry streams  
- Global monitoring streams
- Global security streams
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

# Add SDK to path
sys.path.append(str(Path(__file__).parent.parent / "sdk"))

from sdk.registry import StreamBus

async def initialize_stream_bus():
    """Initialize the shared stream bus"""
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("stream-bus-init")
    
    nats_url = os.getenv("NATS_URL", "nats://localhost:4222")
    bus_did = os.getenv("BUS_DID", "did:droq:bus:global-v1")
    
    logger.info(f"Initializing stream bus at {nats_url}")
    
    try:
        # Create stream bus
        bus = StreamBus(nats_url)
        
        # Connect to NATS
        await bus.connect(bus_did)
        logger.info("Connected to NATS JetStream")
        
        # Initialize global streams
        logger.info("Creating global streams...")
        
        # The global streams are created in the StreamBus._create_global_streams() method
        # This includes:
        # - DROQ_WORKFLOWS (streams.droq.workflows.*)
        # - DROQ_AGENTS (streams.droq.agents.*)
        # - DROQ_MONITORING (streams.droq.monitoring.*)
        # - DROQ_SECURITY (streams.droq.security.*)
        
        # List all streams to verify
        streams = await bus.list_streams()
        logger.info(f"Created {len(streams)} global streams:")
        for stream in streams:
            logger.info(f"  - {stream['name']}: {stream['subjects']}")
        
        # Get bus status
        status = bus.get_bus_status()
        logger.info(f"Stream bus status: {status}")
        
        logger.info("✅ Stream bus initialization completed successfully")
        
    except Exception as e:
        logger.error(f"❌ Stream bus initialization failed: {e}")
        sys.exit(1)
    finally:
        if 'bus' in locals():
            await bus.disconnect()

if __name__ == "__main__":
    asyncio.run(initialize_stream_bus())
