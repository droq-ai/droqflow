#!/bin/bash
set -e

cd "$(dirname "$0")"

echo "Starting droqflow backend locally..."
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

# Store original LANGFLOW_DATABASE_URL if set (from Docker Compose)
ORIGINAL_DB_URL="${LANGFLOW_DATABASE_URL:-}"

# Load .env file if it exists (but don't override existing env vars from Docker)
if [ -f ".env.local" ]; then
    echo "Loading .env.local..."
    # Only export variables that aren't already set
    while IFS='=' read -r key value; do
        # Skip comments and empty lines
        [[ "$key" =~ ^#.*$ ]] && continue
        [[ -z "$key" ]] && continue
        # Only set if not already set (preserves Docker Compose env vars)
        if [ -z "${!key:-}" ]; then
            export "$key=$value"
        fi
    done < <(cat .env.local | grep -v '^#' | grep -v '^$')
elif [ -f ".env" ]; then
    echo "Loading .env..."
    # Only export variables that aren't already set
    while IFS='=' read -r key value; do
        # Skip comments and empty lines
        [[ "$key" =~ ^#.*$ ]] && continue
        [[ -z "$key" ]] && continue
        # Only set if not already set (preserves Docker Compose env vars)
        if [ -z "${!key:-}" ]; then
            export "$key=$value"
        fi
    done < <(cat .env | grep -v '^#' | grep -v '^$')
fi

# Restore original LANGFLOW_DATABASE_URL if it was set (Docker Compose takes precedence)
if [ -n "$ORIGINAL_DB_URL" ]; then
    export LANGFLOW_DATABASE_URL="$ORIGINAL_DB_URL"
fi

# Set default environment variables if not set
# Only set default if variable is not already set (respects Docker Compose env vars)
if [ -z "${LANGFLOW_DATABASE_URL:-}" ]; then
    # Check if running in Docker
    if [ -f "/.dockerenv" ] || [ -n "${DOCKER_CONTAINER:-}" ]; then
        # Running in Docker - use postgres service name
        export LANGFLOW_DATABASE_URL="postgresql://langflow:langflow@postgres:5432/langflow"
    else
        # Running locally - use localhost
        export LANGFLOW_DATABASE_URL="postgresql://langflow:langflow@localhost:5433/langflow"
    fi
fi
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

# Ensure celery is installed (may not be in lock file yet)
echo "Ensuring celery and asgiref are installed..."
(cd src/backend/base && uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0")

# Ensure local lfx package is installed in editable mode so backend picks up current changes
if [ -d "./src/lfx" ]; then
    echo "Installing local lfx package (editable)..."
    (cd src/backend/base && uv pip install -e ../../lfx >/dev/null)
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

# Find the venv created by uv sync (uv creates it at workspace root: .venv)
# Ensure we're at the workspace root (where the script is located)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || exit 1
VENV_PATH="$SCRIPT_DIR/.venv"
if [ ! -d "$VENV_PATH" ]; then
    echo "Error: Virtual environment not found at $VENV_PATH"
    echo "Current directory: $(pwd)"
    echo "Please run 'make install_backend' first"
    exit 1
fi

# Use the venv Python directly to avoid subprocess issues with uv run
export VIRTUAL_ENV="$VENV_PATH"
export PATH="$VENV_PATH/bin:$PATH"
PYTHON_CMD="$VENV_PATH/bin/python"

if [ -f "$ENV_FILE" ]; then
    $PYTHON_CMD -m uvicorn \
        --factory langflow.main:create_app \
        --host 0.0.0.0 \
        --port 7860 \
        --reload \
        --env-file "$ENV_FILE" \
        --loop asyncio
else
    $PYTHON_CMD -m uvicorn \
        --factory langflow.main:create_app \
        --host 0.0.0.0 \
        --port 7860 \
        --reload \
        --loop asyncio
fi

