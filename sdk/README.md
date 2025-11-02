# Droq SDK

Programmatic SDK for building and deploying Droq workflows.

## Table of Contents

- [Build](#build)
- [Deploy](#deploy)
- [Status](#status)
- [Clean](#clean)
- [Multi-Tenant Namespace](#multi-tenant-namespace)
- [Error Handling](#error-handling)
- [Exception Types](#exception-types)
- [Complete Example](#complete-example)

## Build

Build workflows from file or YAML string:

```python
from sdk.build import DroqWorkflowBuilder

# From file
builder = DroqWorkflowBuilder(flow_file="flow.yml")
builder.load_workflow()
builder.generate_artifacts()

# From YAML string
yaml_content = """
workflow:
  name: my-workflow
  version: "1.0"
  description: A workflow from YAML
  nodes:
    - name: source1
      type: stream-source
      did: did:example:123
      output: output-stream
"""
builder = DroqWorkflowBuilder(yaml_content=yaml_content)
builder.load_workflow()
builder.generate_artifacts(output_dir="artifacts")
```

## Deploy

Deploy workflows programmatically (returns structured data instead of shell output):

```python
# Get deployer instance (requires artifacts to be generated first)
deployer = builder.get_deployer()

# Deploy to Kubernetes
result = deployer.deploy()
print(f"Deployed to namespace: {result['namespace']}")
print(f"Applied manifests: {result['applied_manifests']}")
print(f"Failed: {result['failed_manifests']}")

# Deploy returns:
# {
#     "namespace": "droq-workflow-name",
#     "applied_manifests": ["Namespace/droq-workflow-name", "Deployment/droq-agent1", ...],
#     "failed_manifests": [],
#     "status": "deployed"
# }
```

## Status

Get deployment status with pod counts and readiness:

```python
# Get current deployment status
status = deployer.get_status()
print(f"Namespace: {status.namespace}")
print(f"Total pods: {status.total_pods}")
print(f"Running pods: {status.running_pods}")
print(f"Ready pods: {status.ready_pods}")
print(f"Failed pods: {status.failed_pods}")
print(f"Pending pods: {status.pending_pods}")
print(f"All ready: {status.all_ready}")

# Check if deployment is healthy
if status.all_ready:
    print("✅ All pods are ready")
else:
    print(f"⚠️ {status.total_pods - status.ready_pods} pods not ready yet")
```

## Clean

Clean up deployment (deletes namespace and all resources):

```python
# Clean up deployment
result = deployer.clean()
print(f"Namespace {result['namespace']}: {result['status']}")

# Returns:
# {"namespace": "droq-workflow-name", "status": "deleted"}
# or
# {"namespace": "droq-workflow-name", "status": "not_found"}
```

## Multi-Tenant Namespace

Support for multi-tenant deployments with namespace isolation:

```python
# Single tenant (default)
builder = DroqWorkflowBuilder(flow_file="flow.yml")
builder.load_workflow()  # Namespace: droq-workflow-name

# With user_id
builder = DroqWorkflowBuilder(
    flow_file="flow.yml",
    user_id="user-123"
)
builder.load_workflow()  # Namespace: droq-user-123-workflow-name

# With tenant_id (alternative to user_id)
builder = DroqWorkflowBuilder(
    flow_file="flow.yml",
    tenant_id="tenant-456"
)
builder.load_workflow()  # Namespace: droq-tenant-456-workflow-name
```

## Error Handling

Comprehensive error handling with structured exceptions:

```python
from sdk.exceptions import (
    DroqWorkflowError,
    YAMLParseError,
    WorkflowValidationError,
    ArtifactGenerationError,
    DeploymentError
)

try:
    builder = DroqWorkflowBuilder(flow_file="invalid.yml")
    builder.load_workflow()
    builder.generate_artifacts()
    
    deployer = builder.get_deployer()
    deployer.deploy()
    
except YAMLParseError as e:
    print(f"YAML parsing failed: {e.message}")
    print(f"Context: {e.context}")
    print(f"Details: {e.details}")
    
except WorkflowValidationError as e:
    print(f"Invalid workflow: {e.message}")
    print(f"Missing fields: {e.context.get('missing_fields', [])}")
    
except ArtifactGenerationError as e:
    print(f"Failed to generate artifacts: {e.message}")
    print(f"Workflow: {e.context.get('workflow')}")
    
except DeploymentError as e:
    print(f"Deployment failed: {e.message}")
    print(f"Namespace: {e.context.get('namespace')}")
    print(f"Failed manifests: {e.details}")
    
except DroqWorkflowError as e:
    print(f"Workflow error: {e.message}")
    print(f"Context: {e.context}")
```

## Exception Types

- `DroqWorkflowError` - Base exception for all SDK errors
- `YAMLParseError` - YAML parsing failures (invalid YAML syntax)
- `WorkflowValidationError` - Invalid workflow structure (missing fields, invalid types)
- `ArtifactGenerationError` - Artifact generation failures (metadata, manifests, scripts)
- `ManifestValidationError` - K8s manifest validation failures
- `DeploymentError` - Deployment failures (K8s API errors, connection issues)

## Complete Example

Full workflow lifecycle:

```python
from sdk.build import DroqWorkflowBuilder
from sdk.exceptions import DroqWorkflowError
import time

# 1. Build workflow
builder = DroqWorkflowBuilder(
    flow_file="templates/droqflow.yml",
    user_id="user-123"
)
builder.load_workflow()
builder.generate_artifacts()

# 2. Deploy
deployer = builder.get_deployer()
try:
    result = deployer.deploy()
    print(f"✅ Deployed to: {result['namespace']}")
except DroqWorkflowError as e:
    print(f"❌ Deployment failed: {e.message}")
    exit(1)

# 3. Wait and check status
print("⏳ Waiting for pods to be ready...")
for i in range(60):
    status = deployer.get_status()
    if status.all_ready:
        print(f"✅ All {status.total_pods} pods are ready!")
        break
    print(f"   {status.ready_pods}/{status.total_pods} ready...")
    time.sleep(2)
else:
    print(f"⚠️ Timeout: {status.ready_pods}/{status.total_pods} pods ready")
    if status.failed_pods:
        print(f"   Failed pods: {status.failed_pods}")

# 4. Monitor deployment
if status.all_ready:
    print("\n📊 Deployment Status:")
    print(f"   Namespace: {status.namespace}")
    print(f"   Running: {status.running_pods}")
    print(f"   Ready: {status.ready_pods}")
    print(f"   Failed: {len(status.failed_pods)}")
    print(f"   Pending: {len(status.pending_pods)}")

# 5. Clean up when done
# deployer.clean()
```

## Programmatic vs CLI

**Programmatic (SDK):**
- Returns structured data (dicts, dataclasses)
- No shell output parsing needed
- Better for services/integrations
- Full exception handling

**CLI (`sdk/run.py`):**
- Convenient for manual testing
- Human-readable output
- Good for debugging

The SDK methods are what you should use in production services.
