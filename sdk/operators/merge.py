#!/usr/bin/env python3
"""
Merge Operator Logic

Generic fan-in merge operator for workflow engines.
"""

import json
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime


class MergeOperator:
    """Generic merge operator for combining multiple input streams"""
    
    def __init__(self):
        self.logger = logging.getLogger("merge-operator")
        self.buffers: Dict[str, List[Any]] = {}
        self.merge_strategy = "wait_all"
        self.timeout_ms = 5000
        self.combine_method = "object"
        self.input_streams: List[str] = []
        self.output_stream: str = ""
    
    def configure(self, config: Dict[str, Any]):
        """Configure the operator from workflow definition"""
        self.merge_strategy = config.get("merge_strategy", "wait_all")
        self.timeout_ms = config.get("timeout_ms", 5000)
        self.combine_method = config.get("combine_method", "object")
        
        self.logger.info(f"Merge operator configured:")
        self.logger.info(f"  Strategy: {self.merge_strategy}")
        self.logger.info(f"  Timeout: {self.timeout_ms}ms")
        self.logger.info(f"  Combine method: {self.combine_method}")
    
    def merge_streams(self, stream_data: Dict[str, List[Any]]) -> Dict[str, Any]:
        """Merge data from multiple streams"""
        result = {}
        
        for stream_name, data_list in stream_data.items():
            if data_list:
                # Take the first (most recent) value from each stream
                result[stream_name] = data_list[0]
            else:
                result[stream_name] = None
        
        return result
    
    def set_streams(self, input_streams: List[str], output_stream: str):
        """Set input and output streams"""
        self.input_streams = input_streams
        self.output_stream = output_stream
        
        # Initialize buffers for each input stream
        for stream in input_streams:
            stream_name = self._extract_stream_name(stream)
            self.buffers[stream_name] = []
        
        self.logger.info(f"Streams configured:")
        self.logger.info(f"  Input streams: {len(input_streams)}")
        self.logger.info(f"  Output stream: {output_stream}")
    
    def _extract_stream_name(self, stream_path: str) -> str:
        """Extract a meaningful name from stream path"""
        # Extract the last meaningful part of the stream name
        parts = stream_path.split('.')
        if len(parts) >= 2:
            return f"{parts[-2]}_{parts[-1]}"  # e.g., "agent_sum.out" -> "sum_out"
        return stream_path.replace('.', '_')
    
    def add_to_buffer(self, stream_name: str, data: Any):
        """Add data to appropriate buffer"""
        if stream_name in self.buffers:
            self.buffers[stream_name].append(data)
            self.logger.debug(f"Added to {stream_name} buffer: {data}")
    
    def should_merge(self) -> bool:
        """Check if we should trigger a merge based on strategy"""
        if self.merge_strategy == "wait_all":
            # Wait for at least one message from each stream
            return all(len(buffer) > 0 for buffer in self.buffers.values())
        elif self.merge_strategy == "wait_any":
            # Wait for at least one message from any stream
            return any(len(buffer) > 0 for buffer in self.buffers.values())
        elif self.merge_strategy == "immediate":
            # Merge immediately when any message arrives
            return True
        else:
            return False
    
    def combine_data(self) -> Dict[str, Any]:
        """Combine data from all buffers based on combine method"""
        if self.combine_method == "object":
            # Create object with stream_id: value pairs
            combined = {}
            for stream_name, buffer in self.buffers.items():
                if buffer:
                    latest = buffer[-1]  # Get latest message
                    combined[f"{stream_name}_value"] = latest.get("value")
                    combined[f"{stream_name}_timestamp"] = latest.get("timestamp")
                    combined[f"{stream_name}_data"] = latest  # Full message
            
            return combined
        elif self.combine_method == "array":
            # Simple array of all values
            all_values = []
            for buffer in self.buffers.values():
                if buffer:
                    all_values.extend([msg.get("value") for msg in buffer])
            return {"values": all_values}
        elif self.combine_method == "latest":
            # Only latest values from each stream
            latest_values = {}
            for stream_name, buffer in self.buffers.items():
                if buffer:
                    latest_values[stream_name] = buffer[-1]
            return latest_values
        else:
            # Default: return all data
            return {"merged_data": {name: buffer for name, buffer in self.buffers.items()}}
    
    def clear_buffers(self):
        """Clear all buffers"""
        for buffer in self.buffers.values():
            buffer.clear()
    
    def process_message(self, stream_path: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process incoming message and return merged result if ready"""
        try:
            stream_name = self._extract_stream_name(stream_path)
            self.add_to_buffer(stream_name, data)
            
            # Check if we should merge
            if self.should_merge():
                # Combine data
                combined_data = self.combine_data()
                
                # Add metadata
                output_data = {
                    **combined_data,
                    "timestamp": datetime.utcnow().isoformat(),
                    "source": "merge-operator",
                    "merge_strategy": self.merge_strategy,
                    "input_streams": self.input_streams
                }
                
                self.logger.info(f"Merged data from {len([b for b in self.buffers.values() if b])} streams")
                
                # Clear buffers based on strategy
                if self.merge_strategy != "immediate":
                    self.clear_buffers()
                
                return output_data
            
            return None
            
        except Exception as e:
            self.logger.error(f"Error processing message from {stream_path}: {e}")
            return None
