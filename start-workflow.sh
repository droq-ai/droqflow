#!/bin/bash

# Droq Workflow Startup Script
# Transforms flow.yml into Dapr-based infrastructure orchestration

set -e

echo "🚀 Starting Droq Workflow Infrastructure"
echo "======================================"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Function to print colored output
print_status() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

print_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

print_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

print_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    print_error "Docker is not running. Please start Docker and try again."
    exit 1
fi

# Check if Docker Compose is available
if ! command -v docker-compose &> /dev/null; then
    print_error "Docker Compose is not installed. Please install Docker Compose and try again."
    exit 1
fi

# Create necessary directories
print_status "Creating necessary directories..."
mkdir -p nats-data redis-data grafana-data monitoring/rules

# Stop any existing containers
print_status "Stopping any existing containers..."
docker-compose -f docker-compose.workflow.yml down --remove-orphans || true

# Build all images
print_status "Building Docker images..."
docker-compose -f docker-compose.workflow.yml build --parallel

# Start shared infrastructure first
print_status "Starting shared infrastructure (NATS + Dapr)..."
docker-compose -f docker-compose.workflow.yml up -d nats dapr-placement dapr-redis dapr-zipkin dapr-scheduler

# Wait for shared infrastructure to be ready
print_status "Waiting for shared infrastructure to be ready..."
sleep 10

# Check NATS health
print_status "Checking NATS health..."
for i in {1..30}; do
    if curl -s http://localhost:8222/varz > /dev/null 2>&1; then
        print_success "NATS is ready"
        break
    fi
    if [ $i -eq 30 ]; then
        print_warning "NATS health check failed, but continuing..."
        break
    fi
    sleep 2
done

# Start workflow orchestrator
print_status "Starting workflow orchestrator..."
docker-compose -f docker-compose.workflow.yml up -d workflow-orchestrator

# Wait for orchestrator to be ready
print_status "Waiting for workflow orchestrator to be ready..."
sleep 5

# Start source agents
print_status "Starting source agents..."
docker-compose -f docker-compose.workflow.yml up -d source1 source2 source3 source4

# Wait for source agents to be ready
print_status "Waiting for source agents to be ready..."
sleep 5

# Start compute agents
print_status "Starting compute agents..."
docker-compose -f docker-compose.workflow.yml up -d agent_sum agent_multiply

# Wait for compute agents to be ready
print_status "Waiting for compute agents to be ready..."
sleep 5

# Start conditional agents
print_status "Starting conditional agents..."
docker-compose -f docker-compose.workflow.yml up -d agent_modulo agent_divide operator-condition

# Wait for conditional agents to be ready
print_status "Waiting for conditional agents to be ready..."
sleep 5

# Start sink agents
print_status "Starting sink agents..."
docker-compose -f docker-compose.workflow.yml up -d sink_console sink_database sink_metrics

# Start operator agents
print_status "Starting operator agents..."
docker-compose -f docker-compose.workflow.yml up -d operator-merge operator-split

# Start monitoring
print_status "Starting monitoring stack..."
docker-compose -f docker-compose.workflow.yml up -d prometheus grafana jaeger

# Wait for all services to be ready
print_status "Waiting for all services to be ready..."
sleep 10

# Display status
print_success "🎉 Droq Workflow Infrastructure Started Successfully!"
echo ""
echo "📊 Monitoring URLs:"
echo "  - Grafana: http://localhost:3000 (admin/admin)"
echo "  - Prometheus: http://localhost:9090"
echo "  - Jaeger: http://localhost:16686"
echo "  - NATS Monitoring: http://localhost:8222"
echo ""
echo "🔧 Dapr Components:"
echo "  - Placement: localhost:50006"
echo "  - Redis: localhost:6379"
echo "  - Zipkin: localhost:9411"
echo "  - Scheduler: localhost:50007"
echo ""
echo "📋 Workflow Agents:"
echo "  - Source Agents: source1, source2, source3, source4"
echo "  - Compute Agents: agent_sum, agent_multiply"
echo "  - Conditional Agents: agent_modulo, agent_divide"
echo "  - Sink Agents: sink_console, sink_database, sink_metrics"
echo "  - Operator Agents: operator-condition, operator-merge, operator-split"
echo ""
echo "🛑 To stop the workflow:"
echo "  docker-compose -f docker-compose.workflow.yml down"
echo ""
print_success "Workflow is now running! Check the logs with:"
echo "  docker-compose -f docker-compose.workflow.yml logs -f"
