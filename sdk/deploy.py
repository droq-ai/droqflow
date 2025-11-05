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
from .models import DeploymentResult, DeploymentStatus, ProgressCallback


class DroqWorkflowDeployer:
    """Programmatic deployer for Droq workflows"""
    
    def __init__(self, artifacts_dir: Optional[Path] = None, namespace: Optional[str] = None, kubeconfig: Optional[str] = None):
        """Initialize deployer with artifacts directory or namespace.
        
        Args:
            artifacts_dir: Path to artifacts directory (contains k8s/ subdirectory). Required for deploy(). Optional for stop/start/clean.
            namespace: Kubernetes namespace. Required if artifacts_dir is not provided. Optional if artifacts_dir is provided (will be read from namespace.yaml).
            kubeconfig: Optional path to kubeconfig file
        
        Note:
            Either artifacts_dir or namespace must be provided.
            - For deploy(): artifacts_dir is required
            - For stop/start/clean/get_status(): Either artifacts_dir or namespace is sufficient
        """
        if not artifacts_dir and not namespace:
            raise DeploymentError(
                "Either artifacts_dir or namespace must be provided",
                context={}
            )
        
        self.artifacts_dir = Path(artifacts_dir) if artifacts_dir else None
        self.k8s_dir = self.artifacts_dir / "k8s" if self.artifacts_dir else None
        self._namespace = namespace
        
        # Only require k8s_dir if artifacts_dir is provided (needed for deploy)
        if self.artifacts_dir and not self.k8s_dir.exists():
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
    
    def _get_namespace(self, namespace: Optional[str] = None) -> str:
        """Get namespace from parameter, instance variable, or namespace.yaml file.
        
        Args:
            namespace: Optional namespace parameter (takes precedence)
            
        Returns:
            Namespace string
            
        Raises:
            DeploymentError: If namespace cannot be determined
        """
        if namespace:
            return namespace
        
        if self._namespace:
            return self._namespace
        
        # Try to read from namespace.yaml
        if self.k8s_dir:
            ns_manifest = self.k8s_dir / "namespace.yaml"
            if ns_manifest.exists():
                with open(ns_manifest, 'r') as f:
                    ns_data = yaml.safe_load(f)
                    return ns_data.get('metadata', {}).get('name', 'droq-workflow')
        
        raise DeploymentError(
            "Namespace not provided and cannot be determined from artifacts_dir",
            context={"artifacts_dir": str(self.artifacts_dir) if self.artifacts_dir else None}
        )
    
    def deploy(self, on_progress: Optional[ProgressCallback] = None) -> DeploymentResult:
        """Deploy workflow manifests to Kubernetes.
        
        Args:
            on_progress: Optional callback for progress updates (progress: float, stage: str)
        
        Returns:
            DeploymentResult with deployment status and results
            
        Raises:
            DeploymentError: If deployment fails or artifacts_dir is not set
        """
        if not self.artifacts_dir or not self.k8s_dir:
            raise DeploymentError(
                "artifacts_dir is required for deploy(). Initialize DroqWorkflowDeployer with artifacts_dir.",
                context={}
            )
        
        applied = []
        failed = []
        errors = []
        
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
            
            total_manifests = len(manifest_files)
            
            for idx, manifest_file in enumerate(manifest_files):
                if on_progress:
                    progress = idx / total_manifests
                    on_progress(progress, f"Applying {manifest_file}...")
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
                            error_info = {
                                "manifest": manifest_file,
                                "resource": f"{kind}/{name}",
                                "error_type": "api_exception",
                                "message": e.reason,
                                "details": {
                                    "status": e.status,
                                    "body": e.body
                                }
                            }
                            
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
                                    error_info["message"] = f"Update failed: {e2.reason}"
                                    error_info["details"]["update_status"] = e2.status
                                    failed.append(f"{manifest_file}/{kind}/{name}")
                                    errors.append(error_info)
                            else:
                                failed.append(f"{manifest_file}/{kind}/{name}")
                                errors.append(error_info)
                except ApiException as e:
                    failed.append(manifest_file)
                    errors.append({
                        "manifest": manifest_file,
                        "error_type": "api_exception",
                        "message": e.reason,
                        "details": {"status": e.status, "body": e.body}
                    })
                except Exception as e:
                    failed.append(manifest_file)
                    errors.append({
                        "manifest": manifest_file,
                        "error_type": "exception",
                        "message": str(e),
                        "details": {}
                    })
            
            if on_progress:
                on_progress(1.0, "Deployment complete")
            
            # Extract namespace from first manifest
            namespace = "droq-workflow"
            ns_manifest = self.k8s_dir / "namespace.yaml"
            if ns_manifest.exists():
                with open(ns_manifest, 'r') as f:
                    ns_data = yaml.safe_load(f)
                    namespace = ns_data.get('metadata', {}).get('name', namespace)
            
            # Determine overall status
            if len(failed) == 0:
                status = "success"
            elif len(applied) > 0:
                status = "partial"
            else:
                status = "failed"
            
            return DeploymentResult(
                namespace=namespace,
                applied_manifests=applied,
                failed_manifests=failed,
                errors=errors,
                status=status
            )
            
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
        namespace = self._get_namespace(namespace)
        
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
    
    def stop(self, namespace: Optional[str] = None, wait_for_termination: bool = True, timeout: int = 300) -> Dict[str, Any]:
        """Stop workflow by scaling down all deployments to 0 replicas.
        
        This gracefully stops all pods by scaling down deployments before deleting the namespace.
        
        Args:
            namespace: Workflow namespace (auto-detected if not provided)
            wait_for_termination: If True, wait for all pods to terminate before returning
            timeout: Maximum time in seconds to wait for pod termination
            
        Returns:
            dict with stop status including scaled deployments and pod termination status
        """
        import time
        
        namespace = self._get_namespace(namespace)
        
        result = {
            "namespace": namespace,
            "scaled_deployments": [],
            "failed_scales": [],
            "pods_terminated": False,
            "status": "stopped"
        }
        
        try:
            # Step 1: Scale down all deployments to 0 replicas
            try:
                deployments = self.apps_v1.list_namespaced_deployment(namespace)
                for deployment in deployments.items:
                    deployment_name = deployment.metadata.name
                    # Skip infrastructure deployments (keep them running)
                    infra_deployments = ["dapr-dashboard", "grafana", "loki", "nats-server", "redis", "zipkin"]
                    if deployment_name in infra_deployments:
                        continue
                    
                    try:
                        # Scale to 0 replicas using scale API
                        scale_body = client.V1Scale(
                            spec=client.V1ScaleSpec(replicas=0)
                        )
                        self.apps_v1.patch_namespaced_deployment_scale(
                            name=deployment_name,
                            namespace=namespace,
                            body=scale_body
                        )
                        result["scaled_deployments"].append(deployment_name)
                    except ApiException as e:
                        result["failed_scales"].append({
                            "deployment": deployment_name,
                            "error": e.reason,
                            "status": e.status
                        })
            except ApiException as e:
                if e.status != 404:  # Namespace not found is OK
                    raise DeploymentError(
                        f"Failed to list deployments: {e.reason}",
                        context={"namespace": namespace},
                        details=e.body
                    ) from e
            
            # Step 2: Wait for pods to terminate if requested
            if wait_for_termination and result["scaled_deployments"]:
                start_time = time.time()
                while time.time() - start_time < timeout:
                    try:
                        pods = self.core_v1.list_namespaced_pod(namespace)
                        # Filter out infrastructure pods
                        workflow_pods = [
                            pod for pod in pods.items
                            if not any(infra in pod.metadata.name for infra in ["dapr", "grafana", "loki", "nats", "redis", "zipkin"])
                        ]
                        
                        if len(workflow_pods) == 0:
                            result["pods_terminated"] = True
                            break
                        
                        # Check if all pods are terminating
                        all_terminating = all(
                            pod.metadata.deletion_timestamp is not None
                            for pod in workflow_pods
                        )
                        if all_terminating:
                            # All pods are terminating, wait a bit more
                            time.sleep(2)
                            continue
                        
                        time.sleep(2)
                    except ApiException as e:
                        if e.status == 404:
                            # Namespace already deleted
                            result["pods_terminated"] = True
                            break
                        raise
                
                if not result["pods_terminated"]:
                    result["status"] = "timeout"
            
            return result
            
        except DeploymentError:
            raise
        except Exception as e:
            raise DeploymentError(
                f"Failed to stop workflow: {e}",
                context={"namespace": namespace},
                details=str(e)
            ) from e
    
    def start(self, namespace: Optional[str] = None, replica_count: int = 1) -> Dict[str, Any]:
        """Start workflow by scaling up all deployments to specified replica count.
        
        This scales up all workflow deployments from 0 replicas to the specified count.
        
        Args:
            namespace: Workflow namespace (auto-detected if not provided)
            replica_count: Number of replicas to scale each deployment to (default: 1)
            
        Returns:
            dict with start status including scaled deployments
        """
        namespace = self._get_namespace(namespace)
        
        result = {
            "namespace": namespace,
            "scaled_deployments": [],
            "failed_scales": [],
            "status": "started"
        }
        
        try:
            # Step 1: Scale up all deployments to replica_count
            try:
                deployments = self.apps_v1.list_namespaced_deployment(namespace)
                for deployment in deployments.items:
                    deployment_name = deployment.metadata.name
                    # Skip infrastructure deployments (they should already be running)
                    infra_deployments = ["dapr-dashboard", "grafana", "loki", "nats-server", "redis", "zipkin"]
                    if deployment_name in infra_deployments:
                        continue
                    
                    try:
                        # Scale to replica_count using scale API
                        scale_body = client.V1Scale(
                            spec=client.V1ScaleSpec(replicas=replica_count)
                        )
                        self.apps_v1.patch_namespaced_deployment_scale(
                            name=deployment_name,
                            namespace=namespace,
                            body=scale_body
                        )
                        result["scaled_deployments"].append(deployment_name)
                    except ApiException as e:
                        result["failed_scales"].append({
                            "deployment": deployment_name,
                            "error": e.reason,
                            "status": e.status
                        })
            except ApiException as e:
                if e.status == 404:
                    # Namespace not found - return error
                    raise DeploymentError(
                        f"Namespace {namespace} not found. Cannot start workflow.",
                        context={"namespace": namespace},
                        details=e.body
                    )
                raise DeploymentError(
                    f"Failed to list deployments: {e.reason}",
                    context={"namespace": namespace},
                    details=e.body
                ) from e
            
            return result
            
        except DeploymentError:
            raise
        except Exception as e:
            raise DeploymentError(
                f"Failed to start workflow: {e}",
                context={"namespace": namespace},
                details=str(e)
            ) from e
    
    def clean(self, namespace: Optional[str] = None, wait_for_deletion: bool = True, timeout: int = 300) -> Dict[str, Any]:
        """Clean up deployment (delete namespace).
        
        This will forcefully delete the namespace and all resources.
        For graceful shutdown, use stop() first.
        
        Args:
            namespace: Workflow namespace (auto-detected if not provided)
            wait_for_deletion: If True, wait for namespace to be fully deleted (default: True)
            timeout: Maximum time to wait for deletion in seconds (default: 300)
            
        Returns:
            dict with cleanup status
        """
        namespace = self._get_namespace(namespace)
        
        try:
            # Delete the namespace
            self.core_v1.delete_namespace(namespace)
            
            # Wait for namespace deletion to complete if requested
            if wait_for_deletion:
                import time
                start_time = time.time()
                while time.time() - start_time < timeout:
                    try:
                        # Try to get the namespace - if it doesn't exist, deletion is complete
                        self.core_v1.read_namespace(namespace)
                        # Namespace still exists, wait a bit
                        time.sleep(2)
                    except ApiException as e:
                        if e.status == 404:
                            # Namespace is deleted - success!
                            return {
                                "namespace": namespace,
                                "status": "deleted",
                                "waited_for_deletion": True
                            }
                        # Other error - re-raise
                        raise
                
                # Timeout - namespace might still be deleting
                return {
                    "namespace": namespace,
                    "status": "deleting",  # Still in progress
                    "waited_for_deletion": True,
                    "timeout": True
                }
            
            return {
                "namespace": namespace,
                "status": "deleted",
                "waited_for_deletion": False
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

