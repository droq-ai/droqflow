# DroqFlow - Decentralized Agentic Workflow Engine

Deflow automatically generates Kubernetes deployments from `flow.yml` configuration files for stream-first architectures.

## Installation

```bash
git clone <repo-url>
cd flow
pip install -r requirements.txt
```

## Usage

```bash
# Build workflow artifacts from template
python sdk/run.py build templates/flow.yml  # Full workflow
python sdk/run.py build templates/simple.yml  # Simple workflow

# Deploy to Kubernetes
python sdk/run.py deploy

# Check status
python sdk/run.py status

# View logs
python sdk/run.py logs

# Stop workflow
python sdk/run.py stop
```

## Prerequisites
- Python 3.11+
- Kubernetes cluster
- `kubectl` configured
- Docker
[dfx-base-node-template-py](../dfx-base-node-template-py)