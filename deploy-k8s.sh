#!/bin/bash

# Kubernetes Deployment Script for Droq Workflow
# This script converts your Docker Compose setup to Kubernetes

set -e

echo "🚀 Starting Droq Workflow Kubernetes Deployment..."

# Check if kubectl is available
if ! command -v kubectl &> /dev/null; then
    echo "❌ kubectl is not installed. Please install kubectl first."
    exit 1
fi

# Check if cluster is accessible
if ! kubectl cluster-info &> /dev/null; then
    echo "❌ Kubernetes cluster is not accessible. Please check your kubeconfig."
    exit 1
fi

echo "✅ Kubernetes cluster is accessible"

# Create namespace
echo "📦 Creating namespace..."
kubectl apply -f k8s/namespace.yaml

# Create NATS configuration
echo "🔧 Creating NATS configuration..."
kubectl apply -f k8s/nats-config.yaml

# Create Dapr components
echo "🔧 Creating Dapr components..."
kubectl apply -f k8s/dapr-components.yaml

# Create Dapr configuration
echo "🔧 Creating Dapr configuration..."
kubectl apply -f k8s/dapr-config.yaml

# Create infrastructure services
echo "🏗️ Creating infrastructure services (NATS, Redis, Zipkin)..."
kubectl apply -f k8s/infrastructure.yaml

# Wait for infrastructure to be ready
echo "⏳ Waiting for infrastructure to be ready..."
kubectl wait --for=condition=ready pod -l app=droq-nats-server -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-redis -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-zipkin -n droq-workflow --timeout=300s

# Create metadata configmaps
echo "📋 Creating metadata configmaps..."
kubectl apply -f k8s/metadata-configmaps.yaml

# Create workflow configuration
echo "📋 Creating workflow configuration..."
kubectl apply -f k8s/workflow-config.yaml

# Create source agents
echo "📡 Creating source agents..."
kubectl apply -f k8s/source-agents.yaml

# Create compute agents
echo "🧮 Creating compute agents..."
kubectl apply -f k8s/compute-agents.yaml

# Create sink agents
echo "📤 Creating sink agents..."
kubectl apply -f k8s/sink-agents.yaml

# Create operator agents
echo "⚙️ Creating operator agents..."
kubectl apply -f k8s/operator-agents.yaml

# Create workflow orchestrator
echo "🎯 Creating workflow orchestrator..."
kubectl apply -f k8s/workflow-orchestrator.yaml

# Wait for all pods to be ready
echo "⏳ Waiting for all pods to be ready..."
kubectl wait --for=condition=ready pod -l app=droq-source1 -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-source2 -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-sum -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-mul -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-sink-console -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-operator-condition -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-operator-merge -n droq-workflow --timeout=300s
kubectl wait --for=condition=ready pod -l app=droq-workflow-orchestrator -n droq-workflow --timeout=300s

echo "✅ All pods are ready!"

# Show deployment status
echo "📊 Deployment Status:"
kubectl get pods -n droq-workflow

echo "🔗 Services:"
kubectl get services -n droq-workflow

echo "📋 ConfigMaps:"
kubectl get configmaps -n droq-workflow

echo ""
echo "🎉 Droq Workflow deployed successfully to Kubernetes!"
echo ""
echo "📱 To access the Dapr Dashboard:"
echo "   kubectl port-forward -n droq-workflow svc/droq-workflow-orchestrator 8080:8000"
echo ""
echo "🔍 To view logs:"
echo "   kubectl logs -n droq-workflow -l app=droq-source1"
echo "   kubectl logs -n droq-workflow -l app=droq-sum"
echo "   kubectl logs -n droq-workflow -l app=droq-workflow-orchestrator"
echo ""
echo "🛠️ To scale agents:"
echo "   kubectl scale deployment droq-source1 -n droq-workflow --replicas=2"
echo ""
echo "🗑️ To clean up:"
echo "   kubectl delete namespace droq-workflow"
