"""
Droq Flow SDK

A comprehensive SDK for managing stream-first workflow execution with multi-agent systems.
Provides tools for workflow validation, agent management, and operator orchestration.
"""

__version__ = "1.0.0"
__author__ = "Droq Team"

# Import main SDK components
from .engine import WorkflowEngine
from .agent import AgentSDK

__all__ = ["WorkflowEngine", "AgentSDK"]
