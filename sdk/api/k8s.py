#!/usr/bin/env python3
"""
Kubernetes-backed implementation of HealthClient.

Queries Kubernetes API to get pod health status using the Kubernetes Python client library.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

try:
    from kubernetes import client, config
    from kubernetes.client.rest import ApiException
    KUBERNETES_AVAILABLE = True
except ImportError:
    KUBERNETES_AVAILABLE = False
    client = None
    config = None
    ApiException = Exception

from .interfaces import HealthClient, PodHealth, AgentHealth


def _load_kube_config(kubeconfig: Optional[str] = None):
    """Load Kubernetes configuration.
    
    Tries multiple strategies:
    1. In-cluster config (if running inside K8s)
    2. kubeconfig file (from env var or parameter)
    3. Default kubeconfig location (~/.kube/config)
    
    If running in Docker, replaces localhost addresses with host.docker.internal.
    """
    if not KUBERNETES_AVAILABLE:
        raise RuntimeError("kubernetes Python library not available. Install with: pip install kubernetes")
    
    # Check if we're in a Kubernetes pod (has service account token)
    in_cluster_token = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    if os.path.exists(in_cluster_token):
        try:
            config.load_incluster_config()
            return
        except config.ConfigException:
            pass
    
    # Detect if running in Docker
    is_docker = (
        os.path.exists("/.dockerenv") or
        os.path.exists("/proc/self/cgroup") and "docker" in open("/proc/self/cgroup", "r").read()
    )
    
    # Fall back to kubeconfig file
    kubeconfig_path = kubeconfig or os.getenv("KUBECONFIG")
    
    # Try multiple common locations
    possible_paths = []
    if kubeconfig_path and os.path.exists(kubeconfig_path):
        possible_paths.append(kubeconfig_path)
    else:
        # Try common locations
        possible_paths.extend([
            os.path.expanduser("~/.kube/config"),
            "/home/user/.kube/config",  # Docker container user
        ])
    
    for path in possible_paths:
        if path and os.path.exists(path):
            try:
                config.load_kube_config(config_file=path)
                # If running in Docker, fix localhost addresses
                if is_docker:
                    _fix_docker_kubeconfig()
                return
            except Exception:
                continue
    
    # Last resort: try default (will use environment or default paths)
    try:
        config.load_kube_config()
        # If running in Docker, fix localhost addresses
        if is_docker:
            _fix_docker_kubeconfig()
    except Exception as e:
        raise RuntimeError(f"Could not load Kubernetes config. Tried: {possible_paths}. Error: {e}")


def _fix_docker_kubeconfig():
    """Replace localhost addresses with host.docker.internal in kubeconfig.
    
    Also disables SSL verification when using host.docker.internal because
    the certificate won't match the hostname (cert is for localhost/127.0.0.1).
    """
    try:
        # Get the current configuration
        configuration = client.Configuration.get_default_copy()
        
        # Replace localhost/127.0.0.1 with host.docker.internal in host
        if configuration.host:
            original_host = configuration.host
            # Replace https://127.0.0.1:port with https://host.docker.internal:port
            if "127.0.0.1" in original_host or "localhost" in original_host:
                new_host = original_host.replace("127.0.0.1", "host.docker.internal")
                new_host = new_host.replace("localhost", "host.docker.internal")
                configuration.host = new_host
                # Disable SSL verification when using host.docker.internal
                # (certificate is for localhost, not host.docker.internal)
                configuration.verify_ssl = False
                configuration.ssl_ca_cert = None
                # Apply the updated configuration
                client.Configuration.set_default(configuration)
    except Exception as e:
        # If fixing fails, continue anyway - might work with original config
        pass


def _parse_pod_age(creation_timestamp: Optional[str]) -> Optional[float]:
    """Parse Kubernetes timestamp and return age in seconds."""
    if not creation_timestamp:
        return None
    try:
        # Kubernetes timestamps are RFC3339
        dt = datetime.fromisoformat(creation_timestamp.replace('Z', '+00:00'))
        now = datetime.now(timezone.utc)
        age = (now - dt).total_seconds()
        return age
    except Exception:
        return None


def _extract_agent_name_from_pod(pod_name: str) -> str:
    """Extract agent name from pod name (e.g., droq-condition-xxx -> condition).
    
    Handles:
    - droq-condition-5d6f4d475-vt2wc -> condition
    - droq-workflow-orchestrator-9d7667497-n6b4d -> workflow-orchestrator
    - droq-stream-source-1-649f8cdc67-42rft -> stream-source-1
    """
    if not pod_name.startswith("droq-"):
        return pod_name
    
    base = pod_name.replace("droq-", "", 1)
    # Remove deployment and pod hashes (typically 2 trailing parts)
    parts = base.split("-")
    if len(parts) >= 3:
        # Check if last 2 parts look like hashes (deployment hash + pod hash)
        last_part = parts[-1]
        second_last = parts[-2]
        # Deployment hash: 8-10 alphanumeric chars, pod hash: 5 alphanumeric chars
        if (len(last_part) == 5 and last_part.isalnum() and 
            len(second_last) >= 8 and len(second_last) <= 10 and second_last.isalnum()):
            return "-".join(parts[:-2])
    # Fallback: remove last part if it looks like a hash
    if len(parts) > 1:
        last = parts[-1]
        if len(last) >= 5 and last.isalnum():
            return "-".join(parts[:-1])
    return base


class K8sHealthClient(HealthClient):
    """Kubernetes-backed health client that queries pod status using Kubernetes API."""
    
    def __init__(self, namespace: str = "droq-workflow", kubeconfig: Optional[str] = None):
        self.namespace = namespace
        self.kubeconfig = kubeconfig
        
        if not KUBERNETES_AVAILABLE:
            raise RuntimeError("kubernetes Python library not available. Install with: pip install kubernetes")
        
        # Load Kubernetes config
        try:
            _load_kube_config(kubeconfig)
        except Exception as e:
            # If config loading fails, we'll try to initialize anyway
            # The API calls will fail with a clear error if needed
            pass
        
        # Initialize Kubernetes API client
        self.core_v1 = client.CoreV1Api()
    
    def list_agents(self, user_id: str, workflow_name: str) -> List[str]:
        """List all agents by querying pods with workflow label.
        
        Filters to only workflow-specific pods using the droq.workflows/name label.
        """
        all_pod_items = []
        
        try:
            # Get pods with workflow label (more precise)
            labeled_pods = self.core_v1.list_namespaced_pod(
                namespace=self.namespace,
                label_selector=f"droq.workflows/name={workflow_name}"
            )
            if labeled_pods.items:
                # Convert V1Pod objects to dict-like structure for compatibility
                for pod in labeled_pods.items:
                    pod_dict = {
                        "metadata": {
                            "name": pod.metadata.name,
                            "labels": pod.metadata.labels or {},
                            "creationTimestamp": pod.metadata.creation_timestamp.isoformat() if pod.metadata.creation_timestamp else None
                        }
                    }
                    all_pod_items.append(pod_dict)
        except ApiException as e:
            # If API call fails, continue with empty list
            pass
        
        try:
            # Also get orchestrator pods (they might not have the label)
            orchestrator_pods = self.core_v1.list_namespaced_pod(
                namespace=self.namespace,
                label_selector="app=droq-workflow-orchestrator"
            )
            if orchestrator_pods.items:
                # Add orchestrator pods that aren't already in the list
                existing_names = {item.get("metadata", {}).get("name") for item in all_pod_items}
                for pod in orchestrator_pods.items:
                    pod_name = pod.metadata.name
                    if pod_name and pod_name not in existing_names:
                        pod_dict = {
                            "metadata": {
                                "name": pod.metadata.name,
                                "labels": pod.metadata.labels or {},
                                "creationTimestamp": pod.metadata.creation_timestamp.isoformat() if pod.metadata.creation_timestamp else None
                            }
                        }
                        all_pod_items.append(pod_dict)
        except ApiException:
            pass
        
        if not all_pod_items:
            return []
        
        # Known infrastructure components to exclude
        infrastructure_pods = {
            "nats-server", "redis", "zipkin", "grafana", "loki", 
            "dapr-dashboard", "alloy", "stream-init"
        }
        
        agents: set[str] = set()
        for item in all_pod_items:
            metadata = item.get("metadata", {})
            pod_name = metadata.get("name", "")
            
            # Skip infrastructure pods
            if any(infra in pod_name for infra in infrastructure_pods):
                continue
            
            if pod_name.startswith("droq-"):
                agent_name = _extract_agent_name_from_pod(pod_name)
                
                if not agent_name or agent_name in infrastructure_pods:
                    continue
                
                # Check if this pod belongs to the workflow (if label is available)
                labels = metadata.get("labels", {})
                workflow_label = labels.get("droq.workflows/name")
                
                # Special cases:
                # 1. workflow-orchestrator: always include (it's workflow-specific by nature)
                # 2. Pods with matching workflow label: include
                # 3. If no label but no workflow_name provided: include (backwards compatibility)
                
                if agent_name == "workflow-orchestrator":
                    # Orchestrator is always workflow-specific
                    agents.add(agent_name)
                elif workflow_name:
                    # We have a workflow_name - check label
                    if workflow_label == workflow_name:
                        # Has matching label - include
                        agents.add(agent_name)
                    # If no label, skip (to avoid infrastructure)
                else:
                    # No workflow_name filter - include all droq-* pods (except infrastructure)
                    agents.add(agent_name)
        
        return sorted(list(agents))
    
    def get_pod_health(self, user_id: str, workflow_name: str, agent_name: str) -> List[PodHealth]:
        """Get health status for all pods belonging to an agent."""
        pods_data_items = []
        
        try:
            # Query pods matching the agent name pattern
            pods = self.core_v1.list_namespaced_pod(
                namespace=self.namespace,
                label_selector=f"app=droq-{agent_name}"
            )
            if pods.items:
                pods_data_items = pods.items
        except ApiException:
            pass
        
        if not pods_data_items:
            # Fallback: try to find pods by name pattern
            try:
                all_pods = self.core_v1.list_namespaced_pod(namespace=self.namespace)
                pods_data_items = [
                    pod for pod in all_pods.items
                    if pod.metadata.name.startswith(f"droq-{agent_name}")
                ]
            except ApiException:
                pass
        
        if not pods_data_items:
            return []
        
        pod_healths: List[PodHealth] = []
        
        for pod in pods_data_items:
            metadata = pod.metadata
            status = pod.status
            spec = pod.spec
            
            pod_name = metadata.name
            phase = status.phase or "Unknown"
            creation_time = metadata.creation_timestamp.isoformat() if metadata.creation_timestamp else None
            
            # Get container statuses
            container_statuses = status.container_statuses or []
            total_containers = len(container_statuses)
            ready_containers = sum(
                1 for cs in container_statuses
                if cs.ready
            )
            ready = ready_containers == total_containers and total_containers > 0
            
            # Count restarts
            restarts = sum(
                cs.restart_count or 0
                for cs in container_statuses
            )
            
            # Parse conditions
            conditions = {}
            for cond in status.conditions or []:
                cond_type = cond.type
                cond_status = cond.status
                conditions[cond_type] = cond_status
            
            # Calculate age
            age_seconds = _parse_pod_age(creation_time)
            
            # Extract container status details
            container_details = []
            for cs in container_statuses:
                container_details.append({
                    "name": cs.name,
                    "ready": cs.ready,
                    "restart_count": cs.restart_count or 0,
                    "state": {
                        "running": cs.state.running.__dict__ if cs.state.running else None,
                        "waiting": cs.state.waiting.__dict__ if cs.state.waiting else None,
                        "terminated": cs.state.terminated.__dict__ if cs.state.terminated else None,
                    } if cs.state else {},
                })
            
            pod_health = PodHealth(
                pod_name=pod_name,
                agent_name=agent_name,
                namespace=self.namespace,
                phase=phase,
                ready=ready,
                ready_containers=ready_containers,
                total_containers=total_containers,
                restarts=restarts,
                age_seconds=age_seconds,
                conditions=conditions if conditions else None,
                container_statuses=container_details if container_details else None
            )
            
            pod_healths.append(pod_health)
        
        return pod_healths
    
    def get_agent_health(self, user_id: str, workflow_name: str, agent_name: str) -> AgentHealth:
        """Get aggregated health status for an agent."""
        pods = self.get_pod_health(user_id, workflow_name, agent_name)
        
        if not pods:
            return AgentHealth(
                agent_name=agent_name,
                pods=[],
                overall_status="unknown"
            )
        
        # Determine overall status
        all_ready = all(p.ready for p in pods)
        all_running = all(p.phase == "Running" for p in pods)
        
        if all_ready and all_running:
            status = "healthy"
        elif all_running and any(p.ready for p in pods):
            status = "degraded"
        else:
            status = "unhealthy"
        
        return AgentHealth(
            agent_name=agent_name,
            pods=pods,
            overall_status=status
        )
    
    def get_workflow_health(self, user_id: str, workflow_name: str) -> Dict[str, AgentHealth]:
        """Get health status for all agents in the workflow."""
        agents = self.list_agents(user_id, workflow_name)
        workflow_health: Dict[str, AgentHealth] = {}
        
        for agent_name in agents:
            workflow_health[agent_name] = self.get_agent_health(user_id, workflow_name, agent_name)
        
        return workflow_health
