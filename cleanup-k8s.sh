#!/bin/bash

# Cleanup Kubernetes Deployment
# This script removes all Kubernetes resources for the Droq workflow

set -e

echo "🗑️ Cleaning up Droq Workflow Kubernetes Deployment..."

# Delete namespace (this will delete all resources in the namespace)
echo "📦 Deleting namespace and all resources..."
kubectl delete namespace droq-workflow --ignore-not-found=true

# Wait for namespace to be deleted
echo "⏳ Waiting for namespace to be deleted..."
kubectl wait --for=delete namespace/droq-workflow --timeout=300s || true

echo "✅ Cleanup completed!"
echo ""
echo "🔍 To verify cleanup:"
echo "   kubectl get namespaces | grep droq"
echo "   kubectl get pods --all-namespaces | grep droq"
