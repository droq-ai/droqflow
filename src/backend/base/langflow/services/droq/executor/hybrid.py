"""
Hybrid Workflow Executor.

Executes workflows that contain both Langflow and Droq components:
- Executes Langflow subgraph first, capturing outputs
- Deploys Droq subgraph to Kubernetes
- Bridges data between executors
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

from lfx.log.logger import logger

from langflow.services.droq.detection import split_workflow_components
from langflow.services.droq.executor.droq import DroqWorkflowExecutor
from langflow.services.droq.state import DroqWorkflowStatus

if TYPE_CHECKING:
    from langflow.services.database.models.flow.model import Flow
    from langflow.api.v1.schemas import SimplifiedAPIRequest, RunResponse
    from langflow.services.database.service import DatabaseService
    from uuid import UUID


class HybridWorkflowExecutor:
    """Executor for hybrid workflows (Langflow + Droq components)."""
    
    def __init__(
        self,
        database_service: DatabaseService,
        user_id: UUID,
    ):
        """
        Initialize hybrid workflow executor.
        
        Args:
            database_service: Database service for deployment registration
            user_id: User ID for deployment tracking
        """
        self.database_service = database_service
        self.user_id = user_id
        self.droq_executor = DroqWorkflowExecutor(database_service, user_id)
    
    async def execute_hybrid_workflow(
        self,
        flow: Flow,
        input_request: SimplifiedAPIRequest,
        langflow_executor: Callable,
        on_progress: Optional[Callable[[float, str], None]] = None,
    ) -> tuple[Any, DroqWorkflowStatus]:
        """
        Execute a hybrid workflow (Langflow + Droq).
        
        Strategy:
        1. Split workflow into Langflow and Droq subgraphs
        2. Execute Langflow subgraph first, capturing outputs
        3. Deploy Droq subgraph to Kubernetes
        4. Bridge data between executors
        
        Args:
            flow: Flow database model
            input_request: Input request for Langflow execution
            langflow_executor: Function to execute Langflow workflow (simple_run_flow)
            on_progress: Optional progress callback
        
        Returns:
            Tuple of (RunResponse, DroqWorkflowStatus)
        """
        if not flow.data:
            raise ValueError(f"Flow {flow.id} has no data")
        
        status = DroqWorkflowStatus(
            workflow_name=flow.name,
            user_id=str(self.user_id),
        )
        
        try:
            status.update_progress(0.05, "Analyzing workflow topology...")
            if on_progress:
                on_progress(0.05, "Analyzing hybrid workflow...")
            
            # Split workflow into Langflow and Droq components
            langflow_data, droq_data = split_workflow_components(flow.data)
            
            if on_progress:
                on_progress(0.1, f"Split workflow: {len(langflow_data.get('nodes', []))} Langflow nodes, {len(droq_data.get('nodes', []))} Droq nodes")
            
            # Phase 1: Execute Langflow subgraph (if any)
            langflow_result = None
            if langflow_data.get("nodes"):
                status.update_progress(0.15, "Executing Langflow subgraph...")
                if on_progress:
                    on_progress(0.15, "Executing Langflow components...")
                
                # Create temporary flow for Langflow subgraph
                langflow_flow = Flow(
                    id=flow.id,
                    name=f"{flow.name}_langflow",
                    data=langflow_data,
                    user_id=flow.user_id,
                )
                
                # Execute Langflow subgraph
                langflow_result = await langflow_executor(
                    flow=langflow_flow,
                    input_request=input_request,
                )
                
                status.update_progress(0.5, "Langflow subgraph executed")
                if on_progress:
                    on_progress(0.5, "Langflow execution complete")
            
            # Phase 2: Deploy Droq subgraph (if any)
            droq_response = None
            if droq_data.get("nodes"):
                status.update_progress(0.55, "Preparing Droq subgraph for deployment...")
                if on_progress:
                    on_progress(0.55, "Converting Droq components to YAML...")
                
                # Convert Droq subgraph to YAML
                from langflow.services.droq.service import DroqService
                from langflow.services.droq.converter import LangflowToDroqConverter
                
                converter = LangflowToDroqConverter(
                    workflow_name=f"{flow.name}_droq",
                    workflow_version="1.0.0",
                )
                droq_yaml = converter.convert(droq_data)
                
                status.update_progress(0.6, "Deploying Droq subgraph...")
                if on_progress:
                    on_progress(0.6, "Deploying Droq components to Kubernetes...")
                
                # Deploy Droq subgraph
                droq_flow = Flow(
                    id=flow.id,
                    name=f"{flow.name}_droq",
                    data=droq_data,
                    user_id=flow.user_id,
                )
                
                droq_response, droq_status = self.droq_executor.execute_droq_workflow(
                    flow=droq_flow,
                    yaml_content=droq_yaml,
                    on_progress=lambda p, s: on_progress(0.6 + (p * 0.35), s) if on_progress else None,
                )
                
                # Merge status
                status.errors.extend(droq_status.errors)
                status.warnings.extend(droq_status.warnings)
                if droq_status.deployment_info:
                    status.deployment_info = droq_status.deployment_info
                
                status.update_progress(0.95, "Hybrid workflow execution complete")
                if on_progress:
                    on_progress(0.95, "Hybrid execution complete")
            
            # Phase 3: Bridge data (placeholder - actual implementation depends on use case)
            if langflow_result and droq_response:
                status.add_warning("Data bridging between Langflow and Droq not yet implemented")
                logger.info("Hybrid workflow executed: Langflow results need to be bridged to Droq inputs")
            
            status.update_progress(1.0, "Complete")
            status.update_state(status.state if status.errors else status.state, "Execution complete")
            
            return langflow_result or type("RunResponse", (), {"outputs": []})(), status
        
        except Exception as e:
            logger.exception(f"Error executing hybrid workflow {flow.name}: {e}")
            status.add_error(
                stage="runtime",
                error_type="hybrid_execution_error",
                message=f"Hybrid workflow execution failed: {str(e)}",
                details={"exception_type": type(e).__name__},
            )
            status.update_state(status.state, "Execution failed")
            raise

