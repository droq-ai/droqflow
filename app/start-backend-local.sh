#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "Starting Langflow backend locally..."
echo ""

# Check if uv is installed
if ! command -v uv >/dev/null 2>&1; then
    echo "Error: uv is not installed. Please install it first:"
    echo "  pipx install uv"
    echo "  or visit: https://github.com/astral-sh/uv"
    exit 1
fi

# Check if Docker is available
if ! command -v docker >/dev/null 2>&1; then
    echo "⚠️  Docker is not installed. Skipping PostgreSQL check."
elif ! docker info >/dev/null 2>&1; then
    echo "⚠️  Docker daemon is not running. Skipping PostgreSQL check."
    echo "   To start PostgreSQL: Start Docker Desktop and run 'cd docker_example && docker-compose up -d postgres'"
else
    # Check if PostgreSQL is running
    if ! docker ps --filter "name=docker_example-postgres" --format "{{.Names}}" 2>/dev/null | grep -q "docker_example-postgres"; then
        echo "⚠️  PostgreSQL Docker container is not running."
        echo "Attempting to start PostgreSQL container..."
        cd docker_example
        if docker-compose up -d postgres 2>/dev/null; then
            echo "✅ PostgreSQL container started."
            cd ..
            sleep 2
        else
            echo "⚠️  Failed to start PostgreSQL container. Continuing anyway..."
            echo "   Make sure Docker is running and run: cd docker_example && docker-compose up -d postgres"
            cd ..
        fi
    else
        echo "✅ PostgreSQL container is running."
    fi
fi

# Load .env file if it exists
if [ -f ".env.local" ]; then
    echo "Loading .env.local..."
    export $(cat .env.local | grep -v '^#' | xargs)
elif [ -f ".env" ]; then
    echo "Loading .env..."
    export $(cat .env | grep -v '^#' | xargs)
fi

# Set default environment variables if not set
export LANGFLOW_DATABASE_URL="${LANGFLOW_DATABASE_URL:-postgresql://langflow:langflow@localhost:5433/langflow}"
export LANGFLOW_SKIP_AUTH_AUTO_LOGIN="${LANGFLOW_SKIP_AUTH_AUTO_LOGIN:-true}"
export LANGFLOW_CONFIG_DIR="${LANGFLOW_CONFIG_DIR:-./langflow-data}"
export LOKI_URL="${LOKI_URL:-http://localhost:30310}"
export DROQ_NAMESPACE="${DROQ_NAMESPACE:-droq-workflow}"
export LANGFLOW_LOG_LEVEL="${LANGFLOW_LOG_LEVEL:-debug}"
export LANGFLOW_PRETTY_LOGS="${LANGFLOW_PRETTY_LOGS:-true}"
export LANGFLOW_EXECUTOR_NODE_URL="${LANGFLOW_EXECUTOR_NODE_URL:-http://localhost:8000}"
# Enable dev mode for dynamic component loading (discovers new components like dfx)
export LFX_DEV="${LFX_DEV:-1}"

echo "Using database: $LANGFLOW_DATABASE_URL"
echo "Using executor node: $LANGFLOW_EXECUTOR_NODE_URL"
echo ""

# Kill any existing process on port 7860
if lsof -ti:7860 > /dev/null 2>&1; then
    echo "Killing existing process on port 7860..."
    kill -9 $(lsof -ti:7860) || true
    sleep 1
fi

# Run setup_env script if it exists
if [ -f "scripts/setup/setup_env.sh" ]; then
    echo "Running environment setup..."
    bash scripts/setup/setup_env.sh
fi

# Install backend dependencies
echo "Installing/updating backend dependencies..."
make install_backend

# Ensure local lfx package is installed in editable mode so backend picks up current changes
if [ -d "./src/lfx" ]; then
    echo "Installing local lfx package (editable)..."
    uv pip install -e ./src/lfx >/dev/null
    # Make sure the running process imports directly from our source tree.
    export PYTHONPATH="$(pwd)/src:${PYTHONPATH:-}"
fi

# Start backend using uv (matching Makefile backend target)
echo ""
echo "Starting backend on http://0.0.0.0:7860"
echo "Press Ctrl+C to stop"
echo ""

ENV_FILE="${ENV_FILE:-.env.local}"
if [ ! -f "$ENV_FILE" ]; then
    ENV_FILE=".env"
fi

if [ -f "$ENV_FILE" ]; then
    uv run uvicorn \
        --factory langflow.main:create_app \
        --host 0.0.0.0 \
        --port 7860 \
        --reload \
        --env-file "$ENV_FILE" \
        --loop asyncio
else
    uv run uvicorn \
        --factory langflow.main:create_app \
        --host 0.0.0.0 \
        --port 7860 \
        --reload \
        --loop asyncio
fi

