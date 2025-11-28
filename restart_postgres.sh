#!/bin/bash
# Script to restart PostgreSQL Docker container

echo "🔍 Checking Docker daemon..."

# Check if Docker is running
if ! docker info >/dev/null 2>&1; then
    echo ""
    echo "❌ Docker daemon is not running!"
    echo ""
    echo "📋 Please follow these steps:"
    echo "   1. Open Docker Desktop application"
    echo "   2. Wait for Docker Desktop to fully start (you'll see 'Docker Desktop is running' in the menu bar)"
    echo "   3. Run this script again: ./restart_postgres.sh"
    echo ""
    echo "   Or start it manually with:"
    echo "   open -a Docker"
    echo ""
    exit 1
fi

echo "✅ Docker daemon is running"
echo ""
echo "Starting PostgreSQL container..."

cd app/docker_example

# Check if docker-compose or docker compose command is available
if command -v docker-compose >/dev/null 2>&1; then
    DOCKER_COMPOSE_CMD="docker-compose"
elif docker compose version >/dev/null 2>&1; then
    DOCKER_COMPOSE_CMD="docker compose"
else
    echo "❌ Neither docker-compose nor docker compose is available!"
    echo "Please install Docker Compose and try again."
    exit 1
fi

echo "Using command: $DOCKER_COMPOSE_CMD"

# Stop the postgres container if it's running
echo "Stopping existing PostgreSQL container (if any)..."
$DOCKER_COMPOSE_CMD down postgres 2>/dev/null || true

# Start the postgres container
echo "Starting PostgreSQL container..."
if $DOCKER_COMPOSE_CMD up -d postgres; then
    # Wait a moment for it to start
    echo "Waiting for PostgreSQL to be ready..."
    sleep 5

    # Check if it's running
    if docker ps --filter "name=docker_example-postgres" --format "{{.Names}}" | grep -q "docker_example-postgres"; then
        echo ""
        echo "✅ PostgreSQL container is running!"
        echo ""
        echo "📊 Container status:"
        docker ps --filter "name=docker_example-postgres" --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
        echo ""
        echo "🔗 Database URL: postgresql://langflow:langflow@localhost:5433/langflow"
        echo ""
        echo "You can now restart your backend server."
    else
        echo "❌ Container started but is not running. Check logs with:"
        echo "   $DOCKER_COMPOSE_CMD logs postgres"
        exit 1
    fi
else
    echo "❌ Failed to start PostgreSQL container"
    echo "Check logs with: $DOCKER_COMPOSE_CMD logs postgres"
    exit 1
fi

