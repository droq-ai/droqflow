# Droq Workflow - Kubernetes Deployment

This directory contains all the Kubernetes manifests and scripts needed to deploy the Droq workflow to Kubernetes while keeping all your existing Dockerfiles and agents.

## 🚀 Quick Start

### Prerequisites
- Kubernetes cluster (minikube, kind, GKE, EKS, AKS, etc.)
- `kubectl` configured to access your cluster
- Docker images built (run `./build-k8s-images.sh` first)

### Deploy to Kubernetes
```bash
# 1. Build all Docker images
./build-k8s-images.sh

# 2. Deploy to Kubernetes
./deploy-k8s.sh

# 3. Check deployment status
kubectl get pods -n droq-workflow

# 4. View logs
kubectl logs -n droq-workflow -l app=droq-source1
```

### Cleanup
```bash
# Remove all resources
./cleanup-k8s.sh
```

## 📁 File Structure

```
k8s/
├── namespace.yaml              # Kubernetes namespace
├── dapr-components.yaml        # Dapr components (NATS, Redis)
├── dapr-config.yaml           # Dapr configuration (tracing)
├── nats-config.yaml           # NATS server configuration
├── infrastructure.yaml        # NATS, Redis, Zipkin services
├── source-agents.yaml         # Source agents (source1, source2)
├── compute-agents.yaml        # Compute agents (sum, mul)
├── sink-agents.yaml           # Sink agents (console, database, metrics)
├── operator-agents.yaml       # Operator agents (condition, merge)
├── workflow-orchestrator.yaml # Workflow orchestrator
├── metadata-configmaps.yaml    # Agent metadata as ConfigMaps
└── workflow-config.yaml       # Workflow definition as ConfigMap

Scripts:
├── build-k8s-images.sh        # Build all Docker images
├── deploy-k8s.sh             # Deploy to Kubernetes
└── cleanup-k8s.sh            # Clean up deployment
```

## 🔧 Key Features

### ✅ **Keeps All Existing Dockerfiles**
- All your existing Dockerfiles in `agents/` and `sdk/operators/` are preserved
- No changes needed to your agent code
- Same Docker images work in both Docker Compose and Kubernetes

### ✅ **Dapr Integration**
- Dapr sidecar injection via annotations
- Dapr components (NATS JetStream, Redis state store)
- Dapr configuration with tracing
- Dapr dashboard compatibility

### ✅ **Kubernetes Best Practices**
- Proper resource limits and requests
- Health checks and readiness probes
- ConfigMaps for configuration
- Services for internal communication
- Namespace isolation

### ✅ **Monitoring & Observability**
- Dapr metrics and tracing
- Kubernetes native monitoring
- Log aggregation
- Health check endpoints

## 🎯 Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Kubernetes Cluster                      │
│  ┌─────────────────────────────────────────────────────────┐│
│  │                droq-workflow namespace                  ││
│  │                                                         ││
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     ││
│  │  │   NATS      │  │   Redis     │  │   Zipkin    │     ││
│  │  │   Server    │  │   State     │  │   Tracing   │     ││
│  │  └─────────────┘  └─────────────┘  └─────────────┘     ││
│  │                                                         ││
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     ││
│  │  │  Source1    │  │  Source2    │  │  Source3    │     ││
│  │  │ + Dapr      │  │ + Dapr      │  │ + Dapr      │     ││
│  │  └─────────────┘  └─────────────┘  └─────────────┘     ││
│  │                                                         ││
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     ││
│  │  │    Sum      │  │  Multiply   │  │  Modulo     │     ││
│  │  │ + Dapr      │  │ + Dapr      │  │ + Dapr      │     ││
│  │  └─────────────┘  └─────────────┘  └─────────────┘     ││
│  │                                                         ││
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     ││
│  │  │ Condition   │  │   Merge     │  │   Split     │     ││
│  │  │ + Dapr      │  │ + Dapr      │  │ + Dapr      │     ││
│  │  └─────────────┘  └─────────────┘  └─────────────┘     ││
│  │                                                         ││
│  │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐     ││
│  │  │ Console     │  │ Database    │  │  Metrics   │     ││
│  │  │ Sink        │  │ Sink        │  │ Sink        │     ││
│  │  │ + Dapr      │  │ + Dapr      │  │ + Dapr      │     ││
│  │  └─────────────┘  └─────────────┘  └─────────────┘     ││
│  │                                                         ││
│  │  ┌─────────────────────────────────────────────────────┐││
│  │  │           Workflow Orchestrator                     │││
│  │  │                + Dapr                               │││
│  │  └─────────────────────────────────────────────────────┘││
│  └─────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────┘
```

## 🔍 Monitoring & Debugging

### View Pod Status
```bash
kubectl get pods -n droq-workflow
kubectl describe pod <pod-name> -n droq-workflow
```

### View Logs
```bash
# All source agents
kubectl logs -n droq-workflow -l app=droq-source1

# All compute agents
kubectl logs -n droq-workflow -l app=droq-sum

# Workflow orchestrator
kubectl logs -n droq-workflow -l app=droq-workflow-orchestrator

# Follow logs
kubectl logs -f -n droq-workflow -l app=droq-source1
```

### Access Dapr Dashboard
```bash
# Port forward to access Dapr dashboard
kubectl port-forward -n droq-workflow svc/droq-workflow-orchestrator 8080:8000

# Then open http://localhost:8080
```

### Scale Agents
```bash
# Scale source1 to 3 replicas
kubectl scale deployment droq-source1 -n droq-workflow --replicas=3

# Scale sum agent to 2 replicas
kubectl scale deployment droq-sum -n droq-workflow --replicas=2
```

## 🔧 Configuration

### Environment Variables
All agents use the same environment variables as Docker Compose:
- `DAPR_APP_ID`: Unique application ID
- `DAPR_APP_PORT`: Application port
- `NATS_URL`: NATS server URL

### ConfigMaps
- `dapr-components`: Dapr components configuration
- `dapr-config`: Dapr tracing configuration
- `nats-config`: NATS server configuration
- `workflow-config`: Workflow definition
- `*-metadata`: Agent-specific metadata

### Services
- `droq-nats-server`: NATS server (port 4222)
- `droq-redis`: Redis state store (port 6379)
- `droq-zipkin`: Zipkin tracing (port 9411)
- `droq-*`: Individual agent services

## 🚀 Benefits of Kubernetes Deployment

### ✅ **Production Ready**
- High availability with pod replicas
- Automatic failover and recovery
- Resource management and limits
- Security policies and RBAC

### ✅ **Scalability**
- Horizontal pod autoscaling
- Load balancing across replicas
- Resource-based scaling
- Cluster autoscaling

### ✅ **Observability**
- Native Kubernetes monitoring
- Dapr metrics and tracing
- Centralized logging
- Health checks and probes

### ✅ **DevOps Integration**
- CI/CD pipeline integration
- GitOps workflows
- Infrastructure as Code
- Automated deployments

## 🔄 Migration from Docker Compose

### What Stays the Same
- ✅ All Dockerfiles in `agents/` and `sdk/operators/`
- ✅ All agent source code
- ✅ All configuration files
- ✅ All dependencies and requirements

### What Changes
- 🔄 Orchestration: Docker Compose → Kubernetes
- 🔄 Service Discovery: Docker networks → Kubernetes services
- 🔄 Configuration: Environment variables → ConfigMaps
- 🔄 Monitoring: Docker logs → Kubernetes logs

### Migration Steps
1. **Build images**: `./build-k8s-images.sh`
2. **Deploy to K8s**: `./deploy-k8s.sh`
3. **Verify deployment**: `kubectl get pods -n droq-workflow`
4. **Test workflow**: Check logs and metrics
5. **Cleanup Docker**: Stop Docker Compose services

## 🆘 Troubleshooting

### Common Issues

**Pods not starting:**
```bash
kubectl describe pod <pod-name> -n droq-workflow
kubectl logs <pod-name> -n droq-workflow
```

**Images not found:**
```bash
# Rebuild images
./build-k8s-images.sh

# Check if images exist
docker images | grep droq
```

**NATS connection issues:**
```bash
# Check NATS pod
kubectl get pods -l app=droq-nats-server -n droq-workflow

# Check NATS logs
kubectl logs -l app=droq-nats-server -n droq-workflow
```

**Dapr sidecar issues:**
```bash
# Check Dapr sidecar logs
kubectl logs <pod-name> -c daprd -n droq-workflow

# Check Dapr components
kubectl get components -n droq-workflow
```

## 📚 Next Steps

1. **Set up monitoring**: Prometheus + Grafana
2. **Configure ingress**: External access to services
3. **Set up CI/CD**: Automated deployments
4. **Add security**: RBAC, network policies
5. **Scale testing**: Load testing and optimization

---

**🎉 Your Droq workflow is now running on Kubernetes with full Dapr integration!**
