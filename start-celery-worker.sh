#!/bin/bash
set -e

# Get script directory (workspace root)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || exit 1

echo "Starting Celery worker..."

# Navigate to backend base directory
cd src/backend/base

# Find the venv created by uv sync
# uv creates .venv in the directory where pyproject.toml is located
# Check multiple possible locations
VENV_PATHS=(
    "$(pwd)/.venv"                    # Current dir (src/backend/base)
    "$SCRIPT_DIR/.venv"               # Workspace root
    "$SCRIPT_DIR/src/backend/base/.venv"  # Explicit path
)

VENV_PATH=""
for path in "${VENV_PATHS[@]}"; do
    if [ -d "$path" ] && [ -f "$path/bin/python" ]; then
        VENV_PATH="$path"
        break
    fi
done

if [ -n "$VENV_PATH" ]; then
    echo "✅ Using virtual environment at: $VENV_PATH"
    export VIRTUAL_ENV="$VENV_PATH"
    export PATH="$VENV_PATH/bin:$PATH"
    PYTHON_CMD="$VENV_PATH/bin/python"
    
    # Verify celery and redis are installed (uv venvs don't have pip, use uv pip)
    if ! $PYTHON_CMD -c "import celery" 2>/dev/null || ! $PYTHON_CMD -c "import redis" 2>/dev/null; then
        echo "⚠️  Celery or redis not found in venv, installing with uv pip..."
        cd "$SCRIPT_DIR/src/backend/base" || exit 1
        uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" "redis>=5.0.0,<6.0.0" "kombu>=5.4.0,<6.0.0"
        cd - >/dev/null || true
    else
        echo "✅ Celery and redis are installed in venv"
    fi
else
    echo "⚠️  Virtual environment not found. Checking possible locations:"
    for path in "${VENV_PATHS[@]}"; do
        echo "  - $path"
    done
    echo "Installing celery using uv pip..."
    cd "$SCRIPT_DIR/src/backend/base" || exit 1
    uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" || {
        echo "⚠️  uv pip failed, trying system pip..."
        python3 -m pip install --user "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" || true
    }
    cd - >/dev/null || true
    PYTHON_CMD="python3"
    if ! command -v python3 >/dev/null 2>&1; then
        PYTHON_CMD="python"
    fi
fi

# Start Celery worker
echo "Starting Celery worker with: $PYTHON_CMD"
echo "Working directory: $(pwd)"
echo "PYTHONPATH: ${PYTHONPATH:-not set}"
echo "VIRTUAL_ENV: ${VIRTUAL_ENV:-not set}"

# Verify celery and redis are available (redis is required for Celery Redis transport)
if ! $PYTHON_CMD -c "import celery" 2>/dev/null || ! $PYTHON_CMD -c "import redis" 2>/dev/null; then
    echo "❌ ERROR: Celery or redis is not available in $PYTHON_CMD"
    echo "Attempting to install celery, redis, and kombu with uv pip..."
    cd "$SCRIPT_DIR/src/backend/base" || exit 1
    uv pip install "celery>=5.4.0,<6.0.0" "asgiref>=3.7.0,<4.0.0" "redis>=5.0.0,<6.0.0" "kombu>=5.4.0,<6.0.0" || {
        echo "❌ Failed to install required packages. Exiting."
        exit 1
    }
    cd - >/dev/null || true
fi

echo "✅ Celery is available. Starting worker..."

# Set C_FORCE_ROOT if not already set (required for running as root in Docker)
export C_FORCE_ROOT=${C_FORCE_ROOT:-true}

exec $PYTHON_CMD -m celery -A langflow.worker.celery_app worker \
    --loglevel=info \
    --concurrency=4 \
    -n worker@%h \
    --max-tasks-per-child=1000 \
    --queues=langflow,celery
