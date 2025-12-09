#!/bin/bash
# Build script for workflow-3 workflow

echo "🐳 Building Docker Images for workflow-3 Workflow..."

# Build source agents

if docker image inspect droq-source:latest >/dev/null 2>&1; then
    echo "✓ droq-source:latest already exists, skipping build"
else
echo "📡 Building stream-source agent image..."
    docker build --no-cache -t droq-source:latest -f ./agents/source/Dockerfile ./agents/source
fi

if docker image inspect droq-source:latest >/dev/null 2>&1; then
    echo "✓ droq-source:latest already exists, skipping build"
else
echo "📡 Building stream-source agent image..."
    docker build --no-cache -t droq-source:latest -f ./agents/source/Dockerfile ./agents/source
fi

if docker image inspect droq-multiply:latest >/dev/null 2>&1; then
    echo "✓ droq-multiply:latest already exists, skipping build"
else
echo "🧮 Building compute agent image..."
    docker build --no-cache -t droq-multiply:latest -f ./agents/compute/Dockerfile ./agents/compute
fi

if docker image inspect droq-sink:latest >/dev/null 2>&1; then
    echo "✓ droq-sink:latest already exists, skipping build"
else
echo "📤 Building stream-sink agent image..."
    docker build --no-cache -t droq-sink:latest -f ./agents/sink/Dockerfile ./agents/sink
fi

if docker image inspect droq-operators:latest >/dev/null 2>&1; then
    echo "✓ droq-operators:latest already exists, skipping build"
else
echo "⚙️ Building operators image..."
    docker build --no-cache -t droq-operators:latest -f sdk/operators/Dockerfile sdk/operators
fi

# Find SDK dockerfile path using the SDK module
SDK_DOCKERFILE=""
if python3 -c "from droqflow.dockerfile import ensure_orchestrator_dockerfile; import os; print(os.path.abspath(ensure_orchestrator_dockerfile()))" 2>/dev/null; then
    SDK_DOCKERFILE=$(python3 -c "from droqflow.dockerfile import ensure_orchestrator_dockerfile, get_sdk_root_path; import os; print(os.path.abspath(ensure_orchestrator_dockerfile()))" 2>/dev/null)
    SDK_ROOT=$(python3 -c "from droqflow.dockerfile import get_sdk_root_path; import os; print(os.path.abspath(get_sdk_root_path()))" 2>/dev/null)
else
    echo "❌ ERROR: Could not find SDK Dockerfile.workflow-orchestrator" >&2
    echo "   Please ensure droqflow SDK is properly installed." >&2
    exit 1
fi

if docker image inspect droq-workflow-3-orchestrator:latest >/dev/null 2>&1; then
    echo "✓ droq-workflow-3-orchestrator:latest already exists, skipping build"
else
echo "🎯 Building workflow orchestrator image from SDK..."
    SDK_BUILD_DIR="$(dirname "$SDK_DOCKERFILE")/.."
    docker build --no-cache -t droq-workflow-3-orchestrator:latest -f "$SDK_DOCKERFILE" "$SDK_BUILD_DIR"
fi

echo "✅ All Docker images built successfully!"
