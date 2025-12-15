import hashlib
from datetime import datetime
from typing import Any

from langchain.embeddings.base import Embeddings
from langchain_community.vectorstores import Qdrant
from langchain_core.documents import Document

from lfx.base.vectorstores.model import LCVectorStoreComponent, check_cached_vector_store
from lfx.helpers.data import docs_to_data
from lfx.io import (
    DropdownInput,
    HandleInput,
    IntInput,
    SecretStrInput,
    StrInput,
)
from lfx.schema.data import Data


class QdrantVectorStoreComponent(LCVectorStoreComponent):
    display_name = "Qdrant"
    description = "Qdrant Vector Store with search capabilities"
    icon = "Qdrant"

    inputs = [
        StrInput(name="collection_name", display_name="Collection Name", required=True),
        StrInput(name="host", display_name="Host", value="localhost", advanced=True),
        IntInput(name="port", display_name="Port", value=6333, advanced=True),
        IntInput(name="grpc_port", display_name="gRPC Port", value=6334, advanced=True),
        SecretStrInput(name="api_key", display_name="Qdrant API Key", advanced=True),
        StrInput(name="prefix", display_name="Prefix", advanced=True),
        IntInput(name="timeout", display_name="Timeout", advanced=True),
        StrInput(name="path", display_name="Path", advanced=True),
        StrInput(name="url", display_name="URL", advanced=True),
        DropdownInput(
            name="distance_func",
            display_name="Distance Function",
            options=["Cosine", "Euclidean", "Dot Product"],
            value="Cosine",
            advanced=True,
        ),
        StrInput(name="content_payload_key", display_name="Content Payload Key", value="page_content", advanced=True),
        StrInput(name="metadata_payload_key", display_name="Metadata Payload Key", value="metadata", advanced=True),
        *LCVectorStoreComponent.inputs,
        HandleInput(name="embedding", display_name="Embedding", input_types=["Embeddings"]),
        IntInput(
            name="number_of_results",
            display_name="Number of Results",
            info="Number of results to return.",
            value=4,
            advanced=True,
        ),
    ]

    def _get_content_hash(self, content: str) -> str:
        """Generate SHA256 hash of content for duplicate detection."""
        return hashlib.sha256(content.encode('utf-8')).hexdigest()
    
    def _get_existing_content_hashes(self, client, collection_name: str) -> set[str]:
        """Retrieve existing content hashes from Qdrant to check for duplicates.
        
        Always enabled - duplicates are prevented by default.
        """
        existing_hashes = set()
        
        try:
            # Scroll through existing documents to get content hashes
            offset = None
            while True:
                result, next_offset = client.scroll(
                    collection_name=collection_name,
                    limit=100,
                    offset=offset,
                    with_payload=True,
                    with_vectors=False
                )
                
                if not result:
                    break
                
                for point in result:
                    payload = point.payload or {}
                    # Check for content hash in metadata
                    metadata = payload.get(self.metadata_payload_key, {})
                    if isinstance(metadata, dict):
                        content_hash = metadata.get('content_hash')
                        if content_hash:
                            existing_hashes.add(content_hash)
                    
                    # Also check page_content for hash (for backward compatibility)
                    page_content = payload.get(self.content_payload_key, '')
                    if page_content:
                        content_hash = self._get_content_hash(str(page_content))
                        existing_hashes.add(content_hash)
                
                if next_offset is None:
                    break
                offset = next_offset
        except Exception as e:
            self.log(f"Warning: Could not retrieve existing hashes: {e}")
        
        return existing_hashes
    
    def _prepare_documents_with_deduplication(self, documents: list[Document]) -> tuple[list[Document], list[str]]:
        """Prepare documents with timestamps and duplicate checking.
        
        Returns:
            tuple: (prepared_documents, document_ids) where document_ids are content hashes
        """
        if not documents:
            return [], []
        
        # Get Qdrant client to check for duplicates
        from qdrant_client import QdrantClient
        
        server_kwargs = {
            "host": self.host or None,
            "port": int(self.port) if self.port else None,
            "grpc_port": int(self.grpc_port) if self.grpc_port else None,
            "api_key": self.api_key,
            "prefix": self.prefix,
            "timeout": int(self.timeout) if self.timeout else None,
            "path": self.path or None,
            "url": self.url or None,
        }
        server_kwargs = {k: v for k, v in server_kwargs.items() if v is not None}
        
        existing_hashes = set()
        existing_ids = set()
        
        # Always check for duplicates (standard behavior - duplicates are prevented by default)
        try:
            client = QdrantClient(**server_kwargs)
            # Check if collection exists
            try:
                collections = client.get_collections()
                collection_names = [c.name for c in collections.collections]
                if self.collection_name in collection_names:
                    existing_hashes = self._get_existing_content_hashes(client, self.collection_name)
                    # Also get existing point IDs
                    offset = None
                    while True:
                        result, next_offset = client.scroll(
                            collection_name=self.collection_name,
                            limit=100,
                            offset=offset,
                            with_payload=False,
                            with_vectors=False
                        )
                        if not result:
                            break
                        for point in result:
                            existing_ids.add(str(point.id))
                        if next_offset is None:
                            break
                        offset = next_offset
                    self.log(f"Found {len(existing_hashes)} existing content hashes and {len(existing_ids)} existing IDs in collection")
            except Exception as e:
                self.log(f"Collection may not exist yet or error checking: {e}")
        except Exception as e:
            self.log(f"Warning: Could not check for duplicates: {e}")
        
        # Prepare documents with timestamps and hash checking
        prepared_documents = []
        document_ids = []
        skipped_count = 0
        
        for doc in documents:
            # Get content for hashing
            content = doc.page_content or ""
            content_hash = self._get_content_hash(content)
            
            # Use content hash as document ID (convert to integer for Qdrant if needed)
            # Qdrant supports both UUID and integer IDs, but we'll use the hash as a string
            # For better compatibility, we can use first 16 chars of hash as integer
            try:
                # Use first 16 characters of hash as integer ID (hex to int)
                doc_id = int(content_hash[:16], 16)
            except (ValueError, TypeError):
                # Fallback: use hash of hash as integer
                doc_id = int(hashlib.md5(content_hash.encode()).hexdigest()[:15], 16)
            
            # Check for duplicates by ID or hash (always enabled - duplicates prevented by default)
            if str(doc_id) in existing_ids or content_hash in existing_hashes:
                skipped_count += 1
                self.log(f"Skipping duplicate document with hash: {content_hash[:16]}... (ID: {doc_id})")
                continue
            
            # Add content hash to metadata
            if not doc.metadata:
                doc.metadata = {}
            
            doc.metadata['content_hash'] = content_hash
            
            # Always add timestamp (standard behavior)
            doc.metadata['timestamp'] = datetime.utcnow().isoformat() + 'Z'
            doc.metadata['stored_at'] = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')
            
            prepared_documents.append(doc)
            document_ids.append(doc_id)
            existing_hashes.add(content_hash)  # Track in current batch too
            existing_ids.add(str(doc_id))
        
        if skipped_count > 0:
            self.log(f"Skipped {skipped_count} duplicate document(s)")
        
        return prepared_documents, document_ids

    @check_cached_vector_store
    def build_vector_store(self) -> Qdrant:
        qdrant_kwargs = {
            "collection_name": self.collection_name,
            "content_payload_key": self.content_payload_key,
            "metadata_payload_key": self.metadata_payload_key,
        }

        server_kwargs = {
            "host": self.host or None,
            "port": int(self.port),  # Ensure port is an integer
            "grpc_port": int(self.grpc_port),  # Ensure grpc_port is an integer
            "api_key": self.api_key,
            "prefix": self.prefix,
            # Ensure timeout is an integer
            "timeout": int(self.timeout) if self.timeout else None,
            "path": self.path or None,
            "url": self.url or None,
        }

        server_kwargs = {k: v for k, v in server_kwargs.items() if v is not None}

        # Convert DataFrame to Data if needed using parent's method
        self.ingest_data = self._prepare_ingest_data()

        documents = []
        for _input in self.ingest_data or []:
            if isinstance(_input, Data):
                documents.append(_input.to_lc_document())
            else:
                documents.append(_input)

        if not isinstance(self.embedding, Embeddings):
            msg = "Invalid embedding object"
            raise TypeError(msg)

        # Prepare documents with deduplication and timestamps
        prepared_documents, document_ids = self._prepare_documents_with_deduplication(documents)

        if prepared_documents:
            # Create vector store and add documents
            # Note: Langchain's Qdrant.add_documents doesn't support custom IDs directly
            # But we've already filtered duplicates, so we can safely add
            qdrant = Qdrant.from_documents(prepared_documents, embedding=self.embedding, **qdrant_kwargs, **server_kwargs)
            self.log(f"Added {len(prepared_documents)} document(s) to Qdrant collection '{self.collection_name}'")
        else:
            from qdrant_client import QdrantClient

            client = QdrantClient(**server_kwargs)
            qdrant = Qdrant(embeddings=self.embedding, client=client, **qdrant_kwargs)
            if documents:
                self.log("No new documents to add (all were duplicates or filtered)")

        return qdrant

    def search_documents(self) -> list[Data]:
        vector_store = self.build_vector_store()

        if self.search_query and isinstance(self.search_query, str) and self.search_query.strip():
            docs = vector_store.similarity_search(
                query=self.search_query,
                k=self.number_of_results,
            )

            data = docs_to_data(docs)
            self.status = data
            return data
        return []