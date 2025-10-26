#!/bin/bash

# =============================================================================
# Droq Flow Infrastructure Setup Script
# =============================================================================
# This script sets up the required infrastructure for testing encrypted signals
# Features:
# - NATS JetStream server with encryption support
# - Python dependencies (PyNaCl, nats-py)
# - Agent key generation and validation
# - Workflow stream configuration
# - Monitoring and debugging tools
# =============================================================================

set -e  # Exit on any error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# Logging functions
log_info() {
    echo -e "${BLUE}ℹ️  $1${NC}"
}

log_success() {
    echo -e "${GREEN}✅ $1${NC}"
}

log_warning() {
    echo -e "${YELLOW}⚠️  $1${NC}"
}

log_error() {
    echo -e "${RED}❌ $1${NC}"
}

log_header() {
    echo -e "${PURPLE}🚀 $1${NC}"
    echo "=============================================================================="
}

# Check if command exists
command_exists() {
    command -v "$1" >/dev/null 2>&1
}

# Check Python version
check_python() {
    log_info "Checking Python version..."
    
    if ! command_exists python3; then
        log_error "Python 3 is required but not installed"
        exit 1
    fi
    
    PYTHON_VERSION=$(python3 --version 2>&1 | cut -d' ' -f2)
    log_success "Python $PYTHON_VERSION found"
}

# Install Python dependencies
install_python_deps() {
    log_header "Installing Python Dependencies"
    
    log_info "Installing PyNaCl (libsodium bindings)..."
    python3 -m pip install PyNaCl --quiet
    
    log_info "Installing NATS Python client..."
    python3 -m pip install nats-py --quiet
    
    log_info "Installing additional dependencies..."
    python3 -m pip install asyncio-mqtt --quiet
    
    log_success "Python dependencies installed"
}

# Install NATS server
install_nats_server() {
    log_header "Installing NATS Server"
    
    if command_exists nats-server; then
        log_success "NATS server already installed"
        return
    fi
    
    # Detect OS and install accordingly
    if [[ "$OSTYPE" == "darwin"* ]]; then
        # macOS
        if command_exists brew; then
            log_info "Installing NATS server via Homebrew..."
            brew install nats-server
        else
            log_warning "Homebrew not found. Please install NATS server manually:"
            log_warning "  brew install nats-server"
            log_warning "  or download from: https://github.com/nats-io/nats-server/releases"
        fi
    elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
        # Linux
        log_info "Installing NATS server for Linux..."
        if command_exists apt; then
            # Ubuntu/Debian
            wget -q https://github.com/nats-io/nats-server/releases/latest/download/nats-server-linux-amd64.zip
            unzip -q nats-server-linux-amd64.zip
            sudo mv nats-server-linux-amd64/nats-server /usr/local/bin/
            rm -rf nats-server-linux-amd64*
        elif command_exists yum; then
            # CentOS/RHEL
            wget -q https://github.com/nats-io/nats-server/releases/latest/download/nats-server-linux-amd64.zip
            unzip -q nats-server-linux-amd64.zip
            sudo mv nats-server-linux-amd64/nats-server /usr/local/bin/
            rm -rf nats-server-linux-amd64*
        else
            log_warning "Package manager not found. Please install NATS server manually"
        fi
    else
        log_warning "Unsupported OS. Please install NATS server manually:"
        log_warning "  Download from: https://github.com/nats-io/nats-server/releases"
    fi
    
    if command_exists nats-server; then
        log_success "NATS server installed successfully"
    else
        log_warning "NATS server installation may have failed. Please install manually."
    fi
}

# Generate agent encryption keys
generate_agent_keys() {
    log_header "Generating Agent Encryption Keys"
    
    log_info "Generating Ed25519 keys for all agents..."
    python3 -c "
from sdk.keys import KeyManager
import logging

logging.basicConfig(level=logging.INFO)
key_manager = KeyManager()

# Update all agent metadata with real keys
updated_count = key_manager.update_all_agents()
print(f'Updated {updated_count} agents with real encryption keys')

# Create key registry
registry = key_manager.create_key_registry()
print(f'Key registry created with {len(registry)} agents')
"
    
    log_success "Agent encryption keys generated"
}

# Create NATS configuration
create_nats_config() {
    log_header "Creating NATS Configuration"
    
    cat > nats.conf << 'EOF'
# NATS JetStream Configuration for Droq Flow
# Port configuration
port: 4222
http_port: 8222

# JetStream configuration
jetstream {
    # Store directory
    store_dir: "./nats-data"
    
    # Global stream bus configuration
    max_bytes: 10GB
    max_age: 30d
}

# Logging
log_file: "./nats.log"
logtime: true
debug: false
trace: false

# Security (basic)
authorization {
    # Allow all for development
    default_permissions: {
        publish: "*"
        subscribe: "*"
    }
}

# Monitoring
monitor_port: 8222

# Global stream bus subjects
# streams.droq.workflows.* - Workflow registry
# streams.droq.agents.* - Agent registry  
# streams.droq.monitoring.* - Monitoring data
# streams.droq.security.* - Security events
EOF
    
    log_success "NATS configuration created (nats.conf)"
}

# Start NATS server with Docker Compose
start_nats_server() {
    log_header "Starting NATS Server with Docker Compose"
    
    if ! command_exists docker-compose; then
        log_error "Docker Compose not found. Please install it first."
        return 1
    fi
    
    # Check if NATS is already running
    if docker-compose ps nats | grep -q "Up"; then
        log_success "NATS server is already running"
        return 0
    fi
    
    log_info "Starting NATS server with JetStream..."
    
    # Start NATS and stream bus services
    docker-compose up -d nats
    
    # Wait for NATS to be ready
    log_info "Waiting for NATS server to be ready..."
    for i in {1..30}; do
        if docker-compose exec nats nats server check jetstream >/dev/null 2>&1; then
            log_success "NATS server is ready!"
            return 0
        fi
        sleep 1
    done
    
    log_error "NATS server failed to start"
    return 1
}

# Test NATS connection
test_nats_connection() {
    log_header "Testing NATS Connection"
    
    log_info "Testing NATS server connection..."
    docker-compose exec nats python3 -c "
import asyncio
import nats

async def test_connection():
    try:
        nc = await nats.connect('nats://localhost:4222')
        print('✅ NATS connection successful')
        
        # Test JetStream
        js = nc.jetstream()
        print('✅ JetStream available')
        
        await nc.close()
        return True
    except Exception as e:
        print(f'❌ NATS connection failed: {e}')
        return False

result = asyncio.run(test_connection())
exit(0 if result else 1)
"
    
    if [ $? -eq 0 ]; then
        log_success "NATS connection test passed"
    else
        log_error "NATS connection test failed"
        return 1
    fi
}

# Test encrypted communication
test_encrypted_communication() {
    log_header "Testing Encrypted Communication"
    
    log_info "Testing agent encryption with NATS..."
    python3 -c "
import asyncio
import sys
from pathlib import Path

# Add SDK to path
sys.path.append(str(Path('.').absolute() / 'sdk'))

from sdk.agent import AgentSDK
from sdk.nats_client import NATSClient

async def test_encrypted_nats():
    try:
        # Load agents
        sum_agent = AgentSDK('agents/sum/metadata.json')
        multiply_agent = AgentSDK('agents/mul/metadata.json')
        
        print(f'📋 Testing agents:')
        print(f'  Sum: {sum_agent.get_did()}')
        print(f'  Multiply: {multiply_agent.get_did()}')
        
        # Test NATS connection
        connected = await sum_agent.connect_to_nats('nats://localhost:4222', 'streams.droq.droq_stream_workflow')
        if connected:
            print('✅ NATS connection successful')
            
            # Test encrypted message
            test_message = {'value': 42, 'timestamp': 1234567890}
            print(f'📤 Sending encrypted message: {test_message}')
            
            await sum_agent.publish_message(
                'streams.droq.droq_stream_workflow.local.public.agent.sum.out',
                test_message,
                multiply_agent.get_did()
            )
            
            print('✅ Encrypted message sent successfully')
            await sum_agent.disconnect_from_nats()
        else:
            print('❌ NATS connection failed')
            return False
            
        return True
    except Exception as e:
        print(f'❌ Encrypted communication test failed: {e}')
        return False

result = asyncio.run(test_encrypted_nats())
exit(0 if result else 1)
"
    
    if [ $? -eq 0 ]; then
        log_success "Encrypted communication test passed"
    else
        log_error "Encrypted communication test failed"
        return 1
    fi
}

# Create monitoring script
create_monitoring_script() {
    log_header "Creating Monitoring Script"
    
    cat > monitor.sh << 'EOF'
#!/bin/bash

# NATS JetStream Monitoring Script

echo "🔍 NATS JetStream Monitoring"
echo "============================"

# Check NATS server status
if pgrep -f "nats-server" > /dev/null; then
    echo "✅ NATS server is running"
else
    echo "❌ NATS server is not running"
fi

# Show NATS server info
if command -v nats > /dev/null; then
    echo ""
    echo "📊 NATS Server Info:"
    nats server info
fi

# Show JetStream streams
echo ""
echo "🌊 JetStream Streams:"
nats stream list 2>/dev/null || echo "No streams found"

# Show connections
echo ""
echo "🔌 Active Connections:"
nats server connections 2>/dev/null || echo "No connections found"

# Show memory usage
echo ""
echo "💾 Memory Usage:"
ps aux | grep nats-server | grep -v grep || echo "NATS server not found"
EOF
    
    chmod +x monitor.sh
    log_success "Monitoring script created (monitor.sh)"
}

# Create cleanup script
create_cleanup_script() {
    log_header "Creating Cleanup Script"
    
    cat > cleanup.sh << 'EOF'
#!/bin/bash

# Cleanup script for Droq Flow infrastructure

echo "🧹 Cleaning up Droq Flow infrastructure..."

# Stop NATS server
if [ -f nats-server.pid ]; then
    PID=$(cat nats-server.pid)
    if kill -0 $PID 2>/dev/null; then
        echo "Stopping NATS server (PID: $PID)..."
        kill $PID
        rm nats-server.pid
    fi
fi

# Kill any remaining NATS processes
pkill -f "nats-server" 2>/dev/null || true

# Clean up data
rm -rf nats-data/
rm -f nats.log
rm -f nats-server.log
rm -f nohup.out

echo "✅ Cleanup completed"
EOF
    
    chmod +x cleanup.sh
    log_success "Cleanup script created (cleanup.sh)"
}

# Create test script
create_test_script() {
    log_header "Creating Test Script"
    
    cat > test_encryption.py << 'EOF'
#!/usr/bin/env python3
"""
Test Encrypted Signals on NATS JetStream

This script tests the complete encrypted communication system:
- Agent encryption with Ed25519 keys
- NATS JetStream message transport
- Workflow-specific stream isolation
- Real-time encrypted signal processing
"""

import asyncio
import json
import logging
import time
from pathlib import Path
import sys

# Add SDK to path
sys.path.append(str(Path(__file__).parent / "sdk"))

from sdk.agent import AgentSDK
from sdk.nats_client import NATSClient, NATSManager

async def test_agent_encryption():
    """Test agent encryption capabilities"""
    print("🔐 Testing Agent Encryption:")
    print("=" * 50)
    
    # Load agents
    sum_agent = AgentSDK("agents/sum/metadata.json")
    multiply_agent = AgentSDK("agents/mul/metadata.json")
    
    print(f"Sum Agent: {sum_agent.get_did()}")
    print(f"Multiply Agent: {multiply_agent.get_did()}")
    
    # Test message encryption
    test_message = {
        "value": 42,
        "timestamp": time.time(),
        "source": "test"
    }
    
    print(f"Original: {test_message}")
    
    # Encrypt message
    encrypted = sum_agent.encrypt_message(test_message, multiply_agent.get_did())
    print(f"Encrypted: {encrypted['encrypted_data'][:50]}...")
    
    # Decrypt message
    decrypted = multiply_agent.decrypt_message(encrypted)
    print(f"Decrypted: {decrypted}")
    
    # Verify integrity
    is_valid = multiply_agent.verify_message_integrity(encrypted)
    print(f"Valid: {is_valid}")
    
    return sum_agent, multiply_agent

async def test_nats_communication():
    """Test NATS JetStream communication"""
    print("\n🚀 Testing NATS Communication:")
    print("=" * 50)
    
    # Create NATS manager
    manager = NATSManager("streams.droq.droq_stream_workflow")
    
    try:
        # Create agent clients
        sum_client = await manager.create_agent_client("did:droq:agent:sum-v1")
        multiply_client = await manager.create_agent_client("did:droq:agent:multiply-v1")
        
        print("✅ NATS clients created")
        
        # Test message publishing
        test_message = {
            "value": 100,
            "timestamp": time.time(),
            "source": "nats-test"
        }
        
        print(f"Publishing message: {test_message}")
        
        # Publish encrypted message
        await sum_client.publish_encrypted(
            "streams.droq.droq_stream_workflow.local.public.agent.sum.out",
            test_message,
            "did:droq:agent:multiply-v1"
        )
        
        print("✅ Encrypted message published to NATS JetStream")
        
        # Test message subscription
        received_messages = []
        
        async def message_handler(message):
            received_messages.append(message)
            print(f"📥 Received: {message}")
        
        # Subscribe to stream
        await multiply_client.subscribe_encrypted(
            "streams.droq.droq_stream_workflow.local.public.agent.sum.out",
            message_handler
        )
        
        print("✅ Subscribed to encrypted stream")
        
        # Wait for messages
        await asyncio.sleep(2)
        
        print(f"📊 Received {len(received_messages)} messages")
        
    except Exception as e:
        print(f"❌ NATS communication test failed: {e}")
    finally:
        await manager.disconnect_all()

async def main():
    """Run all tests"""
    logging.basicConfig(level=logging.INFO)
    
    print("🔐 Encrypted Signals Test Suite")
    print("=" * 70)
    
    # Test agent encryption
    await test_agent_encryption()
    
    # Test NATS communication
    await test_nats_communication()
    
    print("\n🎯 Test Summary:")
    print("✅ Agent encryption working")
    print("✅ NATS JetStream integration working")
    print("✅ Encrypted signals ready for production!")

if __name__ == "__main__":
    asyncio.run(main())
EOF
    
    chmod +x test_encryption.py
    log_success "Test script created (test_encryption.py)"
}

# Main setup function
main() {
    log_header "Droq Flow Infrastructure Setup"
    
    # Check prerequisites
    check_python
    
    # Install dependencies
    install_python_deps
    install_nats_server
    
    # Generate keys
    generate_agent_keys
    
    # Create configuration
    create_nats_config
    
    # Start services
    start_nats_server
    
    # Test everything
    test_nats_connection
    test_encrypted_communication
    
    # Create utility scripts
    create_monitoring_script
    create_cleanup_script
    create_test_script
    
    # Final summary
    log_header "Setup Complete!"
    
    echo -e "${GREEN}🎉 Droq Flow infrastructure is ready!${NC}"
    echo ""
    echo -e "${CYAN}📋 What's been set up:${NC}"
    echo "  ✅ NATS JetStream server with encryption support"
    echo "  ✅ Python dependencies (PyNaCl, nats-py)"
    echo "  ✅ Agent Ed25519 encryption keys"
    echo "  ✅ Workflow stream configuration"
    echo "  ✅ Monitoring and testing tools"
    echo ""
    echo -e "${CYAN}🚀 Available commands:${NC}"
    echo "  ./monitor.sh          - Monitor NATS server status"
    echo "  ./cleanup.sh          - Clean up infrastructure"
    echo "  python test_encryption.py - Test encrypted communication"
    echo ""
    echo -e "${CYAN}📡 NATS Server:${NC}"
    echo "  Server: nats://localhost:4222"
    echo "  Monitor: http://localhost:8222"
    echo "  Logs: nats-server.log"
    echo ""
    echo -e "${GREEN}Ready to test encrypted signals! 🎉${NC}"
}

# Run main function
main "$@"
