"""
Droq Workflow Executor.

Programmatically executes Droq workflows using the SDK:
- Builds artifacts (K8s manifests, scripts)
- Deploys to Kubernetes
- Monitors deployment status
- Handles errors comprehensively
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional
from uuid import UUID, uuid4

from lfx.log.logger import logger

from langflow.services.droq.utils import setup_sdk_path

# Add SDK to path
setup_sdk_path()

from sdk.build import DroqWorkflowBuilder
from sdk.exceptions import (
    ArtifactGenerationError,
    DeploymentError,
    DroqWorkflowError as SDKDroqWorkflowError,
    ManifestValidationError,
    WorkflowValidationError,
    YAMLParseError,
)

from langflow.services.droq.deployment import DeploymentRegistry
from langflow.services.droq.schema import DeployResponse
from langflow.services.droq.state import (
    DroqErrorStage,
    DroqErrorType,
    DroqWorkflowError,
    DroqWorkflowState,
    DroqWorkflowStatus,
)

if TYPE_CHECKING:
    from langflow.services.database.models.flow.model import Flow
    from langflow.api.v1.schemas import SimplifiedAPIRequest
    from langflow.services.database.service import DatabaseService


class DroqWorkflowExecutor:
    """Executor for Droq workflows using programmatic SDK integration."""
    
    def __init__(
        self,
        database_service: DatabaseService,
        user_id: UUID,
        workflow_status_manager: Optional[Any] = None,
        storage_service: Optional[Any] = None,
    ):
        """
        Initialize Droq workflow executor.
        
        Args:
            database_service: Database service for deployment registration
            user_id: User ID for deployment tracking
            workflow_status_manager: Optional workflow status manager for per-workflow status tracking
            storage_service: Optional storage service for artifact storage
        """
        self.database_service = database_service
        self.user_id = user_id
        self._workflow_status_manager = workflow_status_manager
        self._storage_service = storage_service
        self.deployment_registry = DeploymentRegistry(database_service)
        
        # Initialize artifact storage and log services
        self._artifact_storage_service = None
        self._log_service = None
    
    @property
    def workflow_status_manager(self):
        """Get or create workflow status manager."""
        if self._workflow_status_manager is None:
            from langflow.services.deps import get_state_service, get_queue_service
            from langflow.services.droq.workflows import DroqWorkflowStatusManager
            
            state_service = get_state_service()
            job_queue_service = get_queue_service()
            self._workflow_status_manager = DroqWorkflowStatusManager(
                state_service, job_queue_service
            )
        return self._workflow_status_manager
    
    @property
    def storage_service(self):
        """Get or create storage service."""
        if self._storage_service is None:
            from langflow.services.deps import get_storage_service
            self._storage_service = get_storage_service()
        return self._storage_service
    
    @property
    def artifact_storage_service(self):
        """Get or create artifact storage service."""
        if self._artifact_storage_service is None:
            from langflow.services.droq.artifacts.storage import DroqArtifactStorageService
            self._artifact_storage_service = DroqArtifactStorageService(
                database_service=self.database_service,
                storage_service=self.storage_service,
            )
        return self._artifact_storage_service
    
    @property
    def log_service(self):
        """Get or create deployment log service."""
        if self._log_service is None:
            from langflow.services.droq.deployment.log import DroqDeploymentLogService
            self._log_service = DroqDeploymentLogService(database_service=self.database_service)
        return self._log_service
    
    def _update_status(
        self,
        workflow_id: UUID,
        status: DroqWorkflowStatus,
    ) -> None:
        """Update status in state service for this workflow.
        
        Args:
            workflow_id: Workflow/Flow ID
            status: Current workflow status
        """
        try:
            self.workflow_status_manager.set_status(workflow_id, status)
        except Exception as e:
            logger.warning(f"Failed to update status in state service for workflow {workflow_id}: {e}")
    
    def execute_droq_workflow(
        self,
        flow: Flow,
        yaml_content: str,
        workflow_version: Optional[str] = None,
        on_progress: Optional[Callable[[float, str], None]] = None,
        deployment_id: Optional[UUID] = None,
    ) -> tuple[DeployResponse, DroqWorkflowStatus]:
        """
        Execute a Droq workflow: build artifacts and deploy to Kubernetes.
        
        Args:
            flow: Flow database model
            yaml_content: Droq YAML workflow content
            workflow_version: Optional workflow version
            on_progress: Optional progress callback (progress: float, stage: str)
        
        Returns:
            Tuple of (DeployResponse, DroqWorkflowStatus)
        
        Raises:
            ValueError: If flow data is invalid
        """
        workflow_name = flow.name
        status = DroqWorkflowStatus(
            workflow_name=workflow_name,
            user_id=str(self.user_id),
        )
        
        # Initialize status in state service for this workflow
        self.workflow_status_manager.initialize_status(
            workflow_id=flow.id,
            workflow_name=workflow_name,
            user_id=str(self.user_id),
        )
        
        # Track flow.id for status updates
        self._current_workflow_id = flow.id
        
        try:
            # Phase 1: Validate and build (0-60%)
            # Use provided deployment_id or create temporary one
            artifacts_dir, artifact_manifests = self._build_artifacts(
                yaml_content=yaml_content,
                workflow_name=workflow_name,
                user_id=str(self.user_id),
                workflow_version=workflow_version or "1.0.0",
                status=status,
                on_progress=on_progress,
                workflow_id=flow.id,
                deployment_id=deployment_id,  # Use provided deployment_id if available
            )
            
            # Phase 2: Deploy to Kubernetes (60-100%)
            deployment_result = self._deploy_workflow(
                artifacts_dir=artifacts_dir,
                workflow_name=workflow_name,
                namespace=status.namespace or f"droq-{workflow_name}",
                status=status,
                on_progress=on_progress,
                workflow_id=flow.id,
                deployment_id=deployment_id,
            )
            
            # Phase 3: Use deployment_id (already registered in endpoint)
            # Store artifact_manifests reference
            self._current_artifact_manifests = artifact_manifests
            
            # Create response
            response = DeployResponse(
                deployment_id=str(deployment_id) if deployment_id else str(uuid4()),
                status=status.state.value,
                artifact_path=str(artifacts_dir),
                yaml_path=str(artifacts_dir / "workflow.yml"),
            )
            
            # Update status to RUNNING if deployment succeeded
            if deployment_result.is_success:
                status.update_state(DroqWorkflowState.RUNNING, "Deployment complete")
                status.update_progress(1.0, "Running")
                logger.info(f"[DROQ] Deployment successful, setting status to RUNNING for workflow {flow.id}")
            else:
                logger.warning(f"[DROQ] Deployment result shows not successful: {deployment_result.errors}")
            
            # Force sync final status to state service (ensure frontend sees RUNNING)
            logger.info(f"[DROQ] Syncing final status to state service: {status.state.value}")
            self._update_status(flow.id, status)
            
            # Double-check status was set
            current_status = self.workflow_status_manager.get_status(flow.id)
            if current_status:
                logger.info(f"[DROQ] Verified status in state service: {current_status.state.value}")
            else:
                logger.warning(f"[DROQ] Status not found in state service after sync!")
            
            return response, status
        
        except Exception as e:
            logger.exception(f"Error executing Droq workflow {workflow_name}: {e}")
            status.add_error(
                stage=DroqErrorStage.RUNTIME,
                error_type=DroqErrorType.AGENT_ERROR,
                message=f"Unexpected error: {str(e)}",
                details={"exception_type": type(e).__name__},
            )
            status.update_state(DroqWorkflowState.ERROR, "Execution failed")
            
            # Sync error status to state service
            self._update_status(flow.id, status)
            
            # Return partial response even on error
            response = DeployResponse(
                deployment_id=str(uuid4()),  # Dummy ID
                status="error",
                artifact_path="",
                yaml_path="",
            )
            return response, status
    
    def _build_artifacts(
        self,
        yaml_content: str,
        workflow_name: str,
        user_id: str,
        workflow_version: str,
        status: DroqWorkflowStatus,
        on_progress: Optional[Callable[[float, str], None]],
        workflow_id: Optional[UUID] = None,
        deployment_id: Optional[UUID] = None,
    ) -> tuple[Path, Any]:
        """Build workflow artifacts using SDK.
        
        Returns:
            Tuple of (artifacts_dir Path, ArtifactManifests object)
        """
        workflow_id = workflow_id or self._current_workflow_id
        
        def update_and_sync(new_state=None, new_progress=None, new_stage=None):
            """Helper to update status and sync to state service."""
            if new_state:
                status.update_state(new_state, new_stage)
            elif new_stage:
                status.current_stage = new_stage
                status.updated_at = datetime.now(timezone.utc)
            if new_progress is not None:
                if new_stage:
                    status.update_progress(new_progress, new_stage)
                else:
                    status.progress = max(0.0, min(1.0, new_progress))
                    status.updated_at = datetime.now(timezone.utc)
            # Sync to state service
            if workflow_id:
                self._update_status(workflow_id, status)
        
        # Log progress updates helper function (defined before use)
        # Use synchronous logging since executor runs in thread pool
        def log_progress(stage: str, message: str):
            if not deployment_id:
                logger.debug(f"Skipping log (no deployment_id): {message}")
                return
            if not workflow_id:
                logger.debug(f"Skipping log (no workflow_id): {message}")
                return
            if deployment_id and workflow_id:
                try:
                    import asyncio
                    from langflow.services.database.models.droq.deployment.model import (
                        DeploymentStageEnum,
                        LogLevelEnum,
                    )
                    stage_enum = DeploymentStageEnum.VALIDATING
                    if "building" in stage.lower() or "artifact" in stage.lower():
                        stage_enum = DeploymentStageEnum.BUILDING
                    elif "deploy" in stage.lower():
                        stage_enum = DeploymentStageEnum.DEPLOYING
                    
                    # Use asyncio.run() which properly creates and manages event loop
                    async def log_event():
                        async with self.database_service.with_session() as session:
                            await self.log_service.log_deployment_event(
                                session=session,
                                deployment_id=deployment_id,
                                workflow_id=workflow_id,
                                level=LogLevelEnum.INFO,
                                stage=stage_enum,
                                message=message,
                            )
                            await session.commit()
                    
                    # Run in new event loop (asyncio.run handles loop creation/cleanup)
                    try:
                        asyncio.run(log_event())
                        logger.debug(f"Successfully logged: {message}")
                    except RuntimeError as re:
                        # If loop already exists, create new one
                        logger.debug(f"RuntimeError creating loop, using fallback: {re}")
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            loop.run_until_complete(log_event())
                            logger.debug(f"Successfully logged (fallback): {message}")
                        finally:
                            loop.close()
                    except Exception as e:
                        logger.error(f"Failed to log progress '{message}': {type(e).__name__}: {e}", exc_info=True)
                except Exception as e:
                    logger.error(f"Failed to log progress (outer): {type(e).__name__}: {e}", exc_info=True)
        
        # Log validation start if deployment_id is available
        if deployment_id and workflow_id:
            try:
                import asyncio
                from langflow.services.database.models.droq.deployment.model import (
                    DeploymentStageEnum,
                    LogLevelEnum,
                )
                
                async def log_event():
                    async with self.database_service.with_session() as session:
                        await self.log_service.log_deployment_event(
                            session=session,
                            deployment_id=deployment_id,
                            workflow_id=workflow_id,
                            level=LogLevelEnum.INFO,
                            stage=DeploymentStageEnum.VALIDATING,
                            message="Starting workflow validation",
                        )
                        await session.commit()
                
                # Use asyncio.run() which properly creates and manages event loop
                try:
                    asyncio.run(log_event())
                except RuntimeError:
                    # If loop already exists, create new one
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    try:
                        loop.run_until_complete(log_event())
                    finally:
                        loop.close()
            except Exception as e:
                logger.warning(f"Failed to log validation event: {e}")
        
        update_and_sync(new_state=DroqWorkflowState.VALIDATING, new_stage="Validating YAML")
        log_progress("validating", "Validating YAML structure and syntax")
        if on_progress:
            on_progress(0.05, "Validating YAML...")
        
        try:
            # Initialize builder with YAML content
            builder = DroqWorkflowBuilder(
                yaml_content=yaml_content,
                user_id=user_id,
            )
            
            update_and_sync(new_progress=0.1, new_stage="Loading workflow configuration...")
            log_progress("validating", "Loading workflow configuration")
            if on_progress:
                on_progress(0.1, "Loading workflow configuration...")
            
            # Load workflow
            builder.load_workflow()
            
            # Update namespace in status
            if builder.workflow_config:
                status.namespace = builder.workflow_config.namespace
                if workflow_id:
                    self._update_status(workflow_id, status)
            
            update_and_sync(new_state=DroqWorkflowState.BUILDING, new_stage="Generating artifacts")
            update_and_sync(new_progress=0.2, new_stage="Generating Kubernetes manifests...")
            log_progress("building", "Starting artifact generation")
            if on_progress:
                on_progress(0.2, "Generating artifacts...")
            
            # Generate artifacts with progress callback (both in-memory and filesystem)
            def builder_progress(progress: float, stage: str):
                # Map SDK progress (0-1) to our build phase (0.2-0.6)
                mapped_progress = 0.2 + (progress * 0.4)
                update_and_sync(new_progress=mapped_progress, new_stage=stage)
                log_progress("building", stage)  # Log each progress update
                if on_progress:
                    on_progress(mapped_progress, stage)
            
            # Generate artifacts: store locally AND return in-memory
            artifact_manifests, artifacts_dir = builder.generate_artifacts(
                store_locally=True,
                return_in_memory=True,
                on_progress=builder_progress,
            )
            
            # Store artifacts in database/blob storage if deployment_id is available
            if deployment_id and workflow_id:
                try:
                    async def store_artifacts():
                        async with self.database_service.with_session() as session:
                            from langflow.services.database.models.droq.deployment.model import (
                                DeploymentStageEnum,
                                LogLevelEnum,
                            )
                            # Store artifacts
                            stored_artifacts = await self.artifact_storage_service.store_artifacts(
                                session=session,
                                deployment_id=deployment_id,
                                workflow_id=workflow_id,
                                artifacts=artifact_manifests,
                            )
                            # Log artifact storage
                            await self.log_service.log_deployment_event(
                                session=session,
                                deployment_id=deployment_id,
                                workflow_id=workflow_id,
                                level=LogLevelEnum.INFO,
                                stage=DeploymentStageEnum.BUILDING,
                                message=f"Stored {len(stored_artifacts)} artifacts in database/storage",
                                details={"artifact_count": len(stored_artifacts)},
                            )
                            await session.commit()
                            logger.info(f"Stored {len(stored_artifacts)} artifacts for deployment {deployment_id}")
                    
                    import asyncio
                    # Use asyncio.run() which properly creates and manages event loop
                    try:
                        asyncio.run(store_artifacts())
                    except RuntimeError:
                        # If loop already exists, create new one
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            loop.run_until_complete(store_artifacts())
                        finally:
                            loop.close()
                except Exception as e:
                    logger.warning(f"Failed to store artifacts: {e}")
            
            # Store builder reference for deployer access
            self._current_builder = builder
            
            if not artifacts_dir:
                raise ArtifactGenerationError(
                    "Artifacts directory not set after generation",
                    context={"workflow": workflow_name},
                )
            
            update_and_sync(new_progress=0.6, new_stage="Artifacts generated")
            log_progress("building", "Artifacts generated successfully")
            status.build_artifacts_path = str(artifacts_dir)
            if workflow_id:
                self._update_status(workflow_id, status)
            
            if on_progress:
                on_progress(0.6, "Artifacts generated successfully")
            
            return artifacts_dir, artifact_manifests
        
        except YAMLParseError as e:
            logger.error(f"YAML parsing error: {e}")
            status.add_error(
                stage=DroqErrorStage.VALIDATION,
                error_type=DroqErrorType.YAML_PARSE,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            raise
        
        except WorkflowValidationError as e:
            logger.error(f"Workflow validation error: {e}")
            status.add_error(
                stage=DroqErrorStage.VALIDATION,
                error_type=DroqErrorType.WORKFLOW_VALIDATION,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            if workflow_id:
                self._update_status(workflow_id, status)
            raise
        
        except ArtifactGenerationError as e:
            logger.error(f"Artifact generation error: {e}")
            status.add_error(
                stage=DroqErrorStage.BUILD,
                error_type=DroqErrorType.ARTIFACT_GENERATION,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            if workflow_id:
                self._update_status(workflow_id, status)
            raise
        
        except ManifestValidationError as e:
            logger.error(f"Manifest validation error: {e}")
            status.add_error(
                stage=DroqErrorStage.BUILD,
                error_type=DroqErrorType.MANIFEST_INVALID,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            raise
        
        except SDKDroqWorkflowError as e:
            logger.error(f"SDK workflow error: {e}")
            status.add_error(
                stage=DroqErrorStage.BUILD,
                error_type=DroqErrorType.ARTIFACT_GENERATION,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            raise
        
        except Exception as e:
            logger.exception(f"Unexpected error during build: {e}")
            status.add_error(
                stage=DroqErrorStage.BUILD,
                error_type=DroqErrorType.ARTIFACT_GENERATION,
                message=f"Unexpected build error: {str(e)}",
                details={"exception_type": type(e).__name__},
            )
            raise
    
    def _deploy_workflow(
        self,
        artifacts_dir: Path,
        workflow_name: str,
        namespace: str,
        status: DroqWorkflowStatus,
        on_progress: Optional[Callable[[float, str], None]],
        workflow_id: Optional[UUID] = None,
        deployment_id: Optional[UUID] = None,
    ) -> Any:
        """Deploy workflow to Kubernetes using SDK deployer."""
        workflow_id = workflow_id or self._current_workflow_id
        
        # Log deployment start
        if deployment_id and workflow_id:
            try:
                import asyncio
                from langflow.services.database.models.droq.deployment.model import (
                    DeploymentStageEnum,
                    LogLevelEnum,
                )
                
                async def log_event():
                    async with self.database_service.with_session() as session:
                        await self.log_service.log_deployment_event(
                            session=session,
                            deployment_id=deployment_id,
                            workflow_id=workflow_id,
                            level=LogLevelEnum.INFO,
                            stage=DeploymentStageEnum.DEPLOYING,
                            message=f"Starting deployment to Kubernetes namespace: {namespace}",
                        )
                        await session.commit()
                
                # Use asyncio.run() which properly creates and manages event loop
                try:
                    asyncio.run(log_event())
                except RuntimeError:
                    # If loop already exists, create new one
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    try:
                        loop.run_until_complete(log_event())
                    finally:
                        loop.close()
            except Exception as e:
                logger.debug(f"Failed to log deployment start: {e}")
        
        status.update_state(DroqWorkflowState.DEPLOYING, "Deploying to Kubernetes")
        status.update_progress(0.6, "Initializing Kubernetes client...")
        if workflow_id:
            self._update_status(workflow_id, status)
        if on_progress:
            on_progress(0.6, "Deploying to Kubernetes...")
        
        try:
            # Get deployer from existing builder or create one with artifacts_dir
            if hasattr(self, '_current_builder') and self._current_builder and self._current_builder.artifacts_dir == artifacts_dir:
                builder = self._current_builder
            else:
                # Create a minimal builder instance just to get the deployer
                # We need artifacts_dir but not yaml_content for deployment
                from pathlib import Path
                # Create a temporary builder with a minimal valid YAML for initialization
                # The deployer only needs artifacts_dir, not the full builder state
                minimal_yaml = """workflow:
  name: temp
  version: "1.0.0"
  description: "Temporary builder for deployer access"
"""
                builder = DroqWorkflowBuilder(yaml_content=minimal_yaml)
                builder.artifacts_dir = Path(artifacts_dir)
            
            deployer = builder.get_deployer()
            
            # Deploy with progress callback
            def deploy_progress(progress: float, stage: str):
                # Map SDK deploy progress (0-1) to our deploy phase (0.6-0.95)
                mapped_progress = 0.6 + (progress * 0.35)
                status.update_progress(mapped_progress, stage)
                
                # Log each deployment progress step
                if deployment_id and workflow_id:
                    try:
                        async def log_event():
                            async with self.database_service.with_session() as session:
                                from langflow.services.database.models.droq.deployment.model import (
                                    DeploymentStageEnum,
                                    LogLevelEnum,
                                )
                                await self.log_service.log_deployment_event(
                                    session=session,
                                    deployment_id=deployment_id,
                                    workflow_id=workflow_id,
                                    level=LogLevelEnum.INFO,
                                    stage=DeploymentStageEnum.DEPLOYING,
                                    message=stage,
                                )
                                await session.commit()
                        import asyncio
                        # Use asyncio.run() which properly creates and manages event loop
                        try:
                            asyncio.run(log_event())
                        except RuntimeError:
                            # If loop already exists, create new one
                            loop = asyncio.new_event_loop()
                            asyncio.set_event_loop(loop)
                            try:
                                loop.run_until_complete(log_event())
                            finally:
                                loop.close()
                    except Exception:
                        pass  # Don't fail deployment on logging errors
                
                if workflow_id:
                    self._update_status(workflow_id, status)
                if on_progress:
                    on_progress(mapped_progress, stage)
            
            # Deploy - log start with timestamp
            logger.info(f"[DROQ] Starting Kubernetes deployment for {workflow_name} in namespace {namespace}")
            if deployment_id and workflow_id:
                try:
                    async def log_deploy_start():
                        async with self.database_service.with_session() as session:
                            from langflow.services.database.models.droq.deployment.model import (
                                DeploymentStageEnum,
                                LogLevelEnum,
                            )
                            await self.log_service.log_deployment_event(
                                session=session,
                                deployment_id=deployment_id,
                                workflow_id=workflow_id,
                                level=LogLevelEnum.INFO,
                                stage=DeploymentStageEnum.DEPLOYING,
                                message=f"Starting Kubernetes deployment - applying manifests to cluster",
                            )
                            await session.commit()
                    import asyncio
                    asyncio.run(log_deploy_start())
                except Exception as e:
                    logger.debug(f"Failed to log deploy start: {e}")
            
            # Check if Kubernetes is accessible before deploying
            # Use SDK's get_status() method to check connectivity (SDK handles all K8s interactions)
            # This ensures all Kubernetes operations go through the SDK, not direct client calls
            try:
                # Try to get status as a connectivity test (SDK will handle K8s API calls)
                # If namespace doesn't exist yet, that's OK - we'll create it during deploy
                try:
                    test_status = deployer.get_status(namespace=namespace)
                    logger.info(f"[DROQ] Kubernetes cluster is accessible (namespace: {test_status.namespace})")
                except Exception as status_err:
                    # If namespace doesn't exist yet, that's OK - we'll create it during deploy
                    logger.debug(f"[DROQ] Status check (expected if namespace doesn't exist yet): {status_err}")
                    logger.info("[DROQ] Proceeding with deployment (will create namespace if needed)")
            except Exception as conn_err:
                logger.error(f"[DROQ] Cannot connect to Kubernetes: {conn_err}")
                if deployment_id and workflow_id:
                    async def log_conn_error():
                        async with self.database_service.with_session() as session:
                            from langflow.services.database.models.droq.deployment.model import (
                                DeploymentStageEnum,
                                LogLevelEnum,
                            )
                            await self.log_service.log_deployment_event(
                                session=session,
                                deployment_id=deployment_id,
                                workflow_id=workflow_id,
                                level=LogLevelEnum.ERROR,
                                stage=DeploymentStageEnum.DEPLOYING,
                                message=f"Cannot connect to Kubernetes cluster: {str(conn_err)}",
                                details={"error_type": type(conn_err).__name__},
                            )
                            await session.commit()
                    import asyncio
                    try:
                        asyncio.run(log_conn_error())
                    except RuntimeError:
                        # Event loop already running, skip logging
                        pass
                # Don't raise - let SDK handle the error during deploy
                logger.warning("[DROQ] Kubernetes connectivity check failed, but proceeding with deployment (SDK will handle errors)")
            
            try:
                logger.info(f"[DROQ] Calling deployer.deploy()...")
                deployment_result = deployer.deploy(on_progress=deploy_progress)
                logger.info(f"[DROQ] Deployment call completed. Success: {deployment_result.is_success}, Applied: {len(deployment_result.applied_manifests)}, Failed: {len(deployment_result.failed_manifests)}")
            except Exception as deploy_exc:
                logger.error(f"[DROQ] Deployment raised exception: {type(deploy_exc).__name__}: {deploy_exc}", exc_info=True)
                # Log the error
                if deployment_id and workflow_id:
                    try:
                        async def log_deploy_error():
                            async with self.database_service.with_session() as session:
                                from langflow.services.database.models.droq.deployment.model import (
                                    DeploymentStageEnum,
                                    LogLevelEnum,
                                )
                                await self.log_service.log_deployment_event(
                                    session=session,
                                    deployment_id=deployment_id,
                                    workflow_id=workflow_id,
                                    level=LogLevelEnum.ERROR,
                                    stage=DeploymentStageEnum.DEPLOYING,
                                    message=f"Deployment failed: {str(deploy_exc)}",
                                    details={"error_type": type(deploy_exc).__name__},
                                )
                                await session.commit()
                        import asyncio
                        asyncio.run(log_deploy_error())
                    except Exception:
                        pass
                raise
            
            # Log deployment completion
            if deployment_id and workflow_id:
                try:
                    async def log_completion():
                        async with self.database_service.with_session() as session:
                            from langflow.services.database.models.droq.deployment.model import (
                                DeploymentStageEnum,
                                LogLevelEnum,
                            )
                            if deployment_result.is_success:
                                await self.log_service.log_deployment_event(
                                    session=session,
                                    deployment_id=deployment_id,
                                    workflow_id=workflow_id,
                                    level=LogLevelEnum.INFO,
                                    stage=DeploymentStageEnum.DEPLOYING,
                                    message=f"Deployment completed successfully in namespace: {deployment_result.namespace}",
                                    details={
                                        "namespace": deployment_result.namespace,
                                        "applied_manifests": len(deployment_result.applied_manifests or []),
                                    },
                                )
                            else:
                                await self.log_service.log_deployment_event(
                                    session=session,
                                    deployment_id=deployment_id,
                                    workflow_id=workflow_id,
                                    level=LogLevelEnum.ERROR,
                                    stage=DeploymentStageEnum.DEPLOYING,
                                    message="Deployment failed",
                                    details={"errors": deployment_result.errors or []},
                                )
                            await session.commit()
                    import asyncio
                    # Use asyncio.run() which properly creates and manages event loop
                    try:
                        asyncio.run(log_completion())
                    except RuntimeError:
                        # If loop already exists, create new one
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            loop.run_until_complete(log_completion())
                        finally:
                            loop.close()
                except Exception as e:
                    logger.debug(f"Failed to log deployment completion: {e}")
            
            # Handle deployment errors
            if deployment_result.errors:
                for error in deployment_result.errors:
                    status.add_error(
                        stage=DroqErrorStage.DEPLOY,
                        error_type=DroqErrorType.K8S_API,
                        message=error.get("message", "Deployment error"),
                        details=error.get("details", {}),
                    )
                if workflow_id:
                    self._update_status(workflow_id, status)
            
            # Update deployment info
            status.deployment_info = {
                "namespace": deployment_result.namespace,
                "applied_manifests": deployment_result.applied_manifests,
                "failed_manifests": deployment_result.failed_manifests,
                "status": deployment_result.status,
            }
            
            # Update status based on deployment result
            if deployment_result.is_success:
                status.update_state(DroqWorkflowState.RUNNING, "Deployment complete")
                status.update_progress(1.0, "Running")
                logger.info(f"[DROQ] Deployment successful, updating status to RUNNING")
            else:
                status.update_progress(0.95, "Deployment complete with errors")
                logger.warning(f"[DROQ] Deployment completed with errors: {deployment_result.errors}")
            
            if workflow_id:
                self._update_status(workflow_id, status)
            if on_progress:
                if deployment_result.is_success:
                    on_progress(1.0, "Running")
                else:
                    on_progress(0.95, "Deployment complete")
            
            return deployment_result
        
        except DeploymentError as e:
            logger.error(f"Deployment error: {e}")
            status.add_error(
                stage=DroqErrorStage.DEPLOY,
                error_type=DroqErrorType.K8S_API,
                message=str(e),
                details={"context": e.context, "details": e.details},
            )
            if workflow_id:
                self._update_status(workflow_id, status)
            raise
        
        except Exception as e:
            logger.exception(f"Unexpected deployment error: {e}")
            status.add_error(
                stage=DroqErrorStage.DEPLOY,
                error_type=DroqErrorType.K8S_API,
                message=f"Unexpected deployment error: {str(e)}",
                details={"exception_type": type(e).__name__},
            )
            if workflow_id:
                self._update_status(workflow_id, status)
            raise
    

