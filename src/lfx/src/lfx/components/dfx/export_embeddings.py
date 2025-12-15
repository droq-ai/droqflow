"""DFX Export Embeddings Component.

Provides a DroqFlow wrapper around the ExportEmbeddingsDataComponent that lives in
the dfx-hf-models-node. This component collects embedding payloads from upstream
components, forwards them to the executor node, and returns the merged outputs.

The Embeddings output is compatible with vector stores (Qdrant, Pinecone, etc.).
"""

from __future__ import annotations

from typing import Any, List

from langchain.embeddings.base import Embeddings

from lfx.custom.custom_component.component import Component, _fetch_executor_node_metadata
from lfx.io import HandleInput, Output
from lfx.schema.data import Data
from lfx.schema.dataframe import DataFrame
from lfx.schema.message import Message


class PrecomputedEmbeddings(Embeddings):
    """LangChain Embeddings wrapper for pre-computed embeddings.
    
    This class wraps pre-computed embeddings and provides the standard
    LangChain Embeddings interface for use with vector stores.
    """
    
    def __init__(self, embeddings_data: List[dict]):
        """Initialize with pre-computed embeddings.
        
        Args:
            embeddings_data: List of dicts with 'text', 'vector', and optional 'payload'
        """
        self._embeddings_data = embeddings_data
        # Build text-to-vector lookup
        self._text_to_vector: dict[str, List[float]] = {}
        self._vectors: List[List[float]] = []
        self._texts: List[str] = []
        
        for item in embeddings_data:
            vector = item.get("vector") or item.get("embeddings", [])
            text = item.get("text", "")
            if vector and isinstance(vector, list):
                self._vectors.append(vector)
                self._texts.append(text)
                if text:
                    self._text_to_vector[text] = vector
    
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
            else:
                # Return first vector as fallback (shouldn't happen in normal use)
                results.append(self._vectors[0] if self._vectors else [])
        return results
    
    def embed_query(self, text: str) -> List[float]:
        """Return embedding for a query."""
        if text in self._text_to_vector:
            return self._text_to_vector[text]
        # Return first embedding as fallback for queries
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

_REMOTE_COMPONENT_CLASS = "DFXExportEmbeddingsDataComponent"
_REMOTE_COMPONENT_MODULE = "dfx.components.export_embeddings_data"


class DFXExportEmbeddingsDataComponent(Component):
    """Proxy component that executes ExportEmbeddingsDataComponent on dfx-hf-models-node."""

    display_name = "DFX Export Embeddings"
    description = "Merge raw items and embeddings from multiple inputs via dfx-hf-models-node."
    icon = "database"
    name = "DFXExportEmbeddingsData"
    timeout = 30

    inputs = [
        HandleInput(
            name="data_inputs",
            display_name="Embedding Payloads",
            info="Connect embeddings or collector outputs you want to merge.",
            input_types=["Data", "Message", "DataFrame", "dict", "list"],
            is_list=True,
            required=True,
        ),
    ]

    outputs = [
        Output(
            display_name="Data",
            name="data_output",
            method="export_data",
            types=["Data"],
            is_list=True,
            group=True,
        ),
        Output(
            display_name="Embeddings", 
            name="embeddings_output",
            method="export_embeddings",
            types=["Embeddings"],
            group=True,
        ),
    ]

    def _prepare_data_inputs(self, raw_inputs: Any) -> list[dict[str, Any]]:
        """Convert incoming inputs into plain dictionaries for executor serialization.
        
        Handles PrecomputedEmbeddings objects by extracting their vectors and texts.
        """
        if raw_inputs is None:
            return []

        items: list[Any]
        if isinstance(raw_inputs, list):
            items = raw_inputs
        else:
            items = [raw_inputs]

        prepared: list[dict[str, Any]] = []
        for item in items:
            if item is None:
                continue

            # Handle PrecomputedEmbeddings (from DFXEmbeddingsComponent)
            if isinstance(item, Embeddings):
                # Extract vectors and texts from PrecomputedEmbeddings
                vectors = getattr(item, '_vectors', []) or getattr(item, 'vectors', [])
                texts = getattr(item, '_texts', []) or getattr(item, 'texts', [])
                prepared.append({
                    "type": "PrecomputedEmbeddings",
                    "vectors": vectors,
                    "texts": texts,
                    "embeddings": vectors,  # For backward compatibility
                })
            elif isinstance(item, Data):
                data = item.data
                # Check if the Data contains PrecomputedEmbeddings info
                if data.get("type") == "PrecomputedEmbeddings":
                    prepared.append(data)
                elif data.get("embeddings") or data.get("vectors"):
                    # It's embedding data
                    prepared.append(data)
                else:
                    prepared.append(data)
            elif isinstance(item, DataFrame):
                prepared.append({"items": item.to_dict(orient="records")})
            elif isinstance(item, Message):
                prepared.append(item.model_dump())
            elif isinstance(item, list):
                # Flatten nested lists by recursively preparing entries
                for nested in item:
                    nested_prepared = self._prepare_data_inputs(nested)
                    prepared.extend(nested_prepared)
            elif isinstance(item, dict):
                prepared.append(item)
            else:
                # Check if it has vectors/texts attributes (duck typing for Embeddings-like)
                if hasattr(item, 'vectors') or hasattr(item, '_vectors'):
                    vectors = getattr(item, '_vectors', []) or getattr(item, 'vectors', [])
                    texts = getattr(item, '_texts', []) or getattr(item, 'texts', [])
                    prepared.append({
                        "type": "PrecomputedEmbeddings",
                        "vectors": vectors,
                        "texts": texts,
                        "embeddings": vectors,
                    })
                else:
                    prepared.append({"value": item})

        return prepared

    def _serialize_for_executor(self) -> dict[str, Any]:
        serialized = super()._serialize_for_executor()
        prepared_inputs = self._prepare_data_inputs(getattr(self, "data_inputs", None))

        if not prepared_inputs:
            msg = "At least one data input is required for exporting embeddings."
            raise ValueError(msg)

        serialized.setdefault("parameters", {})
        serialized["parameters"]["data_inputs"] = prepared_inputs

        serialized_input_values = serialized.setdefault("input_values", {})
        serialized_input_values["data_inputs"] = prepared_inputs

        metadata = _fetch_executor_node_metadata(_REMOTE_COMPONENT_CLASS)
        module_path = metadata.get("module_path") if metadata else None

        serialized["component_class"] = _REMOTE_COMPONENT_CLASS
        serialized["component_module"] = module_path or _REMOTE_COMPONENT_MODULE
        serialized["component_code"] = None

        # Reset cached result each time we prepare a new execution payload
        if hasattr(self, "_cached_export_result"):
            self._cached_export_result = None

        return serialized

    def build(self):
        return self.export_embeddings

    async def _ensure_remote_result(self) -> dict[str, Any]:
        """Fetch and cache the export result from the executor node."""
        cache = getattr(self, "_cached_export_result", None)
        if cache is not None:
            return cache

        timeout = getattr(self, "timeout", 30) or 30
        result = await self._execute_via_executor_api(
            method_name="export_embeddings",
            is_async=False,
            timeout=timeout,
        )
        if not isinstance(result, dict):
            result = {"data": result}

        self._cached_export_result = result
        return result

    async def _build_data_output(self) -> list[Data]:
        """Build a list of Data objects for Qdrant ingest compatibility.
        
        Each Data object has a 'text' field for to_lc_document() conversion.
        """
        export_result = await self._ensure_remote_result()
        items = export_result.get("data") or []
        
        data_list: list[Data] = []
        for item in items:
            if isinstance(item, dict):
                # Ensure 'text' key exists for to_lc_document() compatibility
                text = item.get("text", "")
                # If text is a list of dicts (e.g., news items), convert to string
                if isinstance(text, list):
                    text = "\n".join(
                        f"- {entry.get('title', '')}: {entry.get('summary', '')}"
                        if isinstance(entry, dict) else str(entry)
                        for entry in text
                    )
                elif isinstance(text, dict):
                    text = str(text)
                
                # Create Data with text as the primary content
                data_dict = item.copy()
                data_dict["text"] = text
                data_list.append(Data(data=data_dict))
            else:
                data_list.append(Data(data={"text": str(item)}))
        
        return data_list

    async def _build_embeddings_output(self) -> Embeddings:
        """Build LangChain-compatible Embeddings from pre-computed vectors."""
        export_result = await self._ensure_remote_result()
        embeddings_data = export_result.get("embeddings") or []
        return PrecomputedEmbeddings(embeddings_data)

    async def _get_output_result(self, output):  # type: ignore[override]
        if output.name == "data_output":
            result = await self._build_data_output()
            # Set status for UI display
            num_items = len(result) if isinstance(result, list) else 1
            self.status = f"Exported {num_items} data item(s)"
            result = output.apply_options(result)
            output.value = result
            return result
        if output.name == "embeddings_output":
            result = await self._build_embeddings_output()
            # Set status for UI display
            num_vectors = len(result.vectors) if hasattr(result, "vectors") else 0
            dim = len(result.vectors[0]) if result.vectors and result.vectors[0] else 0
            self.status = f"Exported {num_vectors} embedding(s) with dimension {dim}"
            result = output.apply_options(result)
            output.value = result
            return result
        return await super()._get_output_result(output)

    def export_data(self) -> list[Data]:
        """Local fallback returning inputs; real execution happens remotely."""
        prepared_inputs = self._prepare_data_inputs(getattr(self, "data_inputs", None))
        return [Data(data={"text": str(item)}) for item in prepared_inputs]

    def export_embeddings(self) -> Embeddings:
        """Local fallback returning empty embeddings; real execution happens remotely."""
        return PrecomputedEmbeddings([])

