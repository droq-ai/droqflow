"""
Stream Topic Name Generator for Droq Workflows

Generates stream topic names following Droq conventions:
streams.droq.{workflow_name}.{environment}.{visibility}.{type}.{node_name}.{direction}
"""

from typing import Optional
from enum import Enum


class StreamVisibility(str, Enum):
    """Stream visibility levels."""
    PUBLIC = "public"
    PRIVATE = "private"


class StreamDirection(str, Enum):
    """Stream direction."""
    IN = "in"
    OUT = "out"


class StreamType(str, Enum):
    """Stream type categories."""
    SOURCE = "source"
    AGENT = "agent"
    OPERATOR = "operator"
    SINK = "sink"


def get_visibility_from_config(config: dict) -> str:
    """
    Determine stream visibility from node configuration.
    
    Args:
        config: Node configuration dictionary
    
    Returns:
        "public" or "private"
    """
    # Check encryption flag
    if config.get("encryption", False):
        return StreamVisibility.PRIVATE.value
    
    # Default to public
    return StreamVisibility.PUBLIC.value


def get_stream_type_from_node_type(node_type: str) -> str:
    """
    Map Droq node type to stream type category.
    
    Args:
        node_type: Droq node type (stream-source, compute, condition, etc.)
    
    Returns:
        Stream type category (source, agent, operator, sink)
    """
    type_map = {
        "stream-source": StreamType.SOURCE.value,
        "compute": StreamType.AGENT.value,
        "condition": StreamType.OPERATOR.value,
        "split": StreamType.OPERATOR.value,
        "merge": StreamType.OPERATOR.value,
        "stream-sink": StreamType.SINK.value,
    }
    return type_map.get(node_type, StreamType.AGENT.value)


def sanitize_for_stream_name(name: str) -> str:
    """
    Sanitize node name for use in stream topic.
    
    Args:
        name: Node name
    
    Returns:
        Sanitized name (lowercase, no special chars)
    """
    import re
    # Replace spaces and special chars with hyphens
    sanitized = re.sub(r'[^a-zA-Z0-9-]', '-', name)
    # Remove consecutive hyphens
    sanitized = re.sub(r'-+', '-', sanitized)
    # Remove leading/trailing hyphens
    sanitized = sanitized.strip('-')
    # Convert to lowercase
    sanitized = sanitized.lower()
    # Ensure it's not empty
    if not sanitized:
        sanitized = "node"
    return sanitized


def generate_stream_topic(
    workflow_name: str,
    environment: str,
    node_type: str,
    node_name: str,
    direction: str,
    config: Optional[dict] = None,
    visibility: Optional[str] = None,
) -> str:
    """
    Generate a stream topic name following Droq conventions.
    
    Args:
        workflow_name: Name of the workflow
        environment: Environment (local, remote, etc.)
        node_type: Type of node (stream-source, compute, etc.)
        node_name: Name of the node
        direction: Stream direction ("in" or "out")
        config: Optional node configuration (for visibility detection)
        visibility: Optional explicit visibility ("public" or "private")
    
    Returns:
        Stream topic name in format: streams.droq.{workflow}.{env}.{visibility}.{type}.{name}.{direction}
    """
    # Determine visibility
    if visibility is None:
        if config:
            visibility = get_visibility_from_config(config)
        else:
            visibility = StreamVisibility.PUBLIC.value
    
    # Get stream type category
    stream_type = get_stream_type_from_node_type(node_type)
    
    # Sanitize names
    sanitized_workflow = sanitize_for_stream_name(workflow_name)
    sanitized_env = sanitize_for_stream_name(environment)
    sanitized_node = sanitize_for_stream_name(node_name)
    
    # Ensure direction is valid
    if direction not in [StreamDirection.IN.value, StreamDirection.OUT.value]:
        direction = StreamDirection.OUT.value
    
    # Build stream topic
    return (
        f"streams.droq.{sanitized_workflow}.{sanitized_env}.{visibility}."
        f"{stream_type}.{sanitized_node}.{direction}"
    )


class StreamTopicGenerator:
    """Helper class for generating stream topics with workflow context."""
    
    def __init__(
        self,
        workflow_name: str,
        environment: str = "local",
    ):
        """
        Initialize stream topic generator with workflow context.
        
        Args:
            workflow_name: Name of the workflow
            environment: Environment name (default: "local")
        """
        self.workflow_name = workflow_name
        self.environment = environment
        self._generated_streams: dict[str, str] = {}
    
    def generate(
        self,
        node_type: str,
        node_name: str,
        direction: str,
        config: Optional[dict] = None,
        visibility: Optional[str] = None,
    ) -> str:
        """
        Generate stream topic for a node.
        
        Args:
            node_type: Type of node
            node_name: Name of the node
            direction: Stream direction ("in" or "out")
            config: Optional node configuration
            visibility: Optional explicit visibility
        
        Returns:
            Stream topic name
        """
        # Create cache key
        cache_key = f"{node_type}:{node_name}:{direction}"
        if cache_key in self._generated_streams:
            return self._generated_streams[cache_key]
        
        stream_topic = generate_stream_topic(
            self.workflow_name,
            self.environment,
            node_type,
            node_name,
            direction,
            config,
            visibility,
        )
        self._generated_streams[cache_key] = stream_topic
        return stream_topic
    
    def generate_input_stream(
        self,
        node_type: str,
        node_name: str,
        config: Optional[dict] = None,
    ) -> str:
        """Generate input stream topic for a node."""
        return self.generate(node_type, node_name, StreamDirection.IN.value, config)
    
    def generate_output_stream(
        self,
        node_type: str,
        node_name: str,
        config: Optional[dict] = None,
    ) -> str:
        """Generate output stream topic for a node."""
        return self.generate(node_type, node_name, StreamDirection.OUT.value, config)
    
    def get_all_streams(self) -> dict[str, str]:
        """Get all generated stream topics."""
        return self._generated_streams.copy()

