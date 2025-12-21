"""DFX LLMLingua Component - Compress text to reduce token count while preserving quality.

This component acts as a proxy to the LLMLinguaComponent running in the dfx-hf-models-node.
It uses LLMLingua-2 (Microsoft's prompt compression) to intelligently reduce tokens.
"""

from __future__ import annotations

from typing import Any

from lfx.custom.custom_component.component import Component
from lfx.io import FloatInput, HandleInput, Output
from lfx.schema.data import Data
from lfx.schema.message import Message


_REMOTE_COMPONENT_CLASS = "LLMLinguaComponent"
_REMOTE_COMPONENT_MODULE = "dfx.components.llmlingua"


class LLMLinguaComponent(Component):
    """Compress text using LLMLingua-2 to reduce token count while preserving content quality.

    This component executes in the dfx-hf-models-node via the registry service.
    It uses Microsoft's LLMLingua-2 prompt compression to intelligently reduce tokens
    without losing important information.
    """

    display_name = "LLMLingua"
    description = (
        "Compress text using LLMLingua-2 to reduce token count while preserving "
        "content quality. Executes in dfx-hf-models-node."
    )
    icon = "Minimize2"
    name = "LLMLingua"
    documentation: str = "https://github.com/droq-ai/dfx-hf-models-node"

    inputs = [
        HandleInput(
            name="input_text",
            display_name="Text Input",
            info="Text to compress. Can be a string, Message, or Data object.",
            input_types=["str", "Data", "Message"],
            required=True,
        ),
        FloatInput(
            name="rate",
            display_name="Compression Rate",
            info="Fraction of tokens to keep (0.9 = keep 90%, reduce by 10%).",
            value=0.9,
            range_spec={"min": 0.1, "max": 1.0, "step": 0.05},
        ),
    ]

    outputs = [
        Output(
            display_name="Compressed Text",
            name="compressed_text",
            types=["Data"],
            method="compress",
        ),
    ]

    def _extract_text(self, input_data: Any) -> str:
        """Extract text string from various input types.
        
        Handles edge case: Data object with data.items array (multiple texts to merge).
        """
        if input_data is None:
            return ""
        if isinstance(input_data, str):
            return input_data
        if isinstance(input_data, Message):
            return input_data.text or ""
        if isinstance(input_data, Data):
            data = input_data.data
            if isinstance(data, str):
                return data
            if isinstance(data, dict):
                # Check for items array (multiple Data objects - merge all texts)
                if "items" in data and isinstance(data["items"], list) and data["items"]:
                    texts = []
                    for item in data["items"]:
                        if isinstance(item, dict):
                            # Try to get text from item.data.text or item.text
                            item_text = None
                            if "data" in item and isinstance(item["data"], dict):
                                item_text = item["data"].get("text")
                            if not item_text and "text" in item:
                                item_text = item["text"]
                            if item_text:
                                texts.append(str(item_text))
                    if texts:
                        # Merge all texts with newlines
                        return "\n".join(texts)
                # Fallback to single text field
                return data.get("text") or data.get("content") or str(data)
            return str(data)
        if isinstance(input_data, dict):
            # Check for data.items array
            if "data" in input_data and isinstance(input_data["data"], dict):
                data = input_data["data"]
                if "items" in data and isinstance(data["items"], list) and data["items"]:
                    texts = []
                    for item in data["items"]:
                        if isinstance(item, dict):
                            item_text = None
                            if "data" in item and isinstance(item["data"], dict):
                                item_text = item["data"].get("text")
                            if not item_text and "text" in item:
                                item_text = item["text"]
                            if item_text:
                                texts.append(str(item_text))
                    if texts:
                        return "\n".join(texts)
            # Fallback to single text field
            return input_data.get("text") or input_data.get("content") or str(input_data)
        return str(input_data)

    def _serialize_for_executor(self) -> dict[str, Any]:
        """Override serialization to pass text via input_values for the executor."""
        serialized = super()._serialize_for_executor()

        # Set the remote component info
        serialized["component_class"] = _REMOTE_COMPONENT_CLASS
        serialized["component_module"] = _REMOTE_COMPONENT_MODULE
        serialized["component_code"] = None

        # Extract text from input
        text = self._extract_text(self.input_text)
        rate = float(self.rate) if self.rate is not None else 0.9

        # Calculate timeout based on text length
        # LLMLingua compression can take time, especially for large merged texts
        # Estimate: ~1 second per 1000 characters, minimum 60 seconds, maximum 600 seconds (10 minutes)
        # text_length = len(text) if text else 0
        # estimated_timeout = max(60, min(600, int(text_length / 1000) + 60))
        # self.timeout = estimated_timeout

        # Pipeline components expect data_inputs in parameters
        # The LLMLinguaRunner expects {"text": ...} as inputs and rate in parameters
        params = serialized.get("parameters") or {}
        params["data_inputs"] = {"text": text}
        params["rate"] = rate
        serialized["parameters"] = params

        return serialized

    def build(self):
        """Return the compress method for execution."""
        return self.compress

    async def _get_output_result(self, output):
        """Execute via executor and set status for UI display."""
        # Calculate timeout based on text length before execution
        # LLMLingua compression can take time, especially for large merged texts
        text = self._extract_text(self.input_text)
        text_length = len(text) if text else 0
        # Estimate: ~1 second per 1000 characters, minimum 120 seconds, maximum 600 seconds (10 minutes)
        # For very large texts (merged items), we need more time
        estimated_timeout = max(120, min(600, int(text_length / 500) + 120))
        self.timeout = estimated_timeout
        
        result = await super()._get_output_result(output)
        
        # Ensure result is a Data object (executor now returns Data-compatible format)
        if isinstance(result, dict) and not isinstance(result, Data):
            # Fallback: if _deserialize_result didn't convert it, do it here
            # Executor now returns: {"data": {...}, "text_key": "text"}
            if "data" in result or "text_key" in result:
                result = Data(**result)
            else:
                # Legacy format: {"compressed_text": "...", ...}
                compressed_text = result.get("compressed_text") or result.get("text", "")
                original_chars = result.get("original_chars", 0)
                compressed_chars = result.get("compressed_chars", 0)
                reduction_percent = result.get("reduction_percent", 0)
                
                result = Data(
                    data={
                        "text": compressed_text,  # Only text (compressed text)
                        "original_chars": original_chars,  # Stats for status display
                        "compressed_chars": compressed_chars,
                        "reduction_percent": reduction_percent,
                    },
                    text_key="text",
                )
        
        # Extract stats from result to set status
        if isinstance(result, Data) and hasattr(result, "data"):
            data = result.data if isinstance(result.data, dict) else {}
            original = data.get("original_chars", 0)
            compressed = data.get("compressed_chars", 0)
            reduction = data.get("reduction_percent", 0)
            self.status = f"Compressed {original} → {compressed} chars ({reduction:.1f}% reduction)"
        
        return result

    def compress(self) -> Data:
        """Compress text using LLMLingua-2.

        This method will be executed in the dfx-hf-models-node via the executor API.

        Returns:
            Data: Contains compressed_text, original_chars, compressed_chars, reduction_percent.
        """
        text = self._extract_text(self.input_text)
        rate = float(self.rate) if self.rate is not None else 0.9

        # Local fallback (shouldn't be called - execution goes to remote node)
        return Data(
            data={
                "text": text,  # Only text (compressed text)
                "original_chars": len(text),
                "compressed_chars": len(text),
                "reduction_percent": 0.0,
                "rate": rate,
            },
            text_key="text",
        )
