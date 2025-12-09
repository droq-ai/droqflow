#!/bin/bash
# Deploy script for workflow-3 workflow

echo "🚀 Deploying workflow-3 Workflow to Kubernetes..."

# Ensure required images exist before deploying
echo "🔍 Checking required Docker images..."

# Check and wait for orchestrator image
if ! docker image inspect droq-workflow-3-orchestrator:latest >/dev/null 2>&1; then
    echo "⚠️  Orchestrator image droq-workflow-3-orchestrator:latest not found. Building it now..."
    # Try to find and run build script
    SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" &> /dev/null && pwd)"
    if [ -f "$SCRIPT_DIR/build.sh" ]; then
        echo "📦 Running build script to create missing images..."
        bash "$SCRIPT_DIR/build.sh"
    else
        echo "❌ Build script not found at $SCRIPT_DIR/build.sh"
        echo "   Please run build.sh first or ensure images are built manually"
        exit 1
    fi
    
    # Wait for orchestrator image to be available (with timeout)
    echo "⏳ Waiting for orchestrator image to be built..."
    MAX_WAIT=300  # 5 minutes
    ELAPSED=0
    while ! docker image inspect droq-workflow-3-orchestrator:latest >/dev/null 2>&1; do
        if [ $ELAPSED -ge $MAX_WAIT ]; then
            echo "❌ Timeout waiting for orchestrator image droq-workflow-3-orchestrator:latest"
            exit 1
        fi
        sleep 2
        ELAPSED=$((ELAPSED + 2))
        echo "   Still waiting... ($ELAPSED/$MAX_WAIT seconds)"
    done
    echo "✅ Orchestrator image droq-workflow-3-orchestrator:latest is now available"
fi

# Check common agent images
for img in droq-source:latest droq-sink:latest droq-operators:latest; do
    if ! docker image inspect "$img" >/dev/null 2>&1; then
        echo "⚠️  Image $img not found. Please ensure all images are built before deploying."
    fi
done

# Apply manifests
echo "📋 Applying Kubernetes manifests..."
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/infrastructure.yaml
kubectl apply -f k8s/source-agents.yaml
kubectl apply -f k8s/compute-agents.yaml
kubectl apply -f k8s/sink-agents.yaml
kubectl apply -f k8s/operator-agents.yaml
kubectl apply -f k8s/workflow-orchestrator.yaml

echo "✅ workflow-3 workflow deployed successfully!"
