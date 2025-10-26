#!/bin/bash

# Droq Workflow Management Script
# Manages the entire workflow infrastructure

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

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

show_help() {
    echo "Droq Workflow Management Script"
    echo "==============================="
    echo ""
    echo "Usage: $0 [COMMAND]"
    echo ""
    echo "Commands:"
    echo "  start       Start the entire workflow infrastructure"
    echo "  stop        Stop the entire workflow infrastructure"
    echo "  restart     Restart the entire workflow infrastructure"
    echo "  status      Show status of all services"
    echo "  logs        Show logs for all services"
    echo "  logs [service] Show logs for specific service"
    echo "  build       Build all Docker images"
    echo "  clean       Clean up all containers and volumes"
    echo "  monitor     Open monitoring dashboards"
    echo "  help        Show this help message"
    echo ""
    echo "Examples:"
    echo "  $0 start                    # Start the workflow"
    echo "  $0 logs workflow-orchestrator  # Show orchestrator logs"
    echo "  $0 status                  # Check service status"
    echo "  $0 monitor                 # Open monitoring dashboards"
}

start_workflow() {
    print_status "Starting Droq Workflow Infrastructure..."
    ./start-workflow.sh
}

stop_workflow() {
    print_status "Stopping Droq Workflow Infrastructure..."
    docker-compose -f docker-compose.workflow.yml down
    print_success "Workflow stopped"
}

restart_workflow() {
    print_status "Restarting Droq Workflow Infrastructure..."
    stop_workflow
    sleep 5
    start_workflow
}

show_status() {
    print_status "Workflow Infrastructure Status:"
    echo ""
    echo "🐳 Docker Containers:"
    docker-compose -f docker-compose.workflow.yml ps
    echo ""
    echo "🌐 Network Status:"
    docker network ls | grep droq-network || echo "No droq-network found"
    echo ""
    echo "💾 Volumes:"
    docker volume ls | grep droq || echo "No droq volumes found"
}

show_logs() {
    if [ -n "$1" ]; then
        print_status "Showing logs for $1..."
        docker-compose -f docker-compose.workflow.yml logs -f "$1"
    else
        print_status "Showing logs for all services..."
        docker-compose -f docker-compose.workflow.yml logs -f
    fi
}

build_images() {
    print_status "Building all Docker images..."
    docker-compose -f docker-compose.workflow.yml build --parallel
    print_success "All images built successfully"
}

clean_workflow() {
    print_warning "This will remove all containers, networks, and volumes. Are you sure? (y/N)"
    read -r response
    if [[ "$response" =~ ^[Yy]$ ]]; then
        print_status "Cleaning up workflow infrastructure..."
        docker-compose -f docker-compose.workflow.yml down -v --remove-orphans
        docker system prune -f
        print_success "Cleanup completed"
    else
        print_status "Cleanup cancelled"
    fi
}

open_monitoring() {
    print_status "Opening monitoring dashboards..."
    
    # Check if running on macOS
    if [[ "$OSTYPE" == "darwin"* ]]; then
        open http://localhost:3000  # Grafana
        open http://localhost:9090 # Prometheus
        open http://localhost:16686 # Jaeger
        open http://localhost:8222 # NATS
    else
        print_status "Please open the following URLs in your browser:"
        echo "  - Grafana: http://localhost:3000"
        echo "  - Prometheus: http://localhost:9090"
        echo "  - Jaeger: http://localhost:16686"
        echo "  - NATS Monitoring: http://localhost:8222"
    fi
}

# Main script logic
case "${1:-help}" in
    start)
        start_workflow
        ;;
    stop)
        stop_workflow
        ;;
    restart)
        restart_workflow
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs "$2"
        ;;
    build)
        build_images
        ;;
    clean)
        clean_workflow
        ;;
    monitor)
        open_monitoring
        ;;
    help|--help|-h)
        show_help
        ;;
    *)
        print_error "Unknown command: $1"
        echo ""
        show_help
        exit 1
        ;;
esac
