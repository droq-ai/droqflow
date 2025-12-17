from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi_pagination import Page, Params
from fastapi_pagination.ext.sqlmodel import apaginate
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
