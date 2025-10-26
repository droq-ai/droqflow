#!/bin/bash

# Build Docker Images for Kubernetes Deployment
# This script builds all the Docker images needed for Kubernetes

set -e

echo "🐳 Building Docker Images for Kubernetes Deployment..."

# Build source agent image
echo "📡 Building source agent image..."
docker build -f agents/source/Dockerfile -t droq-source:latest .

# Build sum agent image
echo "🧮 Building sum agent image..."
docker build -f agents/sum/Dockerfile -t droq-sum:latest .

# Build multiply agent image
echo "🧮 Building multiply agent image..."
docker build -f agents/mul/Dockerfile -t droq-mul:latest .

# Build divide agent image
echo "🧮 Building divide agent image..."
docker build -f agents/div/Dockerfile -t droq-div:latest .

# Build modulo agent image
echo "🧮 Building modulo agent image..."
docker build -f agents/mod/Dockerfile -t droq-mod:latest .

# Build sink agent image
echo "📤 Building sink agent image..."
docker build -f agents/sink/Dockerfile -t droq-sink:latest .

# Build operators image
echo "⚙️ Building operators image..."
docker build -f sdk/operators/Dockerfile -t droq-operators:latest .

# Build workflow orchestrator image
echo "🎯 Building workflow orchestrator image..."
docker build -f docker/Dockerfile.workflow-orchestrator -t droq-workflow-orchestrator:latest .

echo "✅ All Docker images built successfully!"
echo ""
echo "📋 Built images:"
docker images | grep droq

echo ""
echo "🚀 Ready to deploy to Kubernetes!"
echo "   Run: ./deploy-k8s.sh"
