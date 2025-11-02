# DroqFlow

[DroqFlow](https://droq.ai) is a powerful **Agentic Signal Workflow Engine** for building and deploying real-time, stream-first AI-powered agents and workflows. It provides developers with a visual authoring experience and built-in API servers that turn every workflow into a distributed, event-driven system. DroqFlow comes with batteries included and supports NATS JetStream, DID-based identity, encryption, and a growing library of signal processing agents.

## ✨ Highlight features

- **Visual workflow builder** for stream-first, event-driven architectures
- **Real-time signal processing** with NATS JetStream integration
- **Multi-agent orchestration** with decentralized pub/sub messaging
- **DID-based identity** and message-level encryption for security
- **Stream-first DAG architecture** with conditional branching and fan-in/fan-out operations
- **Production-ready monitoring** with Prometheus, Grafana, and Jaeger integration
- **Kubernetes-native deployment** with comprehensive observability
- **Interactive playground** to test and refine your signal workflows
- **Deploy as an API** or export as YAML for distributed systems
- **Enterprise-ready** security and scalability

## ⚡️ Quickstart

### Install locally (recommended)

Requires Python 3.10–3.13 and [uv](https://docs.astral.sh/uv/getting-started/installation/) (recommended package manager).

#### Install

```shell
uv pip install droqflow -U
```

Installs the latest DroqFlow package.

#### Run

```shell
uv run droqflow run
```

Starts the DroqFlow server at http://127.0.0.1:7860.

That's it! You're ready to build agentic signal workflows 🎉

### Other install options

- [Docker](https://docs.droq.ai/deployment-docker)
- [Kubernetes](https://docs.droq.ai/deployment-kubernetes)

### Install from repo

If you're contributing or running from source, see [DEVELOPMENT.md](./DEVELOPMENT.md) for setup instructions.

## 📦 Deployment

DroqFlow is completely open source, and you can deploy it to all major clouds. To learn how to use Docker and Kubernetes to deploy DroqFlow, see the [deployment guide](https://docs.droq.ai/deployment).
