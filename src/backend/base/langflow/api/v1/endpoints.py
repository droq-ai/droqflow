from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncGenerator
from http import HTTPStatus
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID, uuid4

import orjson
import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from lfx.custom.custom_component.component import Component
from lfx.custom.utils import (
    add_code_field_to_build_config,
    build_custom_component_template,
    get_instance_name,
    update_component_build_config,
)
from lfx.graph.graph.base import Graph
from lfx.graph.schema import RunOutputs
from lfx.log.logger import logger
from lfx.schema.schema import InputValueRequest
from lfx.services.settings.service import SettingsService
from sqlmodel import select

from langflow.api.utils import CurrentActiveUser, DbSession, extract_global_variables_from_headers, parse_value
from langflow.api.v1.schemas import (
    ConfigResponse,
    CustomComponentRequest,
    CustomComponentResponse,
    RunResponse,
    SimplifiedAPIRequest,
    TaskStatusResponse,
    UpdateCustomComponentRequest,
    UploadFileResponse,
)
from langflow.events.event_manager import create_stream_tokens_event_manager
from langflow.exceptions.api import APIException, InvalidChatInputError
from langflow.exceptions.serialization import SerializationError
from langflow.helpers.flow import get_flow_by_id_or_endpoint_name
from langflow.interface.initialize.loading import update_params_with_load_from_db_fields
from langflow.processing.process import process_tweaks, run_graph_internal
from langflow.schema.graph import Tweaks
from langflow.services.auth.utils import api_key_security, get_current_active_user, get_webhook_user
from langflow.services.cache.utils import save_uploaded_file
from langflow.services.database.models.flow.model import Flow, FlowRead
from langflow.services.database.models.flow.utils import get_all_webhook_components_in_flow
from langflow.services.database.models.user.model import User, UserRead
from langflow.services.database.models.workflow_execution.model import WorkflowExecutionTable
from langflow.services.deps import get_session_service, get_settings_service, get_telemetry_service
from langflow.services.telemetry.schema import RunPayload
from langflow.utils.compression import compress_response
from langflow.utils.version import get_version_info
from celery.result import AsyncResult
from langflow.core.celery_app import celery_app
from datetime import datetime, timezone

if TYPE_CHECKING:
    from langflow.events.event_manager import EventManager

router = APIRouter(tags=["Base"])


async def parse_input_request_from_body(http_request: Request) -> SimplifiedAPIRequest:
    """Parse SimplifiedAPIRequest from HTTP request body.

    This function handles the case where FastAPI can't automatically parse the request body
    due to the presence of a Request parameter in the endpoint signature.

    Args:
        http_request: The FastAPI Request object

    Returns:
        SimplifiedAPIRequest: Parsed request or default instance if parsing fails
    """
    try:
        body = await http_request.body()
        if body:
            body_data = orjson.loads(body)
            return SimplifiedAPIRequest(**body_data)
        return SimplifiedAPIRequest()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Failed to parse request body: {exc}")
        return SimplifiedAPIRequest()


@router.get("/all", dependencies=[Depends(get_current_active_user)])
async def get_all():
    """Retrieve all component types with compression for better performance.

    Returns a compressed response containing all available component types.
    """
    from langflow.interface.components import get_and_cache_all_types_dict

    try:
        all_types = await get_and_cache_all_types_dict(settings_service=get_settings_service())
        # Return compressed response using our utility function
        return compress_response(all_types)

    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def validate_input_and_tweaks(input_request: SimplifiedAPIRequest) -> None:
    # If the input_value is not None and the input_type is "chat"
    # then we need to check the tweaks if the ChatInput component is present
    # and if its input_value is not None
    # if so, we raise an error
    if not input_request.tweaks:
        return

    for key, value in input_request.tweaks.items():
        if not isinstance(value, dict):
            continue

        input_value = value.get("input_value")
        if input_value is None:
            continue

        request_has_input = input_request.input_value is not None

        if any(chat_key in key for chat_key in ("ChatInput", "Chat Input")):
            if request_has_input and input_request.input_type == "chat":
                msg = "If you pass an input_value to the chat input, you cannot pass a tweak with the same name."
                raise InvalidChatInputError(msg)

        elif (
            any(text_key in key for text_key in ("TextInput", "Text Input"))
            and request_has_input
            and input_request.input_type == "text"
        ):
            msg = "If you pass an input_value to the text input, you cannot pass a tweak with the same name."
            raise InvalidChatInputError(msg)


async def simple_run_flow(
    flow: Flow,
    input_request: SimplifiedAPIRequest,
    *,
    stream: bool = False,
    api_key_user: User | None = None,
    event_manager: EventManager | None = None,
    context: dict | None = None,
    run_id: str | None = None,
):
    validate_input_and_tweaks(input_request)
    try:
        task_result: list[RunOutputs] = []
        user_id = api_key_user.id if api_key_user else None
        flow_id_str = str(flow.id)
        if flow.data is None:
            msg = f"Flow {flow_id_str} has no data"
            raise ValueError(msg)
        graph_data = flow.data.copy()
        graph_data = process_tweaks(graph_data, input_request.tweaks or {}, stream=stream)
        
        # Distinguish between playground mode (interactive) and background mode:
        # - Playground mode: run_id is None, no run_id in context, no graph.set_run_id()
        # - Background mode: run_id comes from Celery job ID, set in context and graph
        is_background_mode = run_id is not None
        
        if context is None:
            context = {}
        
        # Only set run_id in context for background mode (when run_id is provided from Celery)
        if is_background_mode and "run_id" not in context:
            await logger.adebug(f"[CONTEXT] Background mode: Setting run_id to {run_id}")
            context["run_id"] = run_id
        elif not is_background_mode:
            await logger.adebug(f"[CONTEXT] Playground mode: No run_id (interactive execution)")
        
        graph = Graph.from_payload(
            graph_data, flow_id=flow_id_str, user_id=str(user_id), flow_name=flow.name, context=context
        )
        
        # Only set run_id on graph for background mode
        if is_background_mode:
            graph.set_run_id(run_id)
            # Set session_id to run_id for background jobs (so components can access it)
            graph.session_id = run_id
        else:
            # Playground mode: use session_id from input_request if provided, otherwise None
            if input_request.session_id:
                graph.session_id = input_request.session_id
        inputs = None
        if input_request.input_value is not None:
            inputs = [
                InputValueRequest(
                    components=[],
                    input_value=input_request.input_value,
                    type=input_request.input_type,
                )
            ]
        if input_request.output_component:
            outputs = [input_request.output_component]
        else:
            outputs = [
                vertex.id
                for vertex in graph.vertices
                if input_request.output_type == "debug"
                or (
                    vertex.is_output
                    and (input_request.output_type == "any" or input_request.output_type in vertex.id.lower())  # type: ignore[operator]
                )
            ]
        task_result, session_id = await run_graph_internal(
            graph=graph,
            flow_id=flow_id_str,
            session_id=input_request.session_id,
            inputs=inputs,
            outputs=outputs,
            stream=stream,
            event_manager=event_manager,
        )

        return RunResponse(outputs=task_result, session_id=session_id)

    except sa.exc.StatementError as exc:
        raise ValueError(str(exc)) from exc


async def simple_run_flow_task(
    flow: Flow,
    input_request: SimplifiedAPIRequest,
    *,
    stream: bool = False,
    api_key_user: User | None = None,
    event_manager: EventManager | None = None,
    telemetry_service=None,
    start_time: float | None = None,
    run_id: str | None = None,
):
    """Run a flow task as a BackgroundTask, therefore it should not throw exceptions."""
    try:
        result = await simple_run_flow(
            flow=flow,
            input_request=input_request,
            stream=stream,
            api_key_user=api_key_user,
            event_manager=event_manager,
            run_id=run_id,
        )
        if telemetry_service and start_time is not None:
            await telemetry_service.log_package_run(
                RunPayload(
                    run_is_webhook=True,
                    run_seconds=int(time.perf_counter() - start_time),
                    run_success=True,
                    run_error_message="",
                    run_id=run_id,
                )
            )
        return result  # noqa: TRY300

    except Exception as exc:  # noqa: BLE001
        await logger.aexception(f"Error running flow {flow.id} task")
        if telemetry_service and start_time is not None:
            await telemetry_service.log_package_run(
                RunPayload(
                    run_is_webhook=True,
                    run_seconds=int(time.perf_counter() - start_time),
                    run_success=False,
                    run_error_message=str(exc),
                    run_id=run_id,
                )
            )
        return None


async def consume_and_yield(queue: asyncio.Queue, client_consumed_queue: asyncio.Queue) -> AsyncGenerator:
    """Consumes events from a queue and yields them to the client while tracking timing metrics.

    This coroutine continuously pulls events from the input queue and yields them to the client.
    It tracks timing metrics for how long events spend in the queue and how long the client takes
    to process them.

    Args:
        queue (asyncio.Queue): The queue containing events to be consumed and yielded
        client_consumed_queue (asyncio.Queue): A queue for tracking when the client has consumed events

    Yields:
        The value from each event in the queue

    Notes:
        - Events are tuples of (event_id, value, put_time)
        - Breaks the loop when receiving a None value, signaling completion
        - Tracks and logs timing metrics for queue time and client processing time
        - Notifies client consumption via client_consumed_queue
    """
    while True:
        event_id, value, put_time = await queue.get()
        if value is None:
            break
        get_time = time.time()
        yield value
        get_time_yield = time.time()
        client_consumed_queue.put_nowait(event_id)
        await logger.adebug(
            f"consumed event {event_id} "
            f"(time in queue, {get_time - put_time:.4f}, "
            f"client {get_time_yield - get_time:.4f})"
        )


async def run_flow_generator(
    flow: Flow,
    input_request: SimplifiedAPIRequest,
    api_key_user: User | None,
    event_manager: EventManager,
    client_consumed_queue: asyncio.Queue,
    context: dict | None = None,
) -> None:
    """Executes a flow asynchronously and manages event streaming to the client.

    This coroutine runs a flow with streaming enabled and handles the event lifecycle,
    including success completion and error scenarios.

    Args:
        flow (Flow): The flow to execute
        input_request (SimplifiedAPIRequest): The input parameters for the flow
        api_key_user (User | None): Optional authenticated user running the flow
        event_manager (EventManager): Manages the streaming of events to the client
        client_consumed_queue (asyncio.Queue): Tracks client consumption of events
        context (dict | None): Optional context to pass to the flow

    Events Generated:
        - "add_message": Sent when new messages are added during flow execution
        - "token": Sent for each token generated during streaming
        - "end": Sent when flow execution completes, includes final result
        - "error": Sent if an error occurs during execution

    Notes:
        - Runs the flow with streaming enabled via simple_run_flow()
        - On success, sends the final result via event_manager.on_end()
        - On error, logs the error and sends it via event_manager.on_error()
        - Always sends a final None event to signal completion
    """
    try:
        result = await simple_run_flow(
            flow=flow,
            input_request=input_request,
            stream=True,
            api_key_user=api_key_user,
            event_manager=event_manager,
            context=context,
        )
        event_manager.on_end(data={"result": result.model_dump()})
        await client_consumed_queue.get()
    except (ValueError, InvalidChatInputError, SerializationError) as e:
        await logger.aerror(f"Error running flow: {e}")
        event_manager.on_error(data={"error": str(e)})
    finally:
        await event_manager.queue.put((None, None, time.time))


async def check_flow_user_permission(
    flow: FlowRead | None,
    api_key_user: UserRead,
) -> None:
    """Check if the user associated with the API key has permission to run the flow.

    Args:
        flow (FlowRead | None): The flow to check permissions for
        api_key_user (UserRead): The user associated with the API key

    Raises:
        HTTPException: If the user does not have permission to run the flow
    """
    if flow and flow.user_id != api_key_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to run this flow")


@router.post("/run/{flow_id_or_name}", response_model=None, response_model_exclude_none=True)
async def simplified_run_flow(
    *,
    background_tasks: BackgroundTasks,
    flow: Annotated[FlowRead | None, Depends(get_flow_by_id_or_endpoint_name)],
    input_request: SimplifiedAPIRequest | None = None,
    stream: bool = False,
    run_in_background: bool = Query(False),  # NEW: Enable background execution via Celery
    retry_enabled: bool = Query(False),  # NEW: Enable automatic retry on failure
    api_key_user: Annotated[UserRead, Depends(api_key_security)],
    context: dict | None = None,
    http_request: Request,
):
    """Executes a specified flow by ID with support for streaming and telemetry.

    This endpoint executes a flow identified by ID or name, with options for streaming the response
    and tracking execution metrics. It handles both streaming and non-streaming execution modes.

    Args:
        background_tasks (BackgroundTasks): FastAPI background task manager
        flow (FlowRead | None): The flow to execute, loaded via dependency
        input_request (SimplifiedAPIRequest | None): Input parameters for the flow
        stream (bool): Whether to stream the response
        api_key_user (UserRead): Authenticated user from API key
        context (dict | None): Optional context to pass to the flow
        http_request (Request): The incoming HTTP request for extracting global variables

    Returns:
        Union[StreamingResponse, RunResponse]: Either a streaming response for real-time results
        or a RunResponse with the complete execution results

    Raises:
        HTTPException: For flow not found (404) or invalid input (400)
        APIException: For internal execution errors (500)

    Notes:
        - Supports both streaming and non-streaming execution modes
        - Tracks execution time and success/failure via telemetry
        - Handles graceful client disconnection in streaming mode
        - Provides detailed error handling with appropriate HTTP status codes
        - Extracts global variables from HTTP headers with prefix X-LANGFLOW-GLOBAL-VAR-*
        - Merges extracted variables with the context parameter as "request_variables"
        - In streaming mode, uses EventManager to handle events:
            - "add_message": New messages during execution
            - "token": Individual tokens during streaming
            - "end": Final execution result
    """
    await check_flow_user_permission(flow=flow, api_key_user=api_key_user)

    telemetry_service = get_telemetry_service()

    # If input_request is None, manually parse the request body
    # This happens when FastAPI can't automatically parse it due to the Request parameter
    if input_request is None:
        input_request = await parse_input_request_from_body(http_request)

    if flow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Flow not found")

    # Extract request-level variables from headers with prefix X-LANGFLOW-GLOBAL-VAR-*
    request_variables = extract_global_variables_from_headers(http_request.headers)

    # Merge request variables with existing context
    if request_variables:
        if context is None:
            context = {"request_variables": request_variables}
        else:
            context = context.copy()  # Don't modify the original context
            context["request_variables"] = request_variables

    start_time = time.perf_counter()

    # Handle background execution via Celery
    if run_in_background:
        from langflow.api.v1.jobs import execute_workflow_job
        from langflow.services.deps import get_db_service
        
        database_service = get_db_service()
        
        # Prepare context_data with retry settings
        if context is None:
            context = {}
        context["retry_enabled"] = retry_enabled
        context["retry_count"] = 0
        context["max_retries"] = 1000  # Default max retries
        
        # Enqueue Celery job first to get run_id (which is the Celery job ID)
        job = execute_workflow_job.delay(
            flow_id=str(flow.id),
            user_id=str(api_key_user.id),
            input_request_data=input_request.model_dump() if input_request else {},
            context_data=context,
        )
        
        # Use Celery job ID as run_id - this is the single identifier for background executions
        run_id = job.id
        
        # Create execution record with run_id as both execution_id and run_id
        # For backward compatibility, execution_id = run_id (Celery job ID)
        # The Celery worker will fetch this record - it should NOT create a new one
        async with database_service.with_session() as session:
            # Check if execution already exists (race condition protection)
            existing = await session.get(WorkflowExecutionTable, run_id)
            if existing:
                await logger.awarning(
                    f"[ENDPOINT] Execution record already exists for run_id={run_id}. "
                    f"This might be a retry or race condition. Using existing record."
                )
            else:
                try:
                    execution = WorkflowExecutionTable(
                        execution_id=run_id,  # Primary key (for backward compatibility)
                        task_id=run_id,
                        run_id=run_id,  # Single identifier for all queries
                        flow_id=flow.id,
                        user_id=api_key_user.id,
                        status="PENDING",
                        input_data=input_request.model_dump() if input_request else {},
                    )
                    session.add(execution)
                    await session.commit()
                    await logger.adebug(f"[ENDPOINT] Created execution record: run_id={run_id}")
                except Exception as e:
                    # Handle UniqueViolation in case of race condition
                    if "UniqueViolation" in str(type(e).__name__) or "duplicate key" in str(e).lower():
                        await logger.awarning(
                            f"[ENDPOINT] UniqueViolation when creating execution record for run_id={run_id}. "
                            f"This is likely a race condition. Fetching existing record."
                        )
                        # Fetch the existing record
                        await session.rollback()
                        existing = await session.get(WorkflowExecutionTable, run_id)
                        if not existing:
                            raise ValueError(
                                f"Failed to create execution record for run_id={run_id} due to UniqueViolation, "
                                f"but record also not found when fetching. This is unexpected."
                            )
                    else:
                        # Re-raise if it's not a UniqueViolation
                        raise
        
        return {
            "run_id": run_id,
            "status": "PENDING",
            "message": "Workflow execution started in background",
            "status_url": f"/api/v1/flows/{run_id}/job-status",
            "cancel_url": f"/api/v1/jobs/{run_id}/cancel",
        }

    if stream:
        asyncio_queue: asyncio.Queue = asyncio.Queue()
        asyncio_queue_client_consumed: asyncio.Queue = asyncio.Queue()
        event_manager = create_stream_tokens_event_manager(queue=asyncio_queue)
        main_task = asyncio.create_task(
            run_flow_generator(
                flow=flow,
                input_request=input_request,
                api_key_user=api_key_user,
                event_manager=event_manager,
                client_consumed_queue=asyncio_queue_client_consumed,
                context=context,
            )
        )

        async def on_disconnect() -> None:
            await logger.adebug("Client disconnected, closing tasks")
            main_task.cancel()

        return StreamingResponse(
            consume_and_yield(asyncio_queue, asyncio_queue_client_consumed),
            background=on_disconnect,
            media_type="text/event-stream",
        )

    # Check workflow type and route accordingly
    workflow_type = None
    import traceback
    import sys
    
    if flow.data and isinstance(flow.data, dict):
        # Check for explicit workflow type in metadata
        if "_droq_metadata" in flow.data:
            droq_meta = flow.data.get("_droq_metadata", {})
            if isinstance(droq_meta, dict):
                workflow_type = droq_meta.get("workflow_type")
        
        # If not found, detect dynamically
        if not workflow_type:
            try:
                logger.info("[WORKFLOW TYPE] Starting detection...")
                from langflow.services.droq.detection import detect_workflow_type
                workflow_type = detect_workflow_type(flow.data)
                logger.info(f"[WORKFLOW TYPE] Detected: {workflow_type}")
            except KeyError as ke:
                error_tb = traceback.format_exc()
                error_key = str(ke) if ke.args else "unknown"
                logger.error(f"[WORKFLOW TYPE] KeyError during detection (key: '{error_key}'):")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[WORKFLOW TYPE] KEYERROR: Missing key '{error_key}'", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                workflow_type = "langflow"  # Default to langflow
            except (AttributeError, TypeError) as e:
                error_tb = traceback.format_exc()
                logger.warning(f"[WORKFLOW TYPE] Error detecting workflow type: {e}")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[WORKFLOW TYPE] ERROR: {type(e).__name__}: {e}", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                workflow_type = "langflow"  # Default to langflow
            except Exception as e:
                error_tb = traceback.format_exc()
                logger.debug(f"[WORKFLOW TYPE] Unexpected error: {e}")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[WORKFLOW TYPE] UNEXPECTED ERROR: {type(e).__name__}: {e}", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                workflow_type = "langflow"  # Default to langflow
    
    # Route based on workflow type
    if workflow_type == "droq":
        # Execute Droq workflow (deployment-based, not execution-based)
        return await execute_droq_workflow_endpoint(
            flow=flow,
            api_key_user=api_key_user,
            telemetry_service=telemetry_service,
            start_time=start_time,
        )
    elif workflow_type == "hybrid":
        # Execute hybrid workflow
        return await execute_hybrid_workflow_endpoint(
            flow=flow,
            input_request=input_request,
            api_key_user=api_key_user,
            context=context,
            stream=stream,
            telemetry_service=telemetry_service,
            start_time=start_time,
        )
    # Default: Execute Langflow workflow (original behavior)
    # Playground mode (interactive): NO run_id - execution is synchronous/streaming
    # Background mode: run_id comes from Celery job ID (handled above)
    try:
        result = await simple_run_flow(
            flow=flow,
            input_request=input_request,
            stream=stream,
            api_key_user=api_key_user,
            context=context,
            run_id=None,  # Playground mode: no run_id
        )
    except ValueError as graph_error:
        # Graph creation failed - might be a Droq workflow that wasn't detected
        error_msg = str(graph_error)
        if "'_type'" in error_msg or "Error while creating graph from payload" in error_msg:
            error_tb = traceback.format_exc()
            logger.error(f"[GRAPH BUILD] Graph creation failed with '_type' error")
            print(f"\n{'='*80}", file=sys.stderr)
            print(f"[GRAPH BUILD] ERROR: Graph creation failed", file=sys.stderr)
            print(f"Error message: {error_msg}", file=sys.stderr)
            print(f"Full traceback:\n{error_tb}", file=sys.stderr)
            print(f"{'='*80}\n", file=sys.stderr)
            
            # Try to run as Droq workflow instead
            logger.warning("[GRAPH BUILD] Graph creation failed - attempting to run as Droq workflow...")
            logger.info(f"[GRAPH BUILD] Flow name: {flow.name}, Flow ID: {flow.id}")
            
            # Force workflow type to 'droq' to bypass detection
            # Create a modified flow data with explicit droq metadata
            if flow.data and isinstance(flow.data, dict):
                if "_droq_metadata" not in flow.data:
                    flow.data["_droq_metadata"] = {}
                if isinstance(flow.data["_droq_metadata"], dict):
                    flow.data["_droq_metadata"]["workflow_type"] = "droq"
                    logger.info("[GRAPH BUILD] Set workflow_type to 'droq' in metadata")
            
            try:
                return await execute_droq_workflow_endpoint(
                    flow=flow,
                    api_key_user=api_key_user,
                    telemetry_service=telemetry_service,
                    start_time=start_time,
                )
            except Exception as droq_error:
                import traceback
                error_tb = traceback.format_exc()
                logger.error(f"[GRAPH BUILD] Droq execution also failed: {droq_error}")
                print(f"\n{'='*80}", file=sys.stderr)
                print(f"[GRAPH BUILD] DROQ EXECUTION FAILED: {type(droq_error).__name__}: {droq_error}", file=sys.stderr)
                print(f"Full traceback:\n{error_tb}", file=sys.stderr)
                print(f"{'='*80}\n", file=sys.stderr)
                # Return original graph error with context
                raise ValueError(f"Graph creation failed (KeyError: '_type') and Droq execution also failed: {droq_error}. Original error: {graph_error}") from droq_error
        raise
        
        end_time = time.perf_counter()
        background_tasks.add_task(
            telemetry_service.log_package_run,
            RunPayload(
                run_is_webhook=False,
                run_seconds=int(end_time - start_time),
                run_success=True,
                run_error_message="",
                run_id=None,  # Playground mode: no run_id
            ),
        )

    except ValueError as exc:
        background_tasks.add_task(
            telemetry_service.log_package_run,
            RunPayload(
                run_is_webhook=False,
                run_seconds=int(time.perf_counter() - start_time),
                run_success=False,
                run_error_message=str(exc),
                run_id=None,  # Playground mode: no run_id
            ),
        )
        if "badly formed hexadecimal UUID string" in str(exc):
            # This means the Flow ID is not a valid UUID which means it can't find the flow
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if "not found" in str(exc):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        raise APIException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, exception=exc, flow=flow) from exc
    except InvalidChatInputError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        background_tasks.add_task(
            telemetry_service.log_package_run,
            RunPayload(
                run_is_webhook=False,
                run_seconds=int(time.perf_counter() - start_time),
                run_success=False,
                run_error_message=str(exc),
                run_id=None,  # Playground mode: no run_id
            ),
        )
        raise APIException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, exception=exc, flow=flow) from exc

    return result


@router.post("/webhook/{flow_id_or_name}", response_model=dict, status_code=HTTPStatus.ACCEPTED)  # noqa: RUF100, FAST003
async def webhook_run_flow(
    flow_id_or_name: str,
    flow: Annotated[Flow, Depends(get_flow_by_id_or_endpoint_name)],
    request: Request,
    background_tasks: BackgroundTasks,
):
    """Run a flow using a webhook request.

    Args:
        flow_id_or_name (str): The flow ID or endpoint name.
        flow (Flow): The flow to be executed.
        request (Request): The incoming HTTP request.
        background_tasks (BackgroundTasks): The background tasks manager.

    Returns:
        dict: A dictionary containing the status of the task.

    Raises:
        HTTPException: If the flow is not found or if there is an error processing the request.
    """
    telemetry_service = get_telemetry_service()
    start_time = time.perf_counter()
    await logger.adebug("Received webhook request")
    error_msg = ""

    # Get the appropriate user for webhook execution based on auth settings
    webhook_user = await get_webhook_user(flow_id_or_name, request)

    try:
        data = await request.body()
    except Exception as exc:
        error_msg = str(exc)
        raise HTTPException(status_code=500, detail=error_msg) from exc

    if not data:
        error_msg = "Request body is empty. You should provide a JSON payload containing the flow ID."
        raise HTTPException(status_code=400, detail=error_msg)

    try:
        # get all webhook components in the flow
        webhook_components = get_all_webhook_components_in_flow(flow.data)
        tweaks = {}

        for component in webhook_components:
            tweaks[component["id"]] = {"data": data.decode() if isinstance(data, bytes) else data}
        input_request = SimplifiedAPIRequest(
            input_value="",
            input_type="chat",
            output_type="chat",
            tweaks=tweaks,
            session_id=None,
        )

        await logger.adebug("Starting background task")
        run_id = str(uuid4())
        background_tasks.add_task(
            simple_run_flow_task,
            flow=flow,
            input_request=input_request,
            api_key_user=webhook_user,
            telemetry_service=telemetry_service,
            start_time=start_time,
            run_id=run_id,
        )
    except Exception as exc:
        error_msg = str(exc)
        raise HTTPException(status_code=500, detail=error_msg) from exc

    return {"message": "Task started in the background", "status": "in progress"}


@router.post(
    "/run/advanced/{flow_id_or_name}",
    response_model=RunResponse,
    response_model_exclude_none=True,
)
async def experimental_run_flow(
    *,
    session: DbSession,
    flow: Annotated[Flow, Depends(get_flow_by_id_or_endpoint_name)],
    inputs: list[InputValueRequest] | None = None,
    outputs: list[str] | None = None,
    tweaks: Annotated[Tweaks | None, Body(embed=True)] = None,
    stream: Annotated[bool, Body(embed=True)] = False,
    session_id: Annotated[None | str, Body(embed=True)] = None,
    api_key_user: Annotated[UserRead, Depends(api_key_security)],
) -> RunResponse:
    """Executes a specified flow by ID with optional input values, output selection, tweaks, and streaming capability.

    This endpoint supports running flows with caching to enhance performance and efficiency.

    ### Parameters:
    - `flow` (Flow): The flow object to be executed, resolved via dependency injection.
    - `inputs` (List[InputValueRequest], optional): A list of inputs specifying the input values and components
      for the flow. Each input can target specific components and provide custom values.
    - `outputs` (List[str], optional): A list of output names to retrieve from the executed flow.
      If not provided, all outputs are returned.
    - `tweaks` (Optional[Tweaks], optional): A dictionary of tweaks to customize the flow execution.
      The tweaks can be used to modify the flow's parameters and components.
      Tweaks can be overridden by the input values.
    - `stream` (bool, optional): Specifies whether the results should be streamed. Defaults to False.
    - `session_id` (Union[None, str], optional): An optional session ID to utilize existing session data for the flow
      execution.
    - `api_key_user` (User): The user associated with the current API key. Automatically resolved from the API key.

    ### Returns:
    A `RunResponse` object containing the selected outputs (or all if not specified) of the executed flow
    and the session ID.
    The structure of the response accommodates multiple inputs, providing a nested list of outputs for each input.

    ### Raises:
    HTTPException: Indicates issues with finding the specified flow, invalid input formats, or internal errors during
    flow execution.

    ### Example usage:
    ```json
    POST /run/flow_id
    x-api-key: YOUR_API_KEY
    Payload:
    {
        "inputs": [
            {"components": ["component1"], "input_value": "value1"},
            {"components": ["component3"], "input_value": "value2"}
        ],
        "outputs": ["Component Name", "component_id"],
        "tweaks": {"parameter_name": "value", "Component Name": {"parameter_name": "value"}, "component_id": {"parameter_name": "value"}}
        "stream": false
    }
    ```

    This endpoint facilitates complex flow executions with customized inputs, outputs, and configurations,
    catering to diverse application requirements.
    """  # noqa: E501
    # Get the flow from the id or name
    await check_flow_user_permission(flow=flow, api_key_user=api_key_user)

    session_service = get_session_service()
    flow_id_str = str(flow.id)
    if outputs is None:
        outputs = []
    if inputs is None:
        inputs = [InputValueRequest(components=[], input_value="")]

    if session_id:
        try:
            session_data = await session_service.load_session(session_id, flow_id=flow_id_str)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
        graph, _artifacts = session_data or (None, None)
        if graph is None:
            msg = f"Session {session_id} not found"
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
    else:
        try:
            # Get the flow that matches the flow_id and belongs to the user
            # flow = session.query(Flow).filter(Flow.id == flow_id).filter(Flow.user_id == api_key_user.id).first()
            stmt = select(Flow).where(Flow.id == flow.id).where(Flow.user_id == api_key_user.id)
            flow = (await session.exec(stmt)).first()
        except sa.exc.StatementError as exc:
            # StatementError('(builtins.ValueError) badly formed hexadecimal UUID string')
            if "badly formed hexadecimal UUID string" in str(exc):
                await logger.aerror(f"Flow ID {flow_id_str} is not a valid UUID")
                # This means the Flow ID is not a valid UUID which means it can't find the flow
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

        if flow is None:
            msg = f"Flow {flow_id_str} not found"
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)

        if flow.data is None:
            msg = f"Flow {flow_id_str} has no data"
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        try:
            graph_data = flow.data
            graph_data = process_tweaks(graph_data, tweaks or {})
            graph = Graph.from_payload(graph_data, flow_id=flow_id_str)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    try:
        task_result, session_id = await run_graph_internal(
            graph=graph,
            flow_id=flow_id_str,
            session_id=session_id,
            inputs=inputs,
            outputs=outputs,
            stream=stream,
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    return RunResponse(outputs=task_result, session_id=session_id)


@router.post(
    "/predict/{_flow_id}",
    dependencies=[Depends(api_key_security)],
)
@router.post(
    "/process/{_flow_id}",
    dependencies=[Depends(api_key_security)],
)
async def process(_flow_id) -> None:
    """Endpoint to process an input with a given flow_id."""
    # Raise a depreciation warning
    await logger.awarning(
        "The /process endpoint is deprecated and will be removed in a future version. Please use /run instead."
    )
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The /process endpoint is deprecated and will be removed in a future version. Please use /run instead.",
    )


@router.get("/task/{_task_id}", deprecated=True)
async def get_task_status(_task_id: str) -> TaskStatusResponse:
    """Get the status of a task by ID (Deprecated).

    This endpoint is deprecated and will be removed in a future version.
    """
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The /task endpoint is deprecated and will be removed in a future version. Please use /run instead.",
    )


@router.post(
    "/upload/{flow_id}",
    status_code=HTTPStatus.CREATED,
    deprecated=True,
)
async def create_upload_file(
    file: UploadFile,
    flow_id: UUID,
) -> UploadFileResponse:
    """Upload a file for a specific flow (Deprecated).

    This endpoint is deprecated and will be removed in a future version.
    """
    try:
        flow_id_str = str(flow_id)
        file_path = await asyncio.to_thread(save_uploaded_file, file, folder_name=flow_id_str)

        return UploadFileResponse(
            flow_id=flow_id_str,
            file_path=file_path,
        )
    except Exception as exc:
        await logger.aexception("Error saving file")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# get endpoint to return version of langflow
@router.get("/version")
async def get_version():
    return get_version_info()


@router.post("/custom_component", status_code=HTTPStatus.OK)
async def custom_component(
    raw_code: CustomComponentRequest,
    user: CurrentActiveUser,
) -> CustomComponentResponse:
    component = Component(_code=raw_code.code)

    built_frontend_node, component_instance = build_custom_component_template(component, user_id=user.id)
    if raw_code.frontend_node is not None:
        built_frontend_node = await component_instance.update_frontend_node(built_frontend_node, raw_code.frontend_node)

    tool_mode: bool = built_frontend_node.get("tool_mode", False)
    if isinstance(component_instance, Component):
        await component_instance.run_and_validate_update_outputs(
            frontend_node=built_frontend_node,
            field_name="tool_mode",
            field_value=tool_mode,
        )
    type_ = get_instance_name(component_instance)
    return CustomComponentResponse(data=built_frontend_node, type=type_)


@router.post("/custom_component/update", status_code=HTTPStatus.OK)
async def custom_component_update(
    code_request: UpdateCustomComponentRequest,
    user: CurrentActiveUser,
):
    """Update an existing custom component with new code and configuration.

    Processes the provided code and template updates, applies parameter changes (including those loaded from the
    database), updates the component's build configuration, and validates outputs. Returns the updated component node as
    a JSON-serializable dictionary.

    Raises:
        HTTPException: If an error occurs during component building or updating.
        SerializationError: If serialization of the updated component node fails.
    """
    try:
        component = Component(_code=code_request.code)
        component_node, cc_instance = build_custom_component_template(
            component,
            user_id=user.id,
        )

        component_node["tool_mode"] = code_request.tool_mode

        if hasattr(cc_instance, "set_attributes"):
            template = code_request.get_template()
            params = {}

            for key, value_dict in template.items():
                if isinstance(value_dict, dict):
                    value = value_dict.get("value")
                    input_type = str(value_dict.get("_input_type"))
                    params[key] = parse_value(value, input_type)

            load_from_db_fields = [
                field_name
                for field_name, field_dict in template.items()
                if isinstance(field_dict, dict) and field_dict.get("load_from_db") and field_dict.get("value")
            ]
            if isinstance(cc_instance, Component):
                params = await update_params_with_load_from_db_fields(cc_instance, params, load_from_db_fields)
                cc_instance.set_attributes(params)
        updated_build_config = code_request.get_template()
        await update_component_build_config(
            cc_instance,
            build_config=updated_build_config,
            field_value=code_request.field_value,
            field_name=code_request.field,
        )
        if "code" not in updated_build_config or not updated_build_config.get("code", {}).get("value"):
            updated_build_config = add_code_field_to_build_config(updated_build_config, code_request.code)
        component_node["template"] = updated_build_config

        if isinstance(cc_instance, Component):
            await cc_instance.run_and_validate_update_outputs(
                frontend_node=component_node,
                field_name=code_request.field,
                field_value=code_request.field_value,
            )

    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        return jsonable_encoder(component_node)
    except Exception as exc:
        raise SerializationError.from_exception(exc, data=component_node) from exc


@router.get("/config")
async def get_config() -> ConfigResponse:
    """Retrieve the current application configuration settings.

    Returns:
        ConfigResponse: The configuration settings of the application.

    Raises:
        HTTPException: If an error occurs while retrieving the configuration.
    """
    try:
        settings_service: SettingsService = get_settings_service()
        return ConfigResponse.from_settings(settings_service.settings, settings_service.auth_settings)

    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# Job Management Endpoints
@router.get("/jobs/{run_id}/status")
async def get_job_status(
    run_id: str,
    current_user: Annotated[User, Depends(get_current_active_user)],
    session: DbSession,
) -> dict:
    """Get the status of a background workflow job.
    
    Args:
        run_id: The run identifier (same as Celery job/task ID)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: The run identifier
        - status: Job status (PENDING, RUNNING, COMPLETED, FAILED, CANCELLED)
        - progress: Execution progress (0.0 to 1.0)
        - started_at: When the job started
        - completed_at: When the job completed (if applicable)
        - error_message: Error message if failed
        - output_data: Output data if completed
        
    Raises:
        HTTPException: 404 if job not found, 403 if user doesn't have access
    """
    # Get execution record from database (run_id = execution_id)
    execution = await session.get(WorkflowExecutionTable, run_id)
    
    if not execution:
        # Try to get from Celery if not in database
        celery_result = AsyncResult(run_id, app=celery_app)
        if celery_result.state == "PENDING":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Job {run_id} not found"
            )
        # Return Celery state if not in database
        return {
            "run_id": run_id,
            "status": celery_result.state,
            "progress": 0.0,
            "started_at": None,
            "completed_at": None,
            "error_message": str(celery_result.info) if celery_result.failed() else None,
            "output_data": celery_result.result if celery_result.successful() else None,
        }
    
    # Check user access
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this job"
        )
    
    # Get Celery result for additional info
    celery_result = AsyncResult(run_id, app=celery_app)
    celery_state = celery_result.state
    
    # Sync status with Celery if needed
    if execution.status != celery_state:
        if celery_state in ("SUCCESS", "COMPLETED"):
            execution.status = "COMPLETED"
        elif celery_state == "FAILURE":
            execution.status = "FAILED"
            if celery_result.info:
                execution.error_message = str(celery_result.info)
        elif celery_state == "REVOKED":
            execution.status = "CANCELLED"
        await session.commit()
    
    return {
        "run_id": execution.run_id,
        "status": execution.status,
        "progress": execution.progress,
        "started_at": execution.started_at.isoformat() if execution.started_at else None,
        "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
        "error_message": execution.error_message,
        "output_data": execution.output_data,
    }


@router.post("/jobs/{run_id}/cancel")
async def cancel_job(
    run_id: str,
    current_user: Annotated[User, Depends(get_current_active_user)],
    session: DbSession,
) -> dict:
    """Cancel a running background workflow job.
    
    Args:
        run_id: The run identifier (same as Celery job/task ID)
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: The run identifier
        - status: Updated job status
        - message: Confirmation message
        
    Raises:
        HTTPException: 404 if job not found, 403 if user doesn't have access, 400 if already completed
    """
    # Get execution record (run_id = execution_id)
    execution = await session.get(WorkflowExecutionTable, run_id)
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {run_id} not found"
        )
    
    # Check user access
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this job"
        )
    
    # Check if already completed
    if execution.status in ("COMPLETED", "FAILED", "CANCELLED"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {run_id} is already {execution.status.lower()}"
        )
    
    # Revoke Celery task
    celery_app.control.revoke(run_id, terminate=True)
    
    # Update database
    execution.status = "CANCELLED"
    execution.error_message = "Job cancelled by user"
    execution.completed_at = datetime.now(timezone.utc)
    await session.commit()
    
    logger.info(f"[JOB] Job cancelled: run_id={run_id}, user_id={current_user.id if current_user else None}")
    
    return {
        "run_id": run_id,
        "status": "CANCELLED",
        "message": f"Job {run_id} has been cancelled",
    }


@router.get("/flows/{flow_id}/job-status")
async def get_flow_job_status(
    flow_id: str,
    run_id: Annotated[str, Query()],  # REQUIRED: Always filter by specific run_id
    current_user: Annotated[User, Depends(get_current_active_user)],
    session: DbSession,
) -> dict:
    """Get the status of a background workflow job for a flow.
    
    Args:
        flow_id: The flow ID
        run_id: REQUIRED - The specific run_id to query. This is the single identifier for the execution.
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: Workflow run identifier
        - status: Job status (PENDING, RUNNING, COMPLETED, FAILED, CANCELLED) or None if no job
        - progress: Execution progress (0.0 to 1.0)
        - started_at: When the job started
        - completed_at: When the job completed (if applicable)
        - error_message: Error message if failed
        
    Raises:
        HTTPException: 400 if run_id not provided, 403 if user doesn't have access to the flow, 404 if run_id not found
    """
    # Validate flow_id and check user access to flow
    try:
        flow_uuid = UUID(flow_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid flow_id: {flow_id}"
        )
    
    # Check if user has access to the flow
    flow = await session.get(Flow, flow_uuid)
    if not flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Flow {flow_id} not found"
        )
    
    if current_user and flow.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this flow"
        )
    
    from sqlmodel import select
    
    # Query that specific execution by run_id (primary identifier)
    stmt = select(WorkflowExecutionTable).where(
                WorkflowExecutionTable.flow_id == flow_uuid,
        WorkflowExecutionTable.run_id == run_id
    )
    result = await session.exec(stmt)
    execution = result.first()
    
    # If not found by run_id, try by execution_id (backward compatibility with old records)
    if not execution:
        execution = await session.get(WorkflowExecutionTable, run_id)
        if execution and execution.flow_id != flow_uuid:
            execution = None
    
    if not execution:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Execution with run_id {run_id} not found for flow {flow_id}"
        )
    
    if not execution:
        return {
            "run_id": None,
            "status": None,
            "progress": 0.0,
            "started_at": None,
            "completed_at": None,
            "error_message": None,
        }
    
    # Check user access to execution
    if current_user and execution.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this job"
        )
    
    # Priority: Database status is source of truth, but sync with Celery for terminal states
    # The job itself updates the database when it starts (sets started_at and status to RUNNING)
    # So if started_at is set, the job is RUNNING regardless of Celery state
    
    status_to_return = execution.status
    needs_commit = False
    
    # If started_at is set, the job is RUNNING (job updates DB when it starts)
    if execution.started_at and execution.status == "PENDING":
        execution.status = "RUNNING"
        status_to_return = "RUNNING"
        needs_commit = True
    
    # Get Celery result for additional info (mainly for terminal states)
    # execution_id = run_id (they're the same value)
    celery_result = AsyncResult(execution.execution_id, app=celery_app)
    celery_state = celery_result.state
    
    # Sync terminal states from Celery (SUCCESS, FAILURE, REVOKED)
    # But trust database for RUNNING state (job updates it when it starts)
    if celery_state in ("SUCCESS", "COMPLETED"):
        if execution.status != "COMPLETED":
            execution.status = "COMPLETED"
            if not execution.completed_at:
                execution.completed_at = datetime.now(timezone.utc)
            execution.progress = 1.0
            status_to_return = "COMPLETED"
            needs_commit = True
    elif celery_state == "FAILURE":
        if execution.status != "FAILED":
            execution.status = "FAILED"
            if celery_result.info:
                execution.error_message = str(celery_result.info)
            if not execution.completed_at:
                execution.completed_at = datetime.now(timezone.utc)
            status_to_return = "FAILED"
            needs_commit = True
    elif celery_state == "REVOKED":
        if execution.status != "CANCELLED":
            execution.status = "CANCELLED"
            if not execution.completed_at:
                execution.completed_at = datetime.now(timezone.utc)
            status_to_return = "CANCELLED"
            needs_commit = True
    elif celery_state == "STARTED":
        # Celery says started - ensure DB reflects this
        if execution.status != "RUNNING":
            execution.status = "RUNNING"
            if not execution.started_at:
                execution.started_at = datetime.now(timezone.utc)
            status_to_return = "RUNNING"
            needs_commit = True
    
    if needs_commit:
        await session.commit()
    
    return {
        "run_id": execution.run_id,  # Primary identifier (same as Celery job ID)
        "status": status_to_return,
        "progress": execution.progress,
        "started_at": execution.started_at.isoformat() if execution.started_at else None,
        "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
        "error_message": execution.error_message,
    }


@router.get("/flows/{flow_id}/job-status/latest")
async def get_latest_flow_job_status(
    flow_id: str,
    current_user: Annotated[User, Depends(get_current_active_user)],
    session: DbSession,
) -> dict:
    """Get the status of the latest background workflow job for a flow.
    
    This endpoint returns the most recent execution status for a flow,
    useful for displaying workflow status on the project/flow list page.
    
    Args:
        flow_id: The flow ID
        session: Database session
        current_user: Current authenticated user
        
    Returns:
        dict containing:
        - run_id: Workflow run identifier (or None if no executions)
        - status: Job status (PENDING, RUNNING, COMPLETED, FAILED, CANCELLED) or None if no job
        - progress: Execution progress (0.0 to 1.0)
        - started_at: When the job started
        - completed_at: When the job completed (if applicable)
        - error_message: Error message if failed
        
    Raises:
        HTTPException: 400 if invalid flow_id, 403 if user doesn't have access to the flow, 404 if flow not found
    """
    # Validate flow_id and check user access to flow
    try:
        flow_uuid = UUID(flow_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid flow_id: {flow_id}"
        )
    
    # Check if user has access to the flow
    flow = await session.get(Flow, flow_uuid)
    if not flow:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Flow {flow_id} not found"
        )
    
    if current_user and flow.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have access to this flow"
        )
    
    from sqlmodel import select
    from sqlalchemy import desc
    
    # Get the latest execution for this flow
    # Order by execution_id descending (newer executions have newer IDs)
    stmt = select(WorkflowExecutionTable).where(
        WorkflowExecutionTable.flow_id == flow_uuid,
        WorkflowExecutionTable.user_id == current_user.id
    ).order_by(desc(WorkflowExecutionTable.execution_id)).limit(1)
    
    result = await session.exec(stmt)
    execution = result.first()
    
    # If no execution found, return null status
    if not execution:
        return {
            "run_id": None,
            "status": None,
            "progress": 0.0,
            "started_at": None,
            "completed_at": None,
            "error_message": None,
        }
    
    # Sync with Celery for terminal states (same logic as get_flow_job_status)
    status_to_return = execution.status
    needs_commit = False
    
    if execution.started_at and execution.status == "PENDING":
        execution.status = "RUNNING"
        status_to_return = "RUNNING"
        needs_commit = True
    
    # Try to sync with Celery, but don't fail if Celery is unavailable or task doesn't exist
    try:
        if execution.execution_id:
            celery_result = AsyncResult(execution.execution_id, app=celery_app)
            celery_state = celery_result.state
            
            if celery_state in ("SUCCESS", "COMPLETED"):
                if execution.status != "COMPLETED":
                    execution.status = "COMPLETED"
                    if not execution.completed_at:
                        execution.completed_at = datetime.now(timezone.utc)
                    execution.progress = 1.0
                    status_to_return = "COMPLETED"
                    needs_commit = True
            elif celery_state == "FAILURE":
                if execution.status != "FAILED":
                    execution.status = "FAILED"
                    try:
                        if celery_result.info:
                            execution.error_message = str(celery_result.info)
                    except Exception:
                        pass  # Ignore errors accessing celery_result.info
                    if not execution.completed_at:
                        execution.completed_at = datetime.now(timezone.utc)
                    status_to_return = "FAILED"
                    needs_commit = True
            elif celery_state == "REVOKED":
                if execution.status != "CANCELLED":
                    execution.status = "CANCELLED"
                    if not execution.completed_at:
                        execution.completed_at = datetime.now(timezone.utc)
                    status_to_return = "CANCELLED"
                    needs_commit = True
            elif celery_state == "STARTED":
                if execution.status != "RUNNING":
                    execution.status = "RUNNING"
                    if not execution.started_at:
                        execution.started_at = datetime.now(timezone.utc)
                    status_to_return = "RUNNING"
                    needs_commit = True
    except Exception as e:
        # If Celery sync fails, just use the database status
        # Log the error but don't fail the request
        logger.warning(f"[JOB-STATUS-LATEST] Failed to sync with Celery for execution {execution.execution_id}: {e}")
    
    if needs_commit:
        await session.commit()
    
    return {
        "run_id": execution.run_id,
        "status": status_to_return,
        "progress": execution.progress,
        "started_at": execution.started_at.isoformat() if execution.started_at else None,
        "completed_at": execution.completed_at.isoformat() if execution.completed_at else None,
        "error_message": execution.error_message,
    }