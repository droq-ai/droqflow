"""
Langflow JSON to Droq YAML Converter

Converts Langflow JSON workflow definitions to Droq flow.yml format.
Preserves the actual workflow structure from input while following Droq conventions.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from lfx.log.logger import logger
from langflow.utils.droq.generators.did import DIDGenerator
from langflow.utils.droq.generators.stream import StreamTopicGenerator
from langflow.services.droq.registry import DroqComponentRegistry


class LangflowToDroqConverter:
    """Converter class for transforming Langflow JSON to Droq YAML."""
    
    def __init__(
        self,
        workflow_name: str,
        workflow_version: str = "1.0.0",
        environment: str = "local",
        description: Optional[str] = None,
        tenant_id: Optional[str] = None,
        settings_service: Optional[Any] = None,
    ):
        """
        Initialize converter with workflow metadata.
        
        Args:
            workflow_name: Name of the workflow
            workflow_version: Version of the workflow
            environment: Environment name (local, remote, etc.)
            description: Optional workflow description
            settings_service: Optional settings service for registry component cache loading
        """
        self.workflow_name = workflow_name
        self.workflow_version = workflow_version
        self.environment = environment
        self.description = description or f"Droq workflow: {workflow_name}"
        # Tenant identifier for namespacing endpoints/resources across users/workflows
        # If not provided, generate a short deterministic suffix from workflow name + version
        import hashlib
        self.tenant_id = tenant_id or hashlib.sha256(f"{workflow_name}:{workflow_version}".encode()).hexdigest()[:8]
        
        # Initialize generators
        self.did_generator = DIDGenerator(workflow_name, workflow_version)
        self.stream_generator = StreamTopicGenerator(workflow_name, environment)
        
        # Initialize component registry for dynamic mapping
        # Registry now uses Langflow's component metadata system (no YAML mappings)
        # Pass settings_service if available to help with component cache loading
        self.registry = DroqComponentRegistry(
            component_cache=None,  # Will load from Langflow's cache
            settings_service=settings_service
        )
        
        # Build node type mapping from registry for backward compatibility
        # This will be populated dynamically from component metadata
        self.node_type_map = {}
    
    @staticmethod
    def _get_template_value(template: Dict[str, Any], key: str, default: Any = None) -> Any:
        """Extract the stored value from a template field, supporting plain values."""
        field = template.get(key)
        if isinstance(field, dict):
            return field.get("value", default)
        return field if field is not None else default
    
    @staticmethod
    def _get_template_bool(template: Dict[str, Any], key: str, default: bool = False) -> bool:
        """Extract a boolean flag from template data."""
        value = LangflowToDroqConverter._get_template_value(template, key, default)
        if isinstance(value, str):
            return value.lower() in {"true", "1", "yes", "on"}
        return bool(value)
    
    def convert(self, langflow_json: Dict[str, Any]) -> str:
        """
        Convert Langflow JSON to Droq YAML.
        
        Args:
            langflow_json: Langflow workflow JSON structure
        
        Returns:
            Droq YAML content as string
        """
        import traceback
        import sys
        
        try:
            logger.debug("[CONVERTER] Extracting nodes...")
            # Extract nodes and edges from Langflow JSON
            nodes = self._extract_nodes(langflow_json)
            logger.debug(f"[CONVERTER] Found {len(nodes)} nodes")
            
            logger.debug("[CONVERTER] Extracting edges...")
            edges = self._extract_edges(langflow_json)
            logger.debug(f"[CONVERTER] Found {len(edges)} edges")
            
            logger.debug("[CONVERTER] Building stream graph...")
            # Build stream graph from edges
            stream_graph = self._build_stream_graph(nodes, edges)
            logger.debug("[CONVERTER] Stream graph built")
            
            logger.debug("[CONVERTER] Converting nodes to Droq format...")
            # Convert nodes to Droq format
            droq_nodes = self._convert_nodes(nodes, stream_graph)
            logger.debug(f"[CONVERTER] Converted {len(droq_nodes)} nodes")
        except KeyError as ke:
            error_tb = traceback.format_exc()
            error_key = str(ke) if ke.args else "unknown"
            logger.error(f"[CONVERTER] KeyError in convert() method (key: '{error_key}'):")
            print(f"\n{'='*80}", file=sys.stderr)
            print(f"[CONVERTER] KEYERROR: Missing key '{error_key}'", file=sys.stderr)
            print(f"Full traceback:\n{error_tb}", file=sys.stderr)
            print(f"{'='*80}\n", file=sys.stderr)
            raise
        except Exception as e:
            error_tb = traceback.format_exc()
            logger.error(f"[CONVERTER] Unexpected error in convert(): {e}")
            print(f"\n{'='*80}", file=sys.stderr)
            print(f"[CONVERTER] ERROR: {type(e).__name__}: {e}", file=sys.stderr)
            print(f"Full traceback:\n{error_tb}", file=sys.stderr)
            print(f"{'='*80}\n", file=sys.stderr)
            raise
        
        # Generate stream declarations
        stream_declarations = self._generate_stream_declarations(nodes, edges, stream_graph)
        
        # Generate permissions
        permissions = self._generate_permissions(droq_nodes, stream_graph)
        
        # Build complete workflow structure
        workflow_data = {
            "workflow": {
                "name": self.workflow_name,
                "version": self.workflow_version,
                "description": self.description,
                "dependencies": self._generate_dependencies(),
                "streams": stream_declarations,
                "nodes": droq_nodes,
                "permissions": permissions,
                "security": self._generate_security_acls(permissions),
            }
        }
        
        # Export to YAML without anchors/aliases
        class NoAliasDumper(yaml.SafeDumper):
            def ignore_aliases(self, data):  # type: ignore[override]
                return True

        yaml_content = yaml.dump(
            workflow_data,
            Dumper=NoAliasDumper,
            default_flow_style=False,
            sort_keys=False,
        )
        return yaml_content

    def _generate_security_acls(self, permissions: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Generate security.acls mirroring read/write stream permissions.
        - For each principal: write -> publish, read -> subscribe
        """
        acls: List[Dict[str, Any]] = []
        for perm in permissions:
            principal = perm.get("principal")
            streams = perm.get("streams", {})
            reads = streams.get("read", []) or []
            writes = streams.get("write", []) or []
            acl_entry = {
                "principal": principal,
                "permissions": [],
            }
            for s in reads:
                acl_entry["permissions"].append({"action": "subscribe", "stream": s})
            for s in writes:
                acl_entry["permissions"].append({"action": "publish", "stream": s})
            acls.append(acl_entry)
        return {"acls": acls}

    def _endpoint(self, service: str, scheme: str = "http", port: Optional[int] = None, path: Optional[str] = None) -> str:
        """
        Build a namespaced endpoint using pattern:
        {scheme}://{workflow}-{service}-{tenant}.{environment}.svc{[:port]}{/path}
        Note: host format is illustrative; converter should not hardcode real infra hosts.
        """
        base = f"{self.workflow_name}-{service}-{self.tenant_id}.{self.environment}.svc"
        url = f"{scheme}://{base}"
        if port:
            url += f":{port}"
        if path:
            url += f"/{path.lstrip('/')}"
        return url

    def _normalize_stream_namespace(self, stream: str) -> str:
        """Normalize a stream topic to this workflow's namespace if it starts with streams.droq."""
        if not isinstance(stream, str) or not stream.startswith("streams.droq."):
            return stream
        parts = stream.split(".")
        # Expected: streams, droq, {workflow}, {env}, ...
        if len(parts) >= 4:
            parts[2] = self.workflow_name
            return ".".join(parts)
        return stream
    
    def _extract_nodes(self, langflow_json: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract nodes from Langflow JSON structure."""
        # Handle both cases:
        # 1. Full structure: {"data": {"nodes": [...]}}
        # 2. Just data dict: {"nodes": [...]} (from flow.data)
        if "data" in langflow_json and isinstance(langflow_json["data"], dict):
            data = langflow_json["data"]
        else:
            # Assume langflow_json IS the data dict
            data = langflow_json
        
        nodes = data.get("nodes", [])
        
        # Filter out note nodes and only keep actual component nodes
        component_nodes = []
        
        for node in nodes:
            node_data = node.get("data", {})
            node_type = node_data.get("type") or node.get("type")
            
            # Skip note nodes
            if node_type in ["note", "noteNode"]:
                continue
            
            # Get canonical type from node structure
            # CRITICAL: Check node_data.type FIRST (Langflow stores component type here)
            canonical_type = node_data.get("type", "")
            
            # Get comp object (needed for registry check)
            comp = node_data.get("node", {})
            if not isinstance(comp, dict):
                comp = {}
            
            # Fallback to node_data.node.type if node_data.type is empty
            if not canonical_type:
                if isinstance(comp, dict):
                    canonical_type = comp.get("type", "")
            
            # Skip if no type found or if it's a note/generic node
            if not canonical_type or canonical_type in ["note", "noteNode", "genericNode"]:
                continue
            
            # CRITICAL: Fast path check - if type contains known Droq component keywords, accept it immediately
            canonical_type_lower = canonical_type.lower().strip()
            is_droq_fast = (
                ("stream" in canonical_type_lower and "source" in canonical_type_lower) or
                ("stream" in canonical_type_lower and "sink" in canonical_type_lower) or
                canonical_type_lower == "compute" or
                canonical_type_lower == "condition" or
                ("split" in canonical_type_lower and "stream" in canonical_type_lower) or
                ("merge" in canonical_type_lower and "stream" in canonical_type_lower)
            )
            
            if is_droq_fast:
                component_nodes.append(node)
                continue
            
            # Check if this is a Droq component using registry
            # Pass the full node structure so registry can extract type from multiple paths
            node_for_check = {"data": {"node": comp, "type": canonical_type}}
            try:
                is_droq = self.registry.is_droq_component(node_for_check)
                if is_droq:
                    component_nodes.append(node)
            except Exception as reg_error:
                # Component might have malformed template - skip it
                logger.debug(f"Skipping node {node.get('id')} due to registry error: {reg_error}")
                continue
        
        if len(component_nodes) == 0 and len(nodes) > 0:
            logger.warning(f"No Droq components found in {len(nodes)} nodes")
        return component_nodes
    
    def _extract_edges(self, langflow_json: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract edges from Langflow JSON structure."""
        # Handle both cases (same as _extract_nodes)
        if "data" in langflow_json and isinstance(langflow_json["data"], dict):
            data = langflow_json["data"]
        else:
            data = langflow_json
        return data.get("edges", [])
    
    def _build_stream_graph(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """
        Build stream topic mapping from edges.
        
        Returns:
            Dictionary mapping node_id -> {inputs: [streams], outputs: [streams]}
        """
        # Build node lookup
        node_map = {}
        for node in nodes:
            node_id = node.get("id")
            if node_id:
                node_data = node.get("data", {}).get("node", {})
                if not isinstance(node_data, dict):
                    continue
                # Prefer canonical type over display name (display name may include numbering)
                canonical_type = node_data.get("type", "")
                node_type = self.node_type_map.get(canonical_type, "")
                template = node_data.get("template", {})
                if not isinstance(template, dict):
                    template = {}
                config = self._extract_config(template)
                
                node_map[node_id] = {
                    "id": node_id,
                    "display_name": node_data.get("display_name", ""),
                    "type": node_type,
                    "name": self._sanitize_node_name(node_data.get("display_name", node_id)),
                    "config": config,
                }
        
        # Build edge connections
        stream_graph: Dict[str, Dict[str, Any]] = {}
        
        for edge in edges:
            source_id = edge.get("source")
            target_id = edge.get("target")
            source_handle = edge.get("sourceHandle", "")
            source_handle_data = edge.get("data", {}).get("sourceHandle", {})
            target_handle_data = edge.get("data", {}).get("targetHandle", {})
            field_name = target_handle_data.get("fieldName", "")
            
            if not source_id or not target_id:
                continue
            
            source_node = node_map.get(source_id)
            target_node = node_map.get(target_id)
            
            if not source_node or not target_node:
                continue
            
            # Generate stream topics
            source_type = source_node["type"]
            target_type = target_node["type"]
            source_name = source_node["name"]
            target_name = target_node["name"]
            
            # Output stream from source
            output_stream = self.stream_generator.generate_output_stream(
                source_type, source_name, source_node["config"]
            )
            
            # Input stream for target
            input_stream = self.stream_generator.generate_input_stream(
                target_type, target_name, target_node["config"]
            )
            
            # Initialize node entries in stream graph (track name and type for later permissions)
            if source_id not in stream_graph:
                stream_graph[source_id] = {"inputs": [], "outputs": [], "name": source_node["name"], "type": source_node["type"]}
            if target_id not in stream_graph:
                stream_graph[target_id] = {"inputs": [], "outputs": [], "name": target_node["name"], "type": target_node["type"]}
            
            # Add streams (for split nodes, use rule target as the stream topic)
            stream_topic = output_stream
            # If source is a split node, map output handle (output1/output2/...) to rule target
            if source_node["type"] == "split":
                # Determine rule index from source handle name
                out_name = None
                if isinstance(source_handle_data, dict):
                    out_name = source_handle_data.get("name")
                if not out_name and isinstance(source_handle, str):
                    # Try to extract output name from serialized string
                    if "output1" in source_handle:
                        out_name = "output1"
                    elif "output2" in source_handle:
                        out_name = "output2"
                    elif "output3" in source_handle:
                        out_name = "output3"
                if out_name and out_name.startswith("output"):
                    try:
                        idx = int(out_name.replace("output", "")) - 1
                    except Exception:
                        idx = None
                    # Fetch rules from source node template
                    source_node_data = next((n.get("data", {}).get("node", {}) for n in nodes if n.get("id") == source_id), {})
                    tmpl = source_node_data.get("template", {})
                    rules_field = tmpl.get("rules")
                    rules_value = rules_field.get("value") if isinstance(rules_field, dict) else rules_field
                    rules_list = None
                    if isinstance(rules_value, str):
                        try:
                            rules_list = json.loads(rules_value)
                        except json.JSONDecodeError:
                            rules_list = None
                    elif isinstance(rules_value, list):
                        rules_list = rules_value
                    if isinstance(idx, int) and rules_list and 0 <= idx < len(rules_list):
                        rule_target = rules_list[idx].get("target")
                        if isinstance(rule_target, str):
                            stream_topic = self._normalize_stream_namespace(rule_target)
            
            if stream_topic not in stream_graph[source_id]["outputs"]:
                stream_graph[source_id]["outputs"].append(stream_topic)
            if stream_topic not in stream_graph[target_id]["inputs"]:
                stream_graph[target_id]["inputs"].append(stream_topic)
            
            # Store edge mapping for later use
            if "edges" not in stream_graph[source_id]:
                stream_graph[source_id]["edges"] = []
            stream_graph[source_id]["edges"].append({
                "target": target_id,
                "stream": stream_topic,
                "target_field": field_name,
            })

            # Also store input edges on the target for ordered reconstruction
            if "input_edges" not in stream_graph[target_id]:
                stream_graph[target_id]["input_edges"] = []
            stream_graph[target_id]["input_edges"].append({
                "source": source_id,
                "stream": stream_topic,
                "field": field_name,
            })

            # If source is a condition, capture branch target names by output handle
            src = node_map.get(source_id)
            if src and src.get("type") == "condition":
                # Try to get the condition output name (true_output/false_output)
                out_name = None
                if isinstance(source_handle_data, dict):
                    out_name = source_handle_data.get("name")
                # Fallback: parse stringified handle if present
                if not out_name and isinstance(source_handle, str) and "true_output" in source_handle:
                    out_name = "true_output"
                elif not out_name and isinstance(source_handle, str) and "false_output" in source_handle:
                    out_name = "false_output"

                if out_name in {"true_output", "false_output"}:
                    if "branch_targets" not in stream_graph[source_id]:
                        stream_graph[source_id]["branch_targets"] = {}
                    # Map to sanitized target node name
                    tgt = node_map.get(target_id)
                    if tgt:
                        stream_graph[source_id]["branch_targets"][out_name] = tgt.get("name")
        
        # Add id->name mapping for permission generation
        stream_graph["_id_to_name"] = {n.get("id"): self._sanitize_node_name(n.get("data", {}).get("node", {}).get("display_name", n.get("id"))) for n in nodes}
        return stream_graph
    
    def _convert_nodes(
        self,
        nodes: List[Dict[str, Any]],
        stream_graph: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Convert Langflow nodes to Droq node format."""
        droq_nodes = []
        
        for node in nodes:
            try:
                node_id = node.get("id")
                node_data = node.get("data", {})
                
                # Extract canonical type using SAME logic as _extract_nodes
                canonical_type = node_data.get("type", "")
                if not canonical_type:
                    comp = node_data.get("node", {})
                    if isinstance(comp, dict):
                        canonical_type = comp.get("type", "")
                
                if not canonical_type or canonical_type in ["note", "noteNode", "genericNode"]:
                    continue
                
                # Get node object and display name
                comp = node_data.get("node", {})
                if not isinstance(comp, dict):
                    comp = {}
                display_name = comp.get("display_name", "")
                
                # Fast path: Map canonical type to Droq type directly
                canonical_type_lower = canonical_type.lower().strip()
                if "stream" in canonical_type_lower and "source" in canonical_type_lower:
                    droq_type = "stream-source"
                elif "stream" in canonical_type_lower and "sink" in canonical_type_lower:
                    droq_type = "stream-sink"
                elif canonical_type_lower == "compute":
                    droq_type = "compute"
                elif canonical_type_lower == "condition":
                    droq_type = "condition"
                elif "split" in canonical_type_lower and "stream" in canonical_type_lower:
                    droq_type = "split"
                elif "merge" in canonical_type_lower and "stream" in canonical_type_lower:
                    droq_type = "merge"
                else:
                    # Try registry as fallback
                    node_for_check = {"data": {"node": comp, "type": canonical_type}}
                    try:
                        droq_type = self.registry.get_droq_type(canonical_type, node_for_check)
                    except (KeyError, AttributeError, TypeError):
                        droq_type = None
                    
                    if not droq_type:
                        # Fallback to node_type_map for backward compatibility
                        droq_type = self.node_type_map.get(canonical_type)
                        if not droq_type:
                            continue
                
                node_name = self._sanitize_node_name(display_name or node_id)
                # Template is inside node_data.node, not node_data directly
                comp = node_data.get("node", {})
                template = comp.get("template", {}) if isinstance(comp, dict) else {}
                if not isinstance(template, dict):
                    template = {}
                
                # Generate DID
                did = self.did_generator.generate(droq_type, node_name)
                
                # Extract configuration
                config = self._extract_config(template)
                if droq_type == "compute":
                    # Force config to have docker_image, description, input_count if they exist in template
                    if "docker_image" in template:
                        docker_field = template.get("docker_image")
                        if isinstance(docker_field, dict) and docker_field.get("value"):
                            config["docker_image"] = docker_field.get("value")
                    if "description" in template:
                        desc_field = template.get("description")
                        if isinstance(desc_field, dict) and desc_field.get("value"):
                            desc_val = desc_field.get("value", "").strip()
                            if desc_val:
                                config["description"] = desc_val
                    if "input_count" in template:
                        input_count_field = template.get("input_count")
                        if isinstance(input_count_field, dict) and input_count_field.get("value"):
                            config["input_count"] = str(input_count_field.get("value"))
                
                # Get streams for this node
                node_streams = stream_graph.get(node_id, {"inputs": [], "outputs": []})
                
                # Build Droq node based on type
                droq_node = self._build_droq_node(
                    droq_type,
                    node_name,
                    did,
                    config,
                    template,
                    node_streams,
                    node_id,
                )
                
                if droq_node:
                    droq_nodes.append(droq_node)
            except (KeyError, AttributeError, TypeError) as node_error:
                # Node structure might be malformed - log and skip
                logger.debug(f"Skipping malformed node: {node_error}")
                continue
        
        return droq_nodes
    
    def _build_droq_node(
        self,
        node_type: str,
        node_name: str,
        did: str,
        config: Dict[str, Any],
        template: Dict[str, Any],
        streams: Dict[str, List[str]],
        node_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Build a Droq node from Langflow node data."""
        # Ensure config is a dict (not None)
        if not isinstance(config, dict):
            config = {}
        
        base_node = {
            "name": node_name,
            "type": node_type,
            "did": did,
            "config": config,
        }
        
        # For compute nodes, ALWAYS extract docker_image, description, input_count directly from template
        if node_type == "compute":
            # Ensure config dict exists
            if not isinstance(base_node.get("config"), dict):
                base_node["config"] = {}
            
            use_source_code = self._get_template_bool(template, "use_source_code", False)
            docker_image_value = self._get_template_value(template, "docker_image", "")
            if isinstance(docker_image_value, str):
                docker_image_value = docker_image_value.strip()
            if docker_image_value and not use_source_code:
                base_node["config"]["docker_image"] = docker_image_value
            elif use_source_code:
                base_node["config"].pop("docker_image", None)
            
            # Extract docker_image - check template directly
            if "docker_image" in template:
                docker_field = template["docker_image"]
                if isinstance(docker_field, dict) and "value" in docker_field:
                    docker_value = docker_field["value"]
                    if docker_value:
                        base_node["config"]["docker_image"] = str(docker_value).strip()
                elif isinstance(docker_field, str) and docker_field:
                    base_node["config"]["docker_image"] = docker_field.strip()
            
            # Extract description
            if "description" in template:
                desc_field = template["description"]
                if isinstance(desc_field, dict) and "value" in desc_field:
                    desc_val = desc_field["value"]
                    if isinstance(desc_val, str) and desc_val.strip():
                        base_node["config"]["description"] = desc_val.strip()
            
            # Extract input_count
            if "input_count" in template:
                input_count_field = template["input_count"]
                if isinstance(input_count_field, dict) and "value" in input_count_field:
                    input_count_val = input_count_field["value"]
                    if input_count_val:
                        base_node["config"]["input_count"] = str(input_count_val)
            
            logger.info(f"[_build_droq_node] Final config for '{node_name}': {base_node['config']}")
        
        # Add type-specific fields
        if node_type == "stream-source":
            # Source nodes have output stream
            output_stream = streams["outputs"][0] if streams["outputs"] else self.stream_generator.generate_output_stream(
                node_type, node_name, config
            )
            base_node["output"] = output_stream
            base_node["source_code"] = self._build_source_code(template, node_type)
        
        elif node_type == "stream-sink":
            # Sink nodes have input streams
            input_streams = streams["inputs"]
            if not input_streams:
                input_streams = [self.stream_generator.generate_input_stream(
                    node_type, node_name, config
                )]
            base_node["inputs"] = input_streams
            base_node["source_code"] = self._build_source_code(template, node_type)
        
        elif node_type == "compute":
            # Compute nodes have inputs and output
            # If we captured input edges, order inputs by field name (input1, input2, ...)
            input_edges = streams.get("input_edges") if isinstance(streams, dict) else None
            if isinstance(input_edges, list) and input_edges:
                def sort_key(e: dict) -> tuple[int, str]:
                    import re
                    m = re.search(r"(\d+)$", e.get("field", ""))
                    return (int(m.group(1)) if m else 1_000_000, e.get("field", ""))
                ordered = sorted(input_edges, key=sort_key)
                input_streams = [e["stream"] for e in ordered]
            else:
                input_streams = streams["inputs"]
                if not input_streams:
                    # Generate based on input_count if available
                    input_count = int(config.get("input_count", "1"))
                    input_streams = []
                    for i in range(1, input_count + 1):
                        input_streams.append(
                            self.stream_generator.generate_input_stream(
                                node_type, f"{node_name}-input{i}", config
                            )
                        )
            
            output_stream = streams["outputs"][0] if streams["outputs"] else self.stream_generator.generate_output_stream(
                node_type, node_name, config
            )
            
            base_node["inputs"] = input_streams
            base_node["output"] = output_stream
            base_node["operation"] = config.get("operation") or self._infer_operation(node_name, config)
            base_node["source_code"] = self._build_source_code(template, node_type)
        
        elif node_type == "condition":
            # Condition nodes have input and route to outputs
            input_stream = streams["inputs"][0] if streams["inputs"] else self.stream_generator.generate_input_stream(
                node_type, node_name, config
            )
            base_node["input"] = input_stream
            # Prefer template expression value; fallback to config or 'true'
            expr_val = template.get("expression", {}).get("value") if isinstance(template, dict) else None
            if not expr_val:
                expr_val = config.get("expression") if isinstance(config, dict) else None
            base_node["expression"] = expr_val if expr_val else "true"
            # If we captured branch targets, emit true_target/false_target like flow.yml
            branch = streams.get("branch_targets") if isinstance(streams, dict) else None
            if isinstance(branch, dict):
                if branch.get("true_output"):
                    base_node["true_target"] = branch["true_output"]
                if branch.get("false_output"):
                    base_node["false_target"] = branch["false_output"]
            base_node["source_code"] = self._build_source_code(template, node_type)
            # Ensure config has docker_image default as per templates/flow.yml
            if not isinstance(config, dict):
                config = {}
            if not config.get("docker_image"):
                config["docker_image"] = "droq/operator-condition:v1"
            if not config.get("expression_language"):
                config["expression_language"] = "CEL"
            base_node["config"] = config
            # Note: true_target and false_target are determined from edges
        
        elif node_type == "split":
            # Split nodes have input and multiple outputs from rules
            input_stream = streams["inputs"][0] if streams["inputs"] else self.stream_generator.generate_input_stream(
                node_type, node_name, config
            )
            base_node["input"] = input_stream
            # Prefer rules from template if present
            rules_from_template = None
            if isinstance(template, dict) and "rules" in template:
                rules_field = template["rules"]
                rv = rules_field.get("value") if isinstance(rules_field, dict) else rules_field
                if isinstance(rv, str):
                    try:
                        rules_from_template = json.loads(rv)
                    except json.JSONDecodeError:
                        rules_from_template = None
                elif isinstance(rv, list):
                    rules_from_template = rv
            if rules_from_template:
                # Normalize targets to this workflow namespace
                norm_rules = []
                for r in rules_from_template:
                    r2 = dict(r)
                    if "target" in r2:
                        r2["target"] = self._normalize_stream_namespace(r2["target"])
                    norm_rules.append(r2)
                base_node["rules"] = norm_rules
            else:
                rules = self._extract_split_rules(config, streams)
                # Normalize targets
                norm_rules = []
                for r in rules:
                    r2 = dict(r)
                    if "target" in r2:
                        r2["target"] = self._normalize_stream_namespace(r2["target"])
                    norm_rules.append(r2)
                base_node["rules"] = norm_rules
            base_node["source_code"] = self._build_source_code(template, node_type)

        elif node_type == "merge":
            # Merge nodes have multiple inputs and one output
            input_edges = streams.get("input_edges") if isinstance(streams, dict) else None
            if isinstance(input_edges, list) and input_edges:
                def sort_key(e: dict) -> tuple[int, str]:
                    import re
                    m = re.search(r"(\d+)$", e.get("field", ""))
                    return (int(m.group(1)) if m else 1_000_000, e.get("field", ""))
                ordered = sorted(input_edges, key=sort_key)
                input_streams = [e["stream"] for e in ordered]
            else:
                input_streams = streams["inputs"]
                if not input_streams:
                    input_count = int(config.get("input_count", "2"))
                    input_streams = []
                    for i in range(1, input_count + 1):
                        input_streams.append(
                            self.stream_generator.generate_input_stream(
                                node_type, f"{node_name}-input{i}", config
                            )
                        )
            
            output_stream = streams["outputs"][0] if streams["outputs"] else self.stream_generator.generate_output_stream(
                node_type, node_name, config
            )
            
            base_node["inputs"] = input_streams
            base_node["output"] = output_stream
            base_node["strategy"] = config.get("strategy", "wait_all")
            base_node["source_code"] = self._build_source_code(template, node_type)
        
        # Generate dependencies after inputs/outputs are set so we can reference streams
        base_node["dependencies"] = self._generate_node_dependencies(node_type, config, base_node)

        # For compute nodes, NEVER remove config if it has docker_image, description, or input_count
        config_dict = base_node.get("config")
        if base_node.get("type") == "compute":
            if isinstance(config_dict, dict):
                has_docker_image = "docker_image" in config_dict
                has_description = "description" in config_dict and config_dict.get("description")
                has_input_count = "input_count" in config_dict and config_dict.get("input_count")
                has_parameters = "parameters" in config_dict and config_dict.get("parameters")
                logger.info(f"[CONVERTER] Compute node '{base_node.get('name')}' config check: {config_dict}")
                logger.info(f"[CONVERTER] has_docker_image={has_docker_image}, has_description={has_description}, has_input_count={has_input_count}")
                # NEVER remove config for compute nodes if it has any meaningful fields
                if not has_docker_image and not has_description and not has_input_count and not has_parameters:
                    logger.warning(f"[CONVERTER] Config is empty for compute node '{base_node.get('name')}', but keeping it anyway")
                    # Keep empty config for compute nodes to preserve structure
                else:
                    logger.info(f"[CONVERTER] ✅ Keeping config for compute node '{base_node.get('name')}': {config_dict}")
            else:
                logger.error(f"[CONVERTER] ❌ Config is not a dict for compute node '{base_node.get('name')}': {config_dict}")
        else:
            # For non-compute nodes, remove empty config
            if isinstance(config_dict, dict) and not config_dict:
                base_node.pop("config", None)
        return base_node
    
    def _extract_config(self, template: Dict[str, Any]) -> Dict[str, Any]:
        """Extract configuration from template fields."""
        config = {}
        
        if not isinstance(template, dict):
            return config
        
        # Helper to safely extract value from template field
        def safe_get_value(field: Any, default: Any = None) -> Any:
            """Safely extract value from a template field, handling missing _type."""
            try:
                if isinstance(field, dict):
                    return field.get("value", default)
                return field if field is not None else default
            except (KeyError, AttributeError, TypeError):
                # Silently return default - template fields may have unexpected structure
                return default
        
        # Extract common fields
        if "description" in template:
            # Preserve non-empty descriptions to match templates/flow.yml
            desc_field = template.get("description")
            if isinstance(desc_field, dict):
                # Extract value from template field structure: {"value": "Droq compute component", ...}
                desc_val = desc_field.get("value", "")
                if isinstance(desc_val, str) and desc_val.strip():
                    config["description"] = desc_val
                    logger.debug(f"[_extract_config] Extracted description: {desc_val}")
        
        if "docker_image" in template:
            docker_image_value = self._get_template_value(template, "docker_image", "")
            if isinstance(docker_image_value, str):
                docker_image_value = docker_image_value.strip()
            if docker_image_value:
                config["docker_image"] = docker_image_value
                logger.info(f"[_extract_config] Extracted docker_image: '{docker_image_value}'")
        
        if "parameters" in template:
            params_field = template.get("parameters")
            if isinstance(params_field, dict):
                params_value = safe_get_value(params_field, [])
                if isinstance(params_value, list):
                    # Convert list of strings to dict if possible, otherwise keep as list
                    if params_value and isinstance(params_value[0], str):
                        # For now, keep as list in config
                        config["parameters"] = params_value
        
        # Do not place 'expression' inside config; it belongs at node top-level
        
        # Do not place 'rules' inside config; they belong at node top-level
        
        if "strategy" in template:
            strategy_field = template.get("strategy")
            if isinstance(strategy_field, dict):
                config["strategy"] = safe_get_value(strategy_field, "wait_all")
                # Also expose merge_strategy to mirror templates/flow.yml naming
                # (kept for compatibility with existing examples)
                config.setdefault("merge_strategy", config["strategy"])
        
        if "timeout_ms" in template:
            timeout_field = template.get("timeout_ms")
            if isinstance(timeout_field, dict):
                config["timeout_ms"] = safe_get_value(timeout_field, 5000)
        
        if "combine_method" in template:
            combine_field = template.get("combine_method")
            if isinstance(combine_field, dict):
                config["combine_method"] = safe_get_value(combine_field, "object")
        
        if "broadcast_mode" in template:
            broadcast_field = template.get("broadcast_mode")
            if isinstance(broadcast_field, dict):
                config["broadcast_mode"] = safe_get_value(broadcast_field, True)
        
        if "type" in template:
            type_field = template.get("type")
            if isinstance(type_field, dict):
                config["type"] = safe_get_value(type_field, "console")
        
        if "encryption" in template:
            encryption_field = template.get("encryption")
            if isinstance(encryption_field, dict):
                config["encryption"] = safe_get_value(encryption_field, False)
        
        # Source-specific fields
        if "api_mode" in template:
            api_mode_field = template.get("api_mode")
            if isinstance(api_mode_field, dict):
                config["api_mode"] = safe_get_value(api_mode_field, "URL")
        
        if "api_url" in template:
            api_url_field = template.get("api_url")
            if isinstance(api_url_field, dict):
                config["api_url"] = safe_get_value(api_url_field, "")
        
        if "method" in template:
            method_field = template.get("method")
            if isinstance(method_field, dict):
                config["method"] = safe_get_value(method_field, "GET")
        
        if "curl_command" in template:
            curl_field = template.get("curl_command")
            if isinstance(curl_field, dict):
                config["curl_command"] = safe_get_value(curl_field, "")
        
        if "database_url" in template:
            db_url_field = template.get("database_url")
            if isinstance(db_url_field, dict):
                config["database_url"] = safe_get_value(db_url_field, "")
        
        if "sql_query" in template:
            sql_field = template.get("sql_query")
            if isinstance(sql_field, dict):
                config["sql_query"] = safe_get_value(sql_field, "")
        
        # Compute-specific
        if "operation" in template:
            operation_field = template.get("operation")
            if isinstance(operation_field, dict):
                config["operation"] = safe_get_value(operation_field, None)
        
        if "input_count" in template:
            input_count_field = template.get("input_count")
            if isinstance(input_count_field, dict):
                # Extract value from template field structure: {"value": "2", ...}
                input_count_value = input_count_field.get("value", "1")
                config["input_count"] = str(input_count_value)
                logger.debug(f"[_extract_config] Extracted input_count: {input_count_value}")
        
        return config
    
    def _build_source_code(
        self,
        template: Dict[str, Any],
        node_type: str,
    ) -> Dict[str, Any]:
        """Build source_code structure from template."""
        if not isinstance(template, dict):
            template = {}
        
        use_docker_image_field = template.get("use_docker_image")
        use_docker_image = use_docker_image_field.get("value", True) if isinstance(use_docker_image_field, dict) else True
        
        use_source_code_field = template.get("use_source_code")
        use_source_code = use_source_code_field.get("value", False) if isinstance(use_source_code_field, dict) else False
        
        # Determine agent path based on type
        agent_paths = {
            "stream-source": "./agents/source",
            "compute": "./agents/compute",
            "stream-sink": "./agents/sink",
            "condition": "./sdk/operators",
            "split": "./sdk/operators",
            "merge": "./sdk/operators",
        }
        
        agent_path = agent_paths.get(node_type, "./agents")
        
        # Special default for operators: prefer Dockerfile unless an explicit image is provided
        is_operator = node_type in {"condition", "split", "merge"}
        
        docker_image_field = template.get("docker_image")
        explicit_image = docker_image_field.get("value") if isinstance(docker_image_field, dict) else None
        
        use_docker_image_field_check = template.get("use_docker_image")
        operator_force_image = use_docker_image_field_check.get("value", False) if isinstance(use_docker_image_field_check, dict) else False

        if is_operator and not operator_force_image:
            use_source_code = True
            use_docker_image = False

        # Prefer Dockerfile for all nodes to satisfy SDK build expectations
        default_operator_dockerfile = "./sdk/operators/Dockerfile" if is_operator else f"{agent_path}/Dockerfile"
        dockerfile_path_field = template.get("dockerfile_path")
        dockerfile_path = dockerfile_path_field.get("value", default_operator_dockerfile) if isinstance(dockerfile_path_field, dict) else default_operator_dockerfile
        return {
            "path": agent_path,
            "type": "local",
            "docker": {
                "type": "file",
                "dockerfile": dockerfile_path,
            },
        }
    
    def _extract_split_rules(
        self,
        config: Dict[str, Any],
        streams: Dict[str, List[str]],
    ) -> List[Dict[str, Any]]:
        """Extract split rules, using output streams if rules not provided."""
        rules = config.get("rules", [])
        
        if not rules and streams.get("outputs"):
            # Generate rules from output streams
            rules = []
            for i, output_stream in enumerate(streams["outputs"], 1):
                rules.append({
                    "condition": "true" if i == len(streams["outputs"]) else f"value > {i * 10}",
                    "target": output_stream,
                    "description": f"Route to output {i}",
                })
        
        return rules if rules else [
            {
                "condition": "true",
                "target": streams["outputs"][0] if streams.get("outputs") else self.stream_generator.generate_output_stream(
                    "split", "default", {}
                ),
            }
        ]
    
    def _infer_operation(self, node_name: str, config: Dict[str, Any]) -> Optional[str]:
        """Infer operation from docker_image field in config."""
        # Extract operation from docker_image field (e.g., "droq/agent-sum:v1" -> "sum")
        docker_image = config.get("docker_image", "")
        logger.debug(f"[_infer_operation] node_name={node_name}, docker_image={docker_image}, config_keys={list(config.keys())}")
        if docker_image and isinstance(docker_image, str):
            # Extract word after "agent-" in the image name
            match = re.search(r'agent-(\w+)', docker_image.lower())
            if match:
                operation = match.group(1)
                logger.debug(f"[_infer_operation] Extracted operation '{operation}' from docker_image '{docker_image}'")
                return operation
        
        logger.debug(f"[_infer_operation] Could not infer operation from docker_image='{docker_image}' for node '{node_name}'")
        return None
    
    def _sanitize_node_name(self, name: str) -> str:
        """Sanitize node name for Droq format."""
        # Preserve digits to keep names unique (e.g., "Stream Source 1")
        # Convert to lowercase, replace spaces with hyphens
        name = re.sub(r'[^a-zA-Z0-9-]', '-', name.lower())
        name = re.sub(r'-+', '-', name)
        name = name.strip('-')
        if not name:
            name = "node"
        return name
    
    def _generate_stream_declarations(
        self,
        nodes: List[Dict[str, Any]],
        edges: List[Dict[str, Any]],
        stream_graph: Dict[str, Dict[str, Any]],
    ) -> Dict[str, List[str]]:
        """Generate stream declarations (sources, internal, sinks)."""
        sources = []
        internal = []
        sinks = []
        
        # Collect all streams by category
        for node in nodes:
            node_id = node.get("id")
            node_data = node.get("data", {}).get("node", {})
            canonical_type = node_data.get("type", "")
            
            # Get droq type using same logic as _extract_nodes (don't rely on empty node_type_map)
            canonical_type_lower = canonical_type.lower().strip() if canonical_type else ""
            if "stream" in canonical_type_lower and "source" in canonical_type_lower:
                node_type = "stream-source"
            elif "stream" in canonical_type_lower and "sink" in canonical_type_lower:
                node_type = "stream-sink"
            elif canonical_type_lower == "compute":
                node_type = "compute"
            elif canonical_type_lower == "condition":
                node_type = "condition"
            elif "split" in canonical_type_lower and "stream" in canonical_type_lower:
                node_type = "split"
            elif "merge" in canonical_type_lower and "stream" in canonical_type_lower:
                node_type = "merge"
            else:
                continue
            
            node_streams = stream_graph.get(node_id, {"inputs": [], "outputs": []})
            
            if node_type == "stream-source":
                sources.extend(node_streams["outputs"])
            elif node_type == "stream-sink":
                # For sinks, generate the sink input stream for each sink node
                # The sinks array should list these generated input streams, one per sink node
                node_name = self._sanitize_node_name(node_data.get("display_name", ""))
                config = self._extract_config(node_data.get("template", {}))
                # Generate the sink input stream (pattern: .sink.<name>.in)
                sink_input_stream = self.stream_generator.generate_input_stream(
                    "stream-sink", node_name, config
                )
                if sink_input_stream not in sinks:
                    sinks.append(sink_input_stream)
            else:
                # Compute, condition, split, merge
                internal.extend(node_streams["inputs"])
                internal.extend(node_streams["outputs"])
        
        # Remove duplicates while preserving order
        sources = list(dict.fromkeys(sources))
        internal = list(dict.fromkeys(internal))
        sinks = list(dict.fromkeys(sinks))

        # Deduplicate categories: internal should not contain sources or sinks
        source_set = set(sources)
        sink_set = set(sinks)
        internal = [s for s in internal if s not in source_set and s not in sink_set]

        # Explicitly classify Split rule targets: non-sink targets -> internal, sink targets -> sinks
        # This ensures mixed fan-out (operators and sinks) is always categorized correctly
        for node in nodes:
            node_id = node.get("id")
            node_data = node.get("data", {}).get("node", {})
            canonical_type = node_data.get("type", "")
            if canonical_type == "Split Stream":
                template = node_data.get("template", {})
                rules_field = template.get("rules")
                rules_value = rules_field.get("value") if isinstance(rules_field, dict) else rules_field
                rules_list = None
                if isinstance(rules_value, str):
                    try:
                        rules_list = json.loads(rules_value)
                    except json.JSONDecodeError:
                        rules_list = None
                elif isinstance(rules_value, list):
                    rules_list = rules_value
                if rules_list:
                    for r in rules_list:
                        tgt = r.get("target")
                        if isinstance(tgt, str):
                            norm = self._normalize_stream_namespace(tgt)
                            # Split rules can target sink input streams (.sink.xxx.in)
                            # These should be added to sinks array
                            if ".sink." in norm and ".in" in norm:
                                # This is a generated sink input stream, add to sinks
                                if norm not in sinks:
                                    sinks.append(norm)
                            elif ".sink." in norm:
                                # This shouldn't happen, but if it does, add to sinks
                                if norm not in sinks:
                                    sinks.append(norm)
                            else:
                                if norm not in internal:
                                    internal.append(norm)

        # Ensure operator .in/.out streams are included in internal
        for node in nodes:
            node_data = node.get("data", {}).get("node", {})
            canonical_type = node_data.get("type", "")
            canonical_type_lower = canonical_type.lower().strip() if canonical_type else ""
            
            # Get droq type using same logic
            if "stream" in canonical_type_lower and "source" in canonical_type_lower:
                droq_type = "stream-source"
            elif "stream" in canonical_type_lower and "sink" in canonical_type_lower:
                droq_type = "stream-sink"
            elif canonical_type_lower == "compute":
                droq_type = "compute"
            elif canonical_type_lower == "condition":
                droq_type = "condition"
            elif "split" in canonical_type_lower and "stream" in canonical_type_lower:
                droq_type = "split"
            elif "merge" in canonical_type_lower and "stream" in canonical_type_lower:
                droq_type = "merge"
            else:
                continue
            
            if droq_type in ("merge", "compute", "condition", "split"):
                name = self._sanitize_node_name(node_data.get("display_name", ""))
                cfg = self._extract_config(node_data.get("template", {}))
                # Add input stream topic for operators/compute
                in_stream = self.stream_generator.generate_input_stream(droq_type, name, cfg)
                if in_stream not in internal and in_stream not in source_set and in_stream not in sink_set:
                    internal.append(in_stream)
                # Add output stream for operators that emit outputs
                if droq_type in ("merge", "compute"):
                    out_stream = self.stream_generator.generate_output_stream(droq_type, name, cfg)
                    if out_stream not in internal and out_stream not in source_set and out_stream not in sink_set:
                        internal.append(out_stream)
        
        namespace = f"streams.droq.{self.workflow_name}"
        
        # All sinks collected from sink nodes should be included (no filtering needed)
        # The sinks array already contains streams from sink nodes' inputs

        return {
            "namespace": namespace,
            "sources": sources,
            "internal": internal,
            "sinks": sinks,
        }
    
    def _generate_permissions(
        self,
        droq_nodes: List[Dict[str, Any]],
        stream_graph: Dict[str, Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Generate permissions based on stream connections."""
        permissions = []
        
        # Build node lookup by name and a reverse map for can_read_from using the stream graph edges
        node_map = {node["name"]: node for node in droq_nodes}
        id_to_name = stream_graph.get("_id_to_name", {}) if isinstance(stream_graph, dict) else {}
        # source_id -> set of target names
        readers_map: Dict[str, List[str]] = {}
        for src_id, data in stream_graph.items():
            if not isinstance(data, dict) or src_id.startswith("_"):
                continue
            edges = data.get("edges", [])
            src_name = data.get("name")
            if not edges or not src_name:
                continue
            for e in edges:
                tgt_id = e.get("target")
                tgt_name = id_to_name.get(tgt_id)
                if not tgt_name:
                    continue
                readers_map.setdefault(src_name, [])
                if tgt_name not in readers_map[src_name]:
                    readers_map[src_name].append(tgt_name)
        
        for node in droq_nodes:
            node_name = node["name"]
            node_type = node["type"]
            did = node["did"]
            
            # Get streams for this node
            read_streams = []
            write_streams = []
            
            if node_type == "stream-source":
                if "output" in node:
                    write_streams = [node["output"]]
            
            elif node_type == "stream-sink":
                if "inputs" in node:
                    read_streams = node["inputs"] if isinstance(node["inputs"], list) else [node["inputs"]]
            
            elif node_type == "compute":
                if "inputs" in node:
                    read_streams = node["inputs"] if isinstance(node["inputs"], list) else [node["inputs"]]
                if "output" in node:
                    write_streams = [node["output"]]
            
            elif node_type == "condition":
                if "input" in node:
                    read_streams = [node["input"]]
                # Condition routes but doesn't directly write to streams
            
            elif node_type == "split":
                if "input" in node:
                    read_streams = [node["input"]]
                if "rules" in node:
                    write_streams = [rule.get("target") for rule in node["rules"] if rule.get("target")]
            
            elif node_type == "merge":
                if "inputs" in node:
                    read_streams = node["inputs"] if isinstance(node["inputs"], list) else [node["inputs"]]
                if "output" in node:
                    write_streams = [node["output"]]
            
            permission = {
                "principal": did,
                "streams": {
                    "read": read_streams,
                    "write": write_streams,
                },
                "agents": {
                    # Downstream nodes that consume this node's outputs (or sources -> first consumers)
                    "can_read_from": readers_map.get(node_name, []),
                },
            }
            
            permissions.append(permission)
        
        return permissions
    
    def _generate_dependencies(self) -> Dict[str, Any]:
        """Generate default dependencies structure."""
        deps: Dict[str, Any] = {
            "infrastructure": [
                {
                    "type": "nats",
                    "version": "2.10.x",
                    "clusters": [
                        {
                            "name": f"{self.environment}-{self.workflow_name}-{self.tenant_id}",
                            "endpoint": self._endpoint("nats", scheme="nats", port=4222),
                            "jetstream": True,
                        }
                    ],
                },
                {
                    "type": "kubernetes",
                    "version": "1.28+",
                    "resources": ["pods", "services", "configmaps", "secrets"],
                },
            ],
            "messaging": [
                {
                    "type": "nats-jetstream",
                    "streams": [f"streams.droq.{self.workflow_name}.{self.environment}"],
                    "retention": "7d",
                    "replication": 3,
                }
            ],
            "security": [
                {
                    "type": "did-resolver",
                    "endpoints": [self._endpoint("did-resolver", scheme="https", path="resolve")],
                },
                {
                    "type": "key-management",
                    "provider": "did-keys",
                    "algorithm": "ed25519",
                },
                {
                    "type": "acl",
                    "provider": "nats-acl",
                    "permissions": "stream-based",
                },
            ],
            "monitoring": [
                {
                    "type": "prometheus",
                    "endpoint": self._endpoint("prometheus", port=9090),
                    "metrics": ["workflow", "agent", "stream"],
                },
                {
                    "type": "grafana",
                    "endpoint": self._endpoint("grafana", port=3000),
                    "dashboards": ["workflow-execution", "agent-performance"],
                },
                {
                    "type": "jaeger",
                    "endpoint": self._endpoint("jaeger", port=16686),
                    "tracing": "distributed",
                },
            ],
        }
        return deps
    
    def _generate_node_dependencies(
        self,
        node_type: str,
        config: Dict[str, Any],
        node_obj: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Generate dependencies for a specific node."""
        # Choose a representative stream per node type, following templates/flow.yml examples
        node_stream: Optional[str] = None
        if node_type in {"compute", "merge", "stream-sink", "condition", "split"} and node_obj.get("input"):
            node_stream = node_obj.get("input")
        elif node_type in {"compute", "merge"} and isinstance(node_obj.get("inputs"), list) and node_obj["inputs"]:
            node_stream = node_obj["inputs"][0]
        elif node_type in {"stream-source"} and node_obj.get("output"):
            node_stream = node_obj.get("output")

        external = [
            {
                "type": "nats",
                "cluster": self.environment,
                "stream": node_stream if node_stream else f"streams.droq.{self.environment}",
            },
            {
                "type": "did-resolver",
                "endpoint": "https://did.registry.droq.ai",
            },
        ]
        
        # Add encryption dependency if enabled
        if config.get("encryption", False):
            external.append({
                "type": "encryption",
                "algorithm": "libsodium",
                "key_management": "did-based",
            })
        
        # Add network dependency for remote sources
        if config.get("remote_endpoint"):
            external.append({
                "type": "network",
                "library": "asyncio-nats",
                "version": "0.12.0",
            })
        
        internal = []
        
        # Add math libraries for compute nodes
        if node_type == "compute":
            internal.append({
                "type": "math",
                "library": "numpy",
                "version": "1.24.x",
            })
        
        deps = {"external": external}
        if internal:
            deps["internal"] = internal
        return deps
