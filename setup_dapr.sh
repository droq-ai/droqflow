#!/bin/bash

# =============================================================================
# Droq Dapr Workflow Setup Script
# =============================================================================
# This script sets up Dapr for workflow orchestration with NATS streaming
# Features:
# - Dapr installation and configuration
# - NATS JetStream integration
# - Workflow orchestration setup
# - Real-time monitoring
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

# Install Dapr CLI
install_dapr_cli() {
    log_header "Installing Dapr CLI"
    
    if command_exists dapr; then
        log_success "Dapr CLI already installed"
        return 0
    fi
    
    log_info "Installing Dapr CLI..."
    
    # Install Dapr CLI
    if [[ "$OSTYPE" == "darwin"* ]]; then
        # macOS
        brew install dapr/tap/dapr-cli
    elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
        # Linux
        wget -q https://github.com/dapr/cli/releases/latest/download/dapr_linux_amd64.tar.gz
        tar -xzf dapr_linux_amd64.tar.gz
        sudo mv dapr /usr/local/bin/
        rm dapr_linux_amd64.tar.gz
    else
        log_error "Unsupported OS: $OSTYPE"
        return 1
    fi
    
    log_success "Dapr CLI installed successfully"
}

# Initialize Dapr
initialize_dapr() {
    log_header "Initializing Dapr"
    
    log_info "Initializing Dapr runtime..."
    dapr init
    
    log_success "Dapr initialized successfully"
}

# Install Python dependencies
install_python_deps() {
    log_header "Installing Python Dependencies"
    
    log_info "Installing required Python packages..."
    pip install -r requirements.txt
    
    log_success "Python dependencies installed"
}

# Start NATS server
start_nats_server() {
    log_header "Starting NATS Server"
    
    if command_exists nats-server; then
        log_info "Starting NATS server..."
        nohup nats-server --jetstream --store_dir=./nats-data > nats-server.log 2>&1 &
        NATS_PID=$!
        echo $NATS_PID > nats-server.pid
        
        # Wait for NATS to be ready
        log_info "Waiting for NATS server to be ready..."
        sleep 3
        
        if pgrep -f "nats-server" > /dev/null; then
            log_success "NATS server started successfully (PID: $NATS_PID)"
        else
            log_error "Failed to start NATS server"
            return 1
        fi
    else
        log_error "NATS server not found. Please install it first."
        return 1
    fi
}

# Start Redis server
start_redis_server() {
    log_header "Starting Redis Server"
    
    if command_exists redis-server; then
        log_info "Starting Redis server..."
        nohup redis-server > redis-server.log 2>&1 &
        REDIS_PID=$!
        echo $REDIS_PID > redis-server.pid
        
        # Wait for Redis to be ready
        log_info "Waiting for Redis server to be ready..."
        sleep 2
        
        if pgrep -f "redis-server" > /dev/null; then
            log_success "Redis server started successfully (PID: $REDIS_PID)"
        else
            log_error "Failed to start Redis server"
            return 1
        fi
    else
        log_error "Redis server not found. Please install it first."
        return 1
    fi
}

# Test Dapr setup
test_dapr_setup() {
    log_header "Testing Dapr Setup"
    
    log_info "Testing Dapr CLI..."
    if dapr --version; then
        log_success "Dapr CLI working"
    else
        log_error "Dapr CLI not working"
        return 1
    fi
    
    log_info "Testing Dapr runtime..."
    if dapr status; then
        log_success "Dapr runtime working"
    else
        log_error "Dapr runtime not working"
        return 1
    fi
}

# Create monitoring script
create_monitoring_script() {
    log_header "Creating Monitoring Script"
    
    cat > monitor_dapr.sh << 'EOF'
#!/bin/bash

echo "🔍 Droq Dapr Workflow Monitoring"
echo "================================="

echo "📊 Dapr Status:"
dapr status

echo ""
echo "📡 NATS Status:"
if pgrep -f "nats-server" > /dev/null; then
    echo "✅ NATS Server: Running"
else
    echo "❌ NATS Server: Not running"
fi

echo ""
echo "🗄️  Redis Status:"
if pgrep -f "redis-server" > /dev/null; then
    echo "✅ Redis Server: Running"
else
    echo "❌ Redis Server: Not running"
fi

echo ""
echo "🐳 Docker Status:"
if command -v docker-compose >/dev/null 2>&1; then
    echo "✅ Docker Compose: Available"
else
    echo "❌ Docker Compose: Not available"
fi

echo ""
echo "📋 Recent Logs:"
echo "NATS Server:"
tail -5 nats-server.log 2>/dev/null || echo "No NATS logs found"

echo ""
echo "Redis Server:"
tail -5 redis-server.log 2>/dev/null || echo "No Redis logs found"
EOF
    
    chmod +x monitor_dapr.sh
    log_success "Monitoring script created (monitor_dapr.sh)"
}

# Create cleanup script
create_cleanup_script() {
    log_header "Creating Cleanup Script"
    
    cat > cleanup_dapr.sh << 'EOF'
#!/bin/bash

echo "🧹 Cleaning up Droq Dapr setup..."

# Stop NATS server
if [ -f nats-server.pid ]; then
    PID=$(cat nats-server.pid)
    if kill -0 $PID 2>/dev/null; then
        kill $PID
        echo "✅ NATS server stopped"
    fi
    rm nats-server.pid
fi

# Stop Redis server
if [ -f redis-server.pid ]; then
    PID=$(cat redis-server.pid)
    if kill -0 $PID 2>/dev/null; then
        kill $PID
        echo "✅ Redis server stopped"
    fi
    rm redis-server.pid
fi

# Clean up logs
rm -f nats-server.log redis-server.log

# Clean up data directories
rm -rf nats-data redis-data

echo "✅ Cleanup completed"
EOF
    
    chmod +x cleanup_dapr.sh
    log_success "Cleanup script created (cleanup_dapr.sh)"
}

# Main setup function
main() {
    log_header "Droq Dapr Workflow Setup"
    
    # Install Dapr CLI
    install_dapr_cli
    
    # Initialize Dapr
    initialize_dapr
    
    # Install Python dependencies
    install_python_deps
    
    # Start NATS server
    start_nats_server
    
    # Start Redis server
    start_redis_server
    
    # Test setup
    test_dapr_setup
    
    # Create utility scripts
    create_monitoring_script
    create_cleanup_script
    
    # Final summary
    log_header "Setup Complete!"
    
    echo -e "${GREEN}🎉 Droq Dapr workflow infrastructure is ready!${NC}"
    echo ""
    echo -e "${CYAN}📋 What's been set up:${NC}"
    echo "  ✅ Dapr CLI and runtime"
    echo "  ✅ NATS JetStream server"
    echo "  ✅ Redis server for state management"
    echo "  ✅ Python dependencies"
    echo "  ✅ Monitoring and cleanup scripts"
    echo ""
    echo -e "${CYAN}🚀 Next steps:${NC}"
    echo "  1. Run: python example_dapr.py"
    echo "  2. Or: docker-compose -f compose-dapr.yml up"
    echo "  3. Monitor: ./monitor_dapr.sh"
    echo "  4. Cleanup: ./cleanup_dapr.sh"
    echo ""
    echo -e "${YELLOW}💡 Tips:${NC}"
    echo "  - Use 'dapr status' to check Dapr runtime"
    echo "  - Use 'dapr logs' to view application logs"
    echo "  - Use 'dapr stop' to stop Dapr applications"
}

# Run main function
main "$@"
