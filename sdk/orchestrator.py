#!/usr/bin/env python3
"""
Droq Workflow Orchestrator (SDK entrypoint)

Loads a Droq YAML workflow (converted output), validates it, and ensures NATS
JetStreams for all subjects referenced in the workflow. No hardcoded workflow
name, namespace, or stream naming.
"""

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import logging
import os
import sys
from typing import Set

# Ensure relative imports work when invoked with -m
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from .engine import WorkflowEngine
from .stream import NATSClient


logger = logging.getLogger("workflow-orchestrator")


async def ensure_streams_from_workflow(flow_yaml_path: str, nats_url: str) -> None:
    """Connect to NATS and ensure streams for all subjects in the workflow YAML."""
    client = NATSClient(server_url=nats_url, flow_yml_path=flow_yaml_path)
    await client.connect(agent_did="did:droq:orchestrator")

    # Let the client read subjects from the YAML and create per-subject streams
    subjects = await client._get_streams_from_flow_yml()

    # Create per-subject streams deterministically
    for subject in subjects:
        safe_name = subject.replace('.', '_').replace(':', '_').replace('*', 'STAR').replace('>', 'GT').upper()
        try:
            await client._create_agent_stream(safe_name, subject)
            logger.info(f"Ensured JetStream {safe_name} for {subject}")
        except Exception as e:
            logger.warning(f"Stream ensure skipped for {subject}: {e}")


def _resolve_workflow_path() -> str:
    # 1) Explicit file path via env
    flow_yaml_path = os.getenv("FLOW_YAML_PATH")
    if flow_yaml_path and os.path.exists(flow_yaml_path):
        return flow_yaml_path

    # 2) Directory via env -> pick first *.yml/*.yaml (prefer converted-droqflow.yml)
    flow_yaml_dir = os.getenv("FLOW_YAML_DIR")
    if flow_yaml_dir and os.path.isdir(flow_yaml_dir):
        preferred = [
            os.path.join(flow_yaml_dir, "converted-droqflow.yml"),
            os.path.join(flow_yaml_dir, "converted-droqflow.yaml"),
            os.path.join(flow_yaml_dir, "flow.yml"),
            os.path.join(flow_yaml_dir, "flow.yaml"),
            os.path.join(flow_yaml_dir, "workflow"),
        ]
        for candidate in preferred:
            if os.path.exists(candidate) and (os.path.isfile(candidate) or os.path.islink(candidate)):
                return candidate
        # Fallback: pick any yml/yaml, otherwise any single file
        for name in os.listdir(flow_yaml_dir):
            if name.endswith((".yml", ".yaml")):
                candidate = os.path.join(flow_yaml_dir, name)
                if os.path.exists(candidate) and (os.path.isfile(candidate) or os.path.islink(candidate)):
                    return candidate
        # As a last resort, if there is exactly one file present (including symlinks), use it
        files = []
        for n in os.listdir(flow_yaml_dir):
            # Skip hidden dirs like ..data, ..2025_*
            if not n.startswith('..'):
                candidate = os.path.join(flow_yaml_dir, n)
                if os.path.exists(candidate) and (os.path.isfile(candidate) or os.path.islink(candidate)):
                    files.append(candidate)
        if len(files) == 1:
            return files[0]
        # If multiple files, prefer "workflow" if it exists
        workflow_file = os.path.join(flow_yaml_dir, "workflow")
        if os.path.exists(workflow_file) and (os.path.isfile(workflow_file) or os.path.islink(workflow_file)):
            return workflow_file

    # 3) Defaults inside image
    for candidate in [
        "/app/converted-droqflow.yml",
        "/app/converted-droqflow.yaml",
        "/app/flow.yml",
        "/app/flow.yaml",
    ]:
        if os.path.exists(candidate):
            return candidate

    raise FileNotFoundError("No workflow YAML found. Set FLOW_YAML_PATH or mount volume to FLOW_YAML_DIR")


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

    flow_yaml_path = _resolve_workflow_path()
    nats_url = os.getenv("NATS_URL", "nats://droq-nats-server:4222")

    logger.info("Starting Droq Orchestrator")
    logger.info(f"FLOW_YAML_PATH={flow_yaml_path}")
    logger.info(f"NATS_URL={nats_url}")

    # Load and validate workflow
    engine = WorkflowEngine(flow_yaml_path)
    workflow_data = engine.load_workflow()
    engine.validate_workflow()
    logger.info(f"Loaded workflow: {workflow_data['workflow']['name']} v{workflow_data['workflow']['version']}")

    # Ensure NATS subjects
    await ensure_streams_from_workflow(flow_yaml_path, nats_url)
    logger.info("Streams ensured; orchestrator idle loop started")

    # Start a minimal HTTP server for Dapr app health checks
    class _HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/healthz":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(404)
                self.end_headers()
        def log_message(self, fmt, *args):
            return

    def _serve_health():
        try:
            server = HTTPServer(("0.0.0.0", 8000), _HealthHandler)
            server.serve_forever()
        except Exception as e:
            logger.warning(f"Health server stopped: {e}")

    t = threading.Thread(target=_serve_health, daemon=True)
    t.start()

    # Keep running
    while True:
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())


