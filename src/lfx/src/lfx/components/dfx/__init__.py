"""DFX Components - Components that execute in droq executor nodes via registry service.

These components are wrappers that proxy execution to executor nodes discovered via the registry service.
They inherit from Component and use the executor API for execution.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from lfx.components._importing import import_mod

if TYPE_CHECKING:
    from lfx.components.dfx.multiply import DFXMultiplyComponent
    from lfx.components.dfx.embeddings import MiniLMEmbeddingsComponent
    from lfx.components.dfx.export_embeddings import DFXExportEmbeddingsDataComponent
    from lfx.components.dfx.merge import DFXMergeComponent
    from lfx.components.dfx.split import DFXSplitComponent
    from lfx.components.dfx.telegram import DFXTelegramComponent

_dynamic_imports = {
    "DFXMultiplyComponent": "multiply",
    "MiniLMEmbeddingsComponent": "embeddings",
    "DFXExportEmbeddingsDataComponent": "export_embeddings",
    "DFXMergeComponent": "merge",
    "DFXSplitComponent": "split",
    "DFXTelegramComponent": "telegram",
}

__all__ = [
    "DFXMultiplyComponent",
    "MiniLMEmbeddingsComponent",
    "DFXExportEmbeddingsDataComponent",
    "DFXMergeComponent",
    "DFXSplitComponent",
    "DFXTelegramComponent",
]


def __getattr__(attr_name: str) -> Any:
    """Lazily import dfx components on attribute access."""
    if attr_name not in _dynamic_imports:
        msg = f"module '{__name__}' has no attribute '{attr_name}'"
        raise AttributeError(msg)
    try:
        result = import_mod(attr_name, _dynamic_imports[attr_name], __spec__.parent)
    except (ModuleNotFoundError, ImportError, AttributeError) as e:
        msg = f"Could not import '{attr_name}' from '{__name__}': {e}"
        raise AttributeError(msg) from e
    globals()[attr_name] = result
    return result


def __dir__() -> list[str]:
    return list(__all__)

