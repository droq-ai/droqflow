"""DFX Embeddings Component - High-level component for embedding models from dfx-hf-models-node.

This component provides a unified interface to all embedding models available in the dfx-hf-models-node.
Users can select from available models via a dropdown. The backend component.py automatically routes
execution to the appropriate executor node via the registry service.

Outputs:
- Data: Full embedding data {text, embeddings, model} for Export Embeddings aggregation
- Embeddings: LangChain Embeddings type for vector stores (pre-computed via NATS)

Pattern:
1. _serialize_for_executor() sets component_class to model name (e.g., MiniLMEmbeddingsComponent)
2. Base class calls _execute_via_executor_api() which routes to dfx-hf-models-node
3. Model node generates embeddings and publishes to NATS
4. Base class consumes from NATS and deserializes result
5. _get_output_result() wraps result in appropriate type (Data or PrecomputedEmbeddings)
"""

from __future__ import annotations

from typing import Any, List

from langchain.embeddings.base import Embeddings

from lfx.custom.custom_component.component import Component, _fetch_executor_node_metadata
from lfx.io import DropdownInput, HandleInput, IntInput, Output
from lfx.schema.data import Data
from lfx.schema.dotdict import dotdict


class PrecomputedEmbeddings(Embeddings):
    """LangChain Embeddings wrapper for pre-computed embeddings from NATS.
    
    This class wraps embedding vectors returned from the executor node and provides
    the standard LangChain Embeddings interface for use with vector stores.
    """
    
    def __init__(self, vectors: List[List[float]] | None = None, texts: List[str] | None = None):
        """Initialize with pre-computed vectors and optional text mapping.
        
        Args:
            vectors: List of embedding vectors (each vector is a list of floats)
            texts: Optional list of texts corresponding to each vector for lookup
        """
        self._vectors = vectors or []
        self._texts = texts or []
        self._text_to_vector: dict[str, List[float]] = {}
        # Build text-to-vector lookup for embed_query
        for i, text in enumerate(self._texts):
            if i < len(self._vectors) and text:
                self._text_to_vector[text] = self._vectors[i]
    
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Return embeddings for documents.
        
        If texts match pre-computed ones, return those. Otherwise return
        available pre-computed embeddings in order.
        """
        results = []
        for i, text in enumerate(texts):
            if text in self._text_to_vector:
                results.append(self._text_to_vector[text])
            elif i < len(self._vectors):
                # Fall back to positional matching
                results.append(self._vectors[i])
            elif self._vectors:
                # Fall back to first vector if available
                results.append(self._vectors[0])
            else:
                results.append([])
        return results
    
    def embed_query(self, text: str) -> List[float]:
        """Return embedding for a single query text."""
        if text in self._text_to_vector:
            return self._text_to_vector[text]
        return self._vectors[0] if self._vectors else []
    
    @property
    def vectors(self) -> List[List[float]]:
        """Access raw vectors."""
        return self._vectors
    
    @property
    def texts(self) -> List[str]:
        """Access raw texts."""
        return self._texts
    
    def __repr__(self) -> str:
        """String representation for UI display."""
        num_vectors = len(self._vectors)
        dim = len(self._vectors[0]) if self._vectors and self._vectors[0] else 0
        return f"PrecomputedEmbeddings(vectors={num_vectors}, dimension={dim})"
    
    def __str__(self) -> str:
        """String representation for UI display."""
        return self.__repr__()
    
    def model_dump(self) -> dict:
        """Serialize for Langflow artifact system - returns complete data."""
        return {
            "type": "PrecomputedEmbeddings",
            "num_vectors": len(self._vectors),
            "dimension": len(self._vectors[0]) if self._vectors and self._vectors[0] else 0,
            "texts": self._texts,  # Full texts
            "vectors": self._vectors,  # Complete embedding vectors
        }
    
    def to_dict(self) -> dict:
        """Alias for model_dump for compatibility."""
        return self.model_dump()

_DEFAULT_MODEL = "MiniLMEmbeddingsComponent"

# Hardcoded list of available embedding models in dfx-hf-models-node
# TODO: This should be dynamically discovered in the future
AVAILABLE_EMBEDDING_MODELS = [
    "MiniLMEmbeddingsComponent",
    # Add more models here as they become available
]


class MiniLMEmbeddingsComponent(Component):
    """Expose embeddings from the dfx-hf-models-node as a Langflow component.
    
    Supports all embedding models available in the dfx-hf-models-node.
    The backend component.py automatically routes execution to the executor node.
    """

    display_name = "DFX Embeddings"
    description = "Generate embeddings via the locally hosted dfx-hf-models-node. Select from available embedding models."
    icon = "binary"
    name = "DFXEmbeddings"
    timeout = 10  # seconds

    inputs = [
        HandleInput(
            name="input_data",
            display_name="Input",
            info="Text, JSON, or Data object to generate embeddings for. Can be a string, list of strings, dict, or Data object.",
            input_types=["str", "Data", "DataFrame", "Message"],
            required=True,
        ),
        DropdownInput(
            name="model",
            display_name="Embedding Model",
            info="Select the embedding model to use from available models in dfx-hf-models-node.",
            options=AVAILABLE_EMBEDDING_MODELS,
            value=_DEFAULT_MODEL,
            refresh_button=True,
            required=True,
        ),
        IntInput(
            name="chunk_size",
            display_name="Chunk Size",
            info="Number of texts to embed in a single batch.",
            advanced=True,
            value=32,
        ),
    ]
    
    outputs = [
        Output(
            display_name="Data",
            name="data_output",
            method="generate_embeddings",
            info="Full embedding data {text, embeddings, model} for Export Embeddings aggregation.",
        ),
        Output(
            display_name="Embeddings",
            name="embeddings_output",
            method="get_embeddings_only",
            types=["Embeddings"],
            info="LangChain Embeddings type for vector stores (Qdrant, Pinecone, etc.).",
        ),
    ]

    async def update_build_config(
        self, build_config: dotdict, field_value: str, field_name: str | None = None
    ) -> dotdict:
        """Update build config to refresh available models.
        
        This method is called when the model dropdown is refreshed or when
        the component is built. It updates the available model options.
        """
        if field_name == "model" or field_name is None:
            # Update the model dropdown options with hardcoded list
            if "model" in build_config:
                build_config["model"]["options"] = AVAILABLE_EMBEDDING_MODELS
                # If current value is not in options, reset to first available
                current_value = build_config["model"].get("value")
                if current_value not in AVAILABLE_EMBEDDING_MODELS:
                    build_config["model"]["value"] = (
                        AVAILABLE_EMBEDDING_MODELS[0] if AVAILABLE_EMBEDDING_MODELS else _DEFAULT_MODEL
                    )
        
        return dotdict({k: v.to_dict() if hasattr(v, "to_dict") else v for k, v in build_config.items()})

    def _extract_texts_from_input(self, input_data: Any) -> list[str]:
        """Extract text strings from various input types (text, JSON, Data, etc.)."""
        if input_data is None:
            return []
        
        # Handle string input
        if isinstance(input_data, str):
            return [input_data]
        
        # Handle Data object
        if isinstance(input_data, Data):
            data_dict = input_data.data if hasattr(input_data, "data") else {}
            # Try to extract text from common keys
            if "text" in data_dict:
                text = data_dict["text"]
                return [text] if isinstance(text, str) else text if isinstance(text, list) else [str(text)]
            # If no text key, try to get the first string value
            for value in data_dict.values():
                if isinstance(value, str):
                    return [value]
                elif isinstance(value, list) and all(isinstance(item, str) for item in value):
                    return value
            # Fallback: convert entire data dict to string
            return [str(data_dict)]
        
        # Handle list of strings
        if isinstance(input_data, list):
            texts = []
            for item in input_data:
                if isinstance(item, str):
                    texts.append(item)
                elif isinstance(item, Data):
                    texts.extend(self._extract_texts_from_input(item))
                elif isinstance(item, dict):
                    # Try to extract text from dict
                    if "text" in item:
                        texts.append(str(item["text"]))
                    else:
                        texts.append(str(item))
                else:
                    texts.append(str(item))
            return texts
        
        # Handle dict/JSON
        if isinstance(input_data, dict):
            # Try to extract text from common keys
            if "text" in input_data:
                text = input_data["text"]
                return [text] if isinstance(text, str) else text if isinstance(text, list) else [str(text)]
            # If it's a list-like structure in the dict
            if "data" in input_data:
                return self._extract_texts_from_input(input_data["data"])
            # Fallback: convert to string
            return [str(input_data)]
        
        # Fallback: convert to string
        return [str(input_data)]
    
    def _serialize_for_executor(self) -> dict[str, Any]:
        """Override serialization to use the actual dfx component module path.
        
        Queries the registry to get the module_path for the selected model component.
        This ensures the executor node loads the correct component and routes to the
        correct executor node (dfx-hf-models-node) based on the component class name.
        """
        # Get the base serialization
        serialized = super()._serialize_for_executor()
        
        # Get the selected model name (this is the actual component class in the executor node)
        model_name = getattr(self, "model", _DEFAULT_MODEL) or _DEFAULT_MODEL
        
        # Query the registry to get the module_path for this component
        metadata = _fetch_executor_node_metadata(model_name)
        if metadata and metadata.get("module_path"):
            # Use the module_path from the registry
            serialized["component_module"] = metadata["module_path"]
        else:
            # Fallback: construct module path if registry doesn't have it
            if model_name == "MiniLMEmbeddingsComponent":
                serialized["component_module"] = "dfx.components.minilm_embeddings"
            else:
                # For other models, construct the module path
                module_name = model_name.lower().replace("component", "").replace("embeddings", "embeddings")
                serialized["component_module"] = f"dfx.components.{module_name}"
        
        # Override component_class to the selected model name
        # This tells the registry to route to dfx-hf-models-node, not langflow-executor-node
        serialized["component_class"] = model_name
        serialized["component_code"] = None  # No code needed - executor loads from module
        
        return serialized
    
    def build(self):
        """Return the generate_embeddings method for execution."""
        return self.generate_embeddings
    
    def generate_embeddings(self) -> Data:
        """Stub - actual execution happens on executor node via NATS.
        
        The model node will:
        1. Extract texts from input_values
        2. Generate embeddings using the selected model
        3. Return Data with {text, embeddings, model}
        
        This stub is only called if executor fails.
        """
        # This code only runs as fallback if executor fails
        input_data = getattr(self, "input_data", None)
        texts = self._extract_texts_from_input(input_data) if input_data else []
        model_name = getattr(self, "model", _DEFAULT_MODEL) or _DEFAULT_MODEL
        
        # Return empty embeddings - real embeddings come from executor
        if len(texts) == 1:
            return Data(data={
                "text": texts[0] if texts else "",
                "embeddings": [],  # Populated by executor
                "model": model_name,
            })
        else:
            return Data(data={
                "texts": texts,
                "embeddings": [],  # Populated by executor
                "model": model_name,
                "count": len(texts),
            })
    
    def get_embeddings_only(self) -> Embeddings:
        """Stub - actual execution happens on executor node via NATS.
        
        The model node returns only the embeddings array when method_name="get_embeddings_only".
        This stub is only called if executor fails.
        """
        return PrecomputedEmbeddings([], [])
    
    async def _get_output_result(self, output):
        """Execute via NATS and wrap result appropriately.
        
        - data_output: Uses default flow, returns Data with {text, embeddings, model}
        - embeddings_output: Calls get_embeddings_only, wraps in PrecomputedEmbeddings
        """
        # For data_output, use default behavior (base class calls _execute_via_executor_api)
        if output.name == "data_output":
            return await super()._get_output_result(output)
        
        # For embeddings_output, execute via NATS and wrap in PrecomputedEmbeddings
        if output.name == "embeddings_output":
            timeout = getattr(self, "timeout", 10) or 10
            
            # Execute via NATS - model node returns raw embeddings array
            result = await self._execute_via_executor_api(
                method_name="get_embeddings_only",
                is_async=False,
                timeout=timeout,
            )
            
            # Extract vectors from result
            vectors = self._extract_vectors_from_result(result)
            
            # Get input texts for text-to-vector mapping
            input_data = getattr(self, "input_data", None)
            texts = self._extract_texts_from_input(input_data) if input_data else []
            
            # Wrap in PrecomputedEmbeddings (LangChain compatible)
            embeddings_obj = PrecomputedEmbeddings(vectors, texts)
            
            # Set status for UI display
            num_vectors = len(vectors)
            dim = len(vectors[0]) if vectors and vectors[0] else 0
            self.status = f"Generated {num_vectors} embedding(s) with dimension {dim}"
            
            result = output.apply_options(embeddings_obj)
            output.value = result
            return result
        
        return await super()._get_output_result(output)
    
    def _extract_vectors_from_result(self, result: Any) -> List[List[float]]:
        """Extract embedding vectors from executor result.
        
        Handles various result formats:
        - List of floats (single vector)
        - List of lists (multiple vectors)
        - Dict with 'embeddings' key
        - Dict with 'result' key
        """
        if result is None:
            return []
        
        if isinstance(result, list):
            if not result:
                return []
            # Check if it's a single vector (list of floats)
            if isinstance(result[0], (int, float)):
                return [result]
            # Check if it's multiple vectors (list of lists)
            if isinstance(result[0], list):
                return result
            return []
        
        if isinstance(result, dict):
            # Try common keys
            for key in ["embeddings", "result", "vectors", "data"]:
                if key in result:
                    nested = result[key]
                    if isinstance(nested, list):
                        return self._extract_vectors_from_result(nested)
                    if isinstance(nested, dict) and "embeddings" in nested:
                        return self._extract_vectors_from_result(nested["embeddings"])
            return []
        
        return []
