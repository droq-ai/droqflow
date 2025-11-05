"""Droq Artifact Storage Service.

Handles hybrid storage for Droq workflow artifacts:
- Small files (< 1MB): Stored in database
- Large files: Stored in blob storage (S3/Local)
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any, List, Optional
from uuid import UUID

from lfx.log.logger import logger
from sqlmodel import select

from langflow.services.droq.utils import setup_sdk_path

# Add SDK to path
setup_sdk_path()

from langflow.services.database.models.droq.artifacts.model import (
    ArtifactTypeEnum,
    DroqArtifact,
    DroqArtifactCreate,
    StorageBackendEnum,
)
from sdk.models import ArtifactManifests

if TYPE_CHECKING:
    from sqlmodel.ext.asyncio.session import AsyncSession

    from langflow.services.database.service import DatabaseService
    from langflow.services.storage.service import StorageService

# Size threshold for database vs blob storage (1MB)
STORAGE_THRESHOLD_BYTES = 1024 * 1024  # 1MB


class DroqArtifactStorageService:
    """Service for storing and retrieving Droq workflow artifacts.
    
    Implements hybrid storage strategy:
    - Small files (< 1MB): Store in database content field
    - Large files: Store in blob storage (S3/Local)
    """
    
    def __init__(
        self,
        database_service: DatabaseService,
        storage_service: StorageService,
    ):
        """Initialize artifact storage service.
        
        Args:
            database_service: Database service for session management
            storage_service: Storage service for blob storage
        """
        self.database_service = database_service
        self.storage_service = storage_service
        logger.debug("DroqArtifactStorageService initialized")
    
    def _calculate_checksum(self, content: str | bytes) -> str:
        """Calculate SHA256 checksum for content.
        
        Args:
            content: File content (string or bytes)
            
        Returns:
            SHA256 hash as hex string
        """
        if isinstance(content, str):
            content = content.encode('utf-8')
        return hashlib.sha256(content).hexdigest()
    
    def _determine_artifact_type(self, file_path: str) -> ArtifactTypeEnum:
        """Determine artifact type from file path.
        
        Args:
            file_path: Relative path within artifacts
            
        Returns:
            ArtifactTypeEnum
        """
        if file_path.startswith("k8s/") or file_path.endswith(".yaml") or file_path.endswith(".yml"):
            return ArtifactTypeEnum.MANIFEST
        elif file_path.startswith("scripts/"):
            return ArtifactTypeEnum.SCRIPT
        elif file_path.startswith("metadata/"):
            return ArtifactTypeEnum.METADATA
        else:
            return ArtifactTypeEnum.YAML
    
    async def store_artifacts(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        workflow_id: UUID,
        artifacts: ArtifactManifests,
    ) -> List[DroqArtifact]:
        """Store artifacts in database or blob storage based on size.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            workflow_id: Workflow ID
            artifacts: ArtifactManifests object with all artifacts
            
        Returns:
            List of created DroqArtifact records
        """
        stored_artifacts = []
        
        # Store all artifacts
        all_artifacts = {
            **{f"k8s/{k}": v for k, v in artifacts.manifests.items() if not k.startswith("k8s/")},
            **artifacts.manifests,
            **artifacts.scripts,
            **{k: (v if isinstance(v, str) else str(v)) for k, v in artifacts.metadata.items()},
        }
        
        # Convert metadata to JSON strings
        for key in list(all_artifacts.keys()):
            if key.startswith("metadata/"):
                import json
                if not isinstance(all_artifacts[key], str):
                    all_artifacts[key] = json.dumps(all_artifacts[key])
        
        for file_path, content in all_artifacts.items():
            if not isinstance(content, str):
                content = str(content)
            
            content_bytes = content.encode('utf-8')
            size = len(content_bytes)
            checksum = self._calculate_checksum(content)
            artifact_type = self._determine_artifact_type(file_path)
            
            # Determine storage backend based on size
            if size < STORAGE_THRESHOLD_BYTES:
                # Store in database
                storage_backend = StorageBackendEnum.DATABASE
                storage_path = None
                db_content = content
            else:
                # Store in blob storage
                storage_backend = StorageBackendEnum.BLOB
                # Use deployment_id as the "flow_id" for storage service
                storage_path = f"droq-artifacts/{deployment_id}/{file_path}"
                db_content = None
                
                # Save to blob storage
                await self.storage_service.save_file(
                    flow_id=str(deployment_id),
                    file_name=file_path,
                    data=content_bytes,
                )
            
            # Create artifact record
            artifact = DroqArtifact(
                deployment_id=deployment_id,
                workflow_id=workflow_id,
                artifact_type=artifact_type,
                file_path=file_path,
                storage_backend=storage_backend,
                storage_path=storage_path,
                content=db_content,
                size=size,
                checksum=checksum,
            )
            
            session.add(artifact)
            stored_artifacts.append(artifact)
            
            logger.debug(
                f"Stored artifact {file_path} (size: {size}, backend: {storage_backend.value})"
            )
        
        await session.commit()
        
        # Refresh artifacts to get IDs
        for artifact in stored_artifacts:
            await session.refresh(artifact)
        
        logger.info(f"Stored {len(stored_artifacts)} artifacts for deployment {deployment_id}")
        return stored_artifacts
    
    async def retrieve_artifacts(
        self,
        session: AsyncSession,
        deployment_id: UUID,
    ) -> ArtifactManifests:
        """Retrieve all artifacts for a deployment.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            
        Returns:
            ArtifactManifests object with all artifacts
        """
        statement = select(DroqArtifact).where(
            DroqArtifact.deployment_id == deployment_id
        )
        result = await session.exec(statement)
        artifacts = result.all()
        
        manifests = {}
        scripts = {}
        metadata = {}
        
        for artifact in artifacts:
            # Retrieve content based on storage backend
            if artifact.storage_backend == StorageBackendEnum.DATABASE:
                content = artifact.content
            elif artifact.storage_backend == StorageBackendEnum.BLOB:
                # Retrieve from blob storage
                content_bytes = await self.storage_service.get_file(
                    flow_id=str(deployment_id),
                    file_name=artifact.file_path,
                )
                content = content_bytes.decode('utf-8')
            else:
                # LOCAL backend - should not happen in production
                logger.warning(f"Artifact {artifact.file_path} uses LOCAL backend, skipping")
                continue
            
            # Categorize by artifact type
            if artifact.artifact_type == ArtifactTypeEnum.MANIFEST:
                manifests[artifact.file_path] = content
            elif artifact.artifact_type == ArtifactTypeEnum.SCRIPT:
                scripts[artifact.file_path] = content
            elif artifact.artifact_type == ArtifactTypeEnum.METADATA:
                import json
                try:
                    metadata[artifact.file_path] = json.loads(content)
                except json.JSONDecodeError:
                    metadata[artifact.file_path] = content
            else:
                manifests[artifact.file_path] = content
        
        return ArtifactManifests(
            manifests=manifests,
            scripts=scripts,
            metadata=metadata,
        )
    
    async def retrieve_artifact(
        self,
        session: AsyncSession,
        deployment_id: UUID,
        file_path: str,
    ) -> str:
        """Retrieve a single artifact by file path.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
            file_path: Relative path within artifacts
            
        Returns:
            Artifact content as string
            
        Raises:
            ValueError: If artifact not found
        """
        statement = select(DroqArtifact).where(
            DroqArtifact.deployment_id == deployment_id,
            DroqArtifact.file_path == file_path,
        )
        result = await session.exec(statement)
        artifact = result.first()
        
        if not artifact:
            raise ValueError(f"Artifact not found: {file_path} for deployment {deployment_id}")
        
        # Retrieve content based on storage backend
        if artifact.storage_backend == StorageBackendEnum.DATABASE:
            if artifact.content is None:
                raise ValueError(f"Artifact {file_path} has no content in database")
            return artifact.content
        elif artifact.storage_backend == StorageBackendEnum.BLOB:
            # Retrieve from blob storage
            content_bytes = await self.storage_service.get_file(
                flow_id=str(deployment_id),
                file_name=artifact.file_path,
            )
            return content_bytes.decode('utf-8')
        else:
            raise ValueError(f"Unsupported storage backend: {artifact.storage_backend}")
    
    async def delete_artifacts(
        self,
        session: AsyncSession,
        deployment_id: UUID,
    ) -> None:
        """Delete all artifacts for a deployment.
        
        Args:
            session: Database session
            deployment_id: Deployment ID
        """
        statement = select(DroqArtifact).where(
            DroqArtifact.deployment_id == deployment_id
        )
        result = await session.exec(statement)
        artifacts = result.all()
        
        for artifact in artifacts:
            # Delete from blob storage if applicable
            if artifact.storage_backend == StorageBackendEnum.BLOB:
                try:
                    await self.storage_service.delete_file(
                        flow_id=str(deployment_id),
                        file_name=artifact.file_path,
                    )
                except Exception as e:
                    logger.warning(f"Failed to delete blob artifact {artifact.file_path}: {e}")
            
            # Delete database record
            await session.delete(artifact)
        
        await session.commit()
        logger.info(f"Deleted {len(artifacts)} artifacts for deployment {deployment_id}")

