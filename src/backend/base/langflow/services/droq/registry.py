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
                raw_cache = component_cache.all_types_dict
                # Filter out malformed components that might cause KeyError
                filtered_cache = {}
                for comp_type, components in raw_cache.items():
                    if not isinstance(components, dict):
                        continue
                    filtered_components = {}
                    for comp_name, comp_data in components.items():
                        try:
                            # Quick validation - just check if it's a dict
                            if isinstance(comp_data, dict):
                                filtered_components[comp_name] = comp_data
                        except Exception:
                            # Skip malformed component
                            continue
                    if filtered_components:
                        filtered_cache[comp_type] = filtered_components
                self.component_cache = filtered_cache
                return self.component_cache
        except (KeyError, AttributeError, TypeError) as e:
            error_key = str(e) if e.args else "unknown"
            logger.warning(f"KeyError accessing component cache (key: '{error_key}'): {e}")
            self.component_cache = {}
            return {}
        except Exception as e:
            logger.debug(f"Could not access component cache: {e}")
            self.component_cache = {}
            return {}
        
        return None
    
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
        try:
            node_type = self._extract_node_type(node_data)
            if not node_type:
                return False
            
            # Check cache first
            if node_type in self._cache:
                result = self._cache[node_type] is not None
                return result
            
            # Check Langflow component metadata (same way Langflow components store metadata)
            droq_type = self._get_droq_type_from_component_metadata(node_type, node_data)
            
            # Cache result
            self._cache[node_type] = droq_type
            
            return droq_type is not None
        except Exception as e:
            logger.error(f"[REGISTRY] Exception in is_droq_component: {type(e).__name__}: {e}", exc_info=True)
            return False
    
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
        # FIRST: Fast path - check type name patterns immediately for known Droq components
        if not node_type:
            return None
        
        # Type name pattern matching - this is the PRIMARY way to detect Droq components
        node_type_lower = node_type.lower().strip()
        node_type_normalized = node_type_lower.replace(" ", "-").replace("_", "-")
        
        # Direct mapping for all known Droq component types
        if "stream" in node_type_lower and "source" in node_type_lower:
            return "stream-source"
        elif "stream" in node_type_lower and "sink" in node_type_lower:
            return "stream-sink"
        elif node_type_lower == "compute":
            return "compute"
        elif node_type_lower == "condition":
            return "condition"
        elif "split" in node_type_lower and "stream" in node_type_lower:
            return "split"
        elif "merge" in node_type_lower and "stream" in node_type_lower:
            return "merge"
        
        # Fallback to exact mapping
        type_name_mapping = {
            "stream-source": "stream-source",
            "streamsource": "stream-source",
            "compute": "compute",
            "stream-sink": "stream-sink",
            "streamsink": "stream-sink",
            "condition": "condition",
            "split": "split",
            "split-stream": "split",
            "splitstream": "split",
            "merge": "merge",
            "merge-stream": "merge",
            "mergestream": "merge",
            "stream source": "stream-source",
            "stream sink": "stream-sink",
            "split stream": "split",
            "merge stream": "merge",
        }
        
        if node_type_normalized in type_name_mapping:
            return type_name_mapping[node_type_normalized]
        
        if node_type_lower in type_name_mapping:
            return type_name_mapping[node_type_lower]
        
        # SECOND: Check node_data metadata (from workflow node)
        if node_data:
            # Check top-level metadata in node object
            node_obj = None
            if "data" in node_data and "node" in node_data["data"]:
                node_obj = node_data["data"]["node"]
            elif "node" in node_data:
                node_obj = node_data["node"]
            
            if node_obj and isinstance(node_obj, dict):
                try:
                    # Check metadata.droq_enabled and metadata.droq_type
                    metadata = node_obj.get("metadata", {})
                    if isinstance(metadata, dict):
                        droq_enabled = metadata.get("droq_enabled", False)
                        if droq_enabled:
                            droq_type = metadata.get("droq_type")
                            if droq_type:
                                return str(droq_type)
                except (KeyError, AttributeError, TypeError):
                    pass
            
            # Check template for metadata (from workflow node)
            template = None
            if "data" in node_data and "node" in node_data["data"]:
                template = node_data["data"]["node"].get("template", {})
            elif "node" in node_data:
                template = node_data["node"].get("template", {})
            
            if template and isinstance(template, dict):
                try:
                    # Check for _droq_type directly in template (Langflow pattern)
                    # Use .get() to safely access - some fields might be missing _type
                    droq_type_field = template.get("_droq_type")
                    if droq_type_field:
                        # Handle both dict field structure and direct value
                        if isinstance(droq_type_field, dict):
                            droq_type = droq_type_field.get("value")
                        else:
                            droq_type = droq_type_field
                        if droq_type:
                            return str(droq_type)
                    
                    # Check for _droq_enabled flag
                    droq_enabled_field = template.get("_droq_enabled")
                    if droq_enabled_field:
                        # Handle both dict field structure and direct value
                        enabled = droq_enabled_field.get("value") if isinstance(droq_enabled_field, dict) else droq_enabled_field
                        if enabled:
                            # Try to infer type from template metadata
                            template_metadata = template.get("metadata", {})
                            if isinstance(template_metadata, dict):
                                droq_type = template_metadata.get("droq_type")
                                if droq_type:
                                    return str(droq_type)
                except (KeyError, AttributeError, TypeError):
                    pass
        
        # Check component cache (loaded from Langflow's component system)
        component_cache = self._get_component_cache()
        
        if component_cache:
            # Search all component types in the cache
            # Component cache structure: {component_type: {component_name: component_data}}
            try:
                for component_type, components in component_cache.items():
                    if not isinstance(components, dict):
                        continue
                    
                    for comp_name, comp_data in components.items():
                        try:
                            if not isinstance(comp_data, dict):
                                continue
                            
                            # Match by type, display_name, component name, or ID
                            comp_display_name = comp_data.get("display_name", "")
                            comp_type = comp_data.get("type", "")
                            comp_id = comp_data.get("id", "")
                            
                            # Match node_type against all possible identifiers (case-insensitive, partial match)
                            node_type_lower = node_type.lower().strip()
                            matches = (
                                node_type == comp_display_name or
                                node_type == comp_type or
                                node_type == comp_name or
                                node_type == comp_id or
                                comp_type == node_type or
                                comp_name == node_type or
                                comp_id == node_type or
                                node_type_lower == comp_display_name.lower().strip() or
                                node_type_lower == comp_type.lower().strip() or
                                node_type_lower == comp_name.lower().strip() or
                                node_type_lower in comp_display_name.lower() or
                                node_type_lower in comp_type.lower() or
                                comp_type.lower() in node_type_lower
                            )
                            
                            if not matches:
                                continue
                            
                            # Check template metadata (primary location for Langflow components)
                            template = comp_data.get("template", {})
                            if isinstance(template, dict):
                                try:
                                    # Check for _droq_type directly in template
                                    droq_type_field = template.get("_droq_type")
                                    if droq_type_field:
                                        # Handle both dict field structure and direct value
                                        if isinstance(droq_type_field, dict):
                                            droq_type = droq_type_field.get("value")
                                        else:
                                            droq_type = droq_type_field
                                        if droq_type:
                                            return str(droq_type)
                                    
                                    # Check for _droq_enabled flag
                                    droq_enabled_field = template.get("_droq_enabled")
                                    if droq_enabled_field:
                                        enabled = droq_enabled_field.get("value") if isinstance(droq_enabled_field, dict) else droq_enabled_field
                                        if enabled:
                                            # Try to get type from template metadata
                                            template_metadata = template.get("metadata", {})
                                            if isinstance(template_metadata, dict):
                                                droq_type = template_metadata.get("droq_type")
                                                if droq_type:
                                                    return str(droq_type)
                                except (KeyError, AttributeError, TypeError):
                                    # Template field might be malformed - continue to metadata check
                                    continue
                            
                            # Check top-level metadata (alternative location)
                            try:
                                metadata = comp_data.get("metadata", {})
                                if isinstance(metadata, dict):
                                    # Check droq_enabled flag
                                    droq_enabled = metadata.get("droq_enabled", False)
                                    if droq_enabled:
                                        droq_type = metadata.get("droq_type")
                                        if droq_type:
                                            return str(droq_type)
                            except (KeyError, AttributeError, TypeError):
                                continue
                        except (KeyError, AttributeError, TypeError):
                            continue
            except (KeyError, AttributeError, TypeError):
                pass
        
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
    
    def _extract_node_type(self, node_data: Dict[str, Any]) -> Optional[str]:
        """Extract canonical type from node data.
        
        Args:
            node_data: Node data structure (varies)
        
        Returns:
            Canonical type string or None
        """
        # Try various paths for node type
        # Path 1: node_data.data.node.type (most common in Langflow)
        if "data" in node_data:
            inner_data = node_data["data"]
            if isinstance(inner_data, dict):
                # Check node.data.type (component type from Langflow)
                if "type" in inner_data:
                    comp_type = inner_data["type"]
                    if comp_type and comp_type != "genericNode" and comp_type != "noteNode":
                        return comp_type
                
                # Check node.data.node.type (nested node object)
                if "node" in inner_data:
                    node = inner_data["node"]
                    if isinstance(node, dict):
                        # Prefer canonical type
                        if "type" in node:
                            node_type = node["type"]
                            if node_type and node_type != "genericNode" and node_type != "noteNode":
                                return node_type
                        # Fallback to display_name
                        if "display_name" in node:
                            display_name = node["display_name"]
                            if display_name:
                                return display_name
        
        # Path 2: Direct type field (fallback)
        if "type" in node_data:
            direct_type = node_data["type"]
            if direct_type and direct_type != "genericNode" and direct_type != "noteNode":
                return direct_type
        
        return None
    
