"""
Workflow Type Detection

Detects whether a workflow is Langflow-only, Droq-only, or hybrid (mixed).
Uses DroqComponentRegistry for component identification.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from lfx.log.logger import logger

from langflow.services.droq.registry import DroqComponentRegistry


def detect_workflow_type(
    flow_data: Dict[str, Any],
    registry: Optional[DroqComponentRegistry] = None
) -> str:
    """Detect workflow type based on component analysis.
    
    Args:
        flow_data: Langflow workflow JSON structure
        registry: Optional DroqComponentRegistry instance. If None, creates default.
    
    Returns:
        "langflow" - All components are Langflow components
        "droq" - All components are Droq components
        "hybrid" - Mixed Langflow and Droq components
    """
    if registry is None:
        registry = DroqComponentRegistry()
    
    nodes = _extract_nodes(flow_data)
    if not nodes:
        logger.warning("No nodes found in workflow, defaulting to 'langflow'")
        return "langflow"
    
    droq_count = 0
    langflow_count = 0
    
    for node in nodes:
        try:
            if registry.is_droq_component(node):
                droq_count += 1
            else:
                langflow_count += 1
        except (KeyError, AttributeError, TypeError) as node_error:
            # Node might have malformed template - treat as Langflow component
            logger.debug(f"Error checking if node is Droq component: {node_error}")
            langflow_count += 1
    
    logger.debug(
        f"Workflow analysis: {droq_count} Droq components, "
        f"{langflow_count} Langflow components"
    )
    
    if droq_count == 0:
        return "langflow"
    elif langflow_count == 0:
        return "droq"
    else:
        return "hybrid"


def split_workflow_components(
    flow_data: Dict[str, Any],
    registry: Optional[DroqComponentRegistry] = None
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Split workflow into Langflow and Droq subsets.
    
    Args:
        flow_data: Langflow workflow JSON structure
        registry: Optional DroqComponentRegistry instance. If None, creates default.
    
    Returns:
        Tuple of (langflow_data, droq_data) where each is a workflow structure
        containing only nodes/edges for that component type.
    """
    if registry is None:
        registry = DroqComponentRegistry()
    
    nodes = _extract_nodes(flow_data)
    edges = _extract_edges(flow_data)
    
    droq_nodes = []
    langflow_nodes = []
    droq_node_ids = set()
    langflow_node_ids = set()
    
    # Classify nodes
    for node in nodes:
        node_id = node.get("id")
        if not node_id:
            continue
        
        if registry.is_droq_component(node):
            droq_nodes.append(node)
            droq_node_ids.add(node_id)
        else:
            langflow_nodes.append(node)
            langflow_node_ids.add(node_id)
    
    # Classify edges
    droq_edges = []
    langflow_edges = []
    hybrid_edges = []  # Edges between Langflow and Droq (for hybrid workflows)
    
    for edge in edges:
        source_id = edge.get("source")
        target_id = edge.get("target")
        
        source_is_droq = source_id in droq_node_ids
        target_is_droq = target_id in droq_node_ids
        
        if source_is_droq and target_is_droq:
            droq_edges.append(edge)
        elif not source_is_droq and not target_is_droq:
            langflow_edges.append(edge)
        else:
            # Hybrid edge (crosses boundary)
            hybrid_edges.append(edge)
            # Include in both for now (handling will depend on execution strategy)
            droq_edges.append(edge)
            langflow_edges.append(edge)
    
    # Build separate workflow structures
    langflow_data = {
        **flow_data,  # Preserve metadata
        "nodes": langflow_nodes,
        "edges": langflow_edges,
    }
    
    droq_data = {
        **flow_data,  # Preserve metadata
        "nodes": droq_nodes,
        "edges": droq_edges,
    }
    
    if hybrid_edges:
        logger.info(
            f"Found {len(hybrid_edges)} hybrid edges connecting Langflow and Droq components"
        )
    
    return langflow_data, droq_data


def _extract_nodes(flow_data: Dict[str, Any]) -> list[Dict[str, Any]]:
    """Extract nodes from workflow data."""
    if isinstance(flow_data, dict):
        # Try different structures
        if "data" in flow_data:
            return flow_data["data"].get("nodes", [])
        elif "nodes" in flow_data:
            return flow_data["nodes"]
        elif isinstance(flow_data.get("data"), dict):
            return flow_data["data"].get("nodes", [])
    
    return []


def _extract_edges(flow_data: Dict[str, Any]) -> list[Dict[str, Any]]:
    """Extract edges from workflow data."""
    if isinstance(flow_data, dict):
        # Try different structures
        if "data" in flow_data:
            return flow_data["data"].get("edges", [])
        elif "edges" in flow_data:
            return flow_data["edges"]
        elif isinstance(flow_data.get("data"), dict):
            return flow_data["data"].get("edges", [])
    
    return []
