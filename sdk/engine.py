#!/usr/bin/env python3
"""
Agent SDK for Stream Workflow Engine

Converts flow.yml to agent metadata and manages agent configurations.
"""

import yaml
import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass


@dataclass
class StreamInfo:
    """Information about a stream"""
    name: str
    locality: str  # local, remote
    visibility: str  # public, private
    type: str  # source, agent, sink
    direction: str  # in, out
    encryption: bool = False


@dataclass
class AgentInfo:
    """Information about an agent"""
    name: str
    did: str
    type: str
    source_code: Dict[str, str]
    inputs: List[str]
    outputs: List[str]
    config: Dict[str, Any]
    permissions: Dict[str, Any]


class WorkflowEngine:
    """Engine for managing workflow execution and agent metadata"""
    
    def __init__(self, flow_file: str = "flow.yml"):
        self.flow_file = Path(flow_file)
        self.workflow_data = None
        self.logger = logging.getLogger("workflow-engine")
        
    def load_workflow(self) -> Dict[str, Any]:
        """Load workflow from YAML file"""
        try:
            with open(self.flow_file, 'r') as f:
                self.workflow_data = yaml.safe_load(f)
            self.logger.info(f"Loaded workflow: {self.workflow_data['workflow']['name']}")
            return self.workflow_data
        except Exception as e:
            self.logger.error(f"Failed to load workflow: {e}")
            raise
    
    def parse_stream_name(self, stream_name: str) -> StreamInfo:
        """Parse stream name to extract components"""
        # Format: streams.droq.{locality}.{visibility}.{type}.{name}.{direction}
        parts = stream_name.split('.')
        if len(parts) >= 6 and parts[0] == 'streams' and parts[1] == 'droq':
            return StreamInfo(
                name=stream_name,
                locality=parts[2],
                visibility=parts[3],
                type=parts[4],
                direction=parts[-1],
                encryption=parts[3] == 'private'
            )
        else:
            raise ValueError(f"Invalid stream name format: {stream_name}")
    
    def get_agent_permissions(self, agent_name: str, agent_did: str) -> Dict[str, Any]:
        """Get permissions for a specific agent"""
        permissions = self.workflow_data['workflow']['permissions']
        
        for perm in permissions:
            if perm['principal'] == agent_did:
                return perm
        
        # Return default permissions if not found
        return {
            'principal': agent_did,
            'streams': {'read': [], 'write': []},
            'agents': {'can_read_from': []}
        }
    
    def get_agent_info(self, node: Dict[str, Any]) -> AgentInfo:
        """Extract agent information from workflow node"""
        # Get inputs and outputs
        inputs = node.get('inputs', [])
        outputs = []
        
        # Determine outputs based on node type
        if node['type'] == 'stream-source':
            outputs = [node['output']]
        elif node['type'] == 'compute':
            outputs = [node['output']]
        elif node['type'] == 'condition':
            # Condition nodes route to different outputs
            outputs = []
        elif node['type'] == 'merge':
            outputs = [node['output']]
        elif node['type'] == 'split':
            # Split nodes have multiple outputs based on rules
            outputs = [rule['target'] for rule in node.get('rules', [])]
        elif node['type'] == 'stream-sink':
            outputs = []
        
        return AgentInfo(
            name=node['name'],
            did=node['did'],
            type=node['type'],
            source_code=node.get('source_code', {}),
            inputs=inputs,
            outputs=outputs,
            config=node.get('config', {}),
            permissions=self.get_agent_permissions(node['name'], node['did'])
        )
    
    def generate_metadata(self, agent_info: AgentInfo) -> Dict[str, Any]:
        """Generate metadata.json for an agent"""
        # Parse stream names to get read/write streams
        read_streams = []
        write_streams = []
        
        for stream in agent_info.inputs:
            read_streams.append(stream)
        
        for stream in agent_info.outputs:
            write_streams.append(stream)
        
        # Generate real encryption keys using KeyManager (now uses cryptography library)
        from .keys import KeyManager
        key_manager = KeyManager()
        private_key, public_key = key_manager.generate_key_pair()
        
        # Generate metadata structure
        metadata = {
            "did": agent_info.did,
            "publicKey": public_key,
            "privateKey": private_key,
            "streams": {
                "subscribe": read_streams,
                "publish": write_streams
            },
            "permissions": {
                "read": read_streams,
                "write": write_streams
            },
            "dependencies": {
                "external": []
            },
            "config": agent_info.config,
            "source_code": agent_info.source_code
        }
        
        return metadata
    
    def update_agent_metadata(self, agent_path: str, agent_info: AgentInfo) -> bool:
        """Update metadata.json for a specific agent"""
        try:
            agent_dir = Path(agent_path)
            metadata_file = agent_dir / "metadata.json"
            
            # Generate new metadata
            metadata = self.generate_metadata(agent_info)
            
            # Write updated metadata
            with open(metadata_file, 'w') as f:
                json.dump(metadata, f, indent=2)
            
            self.logger.info(f"Updated metadata for {agent_info.name} at {metadata_file}")
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to update metadata for {agent_info.name}: {e}")
            return False
    
    def process_all_agents(self) -> Dict[str, bool]:
        """Process all nodes in the workflow and update their metadata"""
        if not self.workflow_data:
            self.load_workflow()
        
        results = {}
        nodes = self.workflow_data['workflow']['nodes']
        
        for node in nodes:
            try:
                # Get node information
                agent_info = self.get_agent_info(node)
                
                # Determine source code path
                source_code = agent_info.source_code
                if source_code.get('type') in ['local', 'remote']:
                    agent_path = source_code['path']
                else:
                    self.logger.warning(f"Unsupported source code type for {agent_info.name}")
                    continue
                
                # Update metadata
                success = self.update_agent_metadata(agent_path, agent_info)
                results[agent_info.name] = success
                
            except Exception as e:
                self.logger.error(f"Failed to process node {node.get('name', 'unknown')}: {e}")
                results[node.get('name', 'unknown')] = False
        
        return results
    
    def validate_workflow(self) -> List[str]:
        """Validate workflow structure and return any issues"""
        issues = []
        
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        
        # Check for required fields
        for node in nodes:
            required_fields = ['name', 'type', 'did']
            for field in required_fields:
                if field not in node:
                    issues.append(f"Node {node.get('name', 'unknown')} missing required field: {field}")
        
        # Check for source code paths
        for node in nodes:
            if 'source_code' not in node:
                issues.append(f"Node {node['name']} missing source_code specification")
            elif node['source_code'].get('type') == 'local':
                path = Path(node['source_code']['path'])
                if not path.exists():
                    issues.append(f"Source code path does not exist for {node['name']}: {path}")
            elif node['source_code'].get('type') == 'remote':
                # For remote agents, we don't check local paths
                pass
        
        # Check stream connectivity
        all_streams = set()
        for node in nodes:
            if 'inputs' in node:
                all_streams.update(node['inputs'])
            if 'output' in node:
                all_streams.add(node['output'])
            if 'outputs' in node:
                all_streams.update(node['outputs'])
        
        declared_streams = set()
        for stream_list in self.workflow_data['workflow']['streams'].values():
            if isinstance(stream_list, list):
                declared_streams.update(stream_list)
        
        # Check for undeclared streams
        undeclared = all_streams - declared_streams
        if undeclared:
            issues.append(f"Undeclared streams found: {undeclared}")
        
        # Validate DAG structure
        dag_issues = self.validate_dag()
        issues.extend(dag_issues)
        
        # Validate permissions follow DAG principle
        permission_issues = self.validate_permissions()
        issues.extend(permission_issues)
        
        # Validate operator-specific configurations
        operator_issues = self.validate_operators()
        issues.extend(operator_issues)
        
        # Validate workflow-specific stream namespace
        namespace_issues = self.validate_workflow_namespace()
        issues.extend(namespace_issues)
        
        return issues
    
    def validate_dag(self) -> List[str]:
        """Validate that the workflow forms a valid Directed Acyclic Graph (DAG)"""
        issues = []
        
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        
        # Build adjacency list for the graph
        graph = {}
        in_degree = {}
        
        # Initialize graph and in-degree count
        for node in nodes:
            node_name = node['name']
            graph[node_name] = []
            in_degree[node_name] = 0
        
        # Build edges based on stream connections and direct node references
        for node in nodes:
            node_name = node['name']
            node_type = node['type']
            
            # Find outputs for this node
            outputs = []
            if node_type == 'stream-source':
                outputs = [node.get('output', '')]
            elif node_type == 'compute':
                outputs = [node.get('output', '')]
            elif node_type == 'merge':
                outputs = [node.get('output', '')]
            elif node_type == 'split':
                # Split nodes have multiple outputs based on rules
                outputs = [rule.get('target', '') for rule in node.get('rules', [])]
            elif node_type == 'condition':
                # Condition nodes route to different targets (node names, not streams)
                if 'true_target' in node:
                    outputs.append(node['true_target'])
                if 'false_target' in node:
                    outputs.append(node['false_target'])
            
            # Find nodes that consume these outputs
            for output in outputs:
                if not output:
                    continue
                
                # Check if output is a direct node reference (for condition nodes)
                if output in [n['name'] for n in nodes]:
                    # Direct node reference - add edge
                    if output not in graph[node_name]:
                        graph[node_name].append(output)
                        in_degree[output] += 1
                else:
                    # Stream reference - find nodes that consume this stream
                    for other_node in nodes:
                        if other_node['name'] == node_name:
                            continue
                        
                        # Check if this node consumes the output stream
                        other_inputs = other_node.get('inputs', [])
                        other_input = other_node.get('input', '')  # Single input for condition nodes
                        if output in other_inputs or output == other_input:
                            # Add edge from current node to other node
                            if other_node['name'] not in graph[node_name]:
                                graph[node_name].append(other_node['name'])
                                in_degree[other_node['name']] += 1
        
        # Check for cycles using DFS
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {node: WHITE for node in graph}
        
        def has_cycle(node):
            if color[node] == GRAY:
                return True  # Back edge found - cycle detected
            if color[node] == BLACK:
                return False  # Already processed
            
            color[node] = GRAY
            for neighbor in graph[node]:
                if has_cycle(neighbor):
                    return True
            color[node] = BLACK
            return False
        
        # Check for cycles starting from each node
        for node in graph:
            if color[node] == WHITE:
                if has_cycle(node):
                    issues.append(f"Cycle detected in workflow graph involving node: {node}")
        
        # Check for unreachable nodes (nodes with no incoming edges except sources)
        sources = [node['name'] for node in nodes if node['type'] == 'stream-source']
        unreachable = []
        
        for node in graph:
            if node not in sources and in_degree[node] == 0:
                unreachable.append(node)
        
        if unreachable:
            issues.append(f"Unreachable nodes detected: {unreachable}")
        
        # Check for nodes with no outgoing edges (sinks should be the only ones)
        sinks = [node['name'] for node in nodes if node['type'] == 'stream-sink']
        dead_ends = []
        
        for node in graph:
            if len(graph[node]) == 0 and node not in sinks:
                dead_ends.append(node)
        
        if dead_ends:
            issues.append(f"Nodes with no outgoing edges (potential dead ends): {dead_ends}")
        
        return issues
    
    def validate_permissions(self) -> List[str]:
        """Validate that permissions follow DAG principle - agents can only read from inputs and write to outputs"""
        issues = []
        
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        permissions = self.workflow_data['workflow'].get('permissions', [])
        
        # Build a mapping of node names to their expected inputs and outputs
        node_io = {}
        for node in nodes:
            node_name = node['name']
            node_type = node['type']
            
            # Determine expected inputs and outputs based on node type
            inputs = []
            outputs = []
            
            if node_type == 'stream-source':
                inputs = []  # Sources have no inputs
                outputs = [node.get('output', '')]
            elif node_type == 'compute':
                inputs = node.get('inputs', [])
                outputs = [node.get('output', '')]
            elif node_type == 'condition':
                inputs = [node.get('input', '')]
                outputs = []  # Condition nodes route to other nodes, not streams
            elif node_type == 'merge':
                inputs = node.get('inputs', [])
                outputs = [node.get('output', '')]
            elif node_type == 'split':
                inputs = [node.get('input', '')]
                outputs = [rule.get('target', '') for rule in node.get('rules', [])]
            elif node_type == 'stream-sink':
                inputs = node.get('inputs', [])
                outputs = []  # Sinks have no outputs
            
            node_io[node_name] = {
                'inputs': inputs,
                'outputs': outputs,
                'type': node_type
            }
        
        # Validate each permission entry
        for perm in permissions:
            principal = perm.get('principal', '')
            streams = perm.get('streams', {})
            read_streams = streams.get('read', [])
            write_streams = streams.get('write', [])
            
            # Find the node this principal belongs to
            node_name = None
            for node in nodes:
                if node.get('did') == principal:
                    node_name = node['name']
                    break
            
            if not node_name:
                issues.append(f"Permission principal {principal} not found in workflow nodes")
                continue
            
            node_info = node_io.get(node_name)
            if not node_info:
                continue
            
            # Validate read permissions - should only read from declared inputs
            expected_inputs = set(node_info['inputs'])
            actual_reads = set(read_streams)
            
            # Check for unauthorized reads
            unauthorized_reads = actual_reads - expected_inputs
            if unauthorized_reads:
                issues.append(f"Node {node_name} has unauthorized read access to: {unauthorized_reads}")
            
            # Check for missing reads (nodes should read from all their inputs)
            missing_reads = expected_inputs - actual_reads
            if missing_reads:
                issues.append(f"Node {node_name} missing read permissions for inputs: {missing_reads}")
            
            # Validate write permissions - should only write to declared outputs
            expected_outputs = set(node_info['outputs'])
            actual_writes = set(write_streams)
            
            # Check for unauthorized writes
            unauthorized_writes = actual_writes - expected_outputs
            if unauthorized_writes:
                issues.append(f"Node {node_name} has unauthorized write access to: {unauthorized_writes}")
            
            # Check for missing writes (nodes should write to all their outputs)
            # Exception: split operators route to nodes, not streams, so they don't need write permissions
            if node_info['type'] != 'split':
                missing_writes = expected_outputs - actual_writes
                if missing_writes:
                    issues.append(f"Node {node_name} missing write permissions for outputs: {missing_writes}")
            
            # Special validation for condition nodes
            if node_info['type'] == 'condition':
                # Condition nodes should not have write permissions to streams
                if actual_writes:
                    issues.append(f"Condition node {node_name} should not have write permissions to streams")
            
            # Special validation for sink nodes
            if node_info['type'] == 'stream-sink':
                # Sink nodes should not have write permissions
                if actual_writes:
                    issues.append(f"Sink node {node_name} should not have write permissions")
        
        # Validate that all streams have proper read/write permissions
        all_streams = set()
        for node in nodes:
            if 'inputs' in node:
                all_streams.update(node['inputs'])
            if 'output' in node:
                all_streams.add(node['output'])
            if 'outputs' in node:
                all_streams.update(node['outputs'])
        
        # Check that each stream has exactly one writer
        stream_writers = {}
        for perm in permissions:
            write_streams = perm.get('streams', {}).get('write', [])
            for stream in write_streams:
                if stream in stream_writers:
                    issues.append(f"Stream {stream} has multiple writers: {stream_writers[stream]} and {perm.get('principal', 'unknown')}")
                else:
                    stream_writers[stream] = perm.get('principal', 'unknown')
        
        # Check that each stream has at least one reader (except source outputs)
        stream_readers = {}
        for perm in permissions:
            read_streams = perm.get('streams', {}).get('read', [])
            for stream in read_streams:
                if stream not in stream_readers:
                    stream_readers[stream] = []
                stream_readers[stream].append(perm.get('principal', 'unknown'))
        
        # Validate that internal streams have readers
        for stream in all_streams:
            if stream.endswith('.out') and not stream.startswith('streams.droq.local.public.source.'):
                if stream not in stream_readers:
                    issues.append(f"Internal stream {stream} has no readers")
        
        return issues
    
    def validate_operators(self) -> List[str]:
        """Validate operator-specific configurations"""
        issues = []
        
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        
        for node in nodes:
            node_name = node['name']
            node_type = node['type']
            
            # Validate condition operators
            if node_type == 'condition':
                issues.extend(self._validate_condition_operator(node))
            
            # Validate merge operators
            elif node_type == 'merge':
                issues.extend(self._validate_merge_operator(node))
            
            # Validate split operators
            elif node_type == 'split':
                issues.extend(self._validate_split_operator(node))
        
        return issues
    
    def _validate_condition_operator(self, node: Dict[str, Any]) -> List[str]:
        """Validate condition operator configuration"""
        issues = []
        node_name = node['name']
        
        # Check required fields
        required_fields = ['expression', 'true_target', 'false_target']
        for field in required_fields:
            if field not in node:
                issues.append(f"Condition operator {node_name} missing required field: {field}")
        
        # Validate expression is not empty
        if 'expression' in node and not node['expression'].strip():
            issues.append(f"Condition operator {node_name} has empty expression")
        
        # Validate targets are valid node names
        if 'true_target' in node and 'false_target' in node:
            all_nodes = [n['name'] for n in self.workflow_data['workflow']['nodes']]
            if node['true_target'] not in all_nodes:
                issues.append(f"Condition operator {node_name} true_target '{node['true_target']}' not found in workflow")
            if node['false_target'] not in all_nodes:
                issues.append(f"Condition operator {node_name} false_target '{node['false_target']}' not found in workflow")
        
        # Validate input stream exists
        if 'input' in node:
            input_stream = node['input']
            all_streams = set()
            for n in self.workflow_data['workflow']['nodes']:
                if 'output' in n:
                    all_streams.add(n['output'])
                if 'outputs' in n:
                    all_streams.update(n['outputs'])
            
            if input_stream not in all_streams:
                issues.append(f"Condition operator {node_name} input stream '{input_stream}' not found in workflow")
        
        return issues
    
    def _validate_merge_operator(self, node: Dict[str, Any]) -> List[str]:
        """Validate merge operator configuration"""
        issues = []
        node_name = node['name']
        
        # Check required fields
        required_fields = ['inputs', 'output']
        for field in required_fields:
            if field not in node:
                issues.append(f"Merge operator {node_name} missing required field: {field}")
        
        # Validate inputs is a list with at least 2 items
        if 'inputs' in node:
            if not isinstance(node['inputs'], list):
                issues.append(f"Merge operator {node_name} inputs must be a list")
            elif len(node['inputs']) < 2:
                issues.append(f"Merge operator {node_name} must have at least 2 inputs")
        
        # Validate merge strategy if specified
        if 'merge_strategy' in node:
            valid_strategies = ['wait_all', 'wait_any', 'immediate']
            if node['merge_strategy'] not in valid_strategies:
                issues.append(f"Merge operator {node_name} invalid merge_strategy: {node['merge_strategy']}")
        
        # Validate timeout if specified
        if 'timeout_ms' in node:
            try:
                timeout = int(node['timeout_ms'])
                if timeout <= 0:
                    issues.append(f"Merge operator {node_name} timeout_ms must be positive")
            except (ValueError, TypeError):
                issues.append(f"Merge operator {node_name} timeout_ms must be a number")
        
        return issues
    
    def _validate_split_operator(self, node: Dict[str, Any]) -> List[str]:
        """Validate split operator configuration"""
        issues = []
        node_name = node['name']
        
        # Check required fields
        required_fields = ['input', 'rules']
        for field in required_fields:
            if field not in node:
                issues.append(f"Split operator {node_name} missing required field: {field}")
        
        # Validate rules is a list with at least 1 rule
        if 'rules' in node:
            if not isinstance(node['rules'], list):
                issues.append(f"Split operator {node_name} rules must be a list")
            elif len(node['rules']) == 0:
                issues.append(f"Split operator {node_name} must have at least 1 rule")
            else:
                # Validate each rule
                for i, rule in enumerate(node['rules']):
                    if not isinstance(rule, dict):
                        issues.append(f"Split operator {node_name} rule {i+1} must be a dictionary")
                        continue
                    
                    # Check rule has required fields
                    if 'condition' not in rule:
                        issues.append(f"Split operator {node_name} rule {i+1} missing condition")
                    if 'target' not in rule:
                        issues.append(f"Split operator {node_name} rule {i+1} missing target")
                    
                    # Validate condition is not empty
                    if 'condition' in rule and not rule['condition'].strip():
                        issues.append(f"Split operator {node_name} rule {i+1} has empty condition")
        
        # Validate input stream exists
        if 'input' in node:
            input_stream = node['input']
            all_streams = set()
            for n in self.workflow_data['workflow']['nodes']:
                if 'output' in n:
                    all_streams.add(n['output'])
                if 'outputs' in n:
                    all_streams.update(n['outputs'])
            
            if input_stream not in all_streams:
                issues.append(f"Split operator {node_name} input stream '{input_stream}' not found in workflow")
        
        return issues
    
    def validate_workflow_namespace(self) -> List[str]:
        """Validate workflow-specific stream namespace"""
        issues = []
        
        if not self.workflow_data:
            self.load_workflow()
        
        workflow_name = self.workflow_data['workflow']['name']
        expected_namespace = f"streams.droq.{workflow_name}"
        
        # Check if workflow has a namespace defined
        if 'streams' in self.workflow_data['workflow']:
            streams_config = self.workflow_data['workflow']['streams']
            if 'namespace' in streams_config:
                namespace = streams_config['namespace']
                if namespace != expected_namespace:
                    issues.append(f"Workflow namespace mismatch: expected '{expected_namespace}', got '{namespace}'")
            else:
                issues.append(f"Workflow missing namespace specification. Expected: '{expected_namespace}'")
        
        # Validate all streams use the correct namespace
        nodes = self.workflow_data['workflow']['nodes']
        for node in nodes:
            node_name = node['name']
            
            # Check output streams
            if 'output' in node:
                stream = node['output']
                if not stream.startswith(expected_namespace):
                    issues.append(f"Node {node_name} output stream '{stream}' not in workflow namespace '{expected_namespace}'")
            
            if 'outputs' in node:
                for stream in node['outputs']:
                    if not stream.startswith(expected_namespace):
                        issues.append(f"Node {node_name} output stream '{stream}' not in workflow namespace '{expected_namespace}'")
            
            # Check input streams
            if 'inputs' in node:
                for stream in node['inputs']:
                    if not stream.startswith(expected_namespace):
                        issues.append(f"Node {node_name} input stream '{stream}' not in workflow namespace '{expected_namespace}'")
            
            if 'input' in node:
                stream = node['input']
                if not stream.startswith(expected_namespace):
                    issues.append(f"Node {node_name} input stream '{stream}' not in workflow namespace '{expected_namespace}'")
        
        return issues
    
    def get_workflow_namespace(self) -> str:
        """Get the workflow-specific stream namespace"""
        if not self.workflow_data:
            self.load_workflow()
        
        workflow_name = self.workflow_data['workflow']['name']
        return f"streams.droq.{workflow_name}"
    
    def get_topological_sort(self) -> List[str]:
        """Get the topological sort of the workflow nodes (execution order)"""
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        
        # Build adjacency list and in-degree count
        graph = {}
        in_degree = {}
        
        # Initialize
        for node in nodes:
            node_name = node['name']
            graph[node_name] = []
            in_degree[node_name] = 0
        
        # Build edges
        for node in nodes:
            node_name = node['name']
            node_type = node['type']
            
            # Find outputs for this node
            outputs = []
            if node_type == 'stream-source':
                outputs = [node.get('output', '')]
            elif node_type == 'compute':
                outputs = [node.get('output', '')]
            elif node_type == 'merge':
                outputs = [node.get('output', '')]
            elif node_type == 'split':
                outputs = [rule.get('target', '') for rule in node.get('rules', [])]
            elif node_type == 'condition':
                if 'true_target' in node:
                    outputs.append(node['true_target'])
                if 'false_target' in node:
                    outputs.append(node['false_target'])
            
            # Find nodes that consume these outputs
            for output in outputs:
                if not output:
                    continue
                
                # Check if output is a direct node reference (for condition nodes)
                if output in [n['name'] for n in nodes]:
                    # Direct node reference - add edge
                    if output not in graph[node_name]:
                        graph[node_name].append(output)
                        in_degree[output] += 1
                else:
                    # Stream reference - find nodes that consume this stream
                    for other_node in nodes:
                        if other_node['name'] == node_name:
                            continue
                        
                        other_inputs = other_node.get('inputs', [])
                        other_input = other_node.get('input', '')  # Single input for condition nodes
                        if output in other_inputs or output == other_input:
                            if other_node['name'] not in graph[node_name]:
                                graph[node_name].append(other_node['name'])
                                in_degree[other_node['name']] += 1
        
        # Kahn's algorithm for topological sort
        queue = []
        result = []
        
        # Add all nodes with no incoming edges to queue
        for node in graph:
            if in_degree[node] == 0:
                queue.append(node)
        
        while queue:
            current = queue.pop(0)
            result.append(current)
            
            # Remove current node and update in-degrees
            for neighbor in graph[current]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
        
        # Check if all nodes were processed (no cycles)
        if len(result) != len(graph):
            raise ValueError("Workflow contains cycles - cannot perform topological sort")
        
        return result
    
    def generate_workflow_summary(self) -> Dict[str, Any]:
        """Generate a summary of the workflow with proper node categorization"""
        if not self.workflow_data:
            self.load_workflow()
        
        nodes = self.workflow_data['workflow']['nodes']
        
        summary = {
            "workflow_name": self.workflow_data['workflow']['name'],
            "version": self.workflow_data['workflow']['version'],
            "total_nodes": len(nodes),
            "node_types": {},
            "sources": [],
            "agents": [],
            "operators": [],
            "sinks": [],
            "streams": {
                "total": 0,
                "by_type": {}
            }
        }
        
        # Categorize nodes by type
        for node in nodes:
            node_type = node['type']
            summary['node_types'][node_type] = summary['node_types'].get(node_type, 0) + 1
            
            node_info = {
                'name': node['name'],
                'type': node_type,
                'did': node['did'],
                'source_path': node.get('source_code', {}).get('path', 'N/A')
            }
            
            # Categorize nodes
            if node_type == 'stream-source':
                summary['sources'].append(node_info)
            elif node_type == 'compute':
                summary['agents'].append(node_info)
            elif node_type in ['condition', 'merge', 'split']:
                summary['operators'].append(node_info)
            elif node_type == 'stream-sink':
                summary['sinks'].append(node_info)
        
        # Count streams
        for stream_list in self.workflow_data['workflow']['streams'].values():
            if isinstance(stream_list, list):
                summary['streams']['total'] += len(stream_list)
                for stream in stream_list:
                    stream_info = self.parse_stream_name(stream)
                    stream_type = stream_info.type
                    summary['streams']['by_type'][stream_type] = summary['streams']['by_type'].get(stream_type, 0) + 1
        
        return summary
    


def main():
    """Example usage of the Agent SDK"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Initialize Engine
    engine = WorkflowEngine("flow.yml")
    
    # Load workflow
    engine.load_workflow()
    
    # Validate workflow
    issues = engine.validate_workflow()
    if issues:
        print("Workflow validation issues:")
        for issue in issues:
            print(f"  - {issue}")
    else:
        print("✅ Workflow validation passed")
    
    # Generate summary
    summary = engine.generate_workflow_summary()
    print(f"\n📊 Workflow Summary:")
    print(f"  Name: {summary['workflow_name']}")
    print(f"  Version: {summary['version']}")
    print(f"  Total Nodes: {summary['total_nodes']}")
    print(f"  Node Types: {summary['node_types']}")
    print(f"  Total Streams: {summary['streams']['total']}")
    print(f"  Stream Types: {summary['streams']['by_type']}")
    
    # Process all agents
    print(f"\n🔄 Processing agents...")
    results = engine.process_all_agents()
    
    print(f"\n📋 Agent Processing Results:")
    for agent_name, success in results.items():
        status = "✅" if success else "❌"
        print(f"  {status} {agent_name}")


if __name__ == "__main__":
    main()
