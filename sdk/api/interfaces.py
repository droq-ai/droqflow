#!/usr/bin/env python3
"""
SDK Logs Interfaces (public API namespace)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, List, Optional, Protocol, Dict


@dataclass(frozen=True)
class LogsQuery:
    user_id: str
    workflow_name: str
    agent_name: str
    container: Optional[str] = None
    since: Optional[str] = None
    until: Optional[str] = None
    limit: Optional[int] = 1000
    pattern: Optional[str] = None


@dataclass(frozen=True)
class LogsEntry:
    ts: str
    line: str
    pod: Optional[str]
    container: Optional[str]
    agent_name: Optional[str]
    workflow_name: Optional[str]


class LogsClient(Protocol):
    def list_agents(self, user_id: str, workflow_name: str) -> List[str]:
        ...

    def list_containers(self, user_id: str, workflow_name: str, agent_name: str) -> List[str]:
        ...

    def get_metadata(self, user_id: str, workflow_name: str, agent_name: str) -> Dict[str, str]:
        ...

    def query(self, q: LogsQuery) -> List[LogsEntry]:
        ...

    async def tail(self, q: LogsQuery) -> AsyncIterator[LogsEntry]:
        ...


@dataclass(frozen=True)
class PodHealth:
    """Health status of a Kubernetes pod."""
    pod_name: str
    agent_name: str
    namespace: str
    phase: str  # Pending, Running, Succeeded, Failed, Unknown
    ready: bool  # True if all containers are ready
    ready_containers: int
    total_containers: int
    restarts: int
    age_seconds: Optional[float] = None
    conditions: Optional[Dict[str, str]] = None  # e.g., {"PodReady": "True", "Initialized": "True"}
    container_statuses: Optional[List[Dict[str, any]]] = None


@dataclass(frozen=True)
class AgentHealth:
    """Health status of an agent (may have multiple pods)."""
    agent_name: str
    pods: List[PodHealth]
    overall_status: str  # "healthy", "degraded", "unhealthy", "unknown"


class HealthClient(Protocol):
    """Protocol for querying health status of workflow pods."""
    
    def list_agents(self, user_id: str, workflow_name: str) -> List[str]:
        """List all agents in the workflow."""
        ...
    
    def get_pod_health(self, user_id: str, workflow_name: str, agent_name: str) -> List[PodHealth]:
        """Get health status for all pods belonging to an agent."""
        ...
    
    def get_agent_health(self, user_id: str, workflow_name: str, agent_name: str) -> AgentHealth:
        """Get aggregated health status for an agent."""
        ...
    
    def get_workflow_health(self, user_id: str, workflow_name: str) -> Dict[str, AgentHealth]:
        """Get health status for all agents in the workflow."""
        ...


