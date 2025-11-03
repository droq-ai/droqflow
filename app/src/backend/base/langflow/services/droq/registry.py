"""
Droq Component Registry

Dynamic component discovery using Langflow's component metadata registry.
Uses the same metadata system as Langflow components - no separate YAML file needed.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from lfx.log.logger import logger


class DroqComponentRegistry:
    """Registry for mapping Langflow components to Droq component types.
    
    Uses Langflow's native component metadata system - checks component metadata
    and templates the same way Langflow components store their metadata.
    No separate YAML file needed - metadata lives with the components.
    """
    
    # Known Droq component types
    DROQ_TYPES = {
        "stream-source",
        "compute",
        "condition",
        "split",
        "merge",
        "stream-sink",
    }
    
    def __init__(
        self,
        component_cache: Optional[Dict[str, Any]] = None,
        settings_service: Optional[Any] = None,
    ):
        """Initialize registry using Langflow's component cache.
        
        Args:
            component_cache: Optional pre-loaded component cache from Langflow.
                If None, will load from Langflow's component system when needed.
            settings_service: Optional settings service for loading components.
        """
        self.component_cache = component_cache
        self.settings_service = settings_service
        self._cache: Dict[str, Optional[str]] = {}  # Cache for lookup results
        
        # Try to load component cache if not provided
        if self.component_cache is None:
            self._try_load_component_cache()
    
    def _try_load_component_cache(self) -> None:
        """Try to load component cache from Langflow's component system."""
        try:
            # Import here to avoid circular dependencies
            from langflow.interface.components import component_cache
            
            # Check if cache is already loaded
            if hasattr(component_cache, 'all_types_dict') and component_cache.all_types_dict:
                self.component_cache = component_cache.all_types_dict
                logger.debug("Loaded component cache from Langflow's component system")
            else:
                logger.debug("Component cache not yet loaded - will check on demand")
        except Exception as e:
            logger.debug(f"Could not access component cache directly: {e}")
    
    def _get_component_cache(self) -> Optional[Dict[str, Any]]:
        """Get component cache, loading if needed."""
        if self.component_cache is not None:
            return self.component_cache
        
        # Try to load from Langflow's component cache
        try:
            from langflow.interface.components import component_cache
            if hasattr(component_cache, 'all_types_dict') and component_cache.all_types_dict:
                self.component_cache = component_cache.all_types_dict
                return self.component_cache
        except Exception as e:
            logger.debug(f"Could not access component cache: {e}")
        
        return None
    
    def reload(self) -> None:
        """Reload component cache from Langflow's component system."""
        self._cache.clear()
        self.component_cache = None
        self._try_load_component_cache()
        logger.info("Component registry reloaded from Langflow's component system")
    
    def is_droq_component(self, node_data: Dict[str, Any]) -> bool:
        """Check if a node is a Droq component.
        
        Uses Langflow component metadata (same way Langflow components store metadata).
        
        Args:
            node_data: Node data dict with structure:
                {
                    "data": {
                        "node": {
                            "type": "Stream Source",  # canonical type
                            "display_name": "...",
                            "template": {...}
                        }
                    }
                }
                OR
                {
                    "node": {
                        "type": "Stream Source",
                        ...
                    }
                }
        
        Returns:
            True if node is a Droq component, False otherwise
        """
        # Extract node type
        node_type = self._extract_node_type(node_data)
        if not node_type:
            return False
        
        # Check cache first
        if node_type in self._cache:
            return self._cache[node_type] is not None
        
        # Check Langflow component metadata (same way Langflow components store metadata)
        droq_type = self._get_droq_type_from_component_metadata(node_type, node_data)
        
        # Cache result
        self._cache[node_type] = droq_type
        
        return droq_type is not None
    
    def _get_droq_type_from_component_metadata(
        self,
        node_type: str,
        node_data: Optional[Dict[str, Any]] = None
    ) -> Optional[str]:
        """Get Droq type from Langflow component metadata/template.
        
        Checks component metadata the same way Langflow components store metadata:
        - component.metadata.get("droq_enabled")
        - component.template.get("_droq_type")
        - component_cache lookup from Langflow's component system
        
        Args:
            node_type: Component type name
            node_data: Optional node data for template inspection
        
        Returns:
            Droq type if found, None otherwise
        """
        # Check node_data template for metadata (from workflow node)
        if node_data:
            template = None
            if "data" in node_data and "node" in node_data["data"]:
                template = node_data["data"]["node"].get("template", {})
            elif "node" in node_data:
                template = node_data["node"].get("template", {})
            
            if template and isinstance(template, dict):
                # Check for _droq_type directly in template (Langflow pattern)
                droq_type = template.get("_droq_type")
                if droq_type:
                    return droq_type
                
                # Check for _droq_enabled flag
                if template.get("_droq_enabled", False):
                    # Try to infer type from metadata
                    metadata = template.get("metadata", {})
                    if isinstance(metadata, dict):
                        droq_type = metadata.get("droq_type")
                        if droq_type:
                            return droq_type
        
        # Check component cache (loaded from Langflow's component system)
        component_cache = self._get_component_cache()
        if component_cache:
            # Search all component types in the cache
            # Component cache structure: {component_type: {component_name: component_data}}
            for component_type, components in component_cache.items():
                if not isinstance(components, dict):
                    continue
                
                for comp_name, comp_data in components.items():
                    if not isinstance(comp_data, dict):
                        continue
                    
                    # Match by type, display_name, or component name
                    comp_display_name = comp_data.get("display_name", "")
                    comp_type = comp_data.get("type", "")
                    
                    if node_type not in (comp_display_name, comp_type, comp_name):
                        continue
                    
                    # Check template metadata (primary location for Langflow components)
                    template = comp_data.get("template", {})
                    if isinstance(template, dict):
                        # Check for _droq_type directly in template
                        droq_type = template.get("_droq_type")
                        if droq_type:
                            return droq_type
                        
                        # Check for _droq_enabled flag
                        if template.get("_droq_enabled", False):
                            # Try to get type from template metadata
                            template_metadata = template.get("metadata", {})
                            if isinstance(template_metadata, dict):
                                droq_type = template_metadata.get("droq_type")
                                if droq_type:
                                    return droq_type
                    
                    # Check top-level metadata (alternative location)
                    metadata = comp_data.get("metadata", {})
                    if isinstance(metadata, dict):
                        # Check droq_enabled flag
                        if metadata.get("droq_enabled", False):
                            droq_type = metadata.get("droq_type")
                            if droq_type:
                                return droq_type
        
        return None
    
    def get_droq_type(self, langflow_type: str, node_data: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """Get Droq type for a Langflow component type.
        
        Uses Langflow's component metadata system - no YAML mapping needed.
        
        Args:
            langflow_type: Langflow component canonical type or display name
            node_data: Optional node data for template inspection
        
        Returns:
            Droq type string if found, None otherwise
        """
        if not langflow_type:
            return None
        
        # Check cache first
        if langflow_type in self._cache:
            return self._cache[langflow_type]
        
        # Use component metadata system (same as Langflow)
        droq_type = self._get_droq_type_from_component_metadata(langflow_type, node_data)
        
        # Cache result
        self._cache[langflow_type] = droq_type
        return droq_type
    
    def get_all_droq_types(self) -> list[str]:
        """Get all registered Droq component types.
        
        Returns:
            List of Droq type strings
        """
        return list(self.DROQ_TYPES)
    
    def _extract_node_type(self, node_data: Dict[str, Any]) -> Optional[str]:
        """Extract canonical type from node data.
        
        Args:
            node_data: Node data structure (varies)
        
        Returns:
            Canonical type string or None
        """
        # Try various paths for node type
        if "data" in node_data:
            node_data = node_data["data"]
        
        if "node" in node_data:
            node = node_data["node"]
            # Prefer canonical type
            if "type" in node:
                return node["type"]
            # Fallback to display_name
            if "display_name" in node:
                return node["display_name"]
        
        # Direct access
        if "type" in node_data:
            return node_data["type"]
        
        return None
    
    def get_metadata(self, langflow_type: str) -> Dict[str, Any]:
        """Get metadata for a component from Langflow's component cache.
        
        Args:
            langflow_type: Langflow component type
        
        Returns:
            Metadata dict if found, empty dict otherwise
        """
        component_cache = self._get_component_cache()
        if component_cache:
            # Search component cache
            for component_type, components in component_cache.items():
                if not isinstance(components, dict):
                    continue
                
                for comp_name, comp_data in components.items():
                    if not isinstance(comp_data, dict):
                        continue
                    
                    comp_display_name = comp_data.get("display_name", "")
                    comp_type = comp_data.get("type", "")
                    
                    if langflow_type in (comp_display_name, comp_type, comp_name):
                        # Return metadata from component (Langflow way)
                        metadata = comp_data.get("metadata", {})
                        if isinstance(metadata, dict):
                            return metadata
                        
                        # Also check template metadata
                        template = comp_data.get("template", {})
                        if isinstance(template, dict):
                            template_metadata = template.get("metadata", {})
                            if isinstance(template_metadata, dict):
                                return template_metadata
        
        return {}
