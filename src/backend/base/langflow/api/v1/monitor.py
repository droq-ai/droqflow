import json
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi_pagination import Page, Params
from fastapi_pagination.ext.sqlmodel import apaginate
from pydantic import BaseModel
from sqlalchemy import delete
from sqlmodel import col, select

from langflow.api.utils import DbSession, custom_params
from langflow.schema.message import MessageResponse
from langflow.services.auth.utils import get_current_active_user
from langflow.services.database.models.message.model import MessageRead, MessageTable, MessageUpdate
from langflow.services.database.models.transactions.crud import transform_transaction_table
from langflow.services.database.models.transactions.model import TransactionTable
from langflow.services.database.models.workflow_execution.model import WorkflowExecutionTable
from langflow.services.database.models.runtime_output.model import RuntimeOutputTable
from langflow.services.database.models.workflow_error.model import WorkflowErrorTable
from langflow.services.database.models.vertex_builds.crud import (
    delete_vertex_builds_by_flow_id,
    get_vertex_builds_by_flow_id,
)
from langflow.services.database.models.vertex_builds.model import VertexBuildMapModel
from langflow.services.database.models.user.model import User

router = APIRouter(prefix="/monitor", tags=["Monitor"])


@router.get("/builds")
async def get_vertex_builds(flow_id: Annotated[UUID, Query()], session: DbSession) -> VertexBuildMapModel:
    try:
        vertex_builds = await get_vertex_builds_by_flow_id(session, flow_id)
        return VertexBuildMapModel.from_list_of_dicts(vertex_builds)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.delete("/builds", status_code=204)
async def delete_vertex_builds(flow_id: Annotated[UUID, Query()], session: DbSession) -> None:
    try:
        await delete_vertex_builds_by_flow_id(session, flow_id)
        await session.commit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/messages/sessions", dependencies=[Depends(get_current_active_user)])
async def get_message_sessions(
    session: DbSession,
    flow_id: Annotated[UUID | None, Query()] = None,
) -> list[str]:
    try:
        stmt = select(MessageTable.session_id).distinct()
        stmt = stmt.where(col(MessageTable.session_id).isnot(None))

        if flow_id:
            stmt = stmt.where(MessageTable.flow_id == flow_id)

        session_ids = await session.exec(stmt)
        return list(session_ids)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/messages")
async def get_messages(
    session: DbSession,
    flow_id: Annotated[UUID | None, Query()] = None,
    session_id: Annotated[str | None, Query()] = None,
    sender: Annotated[str | None, Query()] = None,
    sender_name: Annotated[str | None, Query()] = None,
    order_by: Annotated[str | None, Query()] = "timestamp",
) -> list[MessageResponse]:
    try:
        stmt = select(MessageTable)
        if flow_id:
            stmt = stmt.where(MessageTable.flow_id == flow_id)
        if session_id:
            from urllib.parse import unquote

            decoded_session_id = unquote(session_id)
            stmt = stmt.where(MessageTable.session_id == decoded_session_id)
        if sender:
            stmt = stmt.where(MessageTable.sender == sender)
        if sender_name:
            stmt = stmt.where(MessageTable.sender_name == sender_name)
        if order_by:
            col = getattr(MessageTable, order_by).asc()
            stmt = stmt.order_by(col)
        messages = await session.exec(stmt)
        return [MessageResponse.model_validate(d, from_attributes=True) for d in messages]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.delete("/messages", status_code=204, dependencies=[Depends(get_current_active_user)])
async def delete_messages(message_ids: list[UUID], session: DbSession) -> None:
    try:
        await session.exec(delete(MessageTable).where(MessageTable.id.in_(message_ids)))  # type: ignore[attr-defined]
        await session.commit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.put("/messages/{message_id}", dependencies=[Depends(get_current_active_user)], response_model=MessageRead)
async def update_message(
    message_id: UUID,
    message: MessageUpdate,
    session: DbSession,
):
    try:
        db_message = await session.get(MessageTable, message_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    if not db_message:
        raise HTTPException(status_code=404, detail="Message not found")

    try:
        message_dict = message.model_dump(exclude_unset=True, exclude_none=True)
        if "text" in message_dict and message_dict["text"] != db_message.text:
            message_dict["edit"] = True
        db_message.sqlmodel_update(message_dict)
        session.add(db_message)
        await session.commit()
        await session.refresh(db_message)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    return db_message


@router.patch(
    "/messages/session/{old_session_id}",
    dependencies=[Depends(get_current_active_user)],
)
async def update_session_id(
    old_session_id: str,
    new_session_id: Annotated[str, Query(..., description="The new session ID to update to")],
    session: DbSession,
) -> list[MessageResponse]:
    try:
        # Get all messages with the old session ID
        stmt = select(MessageTable).where(MessageTable.session_id == old_session_id)
        messages = (await session.exec(stmt)).all()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    if not messages:
        raise HTTPException(status_code=404, detail="No messages found with the given session ID")

    try:
        # Update all messages with the new session ID
        for message in messages:
            message.session_id = new_session_id

        session.add_all(messages)

        await session.commit()
        message_responses = []
        for message in messages:
            await session.refresh(message)
            message_responses.append(MessageResponse.model_validate(message, from_attributes=True))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    return message_responses


@router.delete("/messages/session/{session_id}", status_code=204)
async def delete_messages_session(
    session_id: str,
    session: DbSession,
):
    try:
        await session.exec(
            delete(MessageTable)
            .where(col(MessageTable.session_id) == session_id)
            .execution_options(synchronize_session="fetch")
        )
        await session.commit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    return {"message": "Messages deleted successfully"}


@router.get("/transactions")
async def get_transactions(
    flow_id: Annotated[UUID, Query()],
    session: DbSession,
    params: Annotated[Params | None, Depends(custom_params)],
) -> Page[TransactionTable]:
    try:
        stmt = (
            select(TransactionTable)
            .where(TransactionTable.flow_id == flow_id)
            .order_by(col(TransactionTable.timestamp))
        )
        import warnings

        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore", category=DeprecationWarning, module=r"fastapi_pagination\.ext\.sqlalchemy"
            )
            return await apaginate(session, stmt, params=params, transformer=transform_transaction_table)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/runtime-output")
async def get_runtime_output(
    flow_id: Annotated[UUID, Query()],
    session: DbSession,
    current_user: Annotated[User, Depends(get_current_active_user)],
    session_id: Annotated[str | None, Query()] = None,
    execution_id: Annotated[str | None, Query()] = None,  # Optional execution_id to filter by specific execution
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    """Get runtime output data from workflow executions.
    
    Returns the actual output data (published on NATS stream) from component executions,
    showing the results/outputs from workflow components.
    
    This endpoint queries BOTH:
    1. MessageTable (database) - for messages that were saved
    2. NATS JetStream directly - for real-time streamed messages that may not be in DB yet
    
    Args:
        flow_id: The workflow/flow ID
        session_id: Optional session ID (run_id) to filter by
        limit: Maximum number of messages to return (1-100)
        session: Database session
        
    Returns:
        dict containing:
        - flow_id: The flow identifier
        - session_id: Session ID if provided
        - outputs: List of output data from components
        - count: Number of outputs returned
    """
    try:
        import os
        import json
        from datetime import datetime, timezone
        from urllib.parse import unquote
        
        # If execution_id is provided, get the run_id from the execution record
        # This ensures we're querying for the correct execution's messages
        actual_session_id = session_id
        if execution_id:
            try:
                execution = await session.get(WorkflowExecutionTable, execution_id)
                if execution and execution.run_id:
                    # Use the run_id from the execution as session_id
                    actual_session_id = execution.run_id
            except Exception:
                # If execution not found, continue with provided session_id
                pass
        
        # First, get messages from database (MessageTable)
        stmt = select(MessageTable).where(MessageTable.flow_id == flow_id)
        
        if actual_session_id:
            from urllib.parse import unquote
            decoded_session_id = unquote(actual_session_id)
            stmt = stmt.where(MessageTable.session_id == decoded_session_id)
        
        # Order by timestamp descending (most recent first)
        stmt = stmt.order_by(col(MessageTable.timestamp).desc()).limit(limit)
        
        messages = await session.exec(stmt)
        message_list = list(messages)
        
        # Also get runtime output messages from database (RuntimeOutputTable)
        runtime_output_stmt = select(RuntimeOutputTable).where(RuntimeOutputTable.flow_id == str(flow_id))
        
        if actual_session_id:
            from urllib.parse import unquote
            decoded_session_id = unquote(actual_session_id)
            # First try to get messages for the specific session_id
            runtime_output_stmt_filtered = runtime_output_stmt.where(RuntimeOutputTable.run_id == decoded_session_id)
            runtime_output_stmt_filtered = runtime_output_stmt_filtered.order_by(col(RuntimeOutputTable.created_at).desc()).limit(limit)
            runtime_outputs_filtered = await session.exec(runtime_output_stmt_filtered)
            runtime_output_list = list(runtime_outputs_filtered)
            
            # If no messages found for this session_id, get the most recent messages for this flow_id
            # This handles the case where data was saved with a different run_id (e.g., from a previous execution)
            if not runtime_output_list:
                logger.warning(f"[RUNTIME-OUTPUT] No messages found for session_id={decoded_session_id}, fetching most recent for flow_id={flow_id}")
                runtime_output_stmt_recent = select(RuntimeOutputTable).where(RuntimeOutputTable.flow_id == str(flow_id))
                runtime_output_stmt_recent = runtime_output_stmt_recent.order_by(col(RuntimeOutputTable.created_at).desc()).limit(limit)
                runtime_outputs_recent = await session.exec(runtime_output_stmt_recent)
                runtime_output_list = list(runtime_outputs_recent)
        else:
            # No session_id provided, get most recent messages for this flow_id
            runtime_output_stmt = runtime_output_stmt.order_by(col(RuntimeOutputTable.created_at).desc()).limit(limit)
            runtime_outputs = await session.exec(runtime_output_stmt)
            runtime_output_list = list(runtime_outputs)
        
        # Runtime output messages are now persisted to database when consumed from NATS
        # No need to query NATS directly - all messages are in RuntimeOutputTable
        # This avoids the workqueue stream single-consumer limitation
        nats_messages = []
        
        # Convert runtime output records to message-like format
        for runtime_output in runtime_output_list:
            nats_messages.append({
                "id": str(runtime_output.id),
                "session_id": runtime_output.run_id,
                "text": json.dumps(runtime_output.result, indent=2) if runtime_output.result else "",
                "files": [],
                "data": runtime_output.result,
                "sender": runtime_output.component_id or "component",
                "sender_name": runtime_output.component_name or runtime_output.component_id or "Component",
                "timestamp": runtime_output.created_at.isoformat() if runtime_output.created_at else None,
                "category": "runtime_output",
                "component_id": runtime_output.component_id,
                "source": "runtime_output_table",
                "execution_time": runtime_output.execution_time,
                "result_type": runtime_output.result_type,
                "success": runtime_output.success,
                "error_message": runtime_output.error_message,
            })
        
        # NOTE: NATS querying is disabled because workqueue streams only allow one consumer
        # Instead, messages are persisted to RuntimeOutputTable when consumed in component.py
        # This ensures all runtime output is available in the database for querying
        import logging
        
        # Create logger and ensure it's at INFO level (root logger might be WARNING)
        logger = logging.getLogger(__name__)
        logger.setLevel(logging.INFO)
        # Ensure handler exists and is at INFO level
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setLevel(logging.INFO)
            formatter = logging.Formatter('[%(name)s] %(levelname)s - %(message)s')
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        logger.propagate = True  # Allow propagation to root logger
        
        logger.warning(f"[RUNTIME-OUTPUT] Querying runtime output: flow_id={flow_id}, session_id={actual_session_id}, limit={limit}")
        logger.warning(f"[RUNTIME-OUTPUT] DB messages found: {len(message_list)}, RuntimeOutput messages found: {len(runtime_output_list)}")
        
        # NOTE: NATS querying is disabled - all runtime output is persisted to RuntimeOutputTable
        # when messages are consumed in component.py. This avoids the workqueue stream
        # single-consumer limitation.
        
        logger.info(f"[RUNTIME-OUTPUT] Total messages: DB={len(message_list)}, RuntimeOutput={len(nats_messages)}, Combined={len(message_list) + len(nats_messages)}")
        
        # Combine database messages and NATS messages
        # Deduplicate by message ID or timestamp+component_id
        all_messages = []
        
        # Add database messages
        for msg in message_list:
            all_messages.append({
                "source": "database",
                "msg": msg,
                "timestamp": msg.timestamp if msg.timestamp else datetime.min.replace(tzinfo=timezone.utc),
            })
        
        # Add NATS messages
        for nats_msg in nats_messages:
            all_messages.append({
                "source": "nats",
                "msg": nats_msg,
                "timestamp": datetime.fromisoformat(nats_msg["timestamp"]) if isinstance(nats_msg["timestamp"], str) else datetime.now(timezone.utc),
            })
        
        # Sort by timestamp descending and deduplicate
        all_messages.sort(key=lambda x: x["timestamp"], reverse=True)
        
        # Deduplicate: prefer NATS messages (more recent) over DB messages with same component_id+timestamp
        seen_keys = set()
        unique_messages = []
        for item in all_messages:
            msg = item["msg"]
            if item["source"] == "database":
                key = f"{msg.session_id}_{msg.timestamp}_{getattr(msg, 'component_id', '')}"
            else:
                key = f"{msg.get('session_id')}_{msg.get('timestamp')}_{msg.get('component_id', '')}"
            
            if key not in seen_keys:
                seen_keys.add(key)
                unique_messages.append(item)
        
        # Limit to requested count
        unique_messages = unique_messages[:limit]
        
        # Extract output data from messages
        # Include ALL messages from NATS stream to show complete component execution data
        output_data = []
        for item in unique_messages:
            msg = item["msg"]
            source = item["source"]
            
            if source == "database":
                # Process database message (existing logic)
                db_msg = msg
                
                # Get component_id from properties.source.id
                component_id = None
                if db_msg.properties:
                    # Properties is a Pydantic model, access source.id directly
                    if hasattr(db_msg.properties, 'source') and db_msg.properties.source:
                        component_id = db_msg.properties.source.id if hasattr(db_msg.properties.source, 'id') else None
                    # Fallback: if properties is a dict (from JSON)
                    elif isinstance(db_msg.properties, dict):
                        source_dict = db_msg.properties.get("source", {})
                        component_id = source_dict.get("id") if isinstance(source_dict, dict) else None
                
                # Extract actual data from message
                # Try to parse JSON from text if it's a JSON string
                parsed_data = None
                message_text = db_msg.text or ""
                
                # If text looks like JSON, try to parse it
                if message_text and (message_text.strip().startswith("{") or message_text.strip().startswith("[")):
                    try:
                        parsed_data = json.loads(message_text)
                    except (json.JSONDecodeError, ValueError):
                        pass  # Not JSON, keep as text
                
                # Extract data from content_blocks if available
                content_data = None
                if db_msg.content_blocks:
                    try:
                        blocks_data = []
                        for block in db_msg.content_blocks:
                            if isinstance(block, dict):
                                blocks_data.append(block)
                            elif hasattr(block, 'model_dump'):
                                blocks_data.append(block.model_dump())
                        if blocks_data:
                            content_data = blocks_data
                    except Exception:
                        pass
                
                # Use content_data if available, otherwise use parsed_data, otherwise None
                final_data = content_data or parsed_data
                
                output_data.append({
                    "id": str(db_msg.id),
                    "session_id": db_msg.session_id,
                    "text": message_text,
                    "files": db_msg.files if db_msg.files else [],
                    "data": final_data,
                    "sender": db_msg.sender,
                    "sender_name": db_msg.sender_name,
                    "timestamp": db_msg.timestamp.isoformat() if db_msg.timestamp else None,
                    "category": db_msg.category,
                    "component_id": component_id,
                })
            else:
                # Process NATS message (from stream)
                nats_msg = msg
                output_data.append({
                    "id": nats_msg.get("id", "unknown"),
                    "session_id": nats_msg.get("session_id", ""),
                    "text": nats_msg.get("text", ""),
                    "files": nats_msg.get("files", []),
                    "data": nats_msg.get("data"),
                    "sender": nats_msg.get("sender", "component"),
                    "sender_name": nats_msg.get("sender_name", "Component"),
                    "timestamp": nats_msg.get("timestamp"),
                    "category": nats_msg.get("category", "runtime_output"),
                    "component_id": nats_msg.get("component_id"),
                })
        
        logger.info(f"[RUNTIME-OUTPUT] ✅ Returning {len(output_data)} output items for flow_id={flow_id}, session_id={actual_session_id or session_id}")
        
        return {
            "flow_id": str(flow_id),
            "session_id": actual_session_id or session_id,
            "outputs": output_data,
            "count": len(output_data),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@router.get("/errors")
async def get_workflow_errors(
    flow_id: Annotated[str, Query(..., description="The workflow/flow ID")],
    session: DbSession,
    current_user: Annotated[User, Depends(get_current_active_user)],
    run_id: str | None = Query(None, description="Optional run/session ID to filter by"),
    execution_id: str | None = Query(None, description="Optional execution/job ID to filter by"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of errors to return"),
) -> dict:
    """Get workflow execution errors for analysis.
    
    Returns errors that occurred during workflow execution, allowing users
    to debug and analyze failures.
    
    Args:
        flow_id: The workflow/flow ID
        run_id: Optional session ID (run_id) to filter by
        execution_id: Optional execution/job ID to filter by
        limit: Maximum number of errors to return (1-1000)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - flow_id: The flow identifier
        - run_id: Run ID if provided
        - execution_id: Execution ID if provided
        - errors: List of error records
        - count: Number of errors returned
    """
    try:
        stmt = select(WorkflowErrorTable).where(WorkflowErrorTable.flow_id == flow_id)
        
        if run_id:
            stmt = stmt.where(WorkflowErrorTable.run_id == run_id)
        
        if execution_id:
            stmt = stmt.where(WorkflowErrorTable.execution_id == execution_id)
        
        # Order by created_at descending (most recent first)
        stmt = stmt.order_by(col(WorkflowErrorTable.created_at).desc()).limit(limit)
        
        errors = await session.exec(stmt)
        error_list = list(errors)
        
        return {
            "flow_id": flow_id,
            "run_id": run_id,
            "execution_id": execution_id,
            "errors": [
                {
                    "id": str(error.id),
                    "flow_id": error.flow_id,
                    "run_id": error.run_id,
                    "execution_id": error.execution_id,
                    "component_id": error.component_id,
                    "component_name": error.component_name,
                    "component_type": error.component_type,
                    "stream_topic": error.stream_topic,
                    "error_message": error.error_message,
                    "error_type": error.error_type,
                    "error_details": error.error_details,
                    "retry_count": error.retry_count,
                    "created_at": error.created_at.isoformat() if error.created_at else None,
                }
                for error in error_list
            ],
            "count": len(error_list),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


# Schema for workflow analysis request
class WorkflowAnalysisRequest(BaseModel):
    workflow_metadata: dict[str, Any]
    selected_outputs: list[dict[str, Any]]
    errors: list[dict[str, Any]]
    user_query: str


# Schema for workflow analysis response
class WorkflowAnalysisResponse(BaseModel):
    analysis: str


@router.post("/analyze", dependencies=[Depends(get_current_active_user)])
async def analyze_workflow(
    request: Annotated[WorkflowAnalysisRequest, Body()],
    current_user: Annotated[User, Depends(get_current_active_user)],
) -> WorkflowAnalysisResponse:
    """
    Analyze workflow execution results and errors using OpenAI.
    
    Args:
        request: Analysis request containing workflow metadata, outputs, errors, and user query
        current_user: Current authenticated user
        
    Returns:
        Analysis response with AI-generated insights
    """
    try:
        import os
        from openai import OpenAI
        
        # Get OpenAI API key from environment
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise HTTPException(
                status_code=500,
                detail="OpenAI API key not configured. Please set OPENAI_API_KEY environment variable."
            )
        
        # Get OpenAI model from environment, default to gpt-4o-mini
        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        
        # Initialize OpenAI client
        client = OpenAI(api_key=api_key)
        
        # Build the analysis prompt
        has_outputs = len(request.selected_outputs) > 0
        has_errors = len(request.errors) > 0
        
        # Truncate large outputs to prevent context length issues
        # Limit each output to max 1000 characters and keep only essential fields
        def truncate_output(output: dict) -> dict:
            """Truncate output data to reduce token count."""
            truncated = {
                "component_id": output.get("component_id", ""),
                "timestamp": output.get("timestamp", ""),
            }
            
            # Truncate formatted_data if it's too long (limit to 1000 chars)
            formatted_data = output.get("formatted_data", "")
            if formatted_data and len(formatted_data) > 1000:
                truncated["formatted_data"] = formatted_data[:1000] + "... [truncated - too large]"
            else:
                truncated["formatted_data"] = formatted_data
            
            # Include text if available and not too long (limit to 300 chars)
            text = output.get("text", "")
            if text and len(text) <= 300:
                truncated["text"] = text
            elif text:
                truncated["text"] = text[:300] + "... [truncated]"
            
            return truncated
        
        # Truncate outputs (limit to first 5 to reduce size significantly)
        truncated_outputs = [truncate_output(out) for out in request.selected_outputs[:5]]
        
        # Process errors with full details (limit to first 15 for better coverage)
        processed_errors = []
        for error in request.errors[:15]:
            error_entry = {
                "component_id": error.get("component_id", "Unknown"),
                "component_name": error.get("component_name", error.get("component_id", "Unknown")),
                "component_type": error.get("component_type", "Unknown"),
                "error_type": error.get("error_type", "Unknown"),
                "error_message": error.get("error_message", "No error message provided"),
                "error_details": error.get("error_details", {}),
                "retry_count": error.get("retry_count", 0),
                "timestamp": error.get("created_at", error.get("timestamp", "Unknown")),
                "stream_topic": error.get("stream_topic", None),
            }
            processed_errors.append(error_entry)
        
        # Enhanced system prompt with error analysis focus
        if has_errors:
            system_prompt = """You are an expert workflow analysis assistant specializing in debugging and error resolution. 
Your role is to:
1. Thoroughly analyze workflow execution errors with complete attention to ALL error details
2. Identify root causes by examining error messages, error types, error details, component context, and execution flow
3. Trace error propagation through the workflow to understand cascading failures
4. Provide specific, actionable solutions with step-by-step fixes
5. Consider component relationships, data flow, and retry patterns when diagnosing issues

When analyzing errors, pay special attention to:
- Error messages and error types (these indicate the nature of the failure)
- Error details (often contain stack traces, exception information, or specific failure points)
- Component context (which component failed, its type, and its position in the workflow)
- Retry counts (indicates if the system attempted automatic recovery)
- Execution order (errors in early components may cause cascading failures)

Be thorough, specific, and prioritize actionable solutions over general advice."""
        else:
            system_prompt = """You are an expert workflow analysis assistant. Your role is to analyze workflow execution results, 
identify issues, and provide actionable solutions. Be thorough, specific, and focus on practical recommendations."""
        
        # Build component summary (limit to first 30 components to reduce token count)
        components_summary = []
        for idx, comp in enumerate(request.workflow_metadata.get('components', [])[:30]):
            comp_summary = f"{idx + 1}. **{comp.get('name', 'Unknown')}** ({comp.get('type', 'Unknown')})"
            if comp.get('description'):
                desc = comp.get('description', '')[:100]  # Limit description length to 100 chars
                comp_summary += f"\n     - Description: {desc}"
            components_summary.append(comp_summary)
        
        # Limit edges to first 50
        edges_summary = [f"{idx + 1}. {edge.get('from', 'Unknown')} → {edge.get('to', 'Unknown')}" 
                        for idx, edge in enumerate(request.workflow_metadata.get('edges', [])[:50])]
        
        # Build detailed error section when errors are present
        error_analysis_section = ""
        if has_errors:
            error_details_list = []
            for idx, error in enumerate(processed_errors, 1):
                error_details_list.append(f"""
**Error #{idx}:**
- **Component:** {error['component_name']} (ID: {error['component_id']}, Type: {error['component_type']})
- **Error Type:** {error['error_type']}
- **Error Message:** {error['error_message']}
- **Retry Count:** {error['retry_count']}
- **Timestamp:** {error['timestamp']}
{f"- **Stream Topic:** {error['stream_topic']}" if error.get('stream_topic') else ""}
- **Error Details:** {json.dumps(error['error_details'], indent=2) if error['error_details'] else 'No additional details provided'}
""")
            
            error_analysis_section = f"""
**⚠️ CRITICAL: WORKFLOW ERRORS DETECTED ⚠️**

The workflow execution encountered {len(request.errors)} error(s). Below are ALL error details that must be thoroughly analyzed:

{''.join(error_details_list)}

**Error Analysis Requirements:**
1. Examine each error's message, type, and details carefully
2. Identify which components failed and why
3. Determine if errors are related (cascading failures) or independent
4. Check if retry attempts were made and why they may have failed
5. Trace the execution flow to understand error propagation
6. Consider component dependencies and data flow issues
"""
        
        user_prompt = f"""**User Query:** {request.user_query}

**Context for Analysis:**

**Workflow Structure and Execution Order:**
The workflow "{request.workflow_metadata.get('name', 'Unknown')}" consists of {request.workflow_metadata.get('componentCount', 0)} components executed in the following order:

{chr(10).join(components_summary)}
{f'{chr(10)}[Note: Showing first 30 components. Total: {request.workflow_metadata.get("componentCount", 0)}]' if request.workflow_metadata.get('componentCount', 0) > 30 else ''}

**Component Execution Flow:**
{chr(10).join(edges_summary)}
{f'{chr(10)}[Note: Showing first 50 edges. Total: {len(request.workflow_metadata.get("edges", []))}]' if len(request.workflow_metadata.get('edges', [])) > 50 else ''}

{f'**Current Run Outputs (showing first 5, truncated for size):**{chr(10)}```json{chr(10)}{json.dumps(truncated_outputs, indent=2)}{chr(10)}```' if has_outputs else '**Current Run Status:** This run has no outputs available.'}
{f'{chr(10)}[Note: Showing first 5 outputs. Total: {len(request.selected_outputs)}]' if has_outputs and len(request.selected_outputs) > 5 else ''}

{error_analysis_section if has_errors else ''}
{f'{chr(10)}[Note: Showing first 15 errors with full details. Total: {len(request.errors)}]' if has_errors and len(request.errors) > 15 else ''}

**Analysis Request:**
Based on the workflow structure, component execution order{f', and the detailed error information above' if has_errors else ''}, please:

1. Analyze what the workflow is designed to do based on the component order and connections
2. {f'**CRITICAL:** Thoroughly analyze ALL errors provided above. For each error:' if has_errors else 'Explain why there might be no outputs for this run'}
   {f'   - Identify the root cause by examining the error message, error type, and ALL error details' if has_errors else ''}
   {f'   - Explain why the component failed (check error_details for stack traces, exception info, or specific failure points)' if has_errors else ''}
   {f'   - Determine if this error caused cascading failures in downstream components' if has_errors else ''}
   {f'   - Assess if retry attempts were appropriate and why they may have failed' if has_errors else ''}
3. Suggest what outputs should be expected at each stage
4. Provide specific, actionable solutions to fix any issues:
   {f'   - For each error, provide concrete steps to resolve it' if has_errors else ''}
   {f'   - Include code fixes, configuration changes, or workflow modifications as needed' if has_errors else ''}
   {f'   - Address both immediate fixes and preventive measures' if has_errors else ''}
5. Suggest optimizations or improvements to the workflow structure

{f'**IMPORTANT:** Pay special attention to error_details in each error - they often contain critical debugging information like stack traces, exception types, or specific failure points that are essential for root cause analysis.' if has_errors else ''}

Please be thorough and provide concrete, actionable solutions."""
        
        # Call OpenAI API
        response = client.chat.completions.create(
            model=model,  # Use model from environment variable
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.7,
            max_tokens=2000,
        )
        
        analysis = response.choices[0].message.content
        
        return WorkflowAnalysisResponse(analysis=analysis)
        
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail="OpenAI library not installed. Please install it with: pip install openai"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error analyzing workflow: {str(e)}") from e
