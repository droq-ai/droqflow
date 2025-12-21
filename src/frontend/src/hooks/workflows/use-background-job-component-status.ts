import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useGetRuntimeOutput } from "@/controllers/API/queries/monitor/use-get-runtime-output";
import { useGetFlowJobStatus, type FlowJobStatusResponse } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import { useGetComponentStatuses, type ComponentStatusesResponse } from "@/controllers/API/queries/jobs/use-get-component-statuses";
import { useComponentStatusStream } from "./use-component-status-stream";
import useFlowStore from "@/stores/flowStore";
import { BuildStatus } from "@/constants/enums";
import type { VertexBuildTypeAPI } from "@/types/api";

/**
 * Calculate execution duration from started_at and completed_at timestamps
 * Returns a formatted string like "821ms", "1.47s", "11s"
 */
function calculateDuration(startedAt: string | null, completedAt: string | null): string | null {
  if (!startedAt || !completedAt) return null;
  
  try {
    const start = new Date(startedAt).getTime();
    const end = new Date(completedAt).getTime();
    const durationMs = end - start;
    
    if (durationMs < 1000) {
      return `${Math.round(durationMs)}ms`;
    } else {
      const seconds = durationMs / 1000;
      if (seconds < 60) {
        return `${seconds.toFixed(2)}s`;
      } else {
        const minutes = Math.floor(seconds / 60);
        const remainingSeconds = seconds % 60;
        return `${minutes}.${Math.round(remainingSeconds * 100) / 100}m`;
      }
    }
  } catch (error) {
    console.error("[useBackgroundJobComponentStatus] Error calculating duration:", error);
    return null;
  }
}

/**
 * Hook to track component execution status for background workflow jobs.
 * Polls runtime output and updates node build statuses based on which components
 * have published data.
 * 
 * NOTE: This hook is specifically for background jobs (Run button).
 * Play button uses streaming events via buildFlow which updates status directly.
 */
export function useBackgroundJobComponentStatus(flowId: string | null) {
  const queryClient = useQueryClient();
  
  // Cache the run_id to query specific executions, not old ones
  // This ensures we always query for the current run, not old executions
  // Persist in sessionStorage to survive page refreshes
  const getCachedRunId = (): string | null => {
    if (!flowId) return null;
    try {
      return sessionStorage.getItem(`run_id_${flowId}`);
    } catch {
      return null;
    }
  };
  
  const setCachedRunId = (runId: string | null) => {
    if (!flowId) return;
    try {
      if (runId) {
        sessionStorage.setItem(`run_id_${flowId}`, runId);
      } else {
        sessionStorage.removeItem(`run_id_${flowId}`);
      }
    } catch {
      // Ignore storage errors
    }
  };
  
  const cachedRunIdRef = useRef<string | null>(getCachedRunId());
  
  // run_id is REQUIRED - only query when we have a cached run_id
  const { data: jobStatus } = useGetFlowJobStatus(flowId ?? null, cachedRunIdRef.current, {
    enabled: !!flowId && !!cachedRunIdRef.current, // Only query if we have a run_id
    refetchInterval: (data: FlowJobStatusResponse | undefined) => (data?.status === "RUNNING" ? 2000 : false),
  });
  
  // Update cached run_id when jobStatus changes (from new run or from query) and persist it
  useEffect(() => {
    if (jobStatus?.run_id && jobStatus.run_id !== cachedRunIdRef.current) {
      cachedRunIdRef.current = jobStatus.run_id;
      setCachedRunId(jobStatus.run_id);
    }
  }, [jobStatus?.run_id]);

  const isRunning = jobStatus?.status === "RUNNING";
  const isPending = jobStatus?.status === "PENDING";
  // CRITICAL: Use cached run_id FIRST (set immediately when button is clicked)
  // This ensures SSE connects immediately, even if jobStatus hasn't loaded yet
  const runId = cachedRunIdRef.current || jobStatus?.run_id || null;
  
  // Check if Play button is building (streaming execution)
  const isBuilding = useFlowStore((state) => state.isBuilding);
  
  // Only poll for background jobs, not for Play button streaming execution
  // Play button uses streaming events which update status directly
  const shouldPoll = (isRunning || isPending) && !isBuilding;

  // Check if there's a recent failed/completed execution to display
  // This allows showing component statuses when opening a workflow that recently failed
  // Also load on page refresh to show last execution status
  // BUT: Don't load historical statuses if there's a PENDING job (new run starting)
  const hasRecentExecution = jobStatus?.status && 
    (jobStatus.status === "FAILED" || jobStatus.status === "COMPLETED" || jobStatus.status === "CANCELLED");
  
  // Load historical status if:
  // 1. There's a recent execution (FAILED/COMPLETED/CANCELLED) AND
  // 2. NOT currently running, building, or pending (new run) AND
  // 3. We have a runId (from the most recent execution)
  // This ensures we show component statuses when opening a workflow that previously failed/completed
  // IMPORTANT: This should work even on initial page load to show previous run results
  // CRITICAL: Always load if there's a failed execution, even if component statuses are empty
  const shouldLoadHistoricalStatus = !isRunning && !isBuilding && !isPending && hasRecentExecution && !!runId;

  // Track whether SSE stream has ended (received "end" event)
  // Use state instead of ref so it triggers re-renders and updates shouldUseSSE
  const [sseEnded, setSseEnded] = useState<boolean>(false);
  
  // Use SSE streaming when we have a run_id
  // CRITICAL: Always connect to SSE when we have a run_id (for background jobs),
  // regardless of jobStatus. The SSE endpoint handles completed jobs by sending
  // the final state and then an "end" event. We only disable SSE after receiving
  // the "end" event, not based on jobStatus (which might load as COMPLETED before
  // we connect, causing us to miss the initial state).
  // 
  // This ensures we:
  // 1. Connect immediately when run_id is available (from cachedRunIdRef)
  // 2. Receive the initial state even if the job completed before we connected
  // 3. Only disable SSE after the stream explicitly tells us it's done
  const shouldUseSSE = !!runId && !sseEnded; // Connect when we have run_id and stream hasn't ended
  const shouldFetchComponentStatuses = shouldLoadHistoricalStatus || (!!runId && sseEnded); // Poll only for historical data or after SSE ends
  
  // SSE stream for real-time updates (when job is running or just completed)
  const { data: streamData, isConnected } = useComponentStatusStream(
    runId,
    shouldUseSSE,
    (data) => {
      console.log("[useBackgroundJobComponentStatus] SSE update received:", {
        runId,
        componentCount: data.components.length,
        statuses: data.components.map(c => `${c.component_id}: ${c.status}`).slice(0, 5),
      });
    },
    (error) => {
      console.error("[useBackgroundJobComponentStatus] SSE error:", error);
    },
    (status) => {
      console.log("[useBackgroundJobComponentStatus] SSE stream ended with status:", status);
      // Mark SSE as ended so we stop using it and switch to polling for historical data
      setSseEnded(true);
    }
  );
  
  // Reset SSE ended flag when runId changes (new execution started)
  useEffect(() => {
    setSseEnded(false);
  }, [runId]);
  
  // Debug SSE connection status and why it might not be connecting
  useEffect(() => {
    console.log("[useBackgroundJobComponentStatus] SSE connection debug:", {
      runId,
      cachedRunId: cachedRunIdRef.current,
      jobStatusRunId: jobStatus?.run_id,
      jobStatusStatus: jobStatus?.status,
      isRunning,
      isPending,
      isBuilding,
      shouldPoll,
      sseEnded,
      shouldUseSSE,
      isConnected,
      hasStreamData: !!streamData,
      streamDataComponentCount: streamData?.components?.length || 0,
    });
  }, [runId, cachedRunIdRef.current, jobStatus?.run_id, jobStatus?.status, isRunning, isPending, isBuilding, shouldPoll, shouldUseSSE, isConnected, streamData]);
  
  // Poll component statuses for historical data (completed/failed executions)
  const componentStatusesQuery = useGetComponentStatuses(runId, {
    enabled: shouldFetchComponentStatuses,
    refetchInterval: false, // No polling - we use SSE for running jobs
  });
  const polledStatuses = componentStatusesQuery.data as ComponentStatusesResponse | undefined;
  
  // Use streamed data if available (running jobs), otherwise use polled data (historical)
  const componentStatuses = shouldUseSSE ? streamData : polledStatuses;
  
  // CRITICAL: Force refetch immediately when runId becomes available (for historical statuses only)
  // SSE handles running jobs automatically
  useEffect(() => {
    if (runId && !shouldUseSSE && !componentStatuses && !componentStatusesQuery.isLoading && !componentStatusesQuery.isError) {
      // If we have a runId but no data, and query is not loading, force a refetch
      // This ensures we fetch component statuses even if the query wasn't enabled initially
      // Only for historical statuses - SSE handles running jobs
      console.log("[useBackgroundJobComponentStatus] RunId available but no component statuses - forcing refetch:", {
        runId,
        jobStatus: jobStatus?.status,
        shouldLoadHistoricalStatus,
        shouldFetchComponentStatuses,
        isEnabled: shouldFetchComponentStatuses,
        shouldUseSSE,
      });
      const timeoutId = setTimeout(() => {
        if (!componentStatusesQuery.isLoading && !componentStatuses) {
          componentStatusesQuery.refetch().catch((err) => {
            console.error("[useBackgroundJobComponentStatus] Failed to refetch component statuses:", err);
          });
        }
      }, 300);
      return () => clearTimeout(timeoutId);
    }
  }, [runId, componentStatuses, componentStatusesQuery.isLoading, componentStatusesQuery.isError, shouldFetchComponentStatuses, jobStatus?.status, shouldLoadHistoricalStatus, componentStatusesQuery, shouldUseSSE]);
  
  // Debug logging for query state - log immediately when conditions are met
  useEffect(() => {
    if (shouldLoadHistoricalStatus && runId) {
      console.log("[useBackgroundJobComponentStatus] Component statuses query state:", {
        runId,
        shouldFetchComponentStatuses,
        isEnabled: shouldFetchComponentStatuses,
        isLoading: componentStatusesQuery.isLoading,
        isError: componentStatusesQuery.isError,
        hasData: !!componentStatuses,
        componentCount: componentStatuses?.components.length || 0,
        error: componentStatusesQuery.error,
      });
      
      // If query is not loading and has no data, it might not be enabled
      if (!componentStatusesQuery.isLoading && !componentStatuses && !componentStatusesQuery.isError) {
        console.warn("[useBackgroundJobComponentStatus] Query is not loading and has no data - checking if enabled:", {
          runId,
          shouldFetchComponentStatuses,
          enabled: shouldFetchComponentStatuses,
        });
      }
    }
  }, [shouldLoadHistoricalStatus, runId, shouldFetchComponentStatuses, componentStatusesQuery.isLoading, componentStatusesQuery.isError, componentStatuses, componentStatusesQuery.error]);

  // Poll runtime output when background job is running (fallback/alternative source)
  // Note: Runtime output is separate from component status - it contains actual component results
  const { data: runtimeOutput } = useGetRuntimeOutput(
    flowId,
    runId,
    {
      enabled: shouldPoll && !!runId,
      refetchInterval: shouldPoll ? 2000 : false, // Keep polling for runtime output (different from status)
    }
  );

  const updateBuildStatus = useFlowStore((state) => state.updateBuildStatus);
  const addDataToFlowPool = useFlowStore((state) => state.addDataToFlowPool);
  const nodes = useFlowStore((state) => state.nodes);

  // When background job starts running, immediately mark all nodes as BUILDING
  // This ensures visual feedback shows "running" state like Play button
  // (Play button handles this via streaming events, so skip if building)
  useEffect(() => {
    if (shouldPoll && nodes && nodes.length > 0) {
      const allNodeIds = nodes.map((node) => node.id);
      // Set all nodes to BUILDING to show they're in "running" state
      // This provides the same visual experience as Play button
      allNodeIds.forEach((nodeId) => {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        // Always set to BUILDING when job starts (unless already BUILT from previous run)
        // This ensures visual "running" feedback is shown
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      });
      console.log(`[useBackgroundJobComponentStatus] Set ${allNodeIds.length} nodes to BUILDING status`);
    }
  }, [shouldPoll, nodes, updateBuildStatus]);

  // Load historical component statuses when opening a workflow with recent execution
  // This shows which components completed/failed even when not currently running
  // This allows users to investigate errors when opening a failed workflow or after page refresh
  // Each execution's component statuses are stored separately in the database
  // CRITICAL: This effect must run on initial mount to show previous run results
  // IMPORTANT: Process component statuses whenever we have them AND jobStatus indicates a failed/completed execution
  useEffect(() => {
    // Process if:
    // 1. We have nodes to update
    // 2. We have component statuses loaded
    // 3. Either shouldLoadHistoricalStatus is true OR we have a failed/completed jobStatus
    // This ensures we process statuses even if shouldLoadHistoricalStatus wasn't true initially
    if (!nodes || nodes.length === 0) {
      return;
    }
    
    // Wait for component statuses to load
    if (!componentStatuses) {
      // Only log if we should be loading historical status
      if (shouldLoadHistoricalStatus || (jobStatus?.status && (jobStatus.status === "FAILED" || jobStatus.status === "COMPLETED" || jobStatus.status === "CANCELLED"))) {
        console.log("[useBackgroundJobComponentStatus] Waiting for component statuses to load...", {
          runId,
          shouldLoadHistoricalStatus,
          jobStatus: jobStatus?.status,
          hasComponentStatuses: !!componentStatuses,
        });
      }
      return;
    }
    
    // Only process if we have a failed/completed/cancelled execution
    // This prevents processing statuses from old executions when a new run is starting
    const shouldProcess = shouldLoadHistoricalStatus || 
      (jobStatus?.status && (jobStatus.status === "FAILED" || jobStatus.status === "COMPLETED" || jobStatus.status === "CANCELLED"));
    
    if (!shouldProcess) {
      return;
    }
    
    // Only load statuses for the current runId
    // This ensures we show the correct statuses for the specific execution
    if (componentStatuses.run_id !== runId) {
      console.log("[useBackgroundJobComponentStatus] Skipping - component statuses are for different run:", {
        expectedRunId: runId,
        receivedRunId: componentStatuses.run_id,
      });
      return;
    }
    
    // Check if componentCount is 0 - this means no components executed or statuses weren't saved
    // BUT: Even if component statuses are empty, we should still show the overall workflow failure
    // This ensures users see that the workflow failed, even if individual component statuses weren't saved
    if (componentStatuses.components.length === 0) {
      console.warn("[useBackgroundJobComponentStatus] No component statuses found for execution:", {
        runId,
        status: jobStatus?.status,
        startedAt: jobStatus?.started_at,
        completedAt: jobStatus?.completed_at,
        errorMessage: jobStatus?.error_message,
        note: "This could mean: 1) Workflow failed before components could report status, 2) Component status reporting failed, 3) Statuses weren't saved to database",
      });
      
      // If workflow failed but no component statuses, try to retroactively extract them
      // This handles old executions that failed before component status reporting was implemented
      // CRITICAL: Always try extraction if runId exists, even if error_message is minimal
      if (jobStatus?.status === "FAILED" && runId) {
        // Use sessionStorage to track if we've already tried extraction for this execution
        // BUT: If extraction failed (404 or other error), allow retry after backend restart
        const extractionKey = `extraction_attempted_${runId}`;
        const extractionResultKey = `extraction_result_${runId}`;
        const alreadyAttempted = sessionStorage.getItem(extractionKey);
        const previousResult = sessionStorage.getItem(extractionResultKey);
        
        console.log(
          `[useBackgroundJobComponentStatus] Failed execution detected: runId=${runId}, error_message=${jobStatus?.error_message?.substring(0, 50)}, alreadyAttempted=${!!alreadyAttempted}, previousResult=${previousResult}`
        );
        
        // Only skip if we previously got a successful result (extracted_count > 0)
        // If previous attempt failed (404, etc.), allow retry
        const shouldSkip = alreadyAttempted && previousResult === "success";
        
        if (!shouldSkip) {
          sessionStorage.setItem(extractionKey, "true");
          
          console.log(
            `[useBackgroundJobComponentStatus] No component statuses found for failed execution, attempting retroactive extraction: ${runId}`
          );
          
          // Make API call to retroactively extract component statuses from error message
          fetch(`/api/v1/component-status/${runId}/retroactive-extract`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            credentials: "include",
          })
            .then((response) => {
              console.log(`[useBackgroundJobComponentStatus] Retroactive extraction response status: ${response.status}`);
              if (response.ok) {
                return response.json();
              }
              return response.text().then(text => {
                throw new Error(`HTTP ${response.status}: ${text}`);
              });
            })
            .then((data) => {
              console.log(
                `[useBackgroundJobComponentStatus] Retroactive extraction result: ${data.extracted_count} components extracted, message: ${data.message}`
              );
              if (data.extracted_count > 0) {
                // Mark as successful
                sessionStorage.setItem(extractionResultKey, "success");
                // Invalidate and refetch component statuses after extraction
                setTimeout(() => {
                  queryClient.invalidateQueries({
                    queryKey: ["useGetComponentStatuses", runId],
                  });
                  componentStatusesQuery.refetch();
                }, 500);
              } else {
                // No components extracted, mark as attempted but failed
                sessionStorage.setItem(extractionResultKey, "no_components");
                // Show overall error
                const setBuildInfo = useFlowStore.getState().setBuildInfo;
                setBuildInfo({
                  error: [jobStatus.error_message || "Workflow execution failed"],
                  success: false,
                });
                console.log("[useBackgroundJobComponentStatus] Set buildInfo for failed workflow without component statuses");
              }
            })
            .catch((error) => {
              console.error(
                `[useBackgroundJobComponentStatus] Failed to retroactively extract component statuses: ${error}`
              );
              // Mark as failed (allows retry on next page load if backend is fixed)
              sessionStorage.setItem(extractionResultKey, "error");
              // Fallback: show overall error
              const setBuildInfo = useFlowStore.getState().setBuildInfo;
              setBuildInfo({
                error: [jobStatus.error_message || "Workflow execution failed"],
                success: false,
              });
            });
        } else {
          // Already tried extraction successfully, just show error
          console.log(`[useBackgroundJobComponentStatus] Extraction already attempted successfully for ${runId}, showing error`);
          const setBuildInfo = useFlowStore.getState().setBuildInfo;
          setBuildInfo({
            error: [jobStatus.error_message || "Workflow execution failed"],
            success: false,
          });
        }
      } else if (jobStatus?.status === "FAILED") {
        // No runId available, just show error
        console.log(`[useBackgroundJobComponentStatus] Failed execution but no runId, showing error`);
        const setBuildInfo = useFlowStore.getState().setBuildInfo;
        setBuildInfo({
          error: [jobStatus.error_message || "Workflow execution failed"],
          success: false,
        });
      }
      
      // Even though we can't show component-level details, we've shown the overall failure
      return;
    }
    
    console.log("[useBackgroundJobComponentStatus] Loading historical component statuses for execution:", {
      runId,
      status: jobStatus?.status,
      componentCount: componentStatuses.components.length,
      nodesCount: nodes.length,
      failedComponents: componentStatuses.components.filter(c => c.status === "FAILED").length,
      completedComponents: componentStatuses.components.filter(c => c.status === "COMPLETED").length,
    });
    
    // Process component statuses from the last execution
    if (componentStatuses.components && componentStatuses.components.length > 0) {
      const componentStatusMap = new Map<string, string>();
      componentStatuses.components.forEach((comp) => {
        componentStatusMap.set(comp.component_id, comp.status);
      });

      nodes.forEach((node) => {
        const nodeId = node.id;
        const nodeDataId = node.data?.id;
        const nodeType = node.data?.type;
        const nodeDisplayName = node.data?.node?.template?.display_name;
        
        // Find matching component status
        let componentStatus: string | undefined;
        let matchedComponentId: string | undefined;
        if (componentStatusMap.has(nodeId)) {
          componentStatus = componentStatusMap.get(nodeId);
          matchedComponentId = nodeId;
        } else if (nodeDataId && componentStatusMap.has(nodeDataId)) {
          componentStatus = componentStatusMap.get(nodeDataId);
          matchedComponentId = nodeDataId;
        } else if (nodeType && componentStatusMap.has(nodeType)) {
          componentStatus = componentStatusMap.get(nodeType);
          matchedComponentId = nodeType;
        } else {
          // Try to find by matching any component_id that contains our identifiers
          for (const [compId, status] of Array.from(componentStatusMap.entries())) {
            if (
              compId === nodeId ||
              compId === nodeDataId ||
              compId === nodeType ||
              (nodeId && compId.includes(nodeId)) ||
              (nodeDataId && compId.includes(nodeDataId))
            ) {
              componentStatus = status;
              matchedComponentId = compId;
              break;
            }
          }
        }
        
        // Update node status based on component status from last execution
        if (componentStatus) {
          const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
          
          if (componentStatus === "COMPLETED") {
            // Component completed - show BUILT status with duration
            if (currentStatus !== BuildStatus.BUILT) {
              updateBuildStatus([nodeId], BuildStatus.BUILT);
              
              // Find the component status to get duration using matchedComponentId
              const compStatus = componentStatuses.components.find(
                (c) => c.component_id === matchedComponentId || 
                       c.component_id === nodeId ||
                       c.component_id === nodeDataId ||
                       c.component_id === nodeType
              );
              
              if (compStatus) {
                // Use execution_time from API if available, otherwise calculate from timestamps
                let duration: string | null = null;
                if (compStatus.execution_time !== null && compStatus.execution_time !== undefined) {
                  // Convert seconds to formatted string (e.g., "821ms", "1.47s")
                  const durationMs = compStatus.execution_time * 1000;
                  if (durationMs < 1000) {
                    duration = `${Math.round(durationMs)}ms`;
                  } else {
                    const seconds = durationMs / 1000;
                    if (seconds < 60) {
                      duration = `${seconds.toFixed(2)}s`;
                    } else {
                      const minutes = Math.floor(seconds / 60);
                      const remainingSeconds = seconds % 60;
                      duration = `${minutes}.${Math.round(remainingSeconds * 100) / 100}m`;
                    }
                  }
                } else {
                  // Fallback to calculating from timestamps
                  duration = calculateDuration(compStatus.started_at, compStatus.completed_at);
                }
                
                if (duration) {
                  const validationData: VertexBuildTypeAPI = {
                    id: nodeId,
                    valid: true,
                    data: {
                      results: {},
                      outputs: {},
                      logs: {},
                      messages: [],
                      duration: duration,
                    },
                    timestamp: compStatus.completed_at || new Date().toISOString(),
                    params: {},
                    messages: [],
                    artifacts: null,
                    inactivated_vertices: null,
                    next_vertices_ids: [],
                    top_level_vertices: [],
                  };
                  addDataToFlowPool(validationData, nodeId);
                }
              }
            }
          } else if (componentStatus === "FAILED") {
            // Component failed - ALWAYS show ERROR status with error message
            // This is critical for displaying failed components on page load
            updateBuildStatus([nodeId], BuildStatus.ERROR);
            
            // Find the component status to get error message using matchedComponentId
            const compStatus = componentStatuses.components.find(
              (c) => c.component_id === matchedComponentId || 
                     c.component_id === nodeId ||
                     c.component_id === nodeDataId ||
                     c.component_id === nodeType
            );
            
            if (compStatus) {
              // Always store error information, even if error_message is empty
              // This ensures the component shows as failed with red border
              const errorMessage = compStatus.error_message || "Component execution failed";
              const validationData: VertexBuildTypeAPI = {
                id: nodeId,
                valid: false,
                data: {
                  results: {},
                  outputs: {
                    error: {
                      message: {
                        errorMessage: errorMessage,
                        stackTrace: "",
                      },
                      type: "error",
                    },
                  },
                  logs: {},
                  messages: [],
                },
                timestamp: compStatus.completed_at || new Date().toISOString(),
                params: {},
                messages: [],
                artifacts: null,
                inactivated_vertices: null,
                next_vertices_ids: [],
                top_level_vertices: [],
              };
              addDataToFlowPool(validationData, nodeId);
              console.log(`[useBackgroundJobComponentStatus] Loaded failed component ${nodeId} (${nodeDisplayName || nodeType || nodeDataId}) with error: ${errorMessage}`);
            }
          }
        }
      });
      
      // CRITICAL: After processing component statuses, if workflow failed, set buildInfo to show error modal
      // This ensures the error modal appears when refreshing a failed workflow page
      if (jobStatus?.status === "FAILED" && jobStatus?.error_message) {
        const setBuildInfo = useFlowStore.getState().setBuildInfo;
        // Only set if buildInfo is not already set (to avoid overwriting)
        const currentBuildInfo = useFlowStore.getState().buildInfo;
        if (!currentBuildInfo?.error) {
          setBuildInfo({
            error: [jobStatus.error_message],
            success: false,
          });
          console.log(`[useBackgroundJobComponentStatus] Set buildInfo for failed workflow with error message: ${jobStatus.error_message.substring(0, 100)}`);
        }
      }
    }
  }, [shouldLoadHistoricalStatus, componentStatuses, nodes, updateBuildStatus, addDataToFlowPool, runId, jobStatus?.status, isRunning, jobStatus]);

  // Process component statuses from SSE stream or polling
  // This effect runs whenever componentStatuses changes (from SSE or polling)
  useEffect(() => {
    if (!nodes || nodes.length === 0) return;
    
    // Process statuses for both running jobs (SSE) and historical (polling)
    if (!componentStatuses) {
      return;
    }

    // Ensure we're processing statuses for the current run
    if (componentStatuses.run_id !== runId) {
      console.log("[useBackgroundJobComponentStatus] Skipping - component statuses are for different run:", {
        expectedRunId: runId,
        receivedRunId: componentStatuses.run_id,
      });
      return;
    }

    // PRIMARY: Use component statuses from SSE stream (running jobs) or polling (historical)
    // This provides real-time component execution status
    if (componentStatuses.components && componentStatuses.components.length > 0) {
      // Create a map of component_id -> status for quick lookup
      const componentStatusMap = new Map<string, string>();
      componentStatuses.components.forEach((comp) => {
        componentStatusMap.set(comp.component_id, comp.status);
      });

      // Debug: Log component statuses for troubleshooting
      console.log("[useBackgroundJobComponentStatus] Processing component statuses:", {
        source: shouldUseSSE ? "SSE" : "polling",
          count: componentStatuses.components.length,
        statuses: componentStatuses.components.map(c => `${c.component_id}: ${c.status}`).slice(0, 10),
        runId,
        run_id: componentStatuses.run_id,
        allComponentIds: componentStatuses.components.map(c => c.component_id),
        allNodeIds: nodes.map(n => n.id),
        statusBreakdown: {
          PENDING: componentStatuses.components.filter(c => c.status === "PENDING").length,
          RUNNING: componentStatuses.components.filter(c => c.status === "RUNNING").length,
          COMPLETED: componentStatuses.components.filter(c => c.status === "COMPLETED").length,
          FAILED: componentStatuses.components.filter(c => c.status === "FAILED").length,
        },
        executionTimes: componentStatuses.components
          .filter(c => c.execution_time !== null && c.execution_time !== undefined)
          .map(c => ({ id: c.component_id, time: c.execution_time }))
          .slice(0, 5),
      });
      
      nodes.forEach((node) => {
        const nodeId = node.id;
        const nodeDataId = node.data?.id;
        const nodeType = node.data?.type;
        const nodeDisplayName = node.data?.node?.template?.display_name;
        
        // Find matching component status - try multiple matching strategies
        let componentStatus: string | undefined;
        let matchedComponentId: string | undefined;
        let matchedComponent: typeof componentStatuses.components[0] | undefined;
        
        // Strategy 1: Direct match by nodeId
        if (componentStatusMap.has(nodeId)) {
          componentStatus = componentStatusMap.get(nodeId);
          matchedComponentId = nodeId;
          matchedComponent = componentStatuses.components.find(c => c.component_id === nodeId);
          console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by nodeId`);
        } 
        // Strategy 2: Match by nodeDataId
        else if (nodeDataId && componentStatusMap.has(nodeDataId)) {
          componentStatus = componentStatusMap.get(nodeDataId);
          matchedComponentId = nodeDataId;
          matchedComponent = componentStatuses.components.find(c => c.component_id === nodeDataId);
          console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by nodeDataId: ${nodeDataId}`);
        } 
        // Strategy 3: Match by nodeType
        else if (nodeType && componentStatusMap.has(nodeType)) {
          componentStatus = componentStatusMap.get(nodeType);
          matchedComponentId = nodeType;
          matchedComponent = componentStatuses.components.find(c => c.component_id === nodeType);
          console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by nodeType: ${nodeType}`);
        } 
        // Strategy 4: Reverse match - find component that matches node identifiers
        else {
          for (const comp of componentStatuses.components) {
            const compId = comp.component_id;
            // Try exact matches first
            if (compId === nodeId || compId === nodeDataId || compId === nodeType) {
              componentStatus = comp.status;
              matchedComponentId = compId;
              matchedComponent = comp;
              console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by exact match: ${compId}`);
              break;
            }
            // Try partial matches (component_id contains nodeId or vice versa)
            if (
              (nodeId && (compId.includes(nodeId) || nodeId.includes(compId))) ||
              (nodeDataId && (compId.includes(nodeDataId) || nodeDataId.includes(compId))) ||
              (nodeType && compId.includes(nodeType))
            ) {
              componentStatus = comp.status;
              matchedComponentId = compId;
              matchedComponent = comp;
              console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by partial match: ${compId}`);
              break;
            }
            // Try matching by component_name or component_type
            if (comp.component_name === nodeDisplayName || comp.component_type === nodeType) {
              componentStatus = comp.status;
              matchedComponentId = compId;
              matchedComponent = comp;
              console.log(`[useBackgroundJobComponentStatus] ✅ Matched node ${nodeId} by name/type: ${compId} (${comp.component_name || comp.component_type})`);
              break;
            }
          }
        }
        
        if (!componentStatus) {
          console.log(`[useBackgroundJobComponentStatus] ❌ NO MATCH for node ${nodeId} (${nodeDisplayName || nodeType || nodeDataId})`, {
            nodeId,
            nodeDataId,
            nodeType,
            availableComponentIds: Array.from(componentStatusMap.keys()).slice(0, 5),
          });
        }
        
        // Update node status based on component status
        if (componentStatus) {
          const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
          
          console.log(`[useBackgroundJobComponentStatus] Processing matched component for node ${nodeId}:`, {
            componentStatus,
            currentStatus,
            matchedComponentId,
            hasMatchedComponent: !!matchedComponent,
          });
          
          if (componentStatus === "PENDING") {
            // Component is pending - show BUILDING status
            if (currentStatus !== BuildStatus.BUILDING) {
              updateBuildStatus([nodeId], BuildStatus.BUILDING);
            }
          } else if (componentStatus === "RUNNING") {
            // Component is running - show BUILDING status
            if (currentStatus !== BuildStatus.BUILDING) {
              updateBuildStatus([nodeId], BuildStatus.BUILDING);
            }
          } else if (componentStatus === "COMPLETED") {
            console.log(`[useBackgroundJobComponentStatus] COMPLETED status for node ${nodeId}, currentStatus: ${currentStatus}`);
            // Component completed - show BUILT status
            console.log(`[useBackgroundJobComponentStatus] Checking if should update to BUILT for node ${nodeId}:`, {
              currentStatus,
              isNotBuilt: currentStatus !== BuildStatus.BUILT,
            });
            
            if (currentStatus !== BuildStatus.BUILT) {
              console.log(`[useBackgroundJobComponentStatus] Marking node ${nodeId} (${nodeDisplayName || nodeType || nodeDataId}) as BUILT (from API)`);
              updateBuildStatus([nodeId], BuildStatus.BUILT);
              
              // Use the matched component we found earlier, or try to find it again
              const compStatus = matchedComponent || componentStatuses.components.find(
                (c) => c.component_id === matchedComponentId || 
                       c.component_id === nodeId ||
                       c.component_id === nodeDataId ||
                       c.component_id === nodeType
              );
              
              if (compStatus) {
                console.log(`[useBackgroundJobComponentStatus] Found compStatus for node ${nodeId}:`, {
                  component_id: compStatus.component_id,
                  status: compStatus.status,
                  execution_time: compStatus.execution_time,
                  started_at: compStatus.started_at,
                  completed_at: compStatus.completed_at,
                });
                
                // Use execution_time from API if available, otherwise calculate from timestamps
                let duration: string | null = null;
                if (compStatus.execution_time !== null && compStatus.execution_time !== undefined) {
                  // Convert seconds to formatted string (e.g., "821ms", "1.47s")
                  const durationMs = compStatus.execution_time * 1000;
                  if (durationMs < 1000) {
                    duration = `${Math.round(durationMs)}ms`;
                  } else {
                    const seconds = durationMs / 1000;
                    if (seconds < 60) {
                      duration = `${seconds.toFixed(2)}s`;
                    } else {
                      const minutes = Math.floor(seconds / 60);
                      const remainingSeconds = seconds % 60;
                      duration = `${minutes}.${Math.round(remainingSeconds * 100) / 100}m`;
                    }
                  }
                  console.log(`[useBackgroundJobComponentStatus] Calculated duration from execution_time: ${duration} (from ${compStatus.execution_time}s)`);
                } else {
                  // Fallback to calculating from timestamps
                  duration = calculateDuration(compStatus.started_at, compStatus.completed_at);
                  console.log(`[useBackgroundJobComponentStatus] Calculated duration from timestamps: ${duration}`);
                }
                
                if (duration) {
                  console.log(`[useBackgroundJobComponentStatus] Setting duration ${duration} for node ${nodeId}`);
                  const validationData: VertexBuildTypeAPI = {
                    id: nodeId,
                    valid: true,
                    data: {
                      results: {},
                      outputs: {},
                      logs: {},
                      messages: [],
                      duration: duration,
                    },
                    timestamp: compStatus.completed_at || new Date().toISOString(),
                    params: {},
                    messages: [],
                    artifacts: null,
                    inactivated_vertices: null,
                    next_vertices_ids: [],
                    top_level_vertices: [],
                  };
                  addDataToFlowPool(validationData, nodeId);
                  console.log(`[useBackgroundJobComponentStatus] ✅ Added duration data to flowPool for node ${nodeId}`);
                } else {
                  console.warn(`[useBackgroundJobComponentStatus] ⚠️ No duration available for node ${nodeId}`, {
                    execution_time: compStatus.execution_time,
                    started_at: compStatus.started_at,
                    completed_at: compStatus.completed_at,
                  });
                }
              } else {
                console.warn(`[useBackgroundJobComponentStatus] ⚠️ compStatus not found for matchedComponentId: ${matchedComponentId}, nodeId: ${nodeId}`);
              }
            }
          } else if (componentStatus === "FAILED") {
            // Component failed - show ERROR status
            // Always store error information, even if error_message is empty
            // This ensures the error is displayed in the UI
            if (currentStatus !== BuildStatus.ERROR) {
              updateBuildStatus([nodeId], BuildStatus.ERROR);
              
              // Find the component status to get error message using matchedComponentId
              const compStatus = componentStatuses.components.find(
                (c) => c.component_id === matchedComponentId || 
                       c.component_id === nodeId ||
                       c.component_id === nodeDataId ||
                       c.component_id === nodeType
              );
              
              // Always store error information, even if error_message is empty
              // This ensures the component shows as failed with error message in UI
              const errorMessage = compStatus?.error_message || "Component execution failed";
              const validationData: VertexBuildTypeAPI = {
                id: nodeId,
                valid: false,
                data: {
                  results: {},
                  outputs: {
                    error: {
                      message: {
                        errorMessage: errorMessage,
                        stackTrace: "",
                      },
                      type: "error",
                    },
                  },
                  logs: {},
                  messages: [],
                },
                timestamp: compStatus?.completed_at || new Date().toISOString(),
                params: {},
                messages: [],
                artifacts: null,
                inactivated_vertices: null,
                next_vertices_ids: [],
                top_level_vertices: [],
              };
              addDataToFlowPool(validationData, nodeId);
              console.log(`[useBackgroundJobComponentStatus] Stored error for failed component ${nodeId} (${nodeDisplayName || nodeType || nodeDataId}): ${errorMessage.substring(0, 100)}`);
            }
          }
        } else if (shouldPoll) {
          // Component not found in status API yet - keep in BUILDING state
          const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
          if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
            updateBuildStatus([nodeId], BuildStatus.BUILDING);
          }
        }
      });
      return; // Component statuses processed
    }

    // If we have componentStatuses but no components, log for debugging
    if (componentStatuses && componentStatuses.components.length === 0) {
      console.log("[useBackgroundJobComponentStatus] Component statuses object exists but has no components:", {
        runId,
        run_id: componentStatuses.run_id,
        shouldUseSSE,
        shouldPoll,
      });
    }
  }, [componentStatuses, nodes, updateBuildStatus, addDataToFlowPool, runId, shouldUseSSE, shouldPoll]);

  // Track previous run_id to detect new job starts
  const prevRunId = useRef<string | null>(null);
  
  // When a new job starts (new run_id), reset node statuses to BUILDING
  // BUT: Don't clear flowPool - we want to keep historical data for multiple executions
  // Each execution's component statuses are stored separately in the database
  useEffect(() => {
    const isNewRun = (isRunning || isPending) && runId && runId !== prevRunId.current;
    
    if (isNewRun) {
      prevRunId.current = runId;
      
      // New job started - reset all nodes to BUILDING for visual feedback
      // DON'T clear flowPool - we want to preserve historical execution data
      if (nodes && nodes.length > 0) {
        const allNodeIds = nodes.map((node) => node.id);
        // Reset all nodes to BUILDING to show "running" state
        // Old statuses will be replaced as new component statuses come in
        allNodeIds.forEach((nodeId) => {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        });
        console.log(`[useBackgroundJobComponentStatus] New job started (run_id: ${runId}), set ${allNodeIds.length} nodes to BUILDING`);
      }
    }
  }, [isRunning, isPending, runId, nodes, updateBuildStatus]);

  // Reset all node statuses when job completes or fails
  useEffect(() => {
    if (jobStatus?.status === "COMPLETED" || jobStatus?.status === "FAILED") {
      // Final update: mark all nodes that have output as built
      if (runtimeOutput?.outputs && nodes) {
        const componentsWithOutput = new Set<string>();
        runtimeOutput.outputs.forEach((output) => {
          if (output.component_id) {
            componentsWithOutput.add(output.component_id);
          }
        });

        nodes.forEach((node) => {
          const nodeId = node.id;
          const nodeDataId = node.data?.id;
          const nodeType = node.data?.type;
          
          const hasOutput = 
            componentsWithOutput.has(nodeId) ||
            (nodeDataId && componentsWithOutput.has(nodeDataId)) ||
            (nodeType && componentsWithOutput.has(nodeType));
          
          if (hasOutput) {
            updateBuildStatus([nodeId], BuildStatus.BUILT);
          }
        });
      }
      // Reset run_id tracking when job completes
      prevRunId.current = null;
    }
  }, [jobStatus?.status, runtimeOutput, nodes, updateBuildStatus]);
}
