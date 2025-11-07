"""
Programmatic deployment of Droq workflows using Kubernetes Python client.

Provides service-friendly methods that return structured data instead of shell output.
"""

from __future__ import annotations

import logging
import subprocess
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

logger = logging.getLogger(__name__)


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
    
    def _extract_workflow_name(self) -> str:
        """Extract workflow name from namespace or artifacts directory.
        
        Returns:
            Workflow name (e.g., "workflow-3" from "droq-{uuid}-workflow-3")
        """
        namespace = self._get_namespace()
        # Namespace format: droq-{uuid}-{workflow_name} where UUID has 5 parts when split by '-'
        # Pattern: droq-{uuid_part1}-{uuid_part2}-{uuid_part3}-{uuid_part4}-{uuid_part5}-{workflow_name}
        # Remove 'droq-' prefix, then skip UUID (5 parts), rest is workflow name
        if namespace.startswith("droq-"):
            parts = namespace[5:].split("-")  # Remove 'droq-' prefix
            if len(parts) > 5:  # UUID has 5 parts, workflow name is everything after
                return "-".join(parts[5:])  # Join all parts after UUID
            elif len(parts) > 0:
                # No UUID case: everything after 'droq-' is the workflow name
                return "-".join(parts)
        return "workflow"
    
    def _check_image_exists(self, image_name: str) -> bool:
        """Check if Docker image exists locally.
        
        Args:
            image_name: Full image name (e.g., "droq-flow1-orchestrator:latest")
            
        Returns:
            True if image exists, False otherwise
        """
        try:
            result = subprocess.run(
                ["docker", "image", "inspect", image_name],
                capture_output=True,
                text=True,
                timeout=5
            )
            return result.returncode == 0
        except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
            return False
    
    def _wait_for_namespace_dapr_label(self, namespace_name: str, max_wait: int = 30) -> None:
        """Wait for namespace Dapr label to be propagated and sidecar injector to be ready.
        
        This ensures that when pods are created, the Dapr mutating webhook can see
        the namespace label and inject the sidecar.
        
        Args:
            namespace_name: Name of the namespace to check
            max_wait: Maximum seconds to wait (default: 30)
        """
        import time
        
        logger.info(f"[Deploy] Waiting for namespace '{namespace_name}' Dapr label propagation...")
        
        # Wait for namespace to be Active
        for i in range(max_wait):
            try:
                ns = self.core_v1.read_namespace(name=namespace_name)
                if ns.status.phase == "Active":
                    break
            except ApiException:
                pass
            if i < max_wait - 1:
                time.sleep(1)
        
        # Verify namespace has dapr.io/enabled label
        for i in range(max_wait):
            try:
                ns = self.core_v1.read_namespace(name=namespace_name)
                labels = ns.metadata.labels or {}
                if labels.get("dapr.io/enabled") == "true":
                    logger.info(f"[Deploy] ✅ Namespace '{namespace_name}' has dapr.io/enabled label")
                    # Small additional wait to ensure webhook cache is updated
                    time.sleep(2)
                    return
            except ApiException as e:
                logger.warning(f"[Deploy] Error checking namespace label: {e}")
            
            if i < max_wait - 1:
                time.sleep(1)
        
        logger.warning(f"[Deploy] ⚠️ Namespace '{namespace_name}' dapr.io/enabled label not found after {max_wait}s, continuing anyway")
    
    def _build_orchestrator_image(self, workflow_name: str) -> bool:
        """Build orchestrator image if it doesn't exist.
        
        Args:
            workflow_name: Workflow name
            
        Returns:
            True if image exists or was built successfully, False otherwise
        """
        image_name = f"droq-{workflow_name}-orchestrator:latest"
        
        # Log image name to file if artifacts_dir exists
        if self.artifacts_dir:
            log_file = self.artifacts_dir / "deploy.log"
            try:
                with open(log_file, 'a', encoding='utf-8') as f:
                    from datetime import datetime
                    f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Building orchestrator image: {image_name}\n")
                    f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Workflow name extracted: {workflow_name}\n")
                    f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Full image name: {image_name}\n")
            except Exception as e:
                logger.debug(f"[Deploy] Could not write to deploy.log: {e}")
        
        logger.info(f"[Deploy] 🐳 Building orchestrator image {image_name} (workflow_name={workflow_name})...")
        
        # Check if image already exists
        if self._check_image_exists(image_name):
            logger.info(f"[Deploy] ✅ Orchestrator image {image_name} already exists, skipping build")
            if self.artifacts_dir:
                try:
                    with open(self.artifacts_dir / "deploy.log", 'a', encoding='utf-8') as f:
                        from datetime import datetime
                        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] ✅ Image {image_name} already exists\n")
                except Exception:
                    pass
            return True
        
        # Find repo root (artifacts_dir is typically at app/artifacts/{user}/{workflow})
        # Or at artifacts/{user}/{workflow} in standalone mode
        # Try to find docker/Dockerfile.workflow-orchestrator by going up from artifacts_dir
        repo_root = self.artifacts_dir
        dockerfile_path = None
        
        # Try multiple potential paths
        potential_paths = [
            # Go up to find repo root (app/artifacts/{user}/{workflow} -> app -> repo root)
            repo_root.parent.parent.parent / "docker" / "Dockerfile.workflow-orchestrator",
            # Or if artifacts is at root level (artifacts/{user}/{workflow} -> artifacts -> repo root)
            repo_root.parent.parent / "docker" / "Dockerfile.workflow-orchestrator",
            # Or try relative to current working directory
            Path("docker") / "Dockerfile.workflow-orchestrator",
            Path("../docker/Dockerfile.workflow-orchestrator"),
            Path("../../docker/Dockerfile.workflow-orchestrator"),
        ]
        
        for path in potential_paths:
            if path.exists():
                dockerfile_path = path
                repo_root = path.parent.parent  # docker/ -> repo root
                break
        
        if not dockerfile_path or not dockerfile_path.exists():
            logger.warning(f"[Deploy] ⚠️ Orchestrator Dockerfile not found, trying to locate from artifacts_dir: {self.artifacts_dir}")
            # Last resort: try to find it by searching
            import os
            current = self.artifacts_dir
            while current and current != current.parent:
                dockerfile_candidate = current / "docker" / "Dockerfile.workflow-orchestrator"
                if dockerfile_candidate.exists():
                    dockerfile_path = dockerfile_candidate
                    repo_root = current
                    break
                current = current.parent
            
            if not dockerfile_path or not dockerfile_path.exists():
                logger.warning(f"[Deploy] ⚠️ Orchestrator Dockerfile not found, skipping build")
                return False
        
        try:
            # Use docker buildx to ensure image is available locally
            build_cmd = [
                "docker", "buildx", "build",
                "--load",
                "-t", image_name,
                "-f", str(dockerfile_path),
                str(repo_root)
            ]
            
            logger.info(f"[Deploy] Running: {' '.join(build_cmd)}")
            
            # Log build command to file
            if self.artifacts_dir:
                try:
                    with open(self.artifacts_dir / "deploy.log", 'a', encoding='utf-8') as f:
                        from datetime import datetime
                        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Build command: {' '.join(build_cmd)}\n")
                        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Image name being built: {image_name}\n")
                        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Dockerfile path: {dockerfile_path}\n")
                        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Repo root: {repo_root}\n")
                except Exception:
                    pass
            
            result = subprocess.run(
                build_cmd,
                capture_output=True,
                text=True,
                timeout=600  # 10 minute timeout
            )
            
            if result.returncode != 0:
                logger.error(f"[Deploy] ❌ Failed to build orchestrator image: {result.stderr}")
                if self.artifacts_dir:
                    try:
                        with open(self.artifacts_dir / "deploy.log", 'a', encoding='utf-8') as f:
                            from datetime import datetime
                            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] ❌ Build failed with return code {result.returncode}\n")
                            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] Build stderr: {result.stderr[:500]}\n")
                    except Exception:
                        pass
                return False
            
            # Verify image exists after build
            if self._check_image_exists(image_name):
                logger.info(f"[Deploy] ✅ Successfully built orchestrator image {image_name}")
                if self.artifacts_dir:
                    try:
                        with open(self.artifacts_dir / "deploy.log", 'a', encoding='utf-8') as f:
                            from datetime import datetime
                            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] ✅ Successfully built and verified image: {image_name}\n")
                    except Exception:
                        pass
                return True
            else:
                logger.error(f"[Deploy] ❌ Orchestrator image {image_name} not found after build")
                if self.artifacts_dir:
                    try:
                        with open(self.artifacts_dir / "deploy.log", 'a', encoding='utf-8') as f:
                            from datetime import datetime
                            f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} - [Deploy] ❌ Image {image_name} not found after build completed\n")
                    except Exception:
                        pass
                return False
                
        except subprocess.TimeoutExpired:
            logger.error(f"[Deploy] ❌ Orchestrator image build timed out")
            return False
        except Exception as e:
            logger.error(f"[Deploy] ❌ Error building orchestrator image: {e}", exc_info=True)
            return False
    
    def _build_compute_images(self, workflow_name: str) -> None:
        """Build compute agent images if build script exists.
        
        Args:
            workflow_name: Workflow name
        """
        if not self.artifacts_dir:
            return
        
        build_script = self.artifacts_dir / "scripts" / "build.sh"
        if not build_script.exists():
            logger.debug(f"[Deploy] Build script not found at {build_script}, skipping compute image builds")
            return
        
        logger.info(f"[Deploy] 🛠️ Building agent images from {build_script}...")
        
        # Find repo root (same logic as orchestrator build)
        # The build script expects agents/ to be at repo root, not in artifacts dir
        repo_root = self.artifacts_dir
        for _ in range(4):  # artifacts/{user}/{workflow} -> artifacts/{user} -> artifacts -> app -> repo root
            if repo_root and repo_root.parent:
                repo_root = repo_root.parent
            else:
                break
        
        # Try to find agents directory to verify repo root
        agents_dir = repo_root / "agents"
        if not agents_dir.exists():
            # Try alternative: maybe artifacts is at root level
            alt_repo_root = self.artifacts_dir
            for _ in range(3):  # artifacts/{user}/{workflow} -> artifacts/{user} -> artifacts -> repo root
                if alt_repo_root and alt_repo_root.parent:
                    alt_repo_root = alt_repo_root.parent
                else:
                    break
            alt_agents_dir = alt_repo_root / "agents"
            if alt_agents_dir.exists():
                repo_root = alt_repo_root
        
        try:
            # Run build script from repo root (where agents/ directory is)
            logger.info(f"[Deploy] Running build script from repo root: {repo_root}")
            result = subprocess.run(
                ["bash", str(build_script)],
                cwd=str(repo_root),  # Run from repo root, not artifacts dir
                capture_output=True,
                text=True,
                timeout=600  # 10 minute timeout
            )
            
            if result.returncode != 0:
                logger.warning(f"[Deploy] ⚠️ Build script exited with code {result.returncode}")
                logger.warning(f"[Deploy] Build script stderr: {result.stderr[:500]}")
                logger.warning(f"[Deploy] Build script stdout: {result.stdout[:500]}")
            else:
                logger.info(f"[Deploy] ✅ Agent images built successfully")
                if result.stdout:
                    logger.debug(f"[Deploy] Build output: {result.stdout[:200]}")
        except subprocess.TimeoutExpired:
            logger.warning(f"[Deploy] ⚠️ Build script timed out")
        except Exception as e:
            logger.warning(f"[Deploy] ⚠️ Error running build script: {e}", exc_info=True)
    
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
        
        # Before deploying, ensure required Docker images exist
        if on_progress:
            on_progress(0.0, "Checking Docker images...")
        
        workflow_name = self._extract_workflow_name()
        logger.info(f"[Deploy] Extracted workflow name: {workflow_name}")
        
        # Build orchestrator image if it doesn't exist
        if not self._build_orchestrator_image(workflow_name):
            logger.warning(f"[Deploy] ⚠️ Orchestrator image build failed or skipped, deployment may fail")
        
        # Build compute agent images (this will also check and build source/sink/operator images)
        if on_progress:
            on_progress(0.1, "Building agent images...")
        self._build_compute_images(workflow_name)
        
        if on_progress:
            on_progress(0.2, "Starting Kubernetes deployment...")
        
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
                                # Wait for namespace label propagation to ensure Dapr sidecar injection works
                                namespace_name = metadata.get('name')
                                if namespace_name:
                                    self._wait_for_namespace_dapr_label(namespace_name)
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
            import time
            
            # First, check if namespace exists and its status
            try:
                ns = self.core_v1.read_namespace(namespace)
                ns_phase = ns.status.phase if ns.status else None
                logger.info(f"[Clean] Namespace {namespace} status: {ns_phase}")
                
                # If namespace is already Terminating, we need to force delete remaining resources
                if ns_phase == "Terminating":
                    logger.warning(f"[Clean] Namespace {namespace} is already Terminating, forcing cleanup...")
                    # Delete all Deployments first (this will cascade delete pods)
                    try:
                        deployments = self.apps_v1.list_namespaced_deployment(namespace)
                        for deployment in deployments.items:
                            try:
                                logger.info(f"[Clean] Force deleting deployment: {deployment.metadata.name}")
                                self.apps_v1.delete_namespaced_deployment(
                                    name=deployment.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException as dep_e:
                                if dep_e.status != 404:
                                    logger.warning(f"[Clean] Failed to delete deployment {deployment.metadata.name}: {dep_e.reason}")
                    except ApiException as list_e:
                        if list_e.status != 404:
                            logger.warning(f"[Clean] Failed to list deployments: {list_e.reason}")
                    
                    # Delete all StatefulSets
                    try:
                        statefulsets = self.apps_v1.list_namespaced_stateful_set(namespace)
                        for statefulset in statefulsets.items:
                            try:
                                logger.info(f"[Clean] Force deleting statefulset: {statefulset.metadata.name}")
                                self.apps_v1.delete_namespaced_stateful_set(
                                    name=statefulset.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException as sts_e:
                                if sts_e.status != 404:
                                    logger.warning(f"[Clean] Failed to delete statefulset {statefulset.metadata.name}: {sts_e.reason}")
                    except ApiException:
                        pass  # Ignore if can't list
                    
                    # Delete all DaemonSets
                    try:
                        daemonsets = self.apps_v1.list_namespaced_daemon_set(namespace)
                        for daemonset in daemonsets.items:
                            try:
                                logger.info(f"[Clean] Force deleting daemonset: {daemonset.metadata.name}")
                                self.apps_v1.delete_namespaced_daemon_set(
                                    name=daemonset.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException as ds_e:
                                if ds_e.status != 404:
                                    logger.warning(f"[Clean] Failed to delete daemonset {daemonset.metadata.name}: {ds_e.reason}")
                    except ApiException:
                        pass  # Ignore if can't list
                    
                    # Force delete any remaining pods directly
                    try:
                        pods = self.core_v1.list_namespaced_pod(namespace)
                        for pod in pods.items:
                            try:
                                logger.info(f"[Clean] Force deleting pod: {pod.metadata.name}")
                                self.core_v1.delete_namespaced_pod(
                                    name=pod.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,  # Force immediate deletion
                                    propagation_policy="Background"
                                )
                            except ApiException as pod_e:
                                if pod_e.status != 404:  # Ignore already deleted
                                    logger.warning(f"[Clean] Failed to delete pod {pod.metadata.name}: {pod_e.reason}")
                    except ApiException as list_e:
                        if list_e.status != 404:
                            logger.warning(f"[Clean] Failed to list pods: {list_e.reason}")
                    
                    # Remove finalizers from namespace to force deletion
                    try:
                        ns.metadata.finalizers = []
                        self.core_v1.patch_namespace(
                            name=namespace,
                            body=ns
                        )
                        logger.info(f"[Clean] Removed finalizers from namespace {namespace}")
                    except Exception as finalizer_e:
                        logger.warning(f"[Clean] Failed to remove finalizers: {finalizer_e}")
            except ApiException as e:
                if e.status == 404:
                    # Namespace doesn't exist, we're done
                    return {
                        "namespace": namespace,
                        "status": "not_found"
                    }
                # Other error reading namespace
                logger.warning(f"[Clean] Could not read namespace status: {e.reason}")
            
            # Before deleting namespace, delete all Deployments, StatefulSets, and DaemonSets
            # This ensures controllers are removed first, which will cascade delete pods
            logger.info(f"[Clean] Deleting all Deployments, StatefulSets, and DaemonSets in namespace {namespace}...")
            
            deleted_controllers = []
            
            # Delete all Deployments
            try:
                deployments = self.apps_v1.list_namespaced_deployment(namespace)
                for deployment in deployments.items:
                    try:
                        logger.info(f"[Clean] Deleting deployment: {deployment.metadata.name}")
                        # Remove finalizers first to ensure deletion
                        if deployment.metadata.finalizers:
                            deployment.metadata.finalizers = []
                            try:
                                self.apps_v1.patch_namespaced_deployment(
                                    name=deployment.metadata.name,
                                    namespace=namespace,
                                    body=deployment
                                )
                                logger.info(f"[Clean] Removed finalizers from deployment {deployment.metadata.name}")
                            except ApiException:
                                pass  # Continue with deletion even if patch fails
                        
                        self.apps_v1.delete_namespaced_deployment(
                            name=deployment.metadata.name,
                            namespace=namespace,
                            grace_period_seconds=0,
                            propagation_policy="Background"
                        )
                        deleted_controllers.append(f"deployment/{deployment.metadata.name}")
                    except ApiException as dep_e:
                        if dep_e.status != 404:
                            logger.warning(f"[Clean] Failed to delete deployment {deployment.metadata.name}: {dep_e.reason}")
            except ApiException as list_e:
                if list_e.status != 404:
                    logger.warning(f"[Clean] Failed to list deployments: {list_e.reason}")
            
            # Delete all StatefulSets
            try:
                statefulsets = self.apps_v1.list_namespaced_stateful_set(namespace)
                for statefulset in statefulsets.items:
                    try:
                        logger.info(f"[Clean] Deleting statefulset: {statefulset.metadata.name}")
                        self.apps_v1.delete_namespaced_stateful_set(
                            name=statefulset.metadata.name,
                            namespace=namespace,
                            grace_period_seconds=0,
                            propagation_policy="Background"
                        )
                        deleted_controllers.append(f"statefulset/{statefulset.metadata.name}")
                    except ApiException as sts_e:
                        if sts_e.status != 404:
                            logger.warning(f"[Clean] Failed to delete statefulset {statefulset.metadata.name}: {sts_e.reason}")
            except ApiException:
                pass  # Ignore if can't list
            
            # Delete all DaemonSets
            try:
                daemonsets = self.apps_v1.list_namespaced_daemon_set(namespace)
                for daemonset in daemonsets.items:
                    try:
                        logger.info(f"[Clean] Deleting daemonset: {daemonset.metadata.name}")
                        # Remove finalizers first to ensure deletion
                        if daemonset.metadata.finalizers:
                            daemonset.metadata.finalizers = []
                            try:
                                self.apps_v1.patch_namespaced_daemon_set(
                                    name=daemonset.metadata.name,
                                    namespace=namespace,
                                    body=daemonset
                                )
                                logger.info(f"[Clean] Removed finalizers from daemonset {daemonset.metadata.name}")
                            except ApiException:
                                pass  # Continue with deletion even if patch fails
                        
                        self.apps_v1.delete_namespaced_daemon_set(
                            name=daemonset.metadata.name,
                            namespace=namespace,
                            grace_period_seconds=0,
                            propagation_policy="Background"
                        )
                        deleted_controllers.append(f"daemonset/{daemonset.metadata.name}")
                    except ApiException as ds_e:
                        if ds_e.status != 404:
                            logger.warning(f"[Clean] Failed to delete daemonset {daemonset.metadata.name}: {ds_e.reason}")
            except ApiException:
                pass  # Ignore if can't list
            
            # Wait a bit for controllers to start deleting (give Kubernetes time to process)
            if deleted_controllers:
                logger.info(f"[Clean] Deleted {len(deleted_controllers)} controllers, waiting 10 seconds for deletion to propagate...")
                time.sleep(10)
                
                # Force delete any remaining pods that weren't cleaned up by controllers
                try:
                    pods = self.core_v1.list_namespaced_pod(namespace)
                    remaining_pods = [pod for pod in pods.items if pod.metadata.deletion_timestamp is None]
                    if remaining_pods:
                        logger.info(f"[Clean] Force deleting {len(remaining_pods)} remaining pods (including infrastructure pods)...")
                        for pod in remaining_pods:
                            try:
                                logger.info(f"[Clean] Force deleting pod: {pod.metadata.name}")
                                self.core_v1.delete_namespaced_pod(
                                    name=pod.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException as pod_err:
                                if pod_err.status != 404:
                                    logger.warning(f"[Clean] Failed to delete pod {pod.metadata.name}: {pod_err.reason}")
                except ApiException as list_err:
                    if list_err.status != 404:
                        logger.warning(f"[Clean] Failed to list pods: {list_err.reason}")
                
                # Double-check that all deployments and daemonsets are gone, force delete if still present
                logger.info(f"[Clean] Verifying all controllers are deleted...")
                try:
                    remaining_deployments = self.apps_v1.list_namespaced_deployment(namespace)
                    if remaining_deployments.items:
                        logger.warning(f"[Clean] Found {len(remaining_deployments.items)} remaining deployments, force deleting...")
                        for deployment in remaining_deployments.items:
                            try:
                                logger.info(f"[Clean] Force deleting remaining deployment: {deployment.metadata.name}")
                                # Remove finalizers and delete
                                if deployment.metadata.finalizers:
                                    deployment.metadata.finalizers = []
                                    try:
                                        self.apps_v1.patch_namespaced_deployment(
                                            name=deployment.metadata.name,
                                            namespace=namespace,
                                            body=deployment
                                        )
                                    except ApiException:
                                        pass
                                self.apps_v1.delete_namespaced_deployment(
                                    name=deployment.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException:
                                pass
                except ApiException:
                    pass  # Namespace might be deleted already
                
                try:
                    remaining_daemonsets = self.apps_v1.list_namespaced_daemon_set(namespace)
                    if remaining_daemonsets.items:
                        logger.warning(f"[Clean] Found {len(remaining_daemonsets.items)} remaining daemonsets, force deleting...")
                        for daemonset in remaining_daemonsets.items:
                            try:
                                logger.info(f"[Clean] Force deleting remaining daemonset: {daemonset.metadata.name}")
                                # Remove finalizers and delete
                                if daemonset.metadata.finalizers:
                                    daemonset.metadata.finalizers = []
                                    try:
                                        self.apps_v1.patch_namespaced_daemon_set(
                                            name=daemonset.metadata.name,
                                            namespace=namespace,
                                            body=daemonset
                                        )
                                    except ApiException:
                                        pass
                                self.apps_v1.delete_namespaced_daemon_set(
                                    name=daemonset.metadata.name,
                                    namespace=namespace,
                                    grace_period_seconds=0,
                                    propagation_policy="Background"
                                )
                            except ApiException:
                                pass
                except ApiException:
                    pass  # Namespace might be deleted already
            
            # Delete the namespace (if not already deleting)
            try:
                self.core_v1.delete_namespace(namespace)
                logger.info(f"[Clean] Initiated namespace deletion for {namespace}")
            except ApiException as e:
                if e.status == 404:
                    # Already deleted
                    return {
                        "namespace": namespace,
                        "status": "not_found"
                    }
                # If already Terminating, that's OK
                if "Terminating" in str(e.body) or e.status == 409:
                    logger.info(f"[Clean] Namespace {namespace} is already being deleted")
                else:
                    raise DeploymentError(
                        f"Failed to delete namespace: {e.reason}",
                        context={"namespace": namespace},
                        details=e.body
                    ) from e
            
            # Wait for namespace deletion to complete if requested
            if wait_for_deletion:
                start_time = time.time()
                while time.time() - start_time < timeout:
                    try:
                        # Try to get the namespace - if it doesn't exist, deletion is complete
                        ns = self.core_v1.read_namespace(namespace)
                        ns_phase = ns.status.phase if ns.status else None
                        
                        # If namespace is Terminating and we've waited a while, try to force delete remaining resources
                        if ns_phase == "Terminating" and (time.time() - start_time) > 30:
                            # Delete all Deployments first (this will cascade delete pods)
                            try:
                                deployments = self.apps_v1.list_namespaced_deployment(namespace)
                                for deployment in deployments.items:
                                    try:
                                        logger.info(f"[Clean] Force deleting stuck deployment: {deployment.metadata.name}")
                                        self.apps_v1.delete_namespaced_deployment(
                                            name=deployment.metadata.name,
                                            namespace=namespace,
                                            grace_period_seconds=0,
                                            propagation_policy="Background"
                                        )
                                    except ApiException:
                                        pass  # Already deleted or error, continue
                            except ApiException:
                                pass  # Can't list deployments, continue waiting
                            
                            # Delete all StatefulSets
                            try:
                                statefulsets = self.apps_v1.list_namespaced_stateful_set(namespace)
                                for statefulset in statefulsets.items:
                                    try:
                                        logger.info(f"[Clean] Force deleting stuck statefulset: {statefulset.metadata.name}")
                                        self.apps_v1.delete_namespaced_stateful_set(
                                            name=statefulset.metadata.name,
                                            namespace=namespace,
                                            grace_period_seconds=0,
                                            propagation_policy="Background"
                                        )
                                    except ApiException:
                                        pass
                            except ApiException:
                                pass
                            
                            # Delete all DaemonSets
                            try:
                                daemonsets = self.apps_v1.list_namespaced_daemon_set(namespace)
                                for daemonset in daemonsets.items:
                                    try:
                                        logger.info(f"[Clean] Force deleting stuck daemonset: {daemonset.metadata.name}")
                                        self.apps_v1.delete_namespaced_daemon_set(
                                            name=daemonset.metadata.name,
                                            namespace=namespace,
                                            grace_period_seconds=0,
                                            propagation_policy="Background"
                                        )
                                    except ApiException:
                                        pass
                            except ApiException:
                                pass
                            
                            # Force delete any remaining pods directly
                            try:
                                pods = self.core_v1.list_namespaced_pod(namespace)
                                for pod in pods.items:
                                    try:
                                        logger.info(f"[Clean] Force deleting stuck pod: {pod.metadata.name}")
                                        self.core_v1.delete_namespaced_pod(
                                            name=pod.metadata.name,
                                            namespace=namespace,
                                            grace_period_seconds=0,
                                            propagation_policy="Background"
                                        )
                                    except ApiException:
                                        pass  # Already deleted or error, continue
                            except ApiException:
                                pass  # Can't list pods, continue waiting
                            
                            # Try to remove finalizers if still stuck after 60 seconds
                            if (time.time() - start_time) > 60:
                                try:
                                    ns.metadata.finalizers = []
                                    self.core_v1.patch_namespace(
                                        name=namespace,
                                        body=ns
                                    )
                                    logger.info(f"[Clean] Removed finalizers to force namespace deletion")
                                except Exception:
                                    pass  # Can't patch, continue waiting
                        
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
                # Check final status
                try:
                    ns = self.core_v1.read_namespace(namespace)
                    if ns.status and ns.status.phase == "Terminating":
                        return {
                            "namespace": namespace,
                            "status": "deleting",  # Still in progress
                            "waited_for_deletion": True,
                            "timeout": True,
                            "message": "Namespace is still terminating, resources may be stuck"
                        }
                except ApiException as check_e:
                    if check_e.status == 404:
                        # Actually deleted, just took longer
                        return {
                            "namespace": namespace,
                            "status": "deleted",
                            "waited_for_deletion": True,
                            "timeout": False
                        }
                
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

