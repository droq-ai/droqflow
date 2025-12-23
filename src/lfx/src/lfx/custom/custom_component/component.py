from __future__ import annotations

import ast
import asyncio
import inspect
import os
from collections.abc import AsyncIterator, Iterator
from copy import deepcopy
from textwrap import dedent
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple, get_type_hints
from uuid import UUID
import uuid as uuid_module

import httpx
import nanoid
import pandas as pd
import yaml
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ValidationError

from lfx.base.tools.constants import (
    TOOL_OUTPUT_DISPLAY_NAME,
    TOOL_OUTPUT_NAME,
    TOOLS_METADATA_INFO,
    TOOLS_METADATA_INPUT_NAME,
)
from lfx.custom.tree_visitor import RequiredInputsVisitor
from lfx.exceptions.component import StreamingError
from lfx.field_typing import Tool  # noqa: TC001

# Lazy import to avoid circular dependency
# from lfx.graph.state.model import create_state_model
# Lazy import to avoid circular dependency
# from lfx.graph.utils import has_chat_output
from lfx.helpers.custom import format_type
from lfx.memory import astore_message, aupdate_messages, delete_message
from lfx.schema.artifact import get_artifact_type, post_process_raw
from lfx.schema.data import Data
from lfx.schema.dataframe import DataFrame
from lfx.schema.log import Log
from lfx.schema.message import ErrorMessage, Message
from lfx.schema.properties import Source
from lfx.template.field.base import UNDEFINED, Input, Output
from lfx.template.frontend_node.custom_components import ComponentFrontendNode
from lfx.utils.async_helpers import run_until_complete
from lfx.utils.util import find_closest_match
from lfx.log.logger import logger

from .custom_component import CustomComponent

if TYPE_CHECKING:
    from collections.abc import Callable

    from lfx.base.tools.component_tool import ComponentToolkit
    from lfx.events.event_manager import EventManager
    from lfx.graph.edge.schema import EdgeData
    from lfx.graph.vertex.base import Vertex
    from lfx.inputs.inputs import InputTypes
    from lfx.schema.log import LoggableType


_ComponentToolkit = None


def get_component_toolkit():
    global _ComponentToolkit  # noqa: PLW0603
    if _ComponentToolkit is None:
        from lfx.base.tools.component_tool import ComponentToolkit

        _ComponentToolkit = ComponentToolkit
    return _ComponentToolkit


BACKWARDS_COMPATIBLE_ATTRIBUTES = ["user_id", "vertex", "tracing_service"]
CONFIG_ATTRIBUTES = ["_display_name", "_description", "_icon", "_name", "_metadata"]

EXECUTOR_METADATA_CACHE: dict[str, dict[str, Any] | None] = {}


def _get_registry_service_url() -> str:
    return os.getenv("REGISTRY_SERVICE_URL", "http://localhost:8002")


def get_local_node_id() -> str:
    return os.getenv("CURRENT_NODE_ID", "langflow-executor-node")


def _fetch_executor_node_metadata(component_class: str) -> dict[str, Any] | None:
    """Query registry service for metadata describing which node owns a component."""
    if component_class in EXECUTOR_METADATA_CACHE:
        return EXECUTOR_METADATA_CACHE[component_class]

    registry_url = _get_registry_service_url()
    try:
        with httpx.Client(timeout=5.0) as client:
            response = client.get(
                f"{registry_url.rstrip('/')}/api/v1/components/{component_class}/node"
            )
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPStatusError:
        EXECUTOR_METADATA_CACHE[component_class] = None
        return None
    except httpx.HTTPError:
        EXECUTOR_METADATA_CACHE[component_class] = None
        return None
    except Exception:  # noqa: BLE001
        EXECUTOR_METADATA_CACHE[component_class] = None
        return None

    node = payload.get("node") or {}
    components_map = payload.get("components") or {}
    module_path = payload.get("module_path") or components_map.get(component_class)

    metadata = {
        "node_id": node.get("node_id"),
        "api_url": node.get("api_url"),
        "deployment_location": node.get("deployment_location"),
        "registry_url": registry_url,
        "module_path": module_path,
    }
    EXECUTOR_METADATA_CACHE[component_class] = metadata
    return metadata


class PlaceholderGraph(NamedTuple):
    """A placeholder graph structure for components, providing backwards compatibility.

    and enabling component execution without a full graph object.

    This lightweight structure contains essential information typically found in a complete graph,
    allowing components to function in isolation or in simplified contexts.

    Attributes:
        flow_id (str | None): Unique identifier for the flow, if applicable.
        user_id (str | None): Identifier of the user associated with the flow, if any.
        session_id (str | None): Identifier for the current session, if applicable.
        context (dict): Additional contextual information for the component's execution.
        flow_name (str | None): Name of the flow, if available.
    """

    flow_id: str | None
    user_id: str | None
    session_id: str | None
    context: dict
    flow_name: str | None


class Component(CustomComponent):
    inputs: list[InputTypes] = []
    outputs: list[Output] = []
    selected_output: str | None = None
    code_class_base_inheritance: ClassVar[str] = "Component"

    def __init__(self, **kwargs) -> None:
        # Initialize instance-specific attributes first
        if overlap := self._there_is_overlap_in_inputs_and_outputs():
            msg = f"Inputs and outputs have overlapping names: {overlap}"
            raise ValueError(msg)
        self._output_logs: dict[str, list[Log]] = {}
        self._current_output: str = ""
        self._metadata: dict = {}
        self._ctx: dict = {}
        self._code: str | None = None
        self._logs: list[Log] = []

        # Initialize component-specific collections
        self._inputs: dict[str, InputTypes] = {}
        self._outputs_map: dict[str, Output] = {}
        self._results: dict[str, Any] = {}
        self._attributes: dict[str, Any] = {}
        self._edges: list[EdgeData] = []
        self._components: list[Component] = []
        self._event_manager: EventManager | None = None
        self._state_model = None
        self._executor_node_metadata: dict[str, Any] | None = None

        # Process input kwargs
        inputs = {}
        config = {}
        for key, value in kwargs.items():
            if key.startswith("_"):
                config[key] = value
            elif key in CONFIG_ATTRIBUTES:
                config[key[1:]] = value
            else:
                inputs[key] = value

        self._parameters = inputs or {}
        self.set_attributes(self._parameters)

        # Store original inputs and config for reference
        self.__inputs = inputs
        self.__config = config or {}

        # Add unique ID if not provided
        if "_id" not in self.__config:
            self.__config |= {"_id": f"{self.__class__.__name__}-{nanoid.generate(size=5)}"}

        # Initialize base class
        super().__init__(**self.__config)

        # Post-initialization setup
        if hasattr(self, "_trace_type"):
            self.trace_type = self._trace_type
        if not hasattr(self, "trace_type"):
            self.trace_type = "chain"

        # Setup inputs and outputs
        self.reset_all_output_values()
        if self.inputs is not None:
            self.map_inputs(self.inputs)
        self.map_outputs()

        # Final setup
        self._set_output_types(list(self._outputs_map.values()))
        self.set_class_code()

    @classmethod
    def get_base_inputs(cls):
        if not hasattr(cls, "_base_inputs"):
            return []
        return cls._base_inputs

    @classmethod
    def get_base_outputs(cls):
        if not hasattr(cls, "_base_outputs"):
            return []
        return cls._base_outputs

    def get_results(self) -> dict[str, Any]:
        return self._results

    def get_artifacts(self) -> dict[str, Any]:
        return self._artifacts

    def get_event_manager(self) -> EventManager | None:
        return self._event_manager

    def get_undesrcore_inputs(self) -> dict[str, InputTypes]:
        return self._inputs

    def get_id(self) -> str:
        return self._id

    def set_id(self, id_: str) -> None:
        self._id = id_

    def get_edges(self) -> list[EdgeData]:
        return self._edges

    def get_components(self) -> list[Component]:
        return self._components

    def get_outputs_map(self) -> dict[str, Output]:
        return self._outputs_map

    def get_output_logs(self) -> dict[str, Any]:
        return self._output_logs

    def _build_source(self, id_: str | None, display_name: str | None, source: str | None) -> Source:
        source_dict = {}
        if id_:
            source_dict["id"] = id_
        if display_name:
            source_dict["display_name"] = display_name
        if source:
            # Handle case where source is a ChatOpenAI and other models objects
            if hasattr(source, "model_name"):
                source_dict["source"] = source.model_name
            elif hasattr(source, "model"):
                source_dict["source"] = str(source.model)
            else:
                source_dict["source"] = str(source)
        return Source(**source_dict)

    def get_incoming_edge_by_target_param(self, target_param: str) -> str | None:
        """Get the source vertex ID for an incoming edge that targets a specific parameter.

        This method delegates to the underlying vertex to find an incoming edge that connects
        to the specified target parameter.

        Args:
            target_param (str): The name of the target parameter to find an incoming edge for

        Returns:
            str | None: The ID of the source vertex if an incoming edge is found, None otherwise
        """
        if self._vertex is None:
            msg = "Vertex not found. Please build the graph first."
            raise ValueError(msg)
        return self._vertex.get_incoming_edge_by_target_param(target_param)

    @property
    def enabled_tools(self) -> list[str] | None:
        """Dynamically determine which tools should be enabled.

        This property can be overridden by subclasses to provide custom tool filtering.
        By default, it returns None, which means all tools are enabled.

        Returns:
            list[str] | None: List of tool names or tags to enable, or None to enable all tools.
        """
        # Default implementation returns None (all tools enabled)
        # Subclasses can override this to provide custom filtering
        return None

    def _there_is_overlap_in_inputs_and_outputs(self) -> set[str]:
        """Check the `.name` of inputs and outputs to see if there is overlap.

        Returns:
            set[str]: Set of names that overlap between inputs and outputs.
        """
        # Create sets of input and output names for O(1) lookup
        input_names = {input_.name for input_ in self.inputs if input_.name is not None}
        output_names = {output.name for output in self.outputs}

        # Return the intersection of the sets
        return input_names & output_names

    def get_base_args(self):
        """Get the base arguments required for component initialization.

        Returns:
            dict: A dictionary containing the base arguments:
                - _user_id: The ID of the current user
                - _session_id: The ID of the current session
                - _tracing_service: The tracing service instance for logging/monitoring
        """
        return {
            "_user_id": self.user_id,
            "_session_id": self.graph.session_id,
            "_tracing_service": self.tracing_service,
        }

    @property
    def ctx(self):
        if not hasattr(self, "graph") or self.graph is None:
            msg = "Graph not found. Please build the graph first."
            raise ValueError(msg)
        return self.graph.context

    def add_to_ctx(self, key: str, value: Any, *, overwrite: bool = False) -> None:
        """Add a key-value pair to the context.

        Args:
            key (str): The key to add.
            value (Any): The value to associate with the key.
            overwrite (bool, optional): Whether to overwrite the existing value. Defaults to False.

        Raises:
            ValueError: If the graph is not built.
        """
        if not hasattr(self, "graph") or self.graph is None:
            msg = "Graph not found. Please build the graph first."
            raise ValueError(msg)
        if key in self.graph.context and not overwrite:
            msg = f"Key {key} already exists in context. Set overwrite=True to overwrite."
            raise ValueError(msg)
        self.graph.context.update({key: value})

    def update_ctx(self, value_dict: dict[str, Any]) -> None:
        """Update the context with a dictionary of values.

        Args:
            value_dict (dict[str, Any]): The dictionary of values to update.

        Raises:
            ValueError: If the graph is not built.
        """
        if not hasattr(self, "graph") or self.graph is None:
            msg = "Graph not found. Please build the graph first."
            raise ValueError(msg)
        if not isinstance(value_dict, dict):
            msg = "Value dict must be a dictionary"
            raise TypeError(msg)

        self.graph.context.update(value_dict)

    def _pre_run_setup(self):
        pass

    def set_event_manager(self, event_manager: EventManager | None = None) -> None:
        self._event_manager = event_manager

    def reset_all_output_values(self) -> None:
        """Reset all output values to UNDEFINED."""
        if isinstance(self._outputs_map, dict):
            for output in self._outputs_map.values():
                output.value = UNDEFINED

    def _build_state_model(self):
        if self._state_model:
            return self._state_model
        name = self.name or self.__class__.__name__
        model_name = f"{name}StateModel"
        fields = {}
        for output in self._outputs_map.values():
            fields[output.name] = getattr(self, output.method)
        # Lazy import to avoid circular dependency
        from lfx.graph.state.model import create_state_model

        self._state_model = create_state_model(model_name=model_name, **fields)
        return self._state_model

    def get_state_model_instance_getter(self):
        state_model = self._build_state_model()

        def _instance_getter(_):
            return state_model()

        _instance_getter.__annotations__["return"] = state_model
        return _instance_getter

    def __deepcopy__(self, memo: dict) -> Component:
        if id(self) in memo:
            return memo[id(self)]
        kwargs = deepcopy(self.__config, memo)
        kwargs["inputs"] = deepcopy(self.__inputs, memo)
        new_component = type(self)(**kwargs)
        new_component._code = self._code
        new_component._outputs_map = self._outputs_map
        new_component._inputs = self._inputs
        new_component._edges = self._edges
        new_component._components = self._components
        new_component._parameters = self._parameters
        new_component._attributes = self._attributes
        new_component._output_logs = self._output_logs
        new_component._logs = self._logs  # type: ignore[attr-defined]
        memo[id(self)] = new_component
        return new_component

    def get_executor_node_metadata(self) -> dict[str, Any] | None:
        """Return cached registry metadata for the executor node that owns this component."""
        if self._executor_node_metadata is not None:
            return self._executor_node_metadata
        metadata = _fetch_executor_node_metadata(self.__class__.__name__)
        self._executor_node_metadata = metadata
        return metadata

    def _deserialize_result(self, result: Any, result_type: str) -> Any:
        """Deserialize result from executor, reconstructing Langflow types.
        
        Args:
            result: Serialized result (usually a dict)
            result_type: Original type name (e.g., "Data", "Message")
            
        Returns:
            Deserialized result with proper types reconstructed
        """
        if not isinstance(result, dict):
            return result
        
        # Try to reconstruct Data, Message, or Embeddings objects
        try:
            from lfx.schema.message import Message
            from lfx.schema.data import Data
            output_result: Any = None
            # Check if it's a serialized PrecomputedEmbeddings object
            if result.get("type") == "PrecomputedEmbeddings" or result_type == "Embeddings":
                vectors = result.get("vectors", [])
                texts = result.get("texts", [])
                # Reconstruct PrecomputedEmbeddings from serialized data
                try:
                    from lfx.components.dfx.embeddings import PrecomputedEmbeddings
                    output_result = PrecomputedEmbeddings(vectors=vectors, texts=texts)
                except ImportError:
                    # Fallback: try export_embeddings version
                    try:
                        from lfx.components.dfx.export_embeddings import PrecomputedEmbeddings
                        output_result = PrecomputedEmbeddings(
                            [{"vector": v, "text": t} for v, t in zip(vectors, texts)]
                        )
                    except ImportError:
                        pass
            
            # Check if it looks like a Message (has Message-specific fields)
            if result_type == "Message" or (
                isinstance(result, dict) and 
                ("text" in result or "sender" in result or "category" in result or "timestamp" in result)
            ):
                # Fix timestamp format if present (convert various formats to YYYY-MM-DD HH:MM:SS UTC)
                if "timestamp" in result and isinstance(result["timestamp"], str):
                    timestamp = result["timestamp"]
                    # Convert ISO format with T separator to space (e.g., "2025-11-14T13:09:23 UTC" -> "2025-11-14 13:09:23 UTC")
                    if "T" in timestamp:
                        # Replace T with space, but preserve the UTC part
                        timestamp = timestamp.replace("T", " ")
                    # Convert ISO format with timezone to UTC format
                    if "+00:00" in timestamp:
                        timestamp = timestamp.replace("+00:00", " UTC")
                    elif timestamp.endswith("Z"):
                        timestamp = timestamp.replace("Z", " UTC")
                    elif "Z " in timestamp:
                        timestamp = timestamp.replace("Z ", " UTC ")
                    result["timestamp"] = timestamp
                
                # Check if it has the data structure from model_dump
                if "data" in result:
                    # The data might be a nested dict or a Data object dict
                    data_value = result["data"]
                    # If data is a dict (from model_dump), use it directly
                    if isinstance(data_value, dict):
                        # Create Message with the data dict
                        output_result = Message(data=data_value, **{k: v for k, v in result.items() if k != "data"})
                    else:
                        # If data is already a Data object or something else, reconstruct
                        output_result = Message(**result)
                elif any(key in result for key in ["text", "sender", "category", "session_id"]):
                    # It's a flattened Message dict - put it in data
                    output_result = Message(data=result)
            
            # Check if it looks like a Data object
            if result_type == "Data" or (
                isinstance(result, dict) and 
                ("data" in result or "text_key" in result)
            ):
                output_result = Data(**result)
                
        except Exception:
            # Return as-is if reconstruction fails
            pass
        
        # For lists/tuples, recursively deserialize items
        if isinstance(result, list):
            output_result = [self._deserialize_result(item, "Unknown") for item in result]
        
        # For dicts, recursively deserialize values
        if isinstance(result, dict):
            output_result = {k: self._deserialize_result(v, "Unknown") for k, v in result.items()}
        return output_result

    def _build_stream_topic(self) -> str | None:
        """Construct the NATS subject for this component instance."""
        user_id = getattr(self, "user_id", None) or getattr(self, "_user_id", None)
        flow_id = None
        if hasattr(self, "_vertex") and self._vertex and hasattr(self._vertex, "graph"):
            flow_id = self._vertex.graph.flow_id
        elif hasattr(self, "graph") and self.graph:
            flow_id = self.graph.flow_id
        elif hasattr(self, "_flow_id"):
            flow_id = self._flow_id

        if not user_id or not flow_id:
            return None

        component_id = self.get_id()
        topic = f"droq.local.public.{user_id}.{flow_id}.{component_id}.out"
        return topic

    def _serialize_value(self, value: Any) -> Any:
        """Recursively serialize a value, handling non-serializable objects.
        
        Args:
            value: Value to serialize
            
        Returns:
            Serialized value (JSON-serializable)
        """
        # Handle None
        if value is None:
            return None
        
        # Handle primitives
        if isinstance(value, (str, int, float, bool)):
            return value
        
        # Handle datetime objects
        from datetime import datetime, date, time
        if isinstance(value, (datetime, date, time)):
            if isinstance(value, datetime):
                # Convert to ISO format string
                return value.isoformat()
            elif isinstance(value, date):
                return value.isoformat()
            elif isinstance(value, time):
                return value.isoformat()
        
        # Handle UUID objects
        from uuid import UUID
        if isinstance(value, UUID):
            return str(value)
        
        # Handle dict - recursively serialize values
        if isinstance(value, dict):
            return {k: self._serialize_value(v) for k, v in value.items()}
        
        # Handle list/tuple - recursively serialize items
        if isinstance(value, (list, tuple)):
            return [self._serialize_value(item) for item in value]
        
        # Handle Embeddings objects (PrecomputedEmbeddings from DFX components)
        # This must come BEFORE model_dump check to ensure proper serialization
        try:
            from langchain.embeddings.base import Embeddings as _EmbeddingsBase
        except ImportError:
            try:
                from langchain_core.embeddings import Embeddings as _EmbeddingsBase
            except ImportError:
                _EmbeddingsBase = None
        
        # Check for Embeddings by type name as well (for cases where import fails)
        type_name = type(value).__name__
        is_embeddings_type = type_name in ("PrecomputedEmbeddings", "Embeddings", "LocalPrecomputedEmbeddings")
        is_embeddings_instance = _EmbeddingsBase and isinstance(value, _EmbeddingsBase)
        
        if is_embeddings_type or is_embeddings_instance:
            logger.info(f"[SERIALIZE] 🎯 Serializing Embeddings object: {type_name}")
            print(f"[SERIALIZE] 🎯 Serializing Embeddings object: {type_name}", flush=True)
            # Check for PrecomputedEmbeddings-style attributes
            vectors = getattr(value, "_vectors", None) or getattr(value, "vectors", None)
            texts = getattr(value, "_texts", None) or getattr(value, "texts", None)
            logger.info(f"[SERIALIZE] 🎯 vectors type: {type(vectors)}, texts type: {type(texts)}")
            print(f"[SERIALIZE] 🎯 vectors type: {type(vectors)}, texts type: {type(texts)}", flush=True)
            if vectors is not None:
                # Convert to list if needed (handle property)
                if callable(vectors):
                    vectors = vectors()
                if hasattr(vectors, 'tolist'):
                    vectors = vectors.tolist()
                texts_list = []
                if texts is not None:
                    if callable(texts):
                        texts_list = texts()
                    else:
                        texts_list = list(texts) if texts else []
                num_vectors = len(vectors) if vectors else 0
                dimension = len(vectors[0]) if vectors and len(vectors) > 0 and vectors[0] else 0
                logger.info(f"[SERIALIZE] 🎯 Serialized PrecomputedEmbeddings: {num_vectors} vectors, dimension {dimension}")
                print(f"[SERIALIZE] 🎯 Serialized PrecomputedEmbeddings: {num_vectors} vectors, dimension {dimension}", flush=True)
                return {
                    "type": "PrecomputedEmbeddings",
                    "vectors": list(vectors) if vectors else [],
                    "texts": texts_list,
                    "num_vectors": num_vectors,
                    "dimension": dimension,
                }
            # Fallback: try model_dump if available
            if hasattr(value, "model_dump"):
                try:
                    logger.info(f"[SERIALIZE] 🎯 Trying model_dump for Embeddings")
                    print(f"[SERIALIZE] 🎯 Trying model_dump for Embeddings", flush=True)
                    return self._serialize_value(value.model_dump())
                except Exception as e:
                    logger.warning(f"[SERIALIZE] model_dump failed: {e}")
            # Last resort: return type marker
            logger.warning(f"[SERIALIZE] ⚠️ Falling back to type marker for Embeddings")
            print(f"[SERIALIZE] ⚠️ Falling back to type marker for Embeddings", flush=True)
            return {
                "type": "Embeddings",
                "class": type_name,
            }
        
        # Handle LangChain Tool objects - explicitly preserve metadata including _component_state
        from langchain_core.tools import BaseTool
        if isinstance(value, BaseTool):
            try:
                tool_dict = {}
                # Get base tool attributes
                if hasattr(value, "model_dump"):
                    tool_dict = value.model_dump()
                elif hasattr(value, "dict"):
                    tool_dict = value.dict()
                else:
                    tool_dict = {
                        "name": getattr(value, "name", ""),
                        "description": getattr(value, "description", ""),
                    }
                
                # CRITICAL: Explicitly include metadata (model_dump might not include it)
                if hasattr(value, "metadata") and value.metadata:
                    tool_dict["metadata"] = self._serialize_value(value.metadata)
                else:
                    tool_dict["metadata"] = {}
                
                # Recursively serialize all values
                return {k: self._serialize_value(v) for k, v in tool_dict.items()}
            except Exception:
                # Fallback: return minimal representation with metadata
                return {
                    "name": getattr(value, "name", ""),
                    "description": getattr(value, "description", ""),
                    "metadata": self._serialize_value(getattr(value, "metadata", {})),
                }
        
        # Handle objects with model_dump (Pydantic models)
        if hasattr(value, "model_dump"):
            try:
                dumped = value.model_dump()
                # Recursively serialize the dumped result to handle nested datetime objects
                return self._serialize_value(dumped)
            except Exception:
                pass
        
        # Handle objects with dict() method
        if hasattr(value, "dict"):
            try:
                dumped = value.dict()
                return self._serialize_value(dumped)
            except Exception:
                pass
        
        # Handle objects with __dict__
        if hasattr(value, "__dict__"):
            try:
                # Skip objects that are likely graph/vertex related
                class_name = value.__class__.__name__
                if any(skip in class_name for skip in ["Vertex", "Graph", "Edge", "EventManager"]):
                    return None
                # For BaseTool objects, include metadata even if it starts with _
                from langchain_core.tools import BaseTool
                if isinstance(value, BaseTool):
                    # Include metadata explicitly
                    result = {k: self._serialize_value(v) for k, v in value.__dict__.items() if not k.startswith("_")}
                    if hasattr(value, "metadata") and value.metadata:
                        result["metadata"] = self._serialize_value(value.metadata)
                    return result
                return {k: self._serialize_value(v) for k, v in value.__dict__.items() if not k.startswith("_")}
            except Exception:
                pass
        
        # Fallback: convert to string representation
        # BUT: Don't convert BaseTool to string - it should have been handled above
        from langchain_core.tools import BaseTool
        if isinstance(value, BaseTool):
            # Last resort: return minimal dict with metadata
            return {
                "name": getattr(value, "name", ""),
                "description": getattr(value, "description", ""),
                "metadata": self._serialize_value(getattr(value, "metadata", {})),
            }
        
        try:
            return str(value)
        except Exception:
            return None

    def _serialize_for_executor(self) -> dict[str, Any]:
        """Serialize component state for executor API.

        Returns:
            Dictionary containing component state for remote execution
        """
        # Get the actual module path where the class is defined FIRST
        component_class = self.__class__
        component_class_name = component_class.__name__
        component_module = component_class.__module__
        
        # If module is lfx.custom.validate or similar, try to find the real module
        if component_module in ("lfx.custom.validate", "lfx.custom.custom_component.component"):
            # Use inspect to get the actual file where the class is defined
            try:
                import importlib
                import os
                
                # Get the file where the class is actually defined
                class_file = None
                try:
                    class_file = inspect.getfile(component_class)
                except (OSError, TypeError) as e:
                    # Try alternative: check if class has __file__ attribute
                    if hasattr(component_class, "__file__"):
                        class_file = component_class.__file__
                    else:
                        # Try to get from the module
                        try:
                            mod = inspect.getmodule(component_class)
                            if mod and hasattr(mod, "__file__"):
                                class_file = mod.__file__
                        except Exception:
                            pass
                
                # First, try to derive module from file path (most reliable)
                if class_file:
                    # File path example: /app/src/lfx/src/lfx/components/input_output/text.py
                    # Module should be: lfx.components.input_output.text
                    if "lfx" in class_file:
                        # Find the lfx/src or lfx directory in the path
                        parts = class_file.split(os.sep)
                        try:
                            # Look for 'lfx' directory in path
                            lfx_idx = next(i for i, p in enumerate(parts) if p == "lfx")
                            # Get path after lfx/src/ or lfx/
                            if lfx_idx + 1 < len(parts) and parts[lfx_idx + 1] == "src":
                                module_parts = parts[lfx_idx + 2:-1]  # Skip 'lfx', 'src', and filename
                            else:
                                module_parts = parts[lfx_idx + 1:-1]  # Skip 'lfx' and filename
                            
                            # Remove 'src' if it's in the path
                            if "src" in module_parts:
                                module_parts = [p for p in module_parts if p != "src"]
                            
                            # Build module path
                            if module_parts:
                                potential_module = "lfx." + ".".join(module_parts)
                                # Verify the module exists and has the class
                                try:
                                    mod = importlib.import_module(potential_module)
                                    if hasattr(mod, component_class_name):
                                        component_module = potential_module
                                except Exception:
                                    pass
                        except (StopIteration, IndexError):
                            pass
                
                # If still not found, try to find the module by checking the MRO
                # But only check modules that actually contain the class name
                if component_module in ("lfx.custom.validate", "lfx.custom.custom_component.component"):
                    for cls in component_class.__mro__:
                        if cls.__module__ and not cls.__module__.startswith("lfx.custom"):
                            # Check if this class is actually defined in that module
                            try:
                                mod = importlib.import_module(cls.__module__)
                                if hasattr(mod, component_class_name):
                                    component_module = cls.__module__
                                    break
                            except Exception:
                                continue
            except Exception:
                pass

        # Now get component code
        component_code = None
        
        # ALWAYS try to get code directly from the class first (most reliable)
        try:
            component_code = inspect.getsource(component_class)
        except (OSError, TypeError):
            # If direct source fails, try to get from the correct module (if we have it)
            if component_module and component_module not in ("lfx.custom.validate", "lfx.custom.custom_component.component"):
                try:
                    import importlib
                    mod = importlib.import_module(component_module)
                    if hasattr(mod, component_class_name):
                        # Get the entire module source (includes imports)
                        component_code = inspect.getsource(mod)
                except Exception:
                    pass
            
            # If module path is wrong, try to find the actual component file
            if not component_code:
                try:
                    # Try to get the actual component file by importing the correct module
                    # Component name maps to module path: TextInput -> lfx.components.input_output.text
                    component_name = getattr(self, "name", None) or getattr(component_class, "name", None)
                    
                    # Dynamically search for component module
                    potential_modules = []
                    
                    # Build potential module paths based on class name patterns
                    if component_class_name.endswith("Component"):
                        base_name = component_class_name[:-9]  # Remove "Component"
                        
                        # Generate potential module paths based on naming patterns
                        # TextInputComponent -> TextInput -> text, text_input, etc.
                        name_variants = [
                            base_name.lower(),  # textinput
                            base_name.lower().replace("_", ""),  # textinput (if already lowercase)
                        ]
                        
                        # Handle camelCase: TextInput -> text_input
                        import re
                        snake_case = re.sub(r'(?<!^)(?=[A-Z])', '_', base_name).lower()
                        if snake_case not in name_variants:
                            name_variants.append(snake_case)
                        
                        # Handle special cases: APIRequest -> api_request
                        if base_name.startswith("API"):
                            api_variant = base_name.lower().replace("api", "api_")
                            if api_variant not in name_variants:
                                name_variants.append(api_variant)
                        
                        # Try common component directories
                        common_dirs = [
                            "input_output",
                            "data", 
                            "processing",
                            "logic",
                            "tools",
                            "agents",
                        ]
                        
                        for variant in name_variants:
                            for dir_name in common_dirs:
                                potential_modules.append(f"lfx.components.{dir_name}.{variant}")
                            # Also try root components directory
                            potential_modules.append(f"lfx.components.{variant}")
                    
                    # Based on component name attribute
                    if component_name:
                        name_lower = component_name.lower()
                        for dir_name in ["input_output", "data", "processing", "logic", "tools"]:
                            potential_modules.append(f"lfx.components.{dir_name}.{name_lower}")
                        potential_modules.append(f"lfx.components.{name_lower}")
                    
                    # Remove duplicates while preserving order
                    seen = set()
                    unique_modules = []
                    for mod in potential_modules:
                        if mod not in seen:
                            seen.add(mod)
                            unique_modules.append(mod)
                    potential_modules = unique_modules
                    
                    if potential_modules:
                        
                        for mod_path in potential_modules:
                            try:
                                import importlib
                                mod = importlib.import_module(mod_path)
                                if hasattr(mod, component_class_name):
                                    # Get the file path from the module
                                    mod_file = inspect.getfile(mod)
                                    if mod_file and os.path.exists(mod_file):
                                        with open(mod_file, 'r') as f:
                                            component_code = f.read()
                                        break
                            except (ImportError, AttributeError, FileNotFoundError):
                                continue
                    
                    # Fallback: try to get file path directly (but skip validation files)
                    if not component_code:
                        class_file = inspect.getfile(component_class)
                        if class_file and "lfx" in class_file and "validate.py" not in class_file:
                            # Read the file directly
                            with open(class_file, 'r') as f:
                                component_code = f.read()
                except Exception:
                    pass
            
            # Last resort: try existing _code ONLY if it's not from validation module
            if not component_code and hasattr(self, "_code") and self._code:
                # Check if _code contains the actual component class (not validation module)
                if component_class_name in self._code and "ValidationError" not in self._code[:500]:
                    component_code = self._code

        # Serialize parameters and config, handling non-serializable objects
        # Collect parameters from multiple sources:
        # 1. self._parameters (initial parameters from __init__)
        # 2. Component attributes (set via set_attributes() or direct assignment)
        # 3. self._attributes (stored attributes)
        all_parameters = {}
        
        # Start with _parameters
        all_parameters.update(self._parameters or {})
        
        # Add values from component attributes (these are the actual configured values)
        for input_name in self._inputs.keys():
            if hasattr(self, input_name):
                attr_value = getattr(self, input_name)
                # Only include if it's not None and not UNDEFINED
                # Handle DataFrame specially to avoid "ambiguous truth value" error
                if attr_value is not None:
                    try:
                        # For DataFrame, check if it's not UNDEFINED using a safe comparison
                        if isinstance(attr_value, DataFrame):
                            # DataFrames should be serialized if they exist
                            all_parameters[input_name] = attr_value
                        elif attr_value != UNDEFINED:
                            all_parameters[input_name] = attr_value
                    except (ValueError, TypeError):
                        # If comparison fails (e.g., DataFrame comparison), skip it
                        # DataFrames and other complex types will be handled by _serialize_value
                        pass
        
        # Also check _attributes dict
        if hasattr(self, "_attributes") and self._attributes:
            # Check if _attributes is a dict (not a DataFrame or other type)
            if isinstance(self._attributes, dict):
                for key, value in self._attributes.items():
                    if value is not None:
                        try:
                            # Handle DataFrame specially
                            if isinstance(value, DataFrame):
                                all_parameters[key] = value
                            elif value != UNDEFINED:
                                all_parameters[key] = value
                        except (ValueError, TypeError):
                            # If comparison fails, skip it
                            pass
        
                # Log serialized data (API keys, secrets, passwords)
                if all_parameters:
                    component_name = self.__class__.__name__
                    for key, value in all_parameters.items():
                        if "key" in key.lower() or "secret" in key.lower() or "password" in key.lower():
                            print(f"[SERIALIZE] 🔑 Component={component_name} {key} = {repr(value)}", flush=True)
                            logger.info(f"[SERIALIZE] 🔑 Component={component_name} {key} = {repr(value)}")
                            # SPECIAL LOGGING FOR AgentQL API KEY
                            if component_name == "AgentQL" and key == "api_key":
                                print(f"[SERIALIZE] 🎯 AgentQL API KEY FOUND: {repr(value)}", flush=True)
                                logger.info(f"[SERIALIZE] 🎯 AgentQL API KEY FOUND: {repr(value)}")
        # Log all parameter keys and types for debugging
        component_name = self.__class__.__name__
        logger.info(f"[SERIALIZE] Component={component_name} all_parameters keys: {list(all_parameters.keys())}")
        print(f"[SERIALIZE] Component={component_name} all_parameters keys: {list(all_parameters.keys())}", flush=True)
        
        # Check for embedding parameter specifically
        if "embedding" in all_parameters:
            emb_value = all_parameters["embedding"]
            logger.info(f"[SERIALIZE] 📍 EMBEDDING FOUND: type={type(emb_value).__name__}, value={repr(emb_value)[:200]}")
            print(f"[SERIALIZE] 📍 EMBEDDING FOUND: type={type(emb_value).__name__}, value={repr(emb_value)[:200]}", flush=True)
        else:
            logger.warning(f"[SERIALIZE] ⚠️ NO EMBEDDING in all_parameters for {component_name}")
            print(f"[SERIALIZE] ⚠️ NO EMBEDDING in all_parameters for {component_name}", flush=True)
            # Check if it exists as an attribute
            if hasattr(self, "embedding"):
                emb_attr = getattr(self, "embedding", None)
                logger.info(f"[SERIALIZE] 📍 self.embedding exists: type={type(emb_attr).__name__}, value={repr(emb_attr)[:200]}")
                print(f"[SERIALIZE] 📍 self.embedding exists: type={type(emb_attr).__name__}, value={repr(emb_attr)[:200]}", flush=True)
        
        # Check if tools parameter exists and log its structure
        if "tools" in all_parameters:
            tools_value = all_parameters["tools"]
            print(f"[SERIALIZE] 🔧 TOOLS PARAMETER TYPE: {type(tools_value)}", flush=True)
            print(f"[SERIALIZE] 🔧 TOOLS PARAMETER VALUE: {repr(tools_value)[:500]}", flush=True)
            logger.info(f"[SERIALIZE] 🔧 TOOLS PARAMETER TYPE: {type(tools_value)}")
            logger.info(f"[SERIALIZE] 🔧 TOOLS PARAMETER VALUE: {repr(tools_value)[:500]}")
            if isinstance(tools_value, list) and len(tools_value) > 0:
                first_tool = tools_value[0]
                print(f"[SERIALIZE] 🔧 FIRST TOOL TYPE: {type(first_tool)}", flush=True)
                print(f"[SERIALIZE] 🔧 FIRST TOOL: {repr(first_tool)[:500]}", flush=True)
                if hasattr(first_tool, "metadata"):
                    print(f"[SERIALIZE] 🔧 FIRST TOOL METADATA: {first_tool.metadata}", flush=True)
                    logger.info(f"[SERIALIZE] 🔧 FIRST TOOL METADATA: {first_tool.metadata}")
                    if first_tool.metadata and "_component_state" in first_tool.metadata:
                        comp_state = first_tool.metadata["_component_state"]
                        params = comp_state.get("parameters", {}) if isinstance(comp_state, dict) else {}
                        api_key_val = params.get("api_key") if isinstance(params, dict) else None
                        print(f"[SERIALIZE] 🔧 FIRST TOOL _component_state['parameters']['api_key'] = {repr(api_key_val)}", flush=True)
                        logger.info(f"[SERIALIZE] 🔧 FIRST TOOL _component_state['parameters']['api_key'] = {repr(api_key_val)}")
        
        serialized_parameters = self._serialize_value(all_parameters)
        
        # Log serialized tools parameter
        if "tools" in serialized_parameters:
            serialized_tools = serialized_parameters["tools"]
            print(f"[SERIALIZE] 🔧 SERIALIZED TOOLS TYPE: {type(serialized_tools)}", flush=True)
            print(f"[SERIALIZE] 🔧 SERIALIZED TOOLS VALUE: {repr(serialized_tools)[:500]}", flush=True)
            logger.info(f"[SERIALIZE] 🔧 SERIALIZED TOOLS TYPE: {type(serialized_tools)}")
            logger.info(f"[SERIALIZE] 🔧 SERIALIZED TOOLS VALUE: {repr(serialized_tools)[:500]}")
            if isinstance(serialized_tools, list) and len(serialized_tools) > 0:
                first_serialized_tool = serialized_tools[0]
                if isinstance(first_serialized_tool, dict) and "metadata" in first_serialized_tool:
                    tool_metadata = first_serialized_tool["metadata"]
                    if isinstance(tool_metadata, dict) and "_component_state" in tool_metadata:
                        comp_state = tool_metadata["_component_state"]
                        if isinstance(comp_state, dict) and "parameters" in comp_state:
                            params = comp_state["parameters"]
                            api_key_val = params.get("api_key") if isinstance(params, dict) else None
                            print(f"[SERIALIZE] 🔧 SERIALIZED TOOL _component_state['parameters']['api_key'] = {repr(api_key_val)}", flush=True)
                            logger.info(f"[SERIALIZE] 🔧 SERIALIZED TOOL _component_state['parameters']['api_key'] = {repr(api_key_val)}")
        serialized_config = self._serialize_value({
            k: v
            for k, v in self.__config.items()
            if k not in ["_vertex", "_event_manager"]
        })
        
        # Serialize current input values from _inputs (these come from upstream components)
        # This is critical for workflow execution - inputs contain the actual runtime values
        serialized_input_values = {}
        for input_name, input_obj in self._inputs.items():
            try:
                # Get the current value of the input (may come from upstream component output)
                input_value = input_obj.value
                # Log embedding input specifically
                if input_name == "embedding":
                    logger.info(f"[SERIALIZE INPUT] 📍 embedding input: type={type(input_value).__name__}, value={repr(input_value)[:200]}")
                    print(f"[SERIALIZE INPUT] 📍 embedding input: type={type(input_value).__name__}, value={repr(input_value)[:200]}", flush=True)
                # Only serialize if it's not UNDEFINED and not a Component reference
                if input_value != UNDEFINED and not isinstance(input_value, Component):
                    serialized_value = self._serialize_value(input_value)
                    serialized_input_values[input_name] = serialized_value
                    # Log serialized embedding
                    if input_name == "embedding":
                        logger.info(f"[SERIALIZE INPUT] 📍 embedding SERIALIZED: type={type(serialized_value).__name__}, value={repr(serialized_value)[:300]}")
                        print(f"[SERIALIZE INPUT] 📍 embedding SERIALIZED: type={type(serialized_value).__name__}, value={repr(serialized_value)[:300]}", flush=True)
                elif input_name == "embedding":
                    logger.warning(f"[SERIALIZE INPUT] ⚠️ embedding SKIPPED: is_undefined={input_value == UNDEFINED}, is_component={isinstance(input_value, Component)}")
                    print(f"[SERIALIZE INPUT] ⚠️ embedding SKIPPED: is_undefined={input_value == UNDEFINED}, is_component={isinstance(input_value, Component)}", flush=True)
            except Exception as e:
                if input_name == "embedding":
                    logger.error(f"[SERIALIZE INPUT] ❌ embedding ERROR: {e}")
                    print(f"[SERIALIZE INPUT] ❌ embedding ERROR: {e}", flush=True)
                pass
        
        stream_topic = self._build_stream_topic()
        
        # Prepend default imports to component code so executor has access to common types
        # This ensures BoolInput, Output, Data, etc. are available when executor executes the code
        # CRITICAL: Always prepend if component_code exists and doesn't already have imports
        from lfx.field_typing.constants import DEFAULT_IMPORT_STRING
        if component_code and component_code.strip():
            # Check if imports are already present (avoid duplication)
            has_imports = (
                "from lfx.io import" in component_code or 
                "from lfx.inputs import" in component_code or
                "BoolInput" in component_code.split("\n")[0:5]  # Check first few lines
            )
            if not has_imports:
                component_code_with_imports = DEFAULT_IMPORT_STRING + "\n" + component_code
                logger.info(f"[SERIALIZE] ✅ Prepended default imports to component_code for {component_class_name} (length: {len(component_code_with_imports)})")
            else:
                component_code_with_imports = component_code
                logger.debug(f"[SERIALIZE] Component code already has imports for {component_class_name}")
        else:
            component_code_with_imports = component_code
            if component_class_name:
                logger.warning(f"[SERIALIZE] ⚠️  No component_code found for {component_class_name} - executor may fail if code is needed")
        
        # Include default imports as a separate field so executor can use them
        # This is a fallback if component_code is None but executor needs to evaluate code
        from lfx.field_typing.constants import DEFAULT_IMPORT_STRING
        default_imports_for_executor = DEFAULT_IMPORT_STRING if not component_code_with_imports else None
        
        return {
            "component_class": component_class_name,
            "component_module": component_module,
            "component_code": component_code_with_imports,  # Include code with default imports prepended
            "default_imports": default_imports_for_executor,  # Fallback imports if component_code is None
            "parameters": serialized_parameters,
            "input_values": serialized_input_values,  # Current input values from upstream
            "config": serialized_config,
            "display_name": self.display_name,
            "component_id": self.get_id(),
            "stream_topic": stream_topic,  # NATS stream topic for publishing results
            "attributes": self._serialize_value(getattr(self, "_attributes", {})),
        }

    def _should_use_executor(self) -> bool:
        """Determine if component should execute via executor node.

        Returns:
            True if executor should be used, False for local execution
        """
        # Always use executor - local execution disabled
        # Check component-level override (for future use if needed)
        if hasattr(self, "_execution_mode"):
            return self._execution_mode != "local"  # Only skip if explicitly set to local

        # Always return True to force executor usage
        return True

    async def _discover_executor_node(self, component_class: str) -> str:
        """Discover which executor node is responsible for a component class.
        
        Queries the registry service to find which node supports the given component.
        
        Args:
            component_class: Name of the component class (e.g., "TextInputComponent")
            
        Returns:
            API URL of the executor node that supports this component
            
        Raises:
            RuntimeError: If component is not found in any node or registry is unavailable
        """
        registry_url = os.getenv("REGISTRY_SERVICE_URL", "http://localhost:8002")
        
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                # Use the new component-to-node mapping endpoint
                response = await client.get(
                    f"{registry_url.rstrip('/')}/api/v1/components/{component_class}/node"
                )
                response.raise_for_status()
                node_data = response.json()
                
                node_metadata = node_data.get("node", {})
                api_url = node_metadata.get("api_url")
                node_id = node_metadata.get("node_id")
                ip_address = node_metadata.get("ip_address")
                
                if api_url:
                    return api_url
                else:
                    error_msg = (
                        f"Node '{node_id}' supports '{component_class}' but has no API URL"
                    )
                    raise RuntimeError(error_msg)
                
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                error_msg = f"Component '{component_class}' not found in any executor node"
                raise RuntimeError(error_msg) from e
            else:
                error_msg = f"Failed to query registry service at {registry_url}: {e}"
                raise RuntimeError(error_msg) from e
        except httpx.HTTPError as e:
            error_msg = f"Failed to query registry service at {registry_url}: {e}"
            raise RuntimeError(error_msg) from e
        except Exception as e:
            error_msg = f"Error discovering executor node for '{component_class}': {e}"
            raise RuntimeError(error_msg) from e

    def _save_runtime_output_to_db(
        self,
        output_result: Any,
        result_type: str,
        message_id: str | None = None,
        subject: str | None = None,
        execution_time: float | None = None,
        success: bool = True,
        error: str | None = None,
    ) -> None:
        """Save component execution output to database for runtime output display.
        
        Args:
            output_result: The deserialized component output result
            result_type: Type of the result (e.g., "Message", "Data", "str")
            message_id: Optional message ID for deduplication
            subject: NATS subject/stream topic
            execution_time: Optional execution time in seconds
            success: Whether execution was successful
            error: Optional error message if execution failed
        """
        try:
            import logging
            logger = logging.getLogger(__name__)
            
            # Get flow_id and run_id from component context
            flow_id = None
            run_id = None
            
            if hasattr(self, "graph") and self.graph:
                flow_id = self.graph.flow_id
                if hasattr(self.graph, "session_id") and self.graph.session_id:
                    run_id = self.graph.session_id
                elif hasattr(self.graph, "_run_id") and self.graph._run_id:
                    run_id = self.graph._run_id
                elif hasattr(self.graph, "_context") and self.graph._context:
                    try:
                        run_id = getattr(self.graph._context, "run_id", None)
                        if not run_id and hasattr(self.graph._context, "session_id"):
                            run_id = getattr(self.graph._context, "session_id", None)
                        if not run_id and isinstance(self.graph._context, dict):
                            run_id = self.graph._context.get("run_id") or self.graph._context.get("session_id")
                    except Exception:
                        pass
            
            if not flow_id or not run_id:
                logger.warning(f"[RUNTIME-OUTPUT] Skipping save: flow_id={flow_id}, run_id={run_id}")
                return
            
            component_id = self.get_id()
            component_name = getattr(self, "display_name", None) or getattr(self, "_display_name", None)
            component_type = self.__class__.__name__
            
            # Build subject if not provided
            if not subject:
                stream_topic = self._build_stream_topic()
                subject = stream_topic or f"droq.local.public.{getattr(self, 'user_id', 'unknown')}.{flow_id}.{component_id}.out"
            
            # Serialize the output result to ensure it's JSON-serializable
            serialized_result = self._serialize_value(output_result)
            print(" YYYYYYYYYYYYYYY serialized result: ", serialized_result)
            
            # Prepare payload matching NATS message format
            payload = {
                "message_id": message_id,
                "result": serialized_result,
                "result_type": result_type,
                "execution_time": execution_time,
                "success": success,
            }
            if error:
                payload["error"] = error
            
            from langflow.api.v1.component_status import save_runtime_output_sync
            save_runtime_output_sync(
                flow_id=str(flow_id),
                run_id=str(run_id),
                component_id=component_id,
                subject=subject,
                payload=payload,
                component_name=component_name,
                component_type=component_type,
            )
            logger.warning(f"[RUNTIME-OUTPUT] ✅ Saved runtime output to database: flow_id={flow_id}, run_id={run_id}, component_id={component_id}, result_type={result_type}")
        except Exception as save_err:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"[RUNTIME-OUTPUT] Failed to save runtime output to database: {save_err}", exc_info=True)

    async def _execute_via_executor_api(
        self, method_name: str, is_async: bool, timeout: int = 300, output_name: str | None = None
    ) -> Any:
        """Execute component method via executor node API.

        Args:
            method_name: Name of the method to execute
            is_async: Whether the method is async
            timeout: Execution timeout in seconds

        Returns:
            Method execution result

        Raises:
            Exception: If execution fails or executor is unavailable
        """
        # Discover which executor node handles this component
        component_class_name = self.__class__.__name__
        try:
            executor_url = await self._discover_executor_node(component_class_name)
            logger.info(f"[EXECUTOR] Discovered URL for {component_class_name}: {executor_url}")
        except RuntimeError as e:
            # Fallback to environment variable if registry discovery fails
            executor_url = os.getenv("LANGFLOW_EXECUTOR_NODE_URL", "http://localhost:8000")
            logger.warning(f"[EXECUTOR] Discovery failed for {component_class_name}, fallback to: {executor_url} (error: {e})")
            if not executor_url:
                raise ValueError(
                    "Cannot determine executor node. Registry discovery failed and "
                    "LANGFLOW_EXECUTOR_NODE_URL not set. "
                    "Please ensure registry service is running or set LANGFLOW_EXECUTOR_NODE_URL."
                ) from e

        # Serialize component state
        component_state = self._serialize_for_executor()
        
        # Use output_name parameter if provided, otherwise fall back to _current_output
        # This ensures the output name is correctly passed to the executor
        final_output_name = output_name or getattr(self, "_current_output", None)
        
        # Add _current_output to config as backup (for components that might check config)
        if final_output_name:
            if "config" not in component_state:
                component_state["config"] = {}
            component_state["config"]["_current_output"] = final_output_name
            logger.info(f"[EXECUTOR] Including _current_output='{final_output_name}' in config")
        
        # Generate unique message ID for this execution (before sending to executor)
        # This allows us to track and match the exact message when consuming from NATS
        message_id = str(uuid_module.uuid4())
        
        # Prepare request payload
        # Include output name if available (for dynamic outputs)
        payload = {
            "component_state": component_state,
            "method_name": method_name,
            "is_async": is_async,
            "timeout": timeout,
            "message_id": message_id,  # Send message_id to executor so it can use it when publishing
        }
        if final_output_name:
            payload["output_name"] = final_output_name
            logger.info(f"[EXECUTOR] Including output_name='{final_output_name}' in payload")

        # Call executor API (use timeout + small buffer for HTTP overhead)
        async with httpx.AsyncClient(timeout=timeout + 5) as client:
            try:
                response = await client.post(
                    f"{executor_url.rstrip('/')}/api/v1/execute", json=payload
                )
                response.raise_for_status()
                result_data = response.json()
                
                # Validate that result_data is a dictionary before accessing it
                if not isinstance(result_data, dict):
                    # If it's a string, it's likely an error message from the executor
                    error_msg = str(result_data) if result_data else "Executor returned non-dict response"
                    logger.error(f"[EXECUTOR] Executor returned non-dict response: {type(result_data).__name__} - {error_msg[:500]}")
                    raise RuntimeError(f"Executor execution failed: {error_msg}")
                
                updated_attributes = result_data.get("updated_attributes")
                http_result = result_data.get("result")
                http_result_type = result_data.get("result_type", "Unknown")

                # Extract and store execution_time from executor response for status reporting
                execution_time = result_data.get("execution_time")
                if execution_time is not None:
                    self._last_execution_time = execution_time

                def _apply_updated_attributes():
                    if isinstance(updated_attributes, dict):
                        if not hasattr(self, "_attributes") or self._attributes is None:
                            self._attributes = {}
                        self._attributes.update(updated_attributes)
                        # Invalidate loop state cache if loop state was updated
                        if "__loop_state" in updated_attributes and hasattr(self, "_loop_state_cache"):
                            delattr(self, "_loop_state_cache")


                if not result_data.get("success", False):
                    error_msg = result_data.get("error", "Unknown error")
                    raise RuntimeError(f"Executor execution failed: {error_msg}")

                # Get execution metadata (but NOT the result - we'll get it from NATS stream)
                result_type = result_data.get("result_type", "Unknown")
                # message_id was generated in this function (above), we already have it

                if not component_state.get('stream_topic') or not message_id:
                    if http_result is not None:
                        _apply_updated_attributes()
                        # Store execution_time from HTTP response for status reporting
                        if execution_time is not None:
                            self._last_execution_time = execution_time
                        output_result = self._deserialize_result(http_result, http_result_type)
                        print(f"xxxxxxxxxxxxxxx output_result 1: {output_result}")
                        return output_result
                    error_msg = (
                        f"Cannot get result from stream: missing stream_topic or message_id. "
                        f"stream_topic={component_state.get('stream_topic')}, message_id={message_id}"
                    )
                    raise RuntimeError(error_msg)
                
                try:
                    # Calculate NATS consumption timeout based on overall timeout
                    # Use most of the remaining timeout for NATS, with small buffer
                    # Minimum 5 seconds for NATS to have time to consume
                    nats_timeout = max(timeout - 1.0, 5.0)
                    
                    # Consume the exact message by message_id
                    consumed = await self.consume_stream_messages(
                        topic=component_state.get('stream_topic'),
                        timeout=nats_timeout,  # Use calculated timeout based on overall timeout
                        max_messages=20,  # Consume more messages to find the matching one
                        message_id=message_id  # Filter by message ID
                    )
                    
                    if not consumed:
                        if http_result is not None:
                            _apply_updated_attributes()
                            output_result = self._deserialize_result(http_result, http_result_type)
                            print("saving the output to the database ")
                            #print(f"xxxxxxxxxxxxxxx output_result 2: {output_result}")
                            # Save runtime output to database
                            stream_topic = component_state.get('stream_topic')
                            execution_time = result_data.get('execution_time')
                            # Store execution_time for status reporting
                            if execution_time is not None:
                                self._last_execution_time = execution_time
                            self._save_runtime_output_to_db(
                                output_result=output_result,
                                result_type=http_result_type,
                                message_id=message_id,
                                subject=stream_topic,
                                execution_time=execution_time,
                                success=True,
                            )
                            
                            return output_result
                        error_msg = f"No messages consumed from topic {component_state.get('stream_topic')} (timeout or no messages available)"
                        raise RuntimeError(error_msg)
                    
                    # Find the exact message matching our message_id
                    matching_messages = [
                        msg for msg in consumed 
                        if msg.get('message_id') == message_id
                    ]
                    
                    if not matching_messages:
                        if http_result is not None:
                            _apply_updated_attributes()
                            # Store execution_time from HTTP response for status reporting
                            if execution_time is not None:
                                self._last_execution_time = execution_time
                            output_result = self._deserialize_result(http_result, http_result_type)
                            print(f"xxxxxxxxxxxxxxx output_result 3: {output_result}")
                            return output_result
                        error_msg = (
                            f"Message with ID {message_id} not found in consumed messages "
                            f"(found {len(consumed)} messages total from topic {component_state.get('stream_topic')})"
                        )
                        raise RuntimeError(error_msg)
                    
                    exact_msg = matching_messages[0]  # Get the exact matching message
                    
                    # Extract execution_time from consumed message if available
                    consumed_execution_time = exact_msg.get('execution_time')
                    if consumed_execution_time is not None:
                        self._last_execution_time = consumed_execution_time
                    elif execution_time is not None:
                        # Fallback to execution_time from HTTP response if not in message
                        self._last_execution_time = execution_time
                    
                    # Extract result from consumed message
                    consumed_result = exact_msg.get('result')
                    consumed_result_type = exact_msg.get('result_type', result_type)
                    
                    if consumed_result is None:
                        if http_result is not None:
                            _apply_updated_attributes()
                            # Store execution_time from HTTP response for status reporting
                            if execution_time is not None:
                                self._last_execution_time = execution_time
                            output_result = self._deserialize_result(http_result, http_result_type)
                            print(f"xxxxxxxxxxxxxxx output_result 4: {output_result}")
                            return output_result
                        error_msg = f"Consumed message has no result field (message_id: {message_id})"
                        raise RuntimeError(error_msg)
                    
                    # Deserialize the result from stream (same as we did for in-memory)
                    result = self._deserialize_result(consumed_result, consumed_result_type)
                    print(f"xxxxxxxxxxxxxxx result: {result}")
                    
                except RuntimeError:
                    # Re-raise RuntimeErrors (these are our intentional failures)
                    raise
                except Exception as e:
                    # Any other exception is unexpected - fail the execution
                    error_msg = f"Failed to consume result from NATS stream: {e}"
                    raise RuntimeError(error_msg) from e
                
                _apply_updated_attributes()
                return result

            except httpx.HTTPError as e:
                raise RuntimeError(f"Failed to call executor node: {e}") from e
            except Exception as e:
                raise

    def set_class_code(self) -> None:
        # Get the source code of the calling class
        if self._code:
            return
        try:
            module = inspect.getmodule(self.__class__)
            if module is None:
                msg = "Could not find module for class"
                raise ValueError(msg)

            class_code = inspect.getsource(module)
            self._code = class_code
        except (OSError, TypeError) as e:
            msg = f"Could not find source code for {self.__class__.__name__}"
            raise ValueError(msg) from e

    def set(self, **kwargs):
        """Connects the component to other components or sets parameters and attributes.

        Args:
            **kwargs: Keyword arguments representing the connections, parameters, and attributes.

        Returns:
            None

        Raises:
            KeyError: If the specified input name does not exist.
        """
        for key, value in kwargs.items():
            self._process_connection_or_parameters(key, value)
        return self

    def list_inputs(self):
        """Returns a list of input names."""
        return [_input.name for _input in self.inputs]

    def list_outputs(self):
        """Returns a list of output names."""
        return [_output.name for _output in self._outputs_map.values()]

    async def run(self):
        """Executes the component's logic and returns the result.

        Returns:
            The result of executing the component's logic.
        """
        return await self._run()

    def set_vertex(self, vertex: Vertex) -> None:
        """Sets the vertex for the component.

        Args:
            vertex (Vertex): The vertex to set.

        Returns:
            None
        """
        self._vertex = vertex

    def get_input(self, name: str) -> Any:
        """Retrieves the value of the input with the specified name.

        Args:
            name (str): The name of the input.

        Returns:
            Any: The value of the input.

        Raises:
            ValueError: If the input with the specified name is not found.
        """
        if name in self._inputs:
            return self._inputs[name]
        msg = f"Input {name} not found in {self.__class__.__name__}"
        raise ValueError(msg)

    def get_output(self, name: str) -> Any:
        """Retrieves the output with the specified name.

        Args:
            name (str): The name of the output to retrieve.

        Returns:
            Any: The output value.

        Raises:
            ValueError: If the output with the specified name is not found.
        """
        if name in self._outputs_map:
            return self._outputs_map[name]
        msg = f"Output {name} not found in {self.__class__.__name__}"
        raise ValueError(msg)

    def set_on_output(self, name: str, **kwargs) -> None:
        output = self.get_output(name)
        for key, value in kwargs.items():
            if not hasattr(output, key):
                msg = f"Output {name} does not have a method {key}"
                raise ValueError(msg)
            setattr(output, key, value)

    def set_output_value(self, name: str, value: Any) -> None:
        if name in self._outputs_map:
            self._outputs_map[name].value = value
        else:
            msg = f"Output {name} not found in {self.__class__.__name__}"
            raise ValueError(msg)

    def map_outputs(self) -> None:
        """Maps the given list of outputs to the component.

        Args:
            outputs (List[Output]): The list of outputs to be mapped.

        Raises:
            ValueError: If the output name is None.

        Returns:
            None
        """
        # override outputs (generated from the class code) with vertex outputs
        # if they exist (generated from the frontend)
        outputs = []
        if self._vertex and self._vertex.outputs:
            for output in self._vertex.outputs:
                try:
                    output_ = Output(**output)
                    outputs.append(output_)
                except ValidationError as e:
                    msg = f"Invalid output: {e}"
                    raise ValueError(msg) from e
        else:
            outputs = self.outputs
        for output in outputs:
            if output.name is None:
                msg = "Output name cannot be None."
                raise ValueError(msg)
            # Deepcopy is required to avoid modifying the original component;
            # allows each instance of each component to modify its own output
            self._outputs_map[output.name] = deepcopy(output)

    def map_inputs(self, inputs: list[InputTypes]) -> None:
        """Maps the given inputs to the component.

        Args:
            inputs (List[InputTypes]): A list of InputTypes objects representing the inputs.

        Raises:
            ValueError: If the input name is None.

        """
        for input_ in inputs:
            if input_.name is None:
                msg = self.build_component_error_message("Input name cannot be None")
                raise ValueError(msg)
            try:
                self._inputs[input_.name] = deepcopy(input_)
            except TypeError:
                self._inputs[input_.name] = input_

    def validate(self, params: dict) -> None:
        """Validates the component parameters.

        Args:
            params (dict): A dictionary containing the component parameters.

        Raises:
            ValueError: If the inputs are not valid.
            ValueError: If the outputs are not valid.
        """
        self._validate_inputs(params)
        self._validate_outputs()

    async def run_and_validate_update_outputs(self, frontend_node: dict, field_name: str, field_value: Any):
        frontend_node = self.update_outputs(frontend_node, field_name, field_value)
        if field_name == "tool_mode" or frontend_node.get("tool_mode"):
            is_tool_mode = field_value or frontend_node.get("tool_mode")
            frontend_node["outputs"] = [self._build_tool_output()] if is_tool_mode else frontend_node["outputs"]
            if is_tool_mode:
                frontend_node.setdefault("template", {})
                frontend_node["tool_mode"] = True
                tools_metadata_input = await self._build_tools_metadata_input()
                frontend_node["template"][TOOLS_METADATA_INPUT_NAME] = tools_metadata_input.to_dict()
                self._append_tool_to_outputs_map()
            elif "template" in frontend_node:
                frontend_node["template"].pop(TOOLS_METADATA_INPUT_NAME, None)
        self.tools_metadata = frontend_node.get("template", {}).get(TOOLS_METADATA_INPUT_NAME, {}).get("value")
        return self._validate_frontend_node(frontend_node)

    def _validate_frontend_node(self, frontend_node: dict):
        # Check if all outputs are either Output or a valid Output model
        for index, output in enumerate(frontend_node["outputs"]):
            if isinstance(output, dict):
                try:
                    output_ = Output(**output)
                    self._set_output_return_type(output_)
                    output_dict = output_.model_dump()
                except ValidationError as e:
                    msg = f"Invalid output: {e}"
                    raise ValueError(msg) from e
            elif isinstance(output, Output):
                # we need to serialize it
                self._set_output_return_type(output)
                output_dict = output.model_dump()
            else:
                msg = f"Invalid output type: {type(output)}"
                raise TypeError(msg)
            frontend_node["outputs"][index] = output_dict
        return frontend_node

    def update_outputs(self, frontend_node: dict, field_name: str, field_value: Any) -> dict:  # noqa: ARG002
        """Default implementation for updating outputs based on field changes.

        Subclasses can override this to modify outputs based on field_name and field_value.
        """
        return frontend_node

    def _set_output_types(self, outputs: list[Output]) -> None:
        for output in outputs:
            self._set_output_return_type(output)

    def _set_output_return_type(self, output: Output) -> None:
        if output.method is None:
            msg = f"Output {output.name} does not have a method"
            raise ValueError(msg)
        return_types = self._get_method_return_type(output.method)
        output.add_types(return_types)

    def _set_output_required_inputs(self) -> None:
        for output in self.outputs:
            if not output.method:
                continue
            method = getattr(self, output.method, None)
            if not method or not callable(method):
                continue
            try:
                source_code = inspect.getsource(method)
                ast_tree = ast.parse(dedent(source_code))
            except Exception:  # noqa: BLE001
                ast_tree = ast.parse(dedent(self._code or ""))

            visitor = RequiredInputsVisitor(self._inputs)
            visitor.visit(ast_tree)
            output.required_inputs = sorted(visitor.required_inputs)

    def get_output_by_method(self, method: Callable):
        # method is a callable and output.method is a string
        # we need to find the output that has the same method
        output = next((output for output in self._outputs_map.values() if output.method == method.__name__), None)
        if output is None:
            method_name = method.__name__ if hasattr(method, "__name__") else str(method)
            msg = f"Output with method {method_name} not found"
            raise ValueError(msg)
        return output

    def _inherits_from_component(self, method: Callable):
        # check if the method is a method from a class that inherits from Component
        # and that it is an output of that class
        return hasattr(method, "__self__") and isinstance(method.__self__, Component)

    def _method_is_valid_output(self, method: Callable):
        # check if the method is a method from a class that inherits from Component
        # and that it is an output of that class
        return (
            hasattr(method, "__self__")
            and isinstance(method.__self__, Component)
            and method.__self__.get_output_by_method(method)
        )

    def _build_error_string_from_matching_pairs(self, matching_pairs: list[tuple[Output, Input]]):
        text = ""
        for output, input_ in matching_pairs:
            text += f"{output.name}[{','.join(output.types)}]->{input_.name}[{','.join(input_.input_types or [])}]\n"
        return text

    def _find_matching_output_method(self, input_name: str, value: Component):
        """Find the output method from the given component and input name.

        Find the output method from the given component (`value`) that matches the specified input (`input_name`)
        in the current component.
        This method searches through all outputs of the provided component to find outputs whose types match
        the input types of the specified input in the current component. If exactly one matching output is found,
        it returns the corresponding method. If multiple matching outputs are found, it raises an error indicating
        ambiguity. If no matching outputs are found, it raises an error indicating that no suitable output was found.

        Args:
            input_name (str): The name of the input in the current component to match.
            value (Component): The component whose outputs are to be considered.

        Returns:
            Callable: The method corresponding to the matching output.

        Raises:
            ValueError: If multiple matching outputs are found, if no matching outputs are found,
                        or if the output method is invalid.
        """
        # Retrieve all outputs from the given component
        outputs = value._outputs_map.values()
        # Prepare to collect matching output-input pairs
        matching_pairs = []
        # Get the input object from the current component
        input_ = self._inputs[input_name]
        # Iterate over outputs to find matches based on types
        matching_pairs = [
            (output, input_)
            for output in outputs
            for output_type in output.types
            # Check if the output type matches the input's accepted types
            if input_.input_types and output_type in input_.input_types
        ]
        # If multiple matches are found, raise an error indicating ambiguity
        if len(matching_pairs) > 1:
            matching_pairs_str = self._build_error_string_from_matching_pairs(matching_pairs)
            msg = self.build_component_error_message(
                f"There are multiple outputs from {value.display_name} that can connect to inputs: {matching_pairs_str}"
            )
            raise ValueError(msg)
        # If no matches are found, raise an error indicating no suitable output
        if not matching_pairs:
            msg = self.build_input_error_message(input_name, f"No matching output from {value.display_name} found")
            raise ValueError(msg)
        # Get the matching output and input pair
        output, input_ = matching_pairs[0]
        # Ensure that the output method is a valid method name (string)
        if not isinstance(output.method, str):
            msg = self.build_component_error_message(
                f"Method {output.method} is not a valid output of {value.display_name}"
            )
            raise TypeError(msg)
        return getattr(value, output.method)

    def _process_connection_or_parameter(self, key, value) -> None:
        # Special handling for Loop components: check if we're setting a loop-enabled output
        if self._is_loop_connection(key, value):
            self._process_loop_connection(key, value)
            return

        input_ = self._get_or_create_input(key)
        # We need to check if callable AND if it is a method from a class that inherits from Component
        if isinstance(value, Component):
            # We need to find the Output that can connect to an input of the current component
            # if there's more than one output that matches, we need to raise an error
            # because we don't know which one to connect to
            value = self._find_matching_output_method(key, value)
        if callable(value) and self._inherits_from_component(value):
            try:
                self._method_is_valid_output(value)
            except ValueError as e:
                msg = f"Method {value.__name__} is not a valid output of {value.__self__.__class__.__name__}"
                raise ValueError(msg) from e
            self._connect_to_component(key, value, input_)
        else:
            self._set_parameter_or_attribute(key, value)

    def _is_loop_connection(self, key: str, value) -> bool:
        """Check if this is a loop feedback connection.

        A loop connection occurs when:
        1. The key matches an output name of this component
        2. That output has allows_loop=True
        3. The value is a callable method from another component
        """
        # Check if key matches a loop-enabled output
        if key not in self._outputs_map:
            return False

        output = self._outputs_map[key]
        if not getattr(output, "allows_loop", False):
            return False

        # Check if value is a callable method from a Component
        return callable(value) and self._inherits_from_component(value)

    def _process_loop_connection(self, key: str, value) -> None:
        """Process a loop feedback connection.

        Creates a special edge that connects the source component's output
        to this Loop component's loop-enabled output (not an input).
        """
        try:
            self._method_is_valid_output(value)
        except ValueError as e:
            msg = f"Method {value.__name__} is not a valid output of {value.__self__.__class__.__name__}"
            raise ValueError(msg) from e

        source_component = value.__self__
        self._components.append(source_component)
        source_output = source_component.get_output_by_method(value)
        target_output = self._outputs_map[key]

        # Create special loop feedback edge
        self._add_loop_edge(source_component, source_output, target_output)

    def _add_loop_edge(self, source_component, source_output, target_output) -> None:
        """Add a special loop feedback edge that targets an output instead of an input."""
        self._edges.append(
            {
                "source": source_component._id,
                "target": self._id,
                "data": {
                    "sourceHandle": {
                        "dataType": source_component.name or source_component.__class__.__name__,
                        "id": source_component._id,
                        "name": source_output.name,
                        "output_types": source_output.types,
                    },
                    "targetHandle": {
                        # Special loop edge structure - targets an output, not an input
                        "dataType": self.name or self.__class__.__name__,
                        "id": self._id,
                        "name": target_output.name,
                        "output_types": target_output.types,
                    },
                },
            }
        )

    def _process_connection_or_parameters(self, key, value) -> None:
        # if value is a list of components, we need to process each component
        # Note this update make sure it is not a list str | int | float | bool | type(None)
        if isinstance(value, list) and not any(
            isinstance(val, str | int | float | bool | type(None) | Message | Data | StructuredTool) for val in value
        ):
            for val in value:
                self._process_connection_or_parameter(key, val)
        else:
            self._process_connection_or_parameter(key, value)

    def _get_or_create_input(self, key):
        try:
            return self._inputs[key]
        except KeyError:
            input_ = self._get_fallback_input(name=key, display_name=key)
            self._inputs[key] = input_
            self.inputs.append(input_)
            return input_

    def _connect_to_component(self, key, value, input_) -> None:
        component = value.__self__
        self._components.append(component)
        output = component.get_output_by_method(value)
        self._add_edge(component, key, output, input_)

    def _add_edge(self, component, key, output, input_) -> None:
        self._edges.append(
            {
                "source": component._id,
                "target": self._id,
                "data": {
                    "sourceHandle": {
                        "dataType": component.name or component.__class__.__name__,
                        "id": component._id,
                        "name": output.name,
                        "output_types": output.types,
                    },
                    "targetHandle": {
                        "fieldName": key,
                        "id": self._id,
                        "inputTypes": input_.input_types,
                        "type": input_.field_type,
                    },
                },
            }
        )

    def _set_parameter_or_attribute(self, key, value) -> None:
        if isinstance(value, Component):
            methods = ", ".join([f"'{output.method}'" for output in value.outputs])
            msg = f"You set {value.display_name} as value for `{key}`. You should pass one of the following: {methods}"
            raise TypeError(msg)
        self.set_input_value(key, value)
        self._parameters[key] = value
        self._attributes[key] = value

    def __call__(self, **kwargs):
        self.set(**kwargs)

        return run_until_complete(self.run())

    async def _run(self):
        # Resolve callable inputs
        for key, _input in self._inputs.items():
            if asyncio.iscoroutinefunction(_input.value):
                self._inputs[key].value = await _input.value()
            elif callable(_input.value):
                self._inputs[key].value = await asyncio.to_thread(_input.value)

        self.set_attributes({})

        return await self.build_results()

    def __getattr__(self, name: str) -> Any:
        if "_attributes" in self.__dict__ and name in self.__dict__["_attributes"]:
            # It is a dict of attributes that are not inputs or outputs all the raw data it should have the loop input.
            return self.__dict__["_attributes"][name]
        if "_inputs" in self.__dict__ and name in self.__dict__["_inputs"]:
            return self.__dict__["_inputs"][name].value
        if "_outputs_map" in self.__dict__ and name in self.__dict__["_outputs_map"]:
            return self.__dict__["_outputs_map"][name]
        if name in BACKWARDS_COMPATIBLE_ATTRIBUTES:
            return self.__dict__[f"_{name}"]
        if name.startswith("_") and name[1:] in BACKWARDS_COMPATIBLE_ATTRIBUTES:
            return self.__dict__[name]
        if name == "graph":
            # If it got up to here it means it was going to raise
            session_id = self._session_id if hasattr(self, "_session_id") else None
            user_id = self._user_id if hasattr(self, "_user_id") else None
            flow_name = self._flow_name if hasattr(self, "_flow_name") else None
            flow_id = self._flow_id if hasattr(self, "_flow_id") else None
            return PlaceholderGraph(
                flow_id=flow_id, user_id=str(user_id), session_id=session_id, context={}, flow_name=flow_name
            )
        msg = f"Attribute {name} not found in {self.__class__.__name__}"
        raise AttributeError(msg)

    def set_input_value(self, name: str, value: Any) -> None:
        if name in self._inputs:
            input_value = self._inputs[name].value
            if isinstance(input_value, Component):
                methods = ", ".join([f"'{output.method}'" for output in input_value.outputs])
                msg = self.build_input_error_message(
                    name,
                    f"You set {input_value.display_name} as value. You should pass one of the following: {methods}",
                )
                raise ValueError(msg)
            if callable(input_value) and hasattr(input_value, "__self__"):
                msg = self.build_input_error_message(
                    name, f"Input is connected to {input_value.__self__.display_name}.{input_value.__name__}"
                )
                raise ValueError(msg)
            try:
                self._inputs[name].value = value
            except Exception as e:
                msg = f"Error setting input value for {name}: {e}"
                raise ValueError(msg) from e
            if hasattr(self._inputs[name], "load_from_db"):
                self._inputs[name].load_from_db = False
        else:
            msg = self.build_component_error_message(f"Input {name} not found")
            raise ValueError(msg)

    def _validate_outputs(self) -> None:
        # Raise Error if some rule isn't met
        if self.selected_output is not None and self.selected_output not in self._outputs_map:
            output_names = ", ".join(list(self._outputs_map.keys()))
            msg = f"selected_output '{self.selected_output}' is not valid. Must be one of: {output_names}"
            raise ValueError(msg)

    def _map_parameters_on_frontend_node(self, frontend_node: ComponentFrontendNode) -> None:
        for name, value in self._parameters.items():
            frontend_node.set_field_value_in_template(name, value)

    def _map_parameters_on_template(self, template: dict) -> None:
        for name, value in self._parameters.items():
            try:
                template[name]["value"] = value
            except KeyError as e:
                close_match = find_closest_match(name, list(template.keys()))
                if close_match:
                    msg = f"Parameter '{name}' not found in {self.__class__.__name__}. Did you mean '{close_match}'?"
                    raise ValueError(msg) from e
                msg = f"Parameter {name} not found in {self.__class__.__name__}. "
                raise ValueError(msg) from e

    def _get_method_return_type(self, method_name: str) -> list[str]:
        method = getattr(self, method_name)
        return_type = get_type_hints(method).get("return")
        if return_type is None:
            return []
        extracted_return_types = self._extract_return_type(return_type)
        return [format_type(extracted_return_type) for extracted_return_type in extracted_return_types]

    def _update_template(self, frontend_node: dict):
        return frontend_node

    def to_frontend_node(self):
        # ! This part here is clunky but we need it like this for
        # ! backwards compatibility. We can change how prompt component
        # ! works and then update this later
        field_config = self.get_template_config(self)
        frontend_node = ComponentFrontendNode.from_inputs(**field_config)
        # for key in self._inputs:
        #     frontend_node.set_field_load_from_db_in_template(key, value=False)
        self._map_parameters_on_frontend_node(frontend_node)

        frontend_node_dict = frontend_node.to_dict(keep_name=False)
        frontend_node_dict = self._update_template(frontend_node_dict)
        self._map_parameters_on_template(frontend_node_dict["template"])

        frontend_node = ComponentFrontendNode.from_dict(frontend_node_dict)
        if not self._code:
            self.set_class_code()
        code_field = Input(
            dynamic=True,
            required=True,
            placeholder="",
            multiline=True,
            value=self._code,
            password=False,
            name="code",
            advanced=True,
            field_type="code",
            is_list=False,
        )
        frontend_node.template.add_field(code_field)

        for output in frontend_node.outputs:
            if output.types:
                continue
            return_types = self._get_method_return_type(output.method)
            output.add_types(return_types)

        frontend_node.validate_component()
        frontend_node.set_base_classes_from_outputs()

        # Get the node dictionary and add selected_output if specified
        node_dict = frontend_node.to_dict(keep_name=False)
        if self.selected_output is not None:
            node_dict["selected_output"] = self.selected_output

        return {
            "data": {
                "node": node_dict,
                "type": self.name or self.__class__.__name__,
                "id": self._id,
            },
            "id": self._id,
        }

    def _validate_inputs(self, params: dict) -> None:
        # Params keys are the `name` attribute of the Input objects
        """Validates and assigns input values from the provided parameters dictionary.

        For each parameter matching a defined input, sets the input's value and updates the parameter
        dictionary with the validated value.
        """
        for key, value in params.copy().items():
            if key not in self._inputs:
                continue
            input_ = self._inputs[key]
            # BaseInputMixin has a `validate_assignment=True`

            input_.value = value
            params[input_.name] = input_.value

    def set_attributes(self, params: dict) -> None:
        """Sets component attributes from the given parameters, preventing conflicts with reserved attribute names.

        Raises:
            ValueError: If a parameter name matches a reserved attribute not managed in _attributes and its
            value differs from the current attribute value.
        """
        self._validate_inputs(params)
        attributes = {}
        for key, value in params.items():
            if key in self.__dict__ and key not in self._attributes and value != getattr(self, key):
                msg = (
                    f"{self.__class__.__name__} defines an input parameter named '{key}' "
                    f"that is a reserved word and cannot be used."
                )
                raise ValueError(msg)
            attributes[key] = value
        for key, input_obj in self._inputs.items():
            if key not in attributes and key not in self._attributes:
                attributes[key] = input_obj.value or None

        self._attributes.update(attributes)

    def _set_outputs(self, outputs: list[dict]) -> None:
        self.outputs = [Output(**output) for output in outputs]
        for output in self.outputs:
            setattr(self, output.name, output)
            self._outputs_map[output.name] = output

    def get_trace_as_inputs(self):
        predefined_inputs = {
            input_.name: input_.value
            for input_ in self.inputs
            if hasattr(input_, "trace_as_input") and input_.trace_as_input
        }
        # Runtime inputs
        runtime_inputs = {name: input_.value for name, input_ in self._inputs.items() if hasattr(input_, "value")}
        return {**predefined_inputs, **runtime_inputs}

    def get_trace_as_metadata(self):
        return {
            input_.name: input_.value
            for input_ in self.inputs
            if hasattr(input_, "trace_as_metadata") and input_.trace_as_metadata
        }

    async def _build_with_tracing(self):
        inputs = self.get_trace_as_inputs()
        metadata = self.get_trace_as_metadata()
        async with self.tracing_service.trace_component(self, self.trace_name, inputs, metadata):
            results, artifacts = await self._build_results()
            self.tracing_service.set_outputs(self.trace_name, results)

        return results, artifacts

    async def _build_without_tracing(self):
        return await self._build_results()

    async def build_results(self):
        """Build the results of the component."""
        if hasattr(self, "graph"):
            session_id = self.graph.session_id
        elif hasattr(self, "_session_id"):
            session_id = self._session_id
        else:
            session_id = None
        try:
            if self.tracing_service:
                return await self._build_with_tracing()
            return await self._build_without_tracing()
        except StreamingError as e:
            await self.send_error(
                exception=e.cause,
                session_id=session_id,
                trace_name=getattr(self, "trace_name", None),
                source=e.source,
            )
            raise e.cause  # noqa: B904
        except Exception as e:
            await self.send_error(
                exception=e,
                session_id=session_id,
                source=Source(id=self._id, display_name=self.display_name, source=self.display_name),
                trace_name=getattr(self, "trace_name", None),
            )
            raise

    async def _build_results(self) -> tuple[dict, dict]:
        results, artifacts = {}, {}

        self._pre_run_setup_if_needed()
        self._handle_tool_mode()

        for output in self._get_outputs_to_process():
            self._current_output = output.name
            result = await self._get_output_result(output)
            results[output.name] = result
            artifacts[output.name] = self._build_artifact(result)
            self._log_output(output)

        self._finalize_results(results, artifacts)
        return results, artifacts

    def _pre_run_setup_if_needed(self):
        if hasattr(self, "_pre_run_setup"):
            self._pre_run_setup()

    def _handle_tool_mode(self):
        if (
            hasattr(self, "outputs") and any(getattr(_input, "tool_mode", False) for _input in self.inputs)
        ) or self.add_tool_output:
            self._append_tool_to_outputs_map()

    def _should_process_output(self, output):
        """Determines whether a given output should be processed based on vertex edge configuration.

        Returns True if the component has no vertex or outgoing edges, or if the output's name is among
        the vertex's source edge names.
        """
        if not self._vertex or not self._vertex.outgoing_edges:
            return True
        return output.name in self._vertex.edges_source_names

    def _get_outputs_to_process(self):
        """Returns a list of outputs to process, ordered according to self.outputs.

        Outputs are included only if they should be processed, as determined by _should_process_output.
        First processes outputs in the order defined by self.outputs, then processes any remaining outputs
        from _outputs_map that weren't in self.outputs.

        Returns:
            list: Outputs to be processed in the defined order.

        Raises:
            ValueError: If an output name in self.outputs is not present in _outputs_map.
        """
        result = []
        processed_names = set()

        # First process outputs in the order defined by self.outputs
        for output in self.outputs:
            output_obj = self._outputs_map.get(output.name, deepcopy(output))
            if self._should_process_output(output_obj):
                result.append(output_obj)
                processed_names.add(output_obj.name)

        # Then process any remaining outputs from _outputs_map
        for name, output_obj in self._outputs_map.items():
            if name not in processed_names and self._should_process_output(output_obj):
                result.append(output_obj)

        return result

    async def _get_output_result(self, output):
        """Computes and returns the result for a given output, applying caching and output options.

        If the output is cached and a value is already defined, returns the cached value. Otherwise,
        invokes the associated output method asynchronously, applies output options, updates the cache,
        and returns the result. Raises a ValueError if the output method is not defined, or a TypeError
        if the method invocation fails.
        """
        if output.cache and output.value != UNDEFINED:
            return output.value

        if output.method is None:
            msg = f'Output "{output.name}" does not have a method defined.'
            raise ValueError(msg)

        # Set _current_output before calling the method (needed for dynamic outputs)
        self._current_output = output.name

        method = getattr(self, output.method)
        is_async = inspect.iscoroutinefunction(method)

        # CRITICAL: Check stop conditions for LoopComponent BEFORE calling executor
        # This prevents unnecessary executor calls when the loop is already stopped
        if self.__class__.__name__ == "LoopComponent":
            # Check if loop is stopped by reading _attributes
            attrs = getattr(self, "_attributes", {}) or {}
            loop_state = attrs.get("__loop_state", {})
            if isinstance(loop_state, dict):
                is_stopped = loop_state.get("stopped", False)
                current_index = loop_state.get("index", 0)
                # Get data list length to check bounds
                data_input = getattr(self, "data", None)
                data_length = 0
                if data_input:
                    if isinstance(data_input, list):
                        data_length = len(data_input)
                    elif hasattr(data_input, "__len__"):
                        try:
                            data_length = len(data_input)
                        except (TypeError, AttributeError):
                            pass
                
                # Handle item_output: stop if loop is stopped or at end
                if output.method == "item_output":
                    if is_stopped or current_index >= data_length:
                        # CRITICAL: If we're at the end, set stopped flag BEFORE returning
                        # This ensures done_output() can detect the loop is truly done
                        if current_index >= data_length and not is_stopped:
                            # Use the component's _set_stopped method if available (properly persists state)
                            if hasattr(self, "_set_stopped"):
                                try:
                                    self._set_stopped(True)
                                except Exception:
                                    # Fallback: update state directly
                                    if not isinstance(loop_state, dict):
                                        loop_state = {}
                                    loop_state["stopped"] = True
                                    if "__loop_state" not in attrs:
                                        attrs["__loop_state"] = {}
                                    attrs["__loop_state"].update(loop_state)
                                    self._attributes = attrs
                        # Mark vertex as INACTIVE if available
                        if hasattr(self, "graph") and self.graph is not None and getattr(self, "_vertex", None):
                            try:
                                self.graph.mark_vertex(self._vertex.id, "INACTIVE")
                            except Exception:
                                pass
                        # Return empty Data immediately without calling executor
                        result = Data(text="")
                        result = output.apply_options(result)
                        output.value = result
                        return result
                
                # Handle done_output: only return results if loop is truly done
                # During iterations, return empty DataFrame and stop the branch
                elif output.method == "done_output":
                    print(f"[LoopBackend] _get_output_result: Processing done_output for LoopComponent", flush=True)
                    is_at_end = data_length > 0 and current_index >= data_length
                    # Loop is truly done only if BOTH stopped AND at end
                    # This prevents infinite activation - once executor resets state, is_stopped will be False
                    is_truly_done = is_stopped and is_at_end
                    
                    print(f"[LoopBackend] done_output check: is_stopped={is_stopped}, current_index={current_index}, data_length={data_length}, is_at_end={is_at_end}, is_truly_done={is_truly_done}", flush=True)
                    
                    if not is_truly_done:
                        # Loop is still running - return empty DataFrame and stop the branch
                        # This ensures the result exists (prevents "Result not found" error)
                        # but prevents successors from being processed
                        if hasattr(self, "graph") and self.graph is not None and getattr(self, "_vertex", None):
                            try:
                                self.stop("done")
                            except Exception:
                                pass
                        # Return empty DataFrame immediately without calling executor
                        from lfx.schema.dataframe import DataFrame
                        result = DataFrame([])
                        result = output.apply_options(result)
                        output.value = result
                        return result
                    # Loop is truly done - activate ONLY the "done" branch (NOT the Loop vertex itself)
                    # Keeping the Loop vertex INACTIVE prevents it from being re-executed after state reset
                    print(f"[LoopBackend] done_output: Loop is truly done, activating 'done' branch only", flush=True)
                    if hasattr(self, "graph") and self.graph is not None and getattr(self, "_vertex", None):
                        try:
                            # Activate only the "done" branch - this marks successors as ACTIVE
                            # Do NOT reactivate the Loop vertex itself - keep it INACTIVE to prevent re-execution
                            self.start("done")
                            print(f"[LoopBackend] done_output: Activated 'done' branch (Loop vertex remains INACTIVE)", flush=True)
                        except Exception as e:
                            print(f"[LoopBackend] done_output: Error activating 'done' branch: {e}", flush=True)

        try:
            # Always use executor node - local execution disabled
            # Default to 300 seconds (5 minutes) for operations that may take longer (e.g., LLMs, embeddings, complex processing)
            # Allow component-specific timeouts via self.timeout attribute or parameters
            executor_timeout = getattr(self, "timeout", None)
            # Also check if timeout is in parameters (some components like Qdrant have timeout param)
            if executor_timeout is None and hasattr(self, "params") and isinstance(self.params, dict):
                executor_timeout = self.params.get("timeout")
            if executor_timeout is None:
                executor_timeout = 300  # Default 300 seconds (5 minutes) for long-running operations
            
            if isinstance(executor_timeout, (int, float)) and executor_timeout > 0:
                # Use component timeout + small buffer (10%), minimum 30 seconds
                timeout_seconds = max(int(executor_timeout * 1.1), 30)
            else:
                timeout_seconds = 300  # Default 300 seconds (5 minutes)
            
            # Pass output name explicitly to ensure it's available on executor
            result = await self._execute_via_executor_api(
                method_name=output.method, 
                is_async=is_async, 
                timeout=timeout_seconds,
                output_name=output.name  # Pass output name explicitly
            )
            # Local execution commented out - all components execute via executor
            # result = await method() if is_async else await asyncio.to_thread(method)
        except TypeError as e:
            msg = f'Error running method "{output.method}": {e}'
            raise TypeError(msg) from e
        except Exception as e:
            raise

        if (
            self._vertex is not None
            and isinstance(result, Message)
            and result.flow_id is None
            and self._vertex.graph.flow_id is not None
        ):
            result.set_flow_id(self._vertex.graph.flow_id)
        result = output.apply_options(result)
        output.value = result

        return result

    async def resolve_output(self, output_name: str) -> Any:
        """Resolves and returns the value for a specified output by name.

        If output caching is enabled and a value is already available, returns the cached value;
        otherwise, computes and returns the output result. Raises a KeyError if the output name
        does not exist.
        """
        output = self._outputs_map.get(output_name)
        if output is None:
            msg = (
                f"Sorry, an output named '{output_name}' could not be found. "
                "Please ensure that the output is correctly configured and try again."
            )
            raise KeyError(msg)
        if output.cache and output.value != UNDEFINED:
            return output.value
        return await self._get_output_result(output)

    def _build_artifact(self, result):
        """Builds an artifact dictionary containing a string representation, raw data, and type for a result.

        The artifact includes a human-readable representation, the processed raw result, and its determined type.
        """
        custom_repr = self.custom_repr()
        if custom_repr is None and isinstance(result, dict | Data | str):
            custom_repr = result
        if not isinstance(custom_repr, str):
            custom_repr = str(custom_repr)

        raw = self._process_raw_result(result)
        artifact_type = get_artifact_type(self.status or raw, result)
        raw, artifact_type = post_process_raw(raw, artifact_type)
        return {"repr": custom_repr, "raw": raw, "type": artifact_type}

    def _process_raw_result(self, result):
        return self.extract_data(result)

    def extract_data(self, result):
        """Extract the data from the result. this is where the self.status is set."""
        if isinstance(result, Message):
            self.status = result.get_text()
            return (
                self.status if self.status is not None else "No text available"
            )  # Provide a default message if .text_key is missing
        if hasattr(result, "data"):
            return result.data
        if hasattr(result, "model_dump"):
            return result.model_dump()
        if isinstance(result, Data | dict | str):
            return result.data if isinstance(result, Data) else result

        if self.status:
            return self.status
        return result

    def _log_output(self, output):
        self._output_logs[output.name] = self._logs
        self._logs = []
        self._current_output = ""

    def _finalize_results(self, results, artifacts):
        self._artifacts = artifacts
        self._results = results
        if self.tracing_service:
            self.tracing_service.set_outputs(self.trace_name, results)

    def custom_repr(self):
        if self.repr_value == "":
            self.repr_value = self.status
        if isinstance(self.repr_value, dict):
            return yaml.dump(self.repr_value)
        if isinstance(self.repr_value, str):
            return self.repr_value
        if isinstance(self.repr_value, BaseModel) and not isinstance(self.repr_value, Data):
            return str(self.repr_value)
        return self.repr_value

    def build_inputs(self):
        """Builds the inputs for the custom component.

        Returns:
            List[Input]: The list of inputs.
        """
        # This function is similar to build_config, but it will process the inputs
        # and return them as a dict with keys being the Input.name and values being the Input.model_dump()
        self.inputs = self.template_config.get("inputs", [])
        if not self.inputs:
            return {}
        return {_input.name: _input.model_dump(by_alias=True, exclude_none=True) for _input in self.inputs}

    def _get_field_order(self):
        try:
            inputs = self.template_config["inputs"]
            return [field.name for field in inputs]
        except KeyError:
            return []

    def build(self, **kwargs) -> None:
        self.set_attributes(kwargs)

    def _get_fallback_input(self, **kwargs):
        return Input(**kwargs)

    async def to_toolkit(self) -> list[Tool]:
        """Convert component to a list of tools.

        This is a template method that defines the skeleton of the toolkit creation
        algorithm. Subclasses can override _get_tools() to provide custom tool
        implementations while maintaining the metadata update functionality.

        Returns:
            list[Tool]: A list of tools with updated metadata. Each tool contains:
                - name: The name of the tool
                - description: A description of what the tool does
                - tags: List of tags associated with the tool
        """
        # Get tools from subclass implementation
        # Handle both sync and async _get_tools methods
        if asyncio.iscoroutinefunction(self._get_tools):
            tools = await self._get_tools()
        else:
            tools = self._get_tools()

        if hasattr(self, TOOLS_METADATA_INPUT_NAME):
            tools = self._filter_tools_by_status(tools=tools, metadata=self.tools_metadata)
            return self._update_tools_with_metadata(tools=tools, metadata=self.tools_metadata)

        # If no metadata exists yet, filter based on enabled_tools
        return self._filter_tools_by_status(tools=tools, metadata=None)

    async def _get_tools(self) -> list[Tool]:
        """Get the list of tools for this component.

        This method can be overridden by subclasses to provide custom tool implementations.
        The default implementation uses ComponentToolkit.

        Returns:
            list[Tool]: List of tools provided by this component
        """
        component_toolkit: type[ComponentToolkit] = get_component_toolkit()
        return component_toolkit(component=self).get_tools(callbacks=self.get_langchain_callbacks())

    def _extract_tools_tags(self, tools_metadata: list[dict]) -> list[str]:
        """Extract the first tag from each tool's metadata."""
        return [tool["tags"][0] for tool in tools_metadata if tool["tags"]]

    def _update_tools_with_metadata(self, tools: list[Tool], metadata: DataFrame | None) -> list[Tool]:
        """Update tools with provided metadata."""
        component_toolkit: type[ComponentToolkit] = get_component_toolkit()
        return component_toolkit(component=self, metadata=metadata).update_tools_metadata(tools=tools)

    def check_for_tool_tag_change(self, old_tags: list[str], new_tags: list[str]) -> bool:
        # First check length - if different lengths, they can't be equal
        if len(old_tags) != len(new_tags):
            return True
        # Use set comparison for O(n) average case complexity, earlier the old_tags.sort() != new_tags.sort() was used
        return set(old_tags) != set(new_tags)

    def _filter_tools_by_status(self, tools: list[Tool], metadata: pd.DataFrame | None) -> list[Tool]:
        """Filter tools based on their status in metadata.

        Args:
            tools (list[Tool]): List of tools to filter.
            metadata (list[dict] | None): Tools metadata containing status information.

        Returns:
            list[Tool]: Filtered list of tools.
        """
        # Convert metadata to a list of dicts if it's a DataFrame
        metadata_dict = None  # Initialize as None to avoid lint issues with empty dict
        if isinstance(metadata, pd.DataFrame):
            metadata_dict = metadata.to_dict(orient="records")

        # If metadata is None or empty, use enabled_tools
        if not metadata_dict:
            enabled = self.enabled_tools
            return (
                tools
                if enabled is None
                else [
                    tool for tool in tools if any(enabled_name in [tool.name, *tool.tags] for enabled_name in enabled)
                ]
            )

        # Ensure metadata is a list of dicts
        if not isinstance(metadata_dict, list):
            return tools

        # Create a mapping of tool names to their status
        tool_status = {item["name"]: item.get("status", True) for item in metadata_dict}
        return [tool for tool in tools if tool_status.get(tool.name, True)]

    def _build_tool_data(self, tool: Tool) -> dict:
        if tool.metadata is None:
            tool.metadata = {}
        return {
            "name": tool.name,
            "description": tool.description,
            "tags": tool.tags if hasattr(tool, "tags") and tool.tags else [tool.name],
            "status": True,  # Initialize all tools with status True
            "display_name": tool.metadata.get("display_name", tool.name),
            "display_description": tool.metadata.get("display_description", tool.description),
            "readonly": tool.metadata.get("readonly", False),
            "args": tool.args,
            # "args_schema": tool.args_schema,
        }

    async def _build_tools_metadata_input(self):
        try:
            from lfx.inputs.inputs import ToolsInput
        except ImportError as e:
            msg = "Failed to import ToolsInput from lfx.inputs.inputs"
            raise ImportError(msg) from e
        placeholder = None
        tools = []
        try:
            # Handle both sync and async _get_tools methods
            # TODO: this check can be remomved ince get tools is async
            if asyncio.iscoroutinefunction(self._get_tools):
                tools = await self._get_tools()
            else:
                tools = self._get_tools()

            placeholder = "Loading actions..." if len(tools) == 0 else ""
        except (TimeoutError, asyncio.TimeoutError):
            placeholder = "Timeout loading actions"
        except (ConnectionError, OSError, ValueError):
            placeholder = "Error loading actions"
        # Always use the latest tool data
        tool_data = [self._build_tool_data(tool) for tool in tools]
        # print(tool_data)
        if hasattr(self, TOOLS_METADATA_INPUT_NAME):
            old_tags = self._extract_tools_tags(self.tools_metadata)
            new_tags = self._extract_tools_tags(tool_data)
            if self.check_for_tool_tag_change(old_tags, new_tags):
                # If enabled tools are set, update status based on them
                enabled = self.enabled_tools
                if enabled is not None:
                    for item in tool_data:
                        item["status"] = any(enabled_name in [item["name"], *item["tags"]] for enabled_name in enabled)
                self.tools_metadata = tool_data
            else:
                # Preserve existing status values
                existing_status = {item["name"]: item.get("status", True) for item in self.tools_metadata}
                for item in tool_data:
                    item["status"] = existing_status.get(item["name"], True)
                tool_data = self.tools_metadata
        else:
            # If enabled tools are set, update status based on them
            enabled = self.enabled_tools
            if enabled is not None:
                for item in tool_data:
                    item["status"] = any(enabled_name in [item["name"], *item["tags"]] for enabled_name in enabled)
            self.tools_metadata = tool_data

        return ToolsInput(
            name=TOOLS_METADATA_INPUT_NAME,
            placeholder=placeholder,
            display_name="Actions",
            info=TOOLS_METADATA_INFO,
            value=tool_data,
        )

    def get_project_name(self):
        if hasattr(self, "_tracing_service") and self.tracing_service:
            return self.tracing_service.project_name
        return "Langflow"

    def log(self, message: LoggableType | list[LoggableType], name: str | None = None) -> None:
        """Logs a message.

        Args:
            message (LoggableType | list[LoggableType]): The message to log.
            name (str, optional): The name of the log. Defaults to None.
        """
        if name is None:
            name = f"Log {len(self._logs) + 1}"
        log = Log(message=message, type=get_artifact_type(message), name=name)
        self._logs.append(log)
        if self.tracing_service and self._vertex:
            self.tracing_service.add_log(trace_name=self.trace_name, log=log)
        if self._event_manager is not None and self._current_output:
            data = log.model_dump()
            data["output"] = self._current_output
            data["component_id"] = self._id
            self._event_manager.on_log(data=data)

    def _append_tool_output(self) -> None:
        if next((output for output in self.outputs if output.name == TOOL_OUTPUT_NAME), None) is None:
            self.outputs.append(
                Output(
                    name=TOOL_OUTPUT_NAME,
                    display_name=TOOL_OUTPUT_DISPLAY_NAME,
                    method="to_toolkit",
                    types=["Tool"],
                )
            )

    def is_connected_to_chat_output(self) -> bool:
        # Lazy import to avoid circular dependency
        from lfx.graph.utils import has_chat_output

        return has_chat_output(self.graph.get_vertex_neighbors(self._vertex))

    def _should_skip_message(self, message: Message) -> bool:
        """Check if the message should be skipped based on vertex configuration and message type."""
        return (
            self._vertex is not None
            and not (self._vertex.is_output or self._vertex.is_input)
            and not self.is_connected_to_chat_output()
            and not isinstance(message, ErrorMessage)
        )

    def _ensure_message_required_fields(self, message: Message) -> None:
        """Ensure message has required fields for storage (session_id, sender, sender_name).

        Only sets default values if the fields are not already provided.
        """
        from lfx.utils.constants import MESSAGE_SENDER_AI, MESSAGE_SENDER_NAME_AI

        # Set default session_id from graph if not already set
        if (
            not message.session_id
            and hasattr(self, "graph")
            and hasattr(self.graph, "session_id")
            and self.graph.session_id
        ):
            session_id = (
                UUID(self.graph.session_id) if isinstance(self.graph.session_id, str) else self.graph.session_id
            )
            message.session_id = session_id

        # Set default sender if not set (preserves existing values)
        if not message.sender:
            message.sender = MESSAGE_SENDER_AI

        # Set default sender_name if not set (preserves existing values)
        if not message.sender_name:
            message.sender_name = MESSAGE_SENDER_NAME_AI

    async def send_message(self, message: Message, id_: str | None = None, *, skip_db_update: bool = False):
        """Send a message with optional database update control.

        Args:
            message: The message to send
            id_: Optional message ID
            skip_db_update: If True, only update in-memory and send event, skip DB write.
                           Useful during streaming to avoid excessive DB round-trips.
                           Note: This assumes the message already exists in the database with message.id set.
        """
        if self._should_skip_message(message):
            return message

        if hasattr(message, "flow_id") and isinstance(message.flow_id, str):
            message.flow_id = UUID(message.flow_id)

        # Ensure required fields for message storage are set
        self._ensure_message_required_fields(message)

        # If skip_db_update is True and message already has an ID, skip the DB write
        # This path is used during agent streaming to avoid excessive DB round-trips
        if skip_db_update and message.id:
            # Create a fresh Message instance for consistency with normal flow
            stored_message = await Message.create(**message.model_dump())
            self._stored_message_id = stored_message.id
            # Still send the event to update the client in real-time
            # Note: If this fails, we don't need DB cleanup since we didn't write to DB
            await self._send_message_event(stored_message, id_=id_)
        else:
            # Normal flow: store/update in database
            stored_message = await self._store_message(message)

            self._stored_message_id = stored_message.id
            try:
                complete_message = ""
                if (
                    self._should_stream_message(stored_message, message)
                    and message is not None
                    and isinstance(message.text, AsyncIterator | Iterator)
                ):
                    complete_message = await self._stream_message(message.text, stored_message)
                    stored_message.text = complete_message
                    stored_message = await self._update_stored_message(stored_message)
                else:
                    # Only send message event for non-streaming messages
                    await self._send_message_event(stored_message, id_=id_)
            except Exception:
                # remove the message from the database
                await delete_message(stored_message.id)
                raise
        self.status = stored_message
        return stored_message

    async def _store_message(self, message: Message) -> Message:
        flow_id: str | None = None
        if hasattr(self, "graph"):
            # Convert UUID to str if needed
            flow_id = str(self.graph.flow_id) if self.graph.flow_id else None
        stored_messages = await astore_message(message, flow_id=flow_id)
        if len(stored_messages) != 1:
            msg = "Only one message can be stored at a time."
            raise ValueError(msg)
        stored_message = stored_messages[0]
        return await Message.create(**stored_message.model_dump())

    async def _send_message_event(self, message: Message, id_: str | None = None, category: str | None = None) -> None:
        if hasattr(self, "_event_manager") and self._event_manager:
            data_dict = message.model_dump()["data"] if hasattr(message, "data") else message.model_dump()
            if id_ and not data_dict.get("id"):
                data_dict["id"] = id_
            category = category or data_dict.get("category", None)

            def _send_event():
                match category:
                    case "error":
                        self._event_manager.on_error(data=data_dict)
                    case "remove_message":
                        # Check if id exists in data_dict before accessing it
                        if "id" in data_dict:
                            self._event_manager.on_remove_message(data={"id": data_dict["id"]})
                        else:
                            # If no id, try to get it from the message object or id_ parameter
                            message_id = getattr(message, "id", None) or id_
                            if message_id:
                                self._event_manager.on_remove_message(data={"id": message_id})
                    case _:
                        self._event_manager.on_message(data=data_dict)

            await asyncio.to_thread(_send_event)

    def _should_stream_message(self, stored_message: Message, original_message: Message) -> bool:
        return bool(
            hasattr(self, "_event_manager")
            and self._event_manager
            and stored_message.id
            and not isinstance(original_message.text, str)
        )

    async def _update_stored_message(self, message: Message) -> Message:
        """Update the stored message."""
        if hasattr(self, "_vertex") and self._vertex is not None and hasattr(self._vertex, "graph"):
            flow_id = (
                UUID(self._vertex.graph.flow_id)
                if isinstance(self._vertex.graph.flow_id, str)
                else self._vertex.graph.flow_id
            )

            message.flow_id = flow_id

        message_tables = await aupdate_messages(message)
        if not message_tables:
            msg = "Failed to update message"
            raise ValueError(msg)
        message_table = message_tables[0]
        return await Message.create(**message_table.model_dump())

    async def _stream_message(self, iterator: AsyncIterator | Iterator, message: Message) -> str:
        if not isinstance(iterator, AsyncIterator | Iterator):
            msg = "The message must be an iterator or an async iterator."
            raise TypeError(msg)

        if isinstance(iterator, AsyncIterator):
            return await self._handle_async_iterator(iterator, message.id, message)
        try:
            complete_message = ""
            first_chunk = True
            for chunk in iterator:
                complete_message = await self._process_chunk(
                    chunk.content, complete_message, message.id, message, first_chunk=first_chunk
                )
                first_chunk = False
        except Exception as e:
            raise StreamingError(cause=e, source=message.properties.source) from e
        else:
            return complete_message

    async def _handle_async_iterator(self, iterator: AsyncIterator, message_id: str, message: Message) -> str:
        complete_message = ""
        first_chunk = True
        async for chunk in iterator:
            complete_message = await self._process_chunk(
                chunk.content, complete_message, message_id, message, first_chunk=first_chunk
            )
            first_chunk = False
        return complete_message

    async def _process_chunk(
        self, chunk: str, complete_message: str, message_id: str, message: Message, *, first_chunk: bool = False
    ) -> str:
        complete_message += chunk
        if self._event_manager:
            if first_chunk:
                # Send the initial message only on the first chunk
                msg_copy = message.model_copy()
                msg_copy.text = complete_message
                await self._send_message_event(msg_copy, id_=message_id)
            await asyncio.to_thread(
                self._event_manager.on_token,
                data={
                    "chunk": chunk,
                    "id": str(message_id),
                },
            )
        return complete_message

    async def send_error(
        self,
        exception: Exception,
        session_id: str,
        trace_name: str,
        source: Source,
    ) -> Message | None:
        """Send an error message to the frontend."""
        flow_id = self.graph.flow_id if hasattr(self, "graph") else None
        if not session_id:
            return None
        error_message = ErrorMessage(
            flow_id=flow_id,
            exception=exception,
            session_id=session_id,
            trace_name=trace_name,
            source=source,
        )
        await self.send_message(error_message)
        return error_message

    def _append_tool_to_outputs_map(self):
        self._outputs_map[TOOL_OUTPUT_NAME] = self._build_tool_output()
        # add a new input for the tool schema
        # self.inputs.append(self._build_tool_schema())

    def _build_tool_output(self) -> Output:
        return Output(name=TOOL_OUTPUT_NAME, display_name=TOOL_OUTPUT_DISPLAY_NAME, method="to_toolkit", types=["Tool"])

    def get_input_display_name(self, input_name: str) -> str:
        """Get the display name of an input.

        This is a public utility method that subclasses can use to get user-friendly
        display names for inputs when building error messages or UI elements.

        Usage:
            msg = f"Input {self.get_input_display_name(input_name)} not found"

        Args:
            input_name (str): The name of the input.

        Returns:
            str: The display name of the input, or the input name if not found.
        """
        if input_name in self._inputs:
            return getattr(self._inputs[input_name], "display_name", input_name)
        return input_name

    def get_output_display_name(self, output_name: str) -> str:
        """Get the display name of an output.

        This is a public utility method that subclasses can use to get user-friendly
        display names for outputs when building error messages or UI elements.

        Args:
            output_name (str): The name of the output.

        Returns:
            str: The display name of the output, or the output name if not found.
        """
        if output_name in self._outputs_map:
            return getattr(self._outputs_map[output_name], "display_name", output_name)
        return output_name

    def build_input_error_message(self, input_name: str, message: str) -> str:
        """Build an error message for an input.

        This is a public utility method that subclasses can use to create consistent,
        user-friendly error messages that reference inputs by their display names.
        The input name is placed at the beginning to ensure it's visible even if the message is truncated.

        Args:
            input_name (str): The name of the input.
            message (str): The error message.

        Returns:
            str: The formatted error message with display name.
        """
        display_name = self.get_input_display_name(input_name)
        return f"[Input: {display_name}] {message}"

    def build_output_error_message(self, output_name: str, message: str) -> str:
        """Build an error message for an output.

        This is a public utility method that subclasses can use to create consistent,
        user-friendly error messages that reference outputs by their display names.
        The output name is placed at the beginning to ensure it's visible even if the message is truncated.

        Args:
            output_name (str): The name of the output.
            message (str): The error message.

        Returns:
            str: The formatted error message with display name.
        """
        display_name = self.get_output_display_name(output_name)
        return f"[Output: {display_name}] {message}"

    def build_component_error_message(self, message: str) -> str:
        """Build an error message for the component.

        This is a public utility method that subclasses can use to create consistent,
        user-friendly error messages that reference the component by its display name.
        The component name is placed at the beginning to ensure it's visible even if the message is truncated.

        Args:
            message (str): The error message.

        Returns:
            str: The formatted error message with component display name.
        """
        return f"[Component: {self.display_name or self.__class__.__name__}] {message}"

    async def consume_stream_messages(
        self, 
        topic: str | None = None, 
        timeout: float = 5.0,
        max_messages: int = 10,
        message_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Consume and print messages from the NATS stream topic for this component.
        
        This helper function subscribes to the component's output stream topic and
        reads messages that were published by the executor node.
        
        Args:
            topic: Optional topic to consume from. If None, uses the component's stream topic.
            timeout: Maximum time to wait for messages (seconds)
            max_messages: Maximum number of messages to consume
            message_id: Optional unique message ID to filter for exact matching message.
                       If provided, only messages with this ID will be collected.
                       If found, consumption stops early.
            
        Returns:
            List of consumed messages (each as a dict). If message_id is provided,
            returns list with the exact matching message (or empty if not found).
        """
        import logging
        logger = logging.getLogger(__name__)
        # Use WARNING level to ensure it shows up (root logger might be WARNING)
        logger.warning(f"[RUNTIME-OUTPUT] consume_stream_messages called: topic={topic}, message_id={message_id}, component={self.__class__.__name__}, component_id={self.get_id()}")
        
        # Build topic if not provided
        if topic is None:
            user_id = getattr(self, "user_id", None) or getattr(self, "_user_id", None)
            flow_id = None
            if hasattr(self, "_vertex") and self._vertex and hasattr(self._vertex, "graph"):
                flow_id = self._vertex.graph.flow_id
            elif hasattr(self, "graph") and self.graph:
                flow_id = self.graph.flow_id
            elif hasattr(self, "_flow_id"):
                flow_id = self._flow_id
            
            if not user_id or not flow_id:
                return []
            
            component_id = self.get_id()
            topic = f"droq.local.public.{user_id}.{flow_id}.{component_id}.out"
        
        try:
            import nats  # type: ignore[import-not-found]
            from nats.js import JetStreamContext  # type: ignore[import-not-found]
        except ImportError:
            return []
        
        messages = []
        nc = None
        
        try:
            # Connect to NATS
            nats_url = os.getenv("NATS_URL", "nats://localhost:4222")
            nc = await nats.connect(nats_url)
            js: JetStreamContext = nc.jetstream()
            
            # Use push subscribe with message collection
            message_queue: asyncio.Queue = asyncio.Queue()
            
            async def message_handler(msg):
                """Handle incoming messages."""
                try:
                    import json
                    data = json.loads(msg.data.decode())
                    await message_queue.put(data)
                    await msg.ack()
                except Exception:
                    pass
            
            # Subscribe to topic
            sub = await js.subscribe(topic, cb=message_handler)
            
            # Consume messages with timeout
            consumed = 0
            start_time = asyncio.get_event_loop().time()
            
            while consumed < max_messages:
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed >= timeout:
                    break
                
                try:
                    # Wait for message with remaining timeout
                    remaining_timeout = timeout - elapsed
                    data = await asyncio.wait_for(
                        message_queue.get(),
                        timeout=min(remaining_timeout, 1.0)
                    )
                    
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.warning(f"[RUNTIME-OUTPUT] Received message: message_id={data.get('message_id')}, has_component_class={'component_class' in data}, is_initialization={'initialized' in data}")
                    
                    # If message_id is provided, only collect messages that match
                    # Otherwise, collect all execution messages (skip initialization)
                    msg_id = data.get('message_id')
                    is_initialization = 'initialized' in data
                    is_execution = 'component_class' in data and not is_initialization
                    
                    logger.warning(f"[RUNTIME-OUTPUT] Message processing: msg_id={msg_id}, message_id_filter={message_id}, is_initialization={is_initialization}, is_execution={is_execution}")
                    
                    # If filtering by message_id, only add matching messages
                    # Otherwise, add all execution messages
                    if message_id:
                        if msg_id == message_id:
                            messages.append(data)
                            consumed += 1
                            
                            # Save to database if this is a background job
                            try:
                                import logging
                                logger = logging.getLogger(__name__)
                                
                                # Get flow_id and run_id from component context
                                flow_id = None
                                run_id = None
                                
                                # Get flow_id and run_id from graph context
                                if hasattr(self, "graph") and self.graph:
                                    flow_id = self.graph.flow_id
                                    logger.warning(f"[RUNTIME-OUTPUT] Found graph, flow_id={flow_id}")
                                    # Try graph.session_id first (set during workflow execution)
                                    if hasattr(self.graph, "session_id") and self.graph.session_id:
                                        run_id = self.graph.session_id
                                        logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph.session_id: {run_id}")
                                    # Try to get run_id from graph._run_id (set via graph.set_run_id())
                                    if not run_id and hasattr(self.graph, "_run_id") and self.graph._run_id:
                                        run_id = self.graph._run_id
                                        logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph._run_id: {run_id}")
                                    # Get run_id from graph context (set during workflow execution)
                                    if not run_id and hasattr(self.graph, "_context") and self.graph._context:
                                        try:
                                            logger.warning(f"[RUNTIME-OUTPUT] Checking graph._context: {type(self.graph._context)}")
                                            # Context is a dotdict, access run_id directly
                                            run_id = getattr(self.graph._context, "run_id", None)
                                            if not run_id and hasattr(self.graph._context, "session_id"):
                                                run_id = getattr(self.graph._context, "session_id", None)
                                            # Also try dict-style access for dotdict
                                            if not run_id and isinstance(self.graph._context, dict):
                                                run_id = self.graph._context.get("run_id") or self.graph._context.get("session_id")
                                            if run_id:
                                                logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph._context: {run_id}")
                                        except Exception as ctx_err:
                                            logger.warning(f"[RUNTIME-OUTPUT] Error accessing graph._context: {ctx_err}")
                                
                                elif hasattr(self, "_vertex") and self._vertex and hasattr(self._vertex, "graph"):
                                    flow_id = self._vertex.graph.flow_id
                                    logger.warning(f"[RUNTIME-OUTPUT] Found vertex.graph, flow_id={flow_id}")
                                    # Try graph.session_id first
                                    if hasattr(self._vertex.graph, "session_id") and self._vertex.graph.session_id:
                                        run_id = self._vertex.graph.session_id
                                        logger.warning(f"[RUNTIME-OUTPUT] Got run_id from vertex.graph.session_id: {run_id}")
                                    # Try to get run_id from graph._run_id
                                    if not run_id and hasattr(self._vertex.graph, "_run_id") and self._vertex.graph._run_id:
                                        run_id = self._vertex.graph._run_id
                                        logger.warning(f"[RUNTIME-OUTPUT] Got run_id from vertex.graph._run_id: {run_id}")
                                    if not run_id and hasattr(self._vertex.graph, "_context") and self._vertex.graph._context:
                                        try:
                                            run_id = getattr(self._vertex.graph._context, "run_id", None)
                                            if not run_id and hasattr(self._vertex.graph._context, "session_id"):
                                                run_id = getattr(self._vertex.graph._context, "session_id", None)
                                            # Also try dict-style access for dotdict
                                            if not run_id and isinstance(self._vertex.graph._context, dict):
                                                run_id = self._vertex.graph._context.get("run_id") or self._vertex.graph._context.get("session_id")
                                            if run_id:
                                                logger.warning(f"[RUNTIME-OUTPUT] Got run_id from vertex.graph._context: {run_id}")
                                        except Exception as ctx_err:
                                            logger.warning(f"[RUNTIME-OUTPUT] Error accessing vertex.graph._context: {ctx_err}")
                                elif hasattr(self, "_flow_id"):
                                    flow_id = self._flow_id
                                    logger.warning(f"[RUNTIME-OUTPUT] Got flow_id from _flow_id: {flow_id}")
                                
                                # Also try to get run_id from component_state if available (from executor request)
                                if not run_id:
                                    component_state = getattr(self, "_component_state", {})
                                    if isinstance(component_state, dict):
                                        run_id = component_state.get("session_id") or component_state.get("run_id")
                                        if run_id:
                                            logger.warning(f"[RUNTIME-OUTPUT] Got run_id from component_state: {run_id}")
                                
                                # Check if this is a background job by checking if we have execution context
                                # or if run_id is set (background jobs always have run_id)
                                is_background = bool(run_id and flow_id)
                                logger.warning(f"[RUNTIME-OUTPUT] Context check: flow_id={flow_id}, run_id={run_id}, is_background={is_background}")
                                
                                if is_background and flow_id and run_id:
                                    component_id = self.get_id()
                                    component_name = getattr(self, "display_name", None) or getattr(self, "_display_name", None)
                                    component_type = self.__class__.__name__
                                    
                                    # Save to database
                                    try:
                                        logger.warning(f"[RUNTIME-OUTPUT] Saving runtime output: flow_id={flow_id}, run_id={run_id}, component_id={component_id}")
                                        
                                        from langflow.api.v1.component_status import save_runtime_output_sync
                                        save_runtime_output_sync(
                                            flow_id=str(flow_id),
                                            run_id=str(run_id),
                                            component_id=component_id,
                                            subject=topic,
                                            payload=data,
                                            component_name=component_name,
                                            component_type=component_type,
                                        )
                                        logger.warning(f"[RUNTIME-OUTPUT] ✅ Successfully saved runtime output for component {component_id}")
                                    except Exception as save_err:
                                        # Log but don't fail - message consumption should continue
                                        logger.warning(f"[RUNTIME-OUTPUT] Failed to save runtime output to database: {save_err}", exc_info=True)
                                else:
                                    # Log when we skip saving (for debugging)
                                    logger.warning(f"[RUNTIME-OUTPUT] Skipping save: flow_id={flow_id}, run_id={run_id}, is_background={is_background}")
                            except Exception as save_exc:
                                # Log the exception but don't break message consumption
                                import logging
                                logger = logging.getLogger(__name__)
                                logger.warning(f"[RUNTIME-OUTPUT] Exception in save logic: {save_exc}", exc_info=True)
                            
                            # Found the exact message, can break early
                            break
                        # Continue searching if not a match
                    elif is_execution:
                        # No message_id filter, collect all execution messages
                        messages.append(data)
                        consumed += 1
                        
                        # Save to database if this is a background job
                        try:
                            import logging
                            logger = logging.getLogger(__name__)
                            
                            # Get flow_id and run_id from component context
                            flow_id = None
                            run_id = None
                            
                            # Get flow_id and run_id from graph context
                            if hasattr(self, "graph") and self.graph:
                                flow_id = self.graph.flow_id
                                logger.warning(f"[RUNTIME-OUTPUT] Found graph, flow_id={flow_id}")
                                # Try graph.session_id first (set during workflow execution)
                                if hasattr(self.graph, "session_id") and self.graph.session_id:
                                    run_id = self.graph.session_id
                                    logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph.session_id: {run_id}")
                                # Try to get run_id from graph._run_id (set via graph.set_run_id())
                                if not run_id and hasattr(self.graph, "_run_id") and self.graph._run_id:
                                    run_id = self.graph._run_id
                                    logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph._run_id: {run_id}")
                                # Get run_id from graph context (set during workflow execution)
                                if not run_id and hasattr(self.graph, "_context") and self.graph._context:
                                    try:
                                        logger.warning(f"[RUNTIME-OUTPUT] Checking graph._context: {type(self.graph._context)}")
                                        # Context is a dotdict, access run_id directly
                                        run_id = getattr(self.graph._context, "run_id", None)
                                        if not run_id and hasattr(self.graph._context, "session_id"):
                                            run_id = getattr(self.graph._context, "session_id", None)
                                        # Also try dict-style access for dotdict
                                        if not run_id and isinstance(self.graph._context, dict):
                                            run_id = self.graph._context.get("run_id") or self.graph._context.get("session_id")
                                        if run_id:
                                            logger.warning(f"[RUNTIME-OUTPUT] Got run_id from graph._context: {run_id}")
                                    except Exception as ctx_err:
                                        logger.warning(f"[RUNTIME-OUTPUT] Error accessing graph._context: {ctx_err}")
                            elif hasattr(self, "_vertex") and self._vertex and hasattr(self._vertex, "graph"):
                                flow_id = self._vertex.graph.flow_id
                                logger.info(f"[RUNTIME-OUTPUT] Found vertex.graph, flow_id={flow_id}")
                                # Try to get run_id from graph._run_id first
                                if hasattr(self._vertex.graph, "_run_id") and self._vertex.graph._run_id:
                                    run_id = self._vertex.graph._run_id
                                    logger.info(f"[RUNTIME-OUTPUT] Got run_id from vertex.graph._run_id: {run_id}")
                                if not run_id and hasattr(self._vertex.graph, "_context") and self._vertex.graph._context:
                                    try:
                                        run_id = getattr(self._vertex.graph._context, "run_id", None)
                                        if not run_id and hasattr(self._vertex.graph._context, "session_id"):
                                            run_id = getattr(self._vertex.graph._context, "session_id", None)
                                        # Also try dict-style access for dotdict
                                        if not run_id and isinstance(self._vertex.graph._context, dict):
                                            run_id = self._vertex.graph._context.get("run_id") or self._vertex.graph._context.get("session_id")
                                        if run_id:
                                            logger.info(f"[RUNTIME-OUTPUT] Got run_id from vertex.graph._context: {run_id}")
                                    except Exception as ctx_err:
                                        logger.warning(f"[RUNTIME-OUTPUT] Error accessing vertex.graph._context: {ctx_err}")
                            elif hasattr(self, "_flow_id"):
                                flow_id = self._flow_id
                                logger.info(f"[RUNTIME-OUTPUT] Got flow_id from _flow_id: {flow_id}")
                            
                            # Also try to get run_id from component_state if available (from executor request)
                            if not run_id:
                                component_state = getattr(self, "_component_state", {})
                                if isinstance(component_state, dict):
                                    run_id = component_state.get("session_id") or component_state.get("run_id")
                                    if run_id:
                                        logger.info(f"[RUNTIME-OUTPUT] Got run_id from component_state: {run_id}")
                            
                            # Check if this is a background job by checking if we have execution context
                            # or if run_id is set (background jobs always have run_id)
                            is_background = bool(run_id and flow_id)
                            logger.warning(f"[RUNTIME-OUTPUT] Context check: flow_id={flow_id}, run_id={run_id}, is_background={is_background}")
                            
                            if is_background and flow_id and run_id:
                                component_id = self.get_id()
                                component_name = getattr(self, "display_name", None) or getattr(self, "_display_name", None)
                                component_type = self.__class__.__name__
                                
                                # Save to database
                                try:
                                    logger.warning(f"[RUNTIME-OUTPUT] Saving runtime output: flow_id={flow_id}, run_id={run_id}, component_id={component_id}")
                                    
                                    from langflow.api.v1.component_status import save_runtime_output_sync
                                    save_runtime_output_sync(
                                        flow_id=str(flow_id),
                                        run_id=str(run_id),
                                        component_id=component_id,
                                        subject=topic,
                                        payload=data,
                                        component_name=component_name,
                                        component_type=component_type,
                                    )
                                    logger.warning(f"[RUNTIME-OUTPUT] ✅ Successfully saved runtime output for component {component_id}")
                                except Exception as save_err:
                                    # Log but don't fail - message consumption should continue
                                    logger.warning(f"[RUNTIME-OUTPUT] Failed to save runtime output to database: {save_err}", exc_info=True)
                            else:
                                # Log when we skip saving (for debugging)
                                logger.warning(f"[RUNTIME-OUTPUT] Skipping save: flow_id={flow_id}, run_id={run_id}, is_background={is_background}")
                        except Exception as save_exc:
                            # Log the exception but don't break message consumption
                            import logging
                            logger = logging.getLogger(__name__)
                            logger.warning(f"[RUNTIME-OUTPUT] Exception in save logic: {save_exc}", exc_info=True)
                    
                except asyncio.TimeoutError:
                    # No message received in this iteration, continue waiting
                    continue
                except Exception:
                    break
            
            # Unsubscribe
            await sub.unsubscribe()
            
        except Exception:
            pass
        finally:
            if nc:
                await nc.close()
        
        return messages


def _get_component_toolkit():
    from lfx.base.tools.component_tool import ComponentToolkit

    return ComponentToolkit
