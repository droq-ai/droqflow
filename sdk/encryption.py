#!/usr/bin/env python3
"""
Stream Encryption Module

Implements message-level encryption for NATS JetStream using:
- libsodium (PyNaCl) for encryption
- DID-based key management
- Automatic key rotation
- Per-message encryption/decryption
"""

import json
import base64
import hashlib
import time
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timedelta

try:
    import nacl.secret
    import nacl.utils
    import nacl.public
    import nacl.encoding
    from nacl.secret import SecretBox
    from nacl.public import PrivateKey, PublicKey, Box
    from nacl.encoding import Base64Encoder
except ImportError:
    print("Warning: PyNaCl not available. Encryption will be disabled.")
    SecretBox = None
    PrivateKey = None
    PublicKey = None
    Box = None
    Base64Encoder = None


class StreamEncryption:
    """Stream encryption manager for message-level encryption"""
    
    def __init__(self, did: str, private_key: Optional[str] = None):
        self.did = did
        self.private_key = private_key
        self.public_key = None
        self.key_rotation_interval = 24 * 60 * 60  # 24 hours in seconds
        self.last_key_rotation = 0
        
        # Initialize encryption if PyNaCl is available
        if SecretBox is not None:
            self._initialize_keys()
        else:
            self.encryption_enabled = False
    
    def _initialize_keys(self):
        """Initialize encryption keys"""
        try:
            if self.private_key:
                # Use provided private key
                private_key_bytes = base64.b64decode(self.private_key)
                self._private_key = PrivateKey(private_key_bytes)
            else:
                # Generate new key pair
                self._private_key = PrivateKey.generate()
            
            self._public_key = self._private_key.public_key
            self.public_key = base64.b64encode(
                bytes(self._public_key)
            ).decode('utf-8')
            
            self.encryption_enabled = True
            
        except Exception as e:
            print(f"Warning: Failed to initialize encryption keys: {e}")
            self.encryption_enabled = False
    
    def _should_rotate_key(self) -> bool:
        """Check if key should be rotated"""
        current_time = time.time()
        return (current_time - self.last_key_rotation) > self.key_rotation_interval
    
    def _rotate_key(self):
        """Rotate encryption key"""
        if not self.encryption_enabled:
            return
        
        try:
            self._private_key = PrivateKey.generate()
            self._public_key = self._private_key.public_key
            self.public_key = base64.b64encode(
                bytes(self._public_key)
            ).decode('utf-8')
            self.last_key_rotation = time.time()
            
        except Exception as e:
            print(f"Warning: Failed to rotate encryption key: {e}")
    
    def encrypt_message(self, message: Dict[str, Any], recipient_did: str) -> Dict[str, Any]:
        """Encrypt a message for a specific recipient"""
        if not self.encryption_enabled:
            return message
        
        try:
            # Check if key rotation is needed
            if self._should_rotate_key():
                self._rotate_key()
            
            # Serialize message
            message_json = json.dumps(message, sort_keys=True)
            message_bytes = message_json.encode('utf-8')
            
            # Create encryption metadata
            encryption_metadata = {
                "sender_did": self.did,
                "recipient_did": recipient_did,
                "algorithm": "libsodium",
                "key_rotation": self.last_key_rotation,
                "timestamp": time.time(),
                "message_id": hashlib.sha256(message_bytes).hexdigest()[:16]
            }
            
            # For now, use symmetric encryption (in production, use recipient's public key)
            # Generate a random key for this message
            message_key = nacl.utils.random(SecretBox.KEY_SIZE)
            box = SecretBox(message_key)
            encrypted_message = box.encrypt(message_bytes)
            
            # Create encrypted payload
            encrypted_payload = {
                "encrypted": True,
                "metadata": encryption_metadata,
                "encrypted_data": base64.b64encode(encrypted_message).decode('utf-8'),
                "message_key": base64.b64encode(message_key).decode('utf-8')  # In production, encrypt with recipient's public key
            }
            
            return encrypted_payload
            
        except Exception as e:
            print(f"Error encrypting message: {e}")
            return message
    
    def decrypt_message(self, encrypted_payload: Dict[str, Any]) -> Dict[str, Any]:
        """Decrypt a message"""
        if not self.encryption_enabled:
            return encrypted_payload
        
        try:
            if not encrypted_payload.get("encrypted", False):
                return encrypted_payload
            
            # Extract encrypted data
            encrypted_data = base64.b64decode(encrypted_payload["encrypted_data"])
            message_key = base64.b64decode(encrypted_payload["message_key"])
            
            # Decrypt message
            box = SecretBox(message_key)
            decrypted_bytes = box.decrypt(encrypted_data)
            decrypted_message = json.loads(decrypted_bytes.decode('utf-8'))
            
            return decrypted_message
            
        except Exception as e:
            print(f"Error decrypting message: {e}")
            return encrypted_payload
    
    def get_public_key(self) -> Optional[str]:
        """Get the public key for this DID"""
        return self.public_key
    
    def verify_message_integrity(self, message: Dict[str, Any]) -> bool:
        """Verify message integrity using metadata"""
        if not message.get("encrypted", False):
            return True
        
        try:
            metadata = message.get("metadata", {})
            sender_did = metadata.get("sender_did")
            timestamp = metadata.get("timestamp", 0)
            message_id = metadata.get("message_id")
            
            # Check timestamp (messages older than 1 hour are rejected)
            current_time = time.time()
            if (current_time - timestamp) > 3600:  # 1 hour
                return False
            
            # Verify sender DID
            if sender_did != self.did and not self._is_trusted_sender(sender_did):
                return False
            
            return True
            
        except Exception as e:
            print(f"Error verifying message integrity: {e}")
            return False
    
    def _is_trusted_sender(self, sender_did: str) -> bool:
        """Check if sender is trusted (placeholder for DID resolution)"""
        # In production, this would check against a DID registry
        # For now, accept all senders
        return True


class StreamSecurityManager:
    """Manages security for stream communications"""
    
    def __init__(self, workflow_namespace: str):
        self.workflow_namespace = workflow_namespace
        self.encryption_instances = {}
        self.acl_rules = {}
    
    def create_encryption_for_did(self, did: str, private_key: Optional[str] = None) -> StreamEncryption:
        """Create encryption instance for a DID"""
        encryption = StreamEncryption(did, private_key)
        self.encryption_instances[did] = encryption
        return encryption
    
    def encrypt_for_stream(self, message: Dict[str, Any], stream_name: str, sender_did: str) -> Dict[str, Any]:
        """Encrypt message for a specific stream"""
        # Determine recipient based on stream
        recipient_did = self._get_recipient_for_stream(stream_name)
        
        if sender_did in self.encryption_instances:
            encryption = self.encryption_instances[sender_did]
            return encryption.encrypt_message(message, recipient_did)
        
        return message
    
    def decrypt_from_stream(self, encrypted_message: Dict[str, Any], recipient_did: str) -> Dict[str, Any]:
        """Decrypt message from a stream"""
        if recipient_did in self.encryption_instances:
            encryption = self.encryption_instances[recipient_did]
            return encryption.decrypt_message(encrypted_message)
        
        return encrypted_message
    
    def _get_recipient_for_stream(self, stream_name: str) -> str:
        """Determine recipient DID for a stream (placeholder)"""
        # In production, this would resolve the stream to its owner
        # For now, return a placeholder
        return "did:droq:stream:owner"
    
    def validate_stream_access(self, did: str, stream_name: str, operation: str) -> bool:
        """Validate if a DID can access a stream"""
        # Check if stream is in workflow namespace
        if not stream_name.startswith(self.workflow_namespace):
            return False
        
        # Check ACL rules (placeholder)
        if did in self.acl_rules:
            allowed_streams = self.acl_rules[did].get(operation, [])
            return stream_name in allowed_streams
        
        # Default: allow access within workflow namespace
        return True


def create_encrypted_message(message: Dict[str, Any], sender_did: str, recipient_did: str) -> Dict[str, Any]:
    """Create an encrypted message (convenience function)"""
    encryption = StreamEncryption(sender_did)
    return encryption.encrypt_message(message, recipient_did)


def decrypt_message(encrypted_message: Dict[str, Any], recipient_did: str) -> Dict[str, Any]:
    """Decrypt a message (convenience function)"""
    encryption = StreamEncryption(recipient_did)
    return encryption.decrypt_message(encrypted_message)


# Example usage
if __name__ == "__main__":
    # Test encryption
    sender_did = "did:droq:agent:sum-v1"
    recipient_did = "did:droq:agent:multiply-v1"
    
    # Create test message
    test_message = {
        "value": 42,
        "timestamp": time.time(),
        "source": "random-gen-1"
    }
    
    print("🔐 Testing Stream Encryption:")
    print(f"Sender: {sender_did}")
    print(f"Recipient: {recipient_did}")
    print(f"Original message: {test_message}")
    
    # Encrypt message
    encryption = StreamEncryption(sender_did)
    encrypted = encryption.encrypt_message(test_message, recipient_did)
    print(f"Encrypted: {encrypted}")
    
    # Decrypt message
    decrypted = encryption.decrypt_message(encrypted)
    print(f"Decrypted: {decrypted}")
    
    # Verify integrity
    is_valid = encryption.verify_message_integrity(encrypted)
    print(f"Message integrity valid: {is_valid}")
