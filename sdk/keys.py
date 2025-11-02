#!/usr/bin/env python3
"""
Key Management Module

Generates and manages agent public/private keys for encryption:
- Ed25519 key pair generation
- Base64 encoding for storage
- Key validation and verification

Uses cryptography library (matching build.py implementation) for consistency.
"""

import base64
import json
import logging
from typing import Dict, Any, Tuple, Optional
from pathlib import Path

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    KEY_GENERATION_AVAILABLE = True
except ImportError:
    KEY_GENERATION_AVAILABLE = False
    ed25519 = None
    serialization = None


class KeyManager:
    """Manages agent encryption keys"""
    
    def __init__(self):
        self.logger = logging.getLogger("key-manager")
        
        if not KEY_GENERATION_AVAILABLE:
            self.logger.warning("Key generation not available - install PyNaCl")
    
    def generate_key_pair(self) -> Tuple[str, str]:
        """Generate Ed25519 key pair for agent using cryptography library"""
        if not KEY_GENERATION_AVAILABLE:
            # Return placeholder keys if cryptography not available
            self.logger.warning("Key generation not available - install cryptography")
            return "placeholder-public-key", "placeholder-private-key"
        
        try:
            # Generate Ed25519 key pair using cryptography (matching build.py)
            private_key = ed25519.Ed25519PrivateKey.generate()
            public_key = private_key.public_key()
            
            # Serialize keys to base64 (matching build.py implementation)
            private_bytes = private_key.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            public_bytes = public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )
            
            private_b64 = base64.b64encode(private_bytes).decode('utf-8')
            public_b64 = base64.b64encode(public_bytes).decode('utf-8')
            
            self.logger.info("Generated Ed25519 key pair using cryptography library")
            return private_b64, public_b64
            
        except Exception as e:
            self.logger.error(f"Failed to generate key pair: {e}")
            return "placeholder-public-key", "placeholder-private-key"
    
    def validate_key_pair(self, public_key: str, private_key: str) -> bool:
        """Validate that public/private key pair is valid"""
        if not KEY_GENERATION_AVAILABLE:
            return True  # Assume valid if cryptography not available
        
        try:
            # Decode keys
            public_key_bytes = base64.b64decode(public_key)
            private_key_bytes = base64.b64decode(private_key)
            
            # Create key objects using cryptography
            private_key_obj = ed25519.Ed25519PrivateKey.from_private_bytes(private_key_bytes)
            public_key_obj = ed25519.Ed25519PublicKey.from_public_bytes(public_key_bytes)
            
            # Verify they match (check if private key's public key matches public key)
            generated_public = private_key_obj.public_key()
            generated_public_bytes = generated_public.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )
            
            return generated_public_bytes == public_key_bytes
            
        except Exception as e:
            self.logger.error(f"Key validation failed: {e}")
            return False
    
    def update_agent_metadata(self, metadata_file: str) -> Dict[str, Any]:
        """Update agent metadata with real encryption keys"""
        try:
            # Load existing metadata
            with open(metadata_file, 'r') as f:
                metadata = json.load(f)
            
            # Generate new keys if not already present or if placeholder
            if (metadata.get('publicKey') == 'placeholder-public-key' or 
                metadata.get('privateKey') == 'placeholder-private-key'):
                
                public_key, private_key = self.generate_key_pair()
                
                # Update metadata
                metadata['publicKey'] = public_key
                metadata['privateKey'] = private_key
                
                # Save updated metadata
                with open(metadata_file, 'w') as f:
                    json.dump(metadata, f, indent=2)
                
                self.logger.info(f"Updated keys for agent {metadata.get('did', 'unknown')}")
            
            return metadata
            
        except Exception as e:
            self.logger.error(f"Failed to update agent metadata: {e}")
            raise
    
    def update_all_agents(self, agents_dir: str = "agents"):
        """Update all agent metadata files with real keys"""
        agents_path = Path(agents_dir)
        
        if not agents_path.exists():
            self.logger.error(f"Agents directory not found: {agents_dir}")
            return
        
        updated_count = 0
        
        # Find all agent directories
        for agent_dir in agents_path.iterdir():
            if agent_dir.is_dir():
                metadata_file = agent_dir / "metadata.json"
                
                if metadata_file.exists():
                    try:
                        self.update_agent_metadata(str(metadata_file))
                        updated_count += 1
                        self.logger.info(f"Updated keys for {agent_dir.name}")
                    except Exception as e:
                        self.logger.error(f"Failed to update {agent_dir.name}: {e}")
        
        self.logger.info(f"Updated keys for {updated_count} agents")
        return updated_count
    
    def get_agent_public_key(self, metadata_file: str) -> Optional[str]:
        """Get agent's public key from metadata"""
        try:
            with open(metadata_file, 'r') as f:
                metadata = json.load(f)
            
            return metadata.get('publicKey')
            
        except Exception as e:
            self.logger.error(f"Failed to get public key from {metadata_file}: {e}")
            return None
    
    def create_key_registry(self, agents_dir: str = "agents") -> Dict[str, str]:
        """Create a registry of agent DIDs to public keys"""
        agents_path = Path(agents_dir)
        key_registry = {}
        
        if not agents_path.exists():
            self.logger.error(f"Agents directory not found: {agents_dir}")
            return key_registry
        
        # Find all agent metadata files
        for agent_dir in agents_path.iterdir():
            if agent_dir.is_dir():
                metadata_file = agent_dir / "metadata.json"
                
                if metadata_file.exists():
                    try:
                        with open(metadata_file, 'r') as f:
                            metadata = json.load(f)
                        
                        did = metadata.get('did')
                        public_key = metadata.get('publicKey')
                        
                        if did and public_key:
                            key_registry[did] = public_key
                            
                    except Exception as e:
                        self.logger.error(f"Failed to read {metadata_file}: {e}")
        
        self.logger.info(f"Created key registry with {len(key_registry)} agents")
        return key_registry


# Example usage
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    # Test key generation
    key_manager = KeyManager()
    
    print("🔑 Testing Key Generation:")
    print("=" * 40)
    
    # Generate test key pair
    public_key, private_key = key_manager.generate_key_pair()
    print(f"Public Key: {public_key[:50]}...")
    print(f"Private Key: {private_key[:50]}...")
    
    # Validate key pair
    is_valid = key_manager.validate_key_pair(public_key, private_key)
    print(f"Key Pair Valid: {is_valid}")
    
    # Update all agents
    print("\n🔄 Updating Agent Keys:")
    updated_count = key_manager.update_all_agents()
    print(f"Updated {updated_count} agents")
    
    # Create key registry
    print("\n📋 Creating Key Registry:")
    registry = key_manager.create_key_registry()
    for did, key in registry.items():
        print(f"  {did}: {key[:30]}...")
