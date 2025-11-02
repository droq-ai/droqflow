"""
Programmatic deployment of Droq workflows using Kubernetes Python client.

Provides service-friendly methods that return structured data instead of shell output.
"""

from __future__ import annotations

import yaml
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

try:
    from kubernetes import client, config
    from kubernetes.client.rest import ApiException
    KUBERNETES_AVAILABLE = True
except ImportError:
    KUBERNETES_AVAILABLE = False
    client = None
    config = None
    ApiException = Exception

from .exceptions import DeploymentError, DroqWorkflowError
from .api.k8s import _load_kube_config


@dataclass
class DeploymentStatus:
    """Status of a deployed workflow"""
    namespace: str
    total_pods: int
    running_pods: int
    ready_pods: int
    failed_pods: List[str]
    pending_pods: List[str]
    all_ready: bool


class DroqWorkflowDeployer:
    """Programmatic deployer for Droq workflows"""
    
    def __init__(self, artifacts_dir: Path, kubeconfig: Optional[str] = None):
        """Initialize deployer with artifacts directory.
        
        Args:
            artifacts_dir: Path to artifacts directory (contains k8s/ subdirectory)
            kubeconfig: Optional path to kubeconfig file
        """
        self.artifacts_dir = Path(artifacts_dir)
        self.k8s_dir = self.artifacts_dir / "k8s"
        
        if not self.k8s_dir.exists():
            raise DeploymentError(
                f"K8s manifests directory not found: {self.k8s_dir}",
                context={"artifacts_dir": str(artifacts_dir)}
            )
        
        if not KUBERNETES_AVAILABLE:
            raise RuntimeError("kubernetes Python library not available. Install with: pip install kubernetes")
        
        # Load Kubernetes config
        try:
            _load_kube_config(kubeconfig)
        except Exception as e:
            raise DeploymentError(
                f"Failed to load Kubernetes config: {e}",
                context={"kubeconfig": kubeconfig},
                details=str(e)
            ) from e
        
        # Initialize Kubernetes API clients
        self.core_v1 = client.CoreV1Api()
        self.apps_v1 = client.AppsV1Api()
        self.rbac_v1 = client.RbacAuthorizationV1Api()
        self.custom_api = client.CustomObjectsApi() if KUBERNETES_AVAILABLE else None
    
    def deploy(self) -> Dict[str, Any]:
        """Deploy workflow manifests to Kubernetes.
        
        Returns:
            dict with keys: namespace, applied_manifests, failed_manifests
            
        Raises:
            DeploymentError: If deployment fails
        """
        applied = []
        failed = []
        
        try:
            # Apply manifests in order
            manifest_files = [
                "namespace.yaml",
                "dapr-config.yaml",
                "nats-config.yaml",
                "infrastructure.yaml",
                "metadata-configmaps.yaml",
                "source-agents.yaml",
                "compute-agents.yaml",
                "sink-agents.yaml",
                "operator-agents.yaml",
                "workflow-orchestrator.yaml",
                "dapr-components.yaml",
            ]
            
            for manifest_file in manifest_files:
                manifest_path = self.k8s_dir / manifest_file
                if not manifest_path.exists():
                    continue
                
                try:
                    with open(manifest_path, 'r') as f:
                        manifests = list(yaml.safe_load_all(f))
                    
                    for manifest in manifests:
                        if not manifest:
                            continue
                        
                        kind = manifest.get('kind', '')
                        metadata = manifest.get('metadata', {})
                        name = metadata.get('name', 'unknown')
                        namespace = metadata.get('namespace', 'default')
                        
                        # Apply based on resource type
                        try:
                            if kind == 'Namespace':
                                self.core_v1.create_namespace(body=manifest)
                            elif kind == 'ConfigMap':
                                self.core_v1.create_namespaced_config_map(namespace, body=manifest)
                            elif kind == 'Service':
                                self.core_v1.create_namespaced_service(namespace, body=manifest)
                            elif kind == 'Deployment':
                                self.apps_v1.create_namespaced_deployment(namespace, body=manifest)
                            elif kind == 'DaemonSet':
                                self.apps_v1.create_namespaced_daemon_set(namespace, body=manifest)
                            elif kind == 'ServiceAccount':
                                self.core_v1.create_namespaced_service_account(namespace, body=manifest)
                            elif kind == 'ClusterRole':
                                self.rbac_v1.create_cluster_role(body=manifest)
                            elif kind == 'ClusterRoleBinding':
                                self.rbac_v1.create_cluster_role_binding(body=manifest)
                            elif kind == 'Configuration':  # Dapr Configuration
                                # Use custom_resource API for Dapr resources
                                api_version = manifest.get('apiVersion', 'dapr.io/v1alpha1')
                                group, version = api_version.split('/')
                                self.custom_api.create_namespaced_custom_object(
                                    group=group,
                                    version=version,
                                    namespace=namespace,
                                    plural='configurations',
                                    body=manifest
                                )
                            elif kind == 'Component':  # Dapr Component
                                api_version = manifest.get('apiVersion', 'dapr.io/v1alpha1')
                                group, version = api_version.split('/')
                                self.custom_api.create_namespaced_custom_object(
                                    group=group,
                                    version=version,
                                    namespace=namespace,
                                    plural='components',
                                    body=manifest
                                )
                            else:
                                # Try generic create via utils (fallback)
                                try:
                                    from kubernetes.utils import create_from_dict
                                    create_from_dict(self.core_v1.api_client, manifest, verbose=False)
                                except:
                                    failed.append(f"{manifest_file}: Unsupported kind '{kind}'")
                                    continue
                            
                            applied.append(f"{kind}/{name}")
                        except ApiException as e:
                            if e.status == 409:  # Already exists - try update
                                try:
                                    if kind == 'Namespace':
                                        # Namespaces can't be updated easily, skip
                                        applied.append(f"{kind}/{name} (exists)")
                                        continue
                                    elif kind == 'ConfigMap':
                                        self.core_v1.replace_namespaced_config_map(name, namespace, body=manifest)
                                    elif kind == 'Service':
                                        self.core_v1.replace_namespaced_service(name, namespace, body=manifest)
                                    elif kind == 'Deployment':
                                        self.apps_v1.replace_namespaced_deployment(name, namespace, body=manifest)
                                    elif kind == 'ClusterRole':
                                        self.rbac_v1.replace_cluster_role(name, body=manifest)
                                    elif kind == 'ClusterRoleBinding':
                                        self.rbac_v1.replace_cluster_role_binding(name, body=manifest)
                                    applied.append(f"{kind}/{name} (updated)")
                                except ApiException as e2:
                                    failed.append(f"{manifest_file}/{kind}/{name}: Update failed - {e2.reason}")
                            else:
                                failed.append(f"{manifest_file}/{kind}/{name}: {e.reason} - {e.status}")
                except ApiException as e:
                    failed.append(f"{manifest_file}: {e.reason} - {e.status}")
                except Exception as e:
                    failed.append(f"{manifest_file}: {str(e)}")
            
            if failed:
                raise DeploymentError(
                    f"Failed to apply some manifests: {', '.join(failed)}",
                    context={"applied": len(applied), "failed": len(failed)},
                    details="\n".join(failed)
                )
            
            # Extract namespace from first manifest
            namespace = "droq-workflow"
            ns_manifest = self.k8s_dir / "namespace.yaml"
            if ns_manifest.exists():
                with open(ns_manifest, 'r') as f:
                    ns_data = yaml.safe_load(f)
                    namespace = ns_data.get('metadata', {}).get('name', namespace)
            
            return {
                "namespace": namespace,
                "applied_manifests": applied,
                "failed_manifests": failed,
                "status": "deployed"
            }
            
        except DroqWorkflowError:
            raise
        except Exception as e:
            raise DeploymentError(
                f"Deployment failed: {e}",
                context={"artifacts_dir": str(self.artifacts_dir)},
                details=str(e)
            ) from e
    
    def get_status(self, namespace: Optional[str] = None) -> DeploymentStatus:
        """Get deployment status for a workflow.
        
        Args:
            namespace: Workflow namespace (auto-detected if not provided)
            
        Returns:
            DeploymentStatus with pod counts and readiness
        """
        if not namespace:
            # Read namespace from namespace.yaml
            ns_manifest = self.k8s_dir / "namespace.yaml"
            if ns_manifest.exists():
                with open(ns_manifest, 'r') as f:
                    ns_data = yaml.safe_load(f)
                    namespace = ns_data.get('metadata', {}).get('name', 'droq-workflow')
            else:
                namespace = "droq-workflow"
        
        try:
            pods = self.core_v1.list_namespaced_pod(namespace)
            
            running = []
            ready = []
            failed = []
            pending = []
            
            for pod in pods.items:
                phase = pod.status.phase
                if phase == "Running":
                    running.append(pod.metadata.name)
                    # Check if all containers are ready
                    if all(c.ready for c in pod.status.container_statuses or []):
                        ready.append(pod.metadata.name)
                elif phase == "Failed":
                    failed.append(pod.metadata.name)
                elif phase == "Pending":
                    pending.append(pod.metadata.name)
            
            total = len(pods.items)
            all_ready = len(running) == total and len(ready) == total
            
            return DeploymentStatus(
                namespace=namespace,
                total_pods=total,
                running_pods=len(running),
                ready_pods=len(ready),
                failed_pods=failed,
                pending_pods=pending,
                all_ready=all_ready
            )
            
        except ApiException as e:
            raise DeploymentError(
                f"Failed to get deployment status: {e.reason}",
                context={"namespace": namespace},
                details=e.body
            ) from e
    
    def clean(self, namespace: Optional[str] = None) -> Dict[str, Any]:
        """Clean up deployment (delete namespace).
        
        Args:
            namespace: Workflow namespace (auto-detected if not provided)
            
        Returns:
            dict with cleanup status
        """
        if not namespace:
            ns_manifest = self.k8s_dir / "namespace.yaml"
            if ns_manifest.exists():
                with open(ns_manifest, 'r') as f:
                    ns_data = yaml.safe_load(f)
                    namespace = ns_data.get('metadata', {}).get('name', 'droq-workflow')
            else:
                namespace = "droq-workflow"
        
        try:
            self.core_v1.delete_namespace(namespace)
            return {
                "namespace": namespace,
                "status": "deleted"
            }
        except ApiException as e:
            if e.status == 404:
                return {
                    "namespace": namespace,
                    "status": "not_found"
                }
            raise DeploymentError(
                f"Failed to delete namespace: {e.reason}",
                context={"namespace": namespace},
                details=e.body
            ) from e

