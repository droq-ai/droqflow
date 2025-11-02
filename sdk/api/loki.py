#!/usr/bin/env python3
"""
Loki-backed implementation of LogsClient (public API namespace)
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Dict, List, Optional

import requests

from .interfaces import LogsClient, LogsEntry, LogsQuery


def _ns_from_since(since: Optional[str]) -> int:
    if not since:
        start = datetime.now(timezone.utc) - timedelta(minutes=15)
        return int(start.timestamp() * 1e9)
    s = since.strip().lower()
    now = datetime.now(timezone.utc)
    if s.endswith("ms"):
        val = float(s[:-2]) / 1000.0
    elif s.endswith("s"):
        val = float(s[:-1])
    elif s.endswith("m"):
        val = float(s[:-1]) * 60.0
    elif s.endswith("h"):
        val = float(s[:-1]) * 3600.0
    elif s.endswith("d"):
        val = float(s[:-1]) * 86400.0
    else:
        try:
            val = float(s)
        except Exception:
            val = 900.0
    start = now - timedelta(seconds=val)
    return int(start.timestamp() * 1e9)


class LokiLogsClient(LogsClient):
    def __init__(self, base_url: Optional[str] = None, namespace: str = "droq-workflow") -> None:
        self.base_url = base_url or os.getenv("LOKI_URL", "http://loki:3100")
        self.namespace = namespace

    def list_agents(self, user_id: str, workflow_name: str) -> List[str]:
        """List agents by querying instance labels and extracting pod names.
        
        This method is agnostic - it extracts agent names from actual pod names
        in Loki without hardcoding any patterns. It removes the 'droq-' prefix
        and deployment hash suffixes to get base agent names.
        """
        try:
            # Query instance labels (format: namespace/pod-name:container-name)
            resp = requests.get(f"{self.base_url}/loki/api/v1/label/instance/values", timeout=5)
            resp.raise_for_status()
            instances = resp.json().get("data", [])
            
            # Extract unique agent names from pods that match droq-* pattern
            agents: set[str] = set()
            seen_pod_names: set[str] = set()
            
            for instance in instances:
                if f"{self.namespace}/" not in instance:
                    continue
                    
                # Parse: namespace/pod-name:container-name
                parts = instance.split("/", 1)
                if len(parts) != 2:
                    continue
                    
                pod_and_container = parts[1].split(":", 1)
                pod_name = pod_and_container[0]
                
                # Only process droq-* pods and avoid duplicates
                if not pod_name.startswith("droq-") or pod_name in seen_pod_names:
                    continue
                    
                seen_pod_names.add(pod_name)
                
                # Remove 'droq-' prefix
                base_name = pod_name.replace("droq-", "", 1)
                
                # Remove deployment hash suffix (typically alphanumeric like "5d6f4d475")
                # Pod names follow pattern: {agent-name}-{hash}
                # We'll try to detect where the agent name ends
                agent_name = self._extract_agent_name_from_pod(base_name)
                if agent_name:
                    agents.add(agent_name)
            
            # Fallback: query pod labels directly if available (for compatibility)
            try:
                resp2 = requests.get(f"{self.base_url}/loki/api/v1/label/pod/values", timeout=5)
                resp2.raise_for_status()
                pods = resp2.json().get("data", [])
                for pod in pods:
                    if pod.startswith("droq-") and pod not in seen_pod_names:
                        base_name = pod.replace("droq-", "", 1)
                        agent_name = self._extract_agent_name_from_pod(base_name)
                        if agent_name:
                            agents.add(agent_name)
            except Exception:
                pass
                
            return sorted(list(agents))
        except Exception as e:
            return []
    
    def _extract_agent_name_from_pod(self, pod_base_name: str) -> Optional[str]:
        """Extract agent name from pod base name (without droq- prefix).
        
        Kubernetes pod names follow pattern: {agent-name}-{deployment-hash}-{pod-hash}
        Examples:
        - "condition-5d6f4d475-vt2wc" -> "condition"
        - "stream-source-1-649f8cdc67-42rft" -> "stream-source-1"
        - "console-sink-7ccf489697-wg6h7" -> "console-sink"
        
        Strategy: Remove trailing hash suffixes (alphanumeric, 5+ chars)
        by iteratively removing them until we find the agent name.
        """
        if not pod_base_name:
            return None
        
        # Split by dashes and work backwards to find where the agent name ends
        parts = pod_base_name.split("-")
        if not parts:
            return None
        
        # Kubernetes pods typically have format: {agent-name}-{deployment-hash}-{pod-hash}
        # Hashes are typically:
        # - Deployment hash: 8-10 alphanumeric chars (mixed letters/numbers, looks random)
        # - Pod hash: 5 alphanumeric chars (also mixed)
        # Agent name parts are typically words (all letters, common patterns)
        
        def looks_like_hash(part: str) -> bool:
            """Heuristic to determine if a part looks like a Kubernetes hash.
            
            Kubernetes hashes:
            - Pod hash: exactly 5 alphanumeric chars (can be all letters, all numbers, or mixed)
            - Deployment hash: 8-10 alphanumeric chars (typically mixed letters/numbers)
            
            Agent name parts are typically longer words or meaningful patterns.
            """
            if not part.isalnum():
                return False
            length = len(part)
            # Pod hashes are exactly 5 chars (can be any alphanumeric combination)
            if length == 5:
                return True
            # Deployment hashes are 8-10 chars and typically contain both letters and numbers
            # (though they can be all numbers for timestamp-based hashes)
            if length >= 8 and length <= 10:
                has_letters = any(c.isalpha() for c in part)
                has_numbers = any(c.isdigit() for c in part)
                # Mixed alphanumeric or all numbers = likely hash
                if (has_letters and has_numbers) or part.isdigit():
                    return True
            return False
        
        # Work backwards from the end
        # If the last 2 parts both look like hashes, remove them
        # Otherwise, remove only the last part if it's a hash
        if len(parts) >= 2:
            # Check if last 2 parts are hashes (typical pattern)
            if looks_like_hash(parts[-1]) and looks_like_hash(parts[-2]):
                # Remove both hashes
                agent_parts = parts[:-2]
                return "-".join(agent_parts) if agent_parts else None
            # Check if only last part is a hash
            elif looks_like_hash(parts[-1]):
                # Remove only last hash
                agent_parts = parts[:-1]
                return "-".join(agent_parts) if agent_parts else None
        
        # If no hash pattern detected, return all parts (might be a custom naming)
        return pod_base_name

    def list_containers(self, user_id: str, workflow_name: str, agent_name: str) -> List[str]:
        """List containers for an agent - typically main container and daprd sidecar."""
        # The main container name is usually the agent name without 'droq-' prefix
        main_container = agent_name.replace("droq-", "") if agent_name.startswith("droq-") else agent_name
        return [main_container, "daprd"]

    def get_metadata(self, user_id: str, workflow_name: str, agent_name: str) -> Dict[str, str]:
        return {"namespace": self.namespace, "agent": agent_name}

    def _build_selector(self, agent_name: str, container: Optional[str]) -> str:
        """Build Loki log stream selector using instance label format.
        
        Alloy pushes logs with instance label format: namespace/pod-name:container-name
        """
        # agent_name may or may not have droq- prefix
        if agent_name.startswith("droq-"):
            base_agent = agent_name.replace("droq-", "", 1)
        else:
            base_agent = agent_name
        
        # Build instance pattern: namespace/pod-name:container-name
        # For agent names with hyphens (like stream-source-1), we need to match them literally
        # Escape only special regex chars, but allow hyphens to match literally
        # Replace hyphens with a pattern that matches literal hyphens in regex
        escaped_agent = base_agent.replace("-", r"[\\-]")
        pod_pattern = f'droq-{escaped_agent}(-[^:]*)?'
        
        if container:
            # Match specific container
            instance_pattern = f'{self.namespace}/{pod_pattern}:{container}'
        else:
            # Match any container for this pod
            instance_pattern = f'{self.namespace}/{pod_pattern}:.*'
        
        # Loki uses =~ for regex matching
        return f'{{instance=~"{instance_pattern}"}}'

    def query(self, q: LogsQuery) -> List[LogsEntry]:
        # agent_name may or may not have droq- prefix
        agent_for_query = q.agent_name if q.agent_name.startswith("droq-") else q.agent_name
        selector = self._build_selector(agent_for_query, q.container)
        params: Dict[str, str] = {"query": selector, "start": str(_ns_from_since(q.since))}
        if q.until:
            try:
                params["end"] = str(int(float(q.until) * 1e9))
            except Exception:
                pass
        if q.limit:
            params["limit"] = str(q.limit)
        resp = requests.get(f"{self.base_url}/loki/api/v1/query_range", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json().get("data", {})
        result: List[LogsEntry] = []
        for stream in data.get("result", []):
            labels = stream.get("stream", {})
            instance = labels.get("instance", "")
            
            # Parse instance format: namespace/pod-name:container-name
            pod_name = ""
            container_name = ""
            agent_from_pod = ""
            
            if instance:
                # Split namespace/pod:container
                if "/" in instance:
                    namespace_part, pod_container = instance.split("/", 1)
                    if ":" in pod_container:
                        pod_name, container_name = pod_container.split(":", 1)
                    else:
                        pod_name = pod_container
                    
                    # Extract agent name from pod name
                    if pod_name.startswith("droq-"):
                        base = pod_name.replace("droq-", "", 1)
                        # Remove hash suffix (format: name-hash)
                        if "-" in base:
                            parts = base.rsplit("-", 1)
                            if len(parts) == 2 and (parts[1].isalnum() or parts[1].isdigit()):
                                agent_from_pod = parts[0]
                            else:
                                agent_from_pod = base
                        else:
                            agent_from_pod = base
            
            # Fallback to direct label extraction if instance parsing fails
            if not pod_name:
                pod_name = labels.get("pod", "")
            if not container_name:
                container_name = labels.get("container", "")
            if not agent_from_pod:
                agent_from_pod = labels.get("app", "")
            
            for ts, line in stream.get("values", []):
                result.append(
                    LogsEntry(
                        ts=ts,
                        line=line,
                        pod=pod_name,
                        container=container_name,
                        agent_name=agent_from_pod,
                        workflow_name=self.namespace,
                    )
                )
        if q.pattern:
            result = [e for e in result if q.pattern in e.line]
        if q.limit and len(result) > q.limit:
            result = result[-q.limit :]
        return result

    async def tail(self, q: LogsQuery) -> AsyncIterator[LogsEntry]:
        start_ns = _ns_from_since(q.since)
        while True:
            entries = self.query(
                LogsQuery(
                    user_id=q.user_id,
                    workflow_name=q.workflow_name,
                    agent_name=q.agent_name,
                    container=q.container,
                    since=str(max(0, (time.time() - 60))),
                    limit=q.limit or 100,
                    pattern=q.pattern,
                )
            )
            for e in entries:
                try:
                    ts_ns = int(e.ts)
                except Exception:
                    continue
                if ts_ns > start_ns:
                    yield e
                    start_ns = ts_ns
            await asyncio.sleep(1.0)


