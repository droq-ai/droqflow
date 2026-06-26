import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useGetRuntimeOutput } from "@/controllers/API/queries/monitor/use-get-runtime-output";
import { useGetFlowJobStatus, type FlowJobStatusResponse } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import { useGetComponentStatuses, type ComponentStatusesResponse } from "@/controllers/API/queries/jobs/use-get-component-statuses";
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
  
  const { data: jobStatus } = useGetFlowJobStatus(flowId ?? null, {
    enabled: !!flowId,
    refetchInterval: (data: FlowJobStatusResponse | undefined) => (data?.status === "RUNNING" ? 2000 : false),
  });

  const isRunning = jobStatus?.status === "RUNNING";
  const runId = jobStatus?.run_id ?? null;
  const executionId = jobStatus?.job_id ?? null;
  
  // Check if Play button is building (streaming execution)
  const isBuilding = useFlowStore((state) => state.isBuilding);
  
  // Only poll for background jobs, not for Play button streaming execution
  // Play button uses streaming events which update status directly
  const shouldPoll = isRunning && !isBuilding;

  // Check if there's a recent failed/completed execution to display
  // This allows showing component statuses when opening a workflow that recently failed
  // Also load on page refresh to show last execution status
  // BUT: Don't load historical statuses if there's a PENDING job (new run starting)
  const hasRecentExecution = jobStatus?.status && 
    (jobStatus.status === "FAILED" || jobStatus.status === "COMPLETED" || jobStatus.status === "CANCELLED");
  const isPending = jobStatus?.status === "PENDING";
  
  // Load historical status if:
  // 1. There's a recent execution (FAILED/COMPLETED/CANCELLED) AND
  // 2. NOT currently running, building, or pending (new run) AND
  // 3. We have an executionId (from the most recent execution)
  // This ensures we show component statuses when opening a workflow that previously failed/completed
  // IMPORTANT: This should work even on initial page load to show previous run results
  // CRITICAL: Always load if there's a failed execution, even if component statuses are empty
  const shouldLoadHistoricalStatus = !isRunning && !isBuilding && !isPending && hasRecentExecution && !!executionId;

  // Poll component statuses from Celery worker API (primary source)
  // Load both for running jobs AND for recent failed/completed executions
  // CRITICAL: Enable query if we have an executionId, even if jobStatus hasn't loaded yet
  // This ensures component statuses are fetched immediately on page load
  // We'll check jobStatus later to determine if we should process the results
  const shouldFetchComponentStatuses = (shouldPoll || shouldLoadHistoricalStatus || (!!executionId && jobStatus?.status)) && !!executionId;
  
  const componentStatusesQuery = useGetComponentStatuses(executionId, {
    enabled: shouldFetchComponentStatuses,
    refetchInterval: shouldPoll ? 2000 : false, // Only poll if running
  });
  const componentStatuses = componentStatusesQuery.data as ComponentStatusesResponse | undefined;
  
  // CRITICAL: Force refetch immediately when executionId becomes available
  // This handles the case where executionId is available but query wasn't enabled on initial mount
  useEffect(() => {
    if (executionId && !componentStatuses && !componentStatusesQuery.isLoading && !componentStatusesQuery.isError) {
      // If we have an executionId but no data, and query is not loading, force a refetch
      // This ensures we fetch component statuses even if the query wasn't enabled initially
      console.log("[useBackgroundJobComponentStatus] ExecutionId available but no component statuses - forcing refetch:", {
        executionId,
        jobStatus: jobStatus?.status,
        shouldLoadHistoricalStatus,
        shouldFetchComponentStatuses,
        isEnabled: shouldFetchComponentStatuses,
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
  }, [executionId, componentStatuses, componentStatusesQuery.isLoading, componentStatusesQuery.isError, shouldFetchComponentStatuses, jobStatus?.status, shouldLoadHistoricalStatus, componentStatusesQuery]);
  
  // Debug logging for query state - log immediately when conditions are met
  useEffect(() => {
    if (shouldLoadHistoricalStatus && executionId) {
      console.log("[useBackgroundJobComponentStatus] Component statuses query state:", {
        executionId,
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
          executionId,
          shouldFetchComponentStatuses,
          enabled: shouldFetchComponentStatuses,
        });
      }
    }
  }, [shouldLoadHistoricalStatus, executionId, shouldFetchComponentStatuses, componentStatusesQuery.isLoading, componentStatusesQuery.isError, componentStatuses, componentStatusesQuery.error]);

  // Poll runtime output when background job is running (fallback/alternative source)
  const { data: runtimeOutput } = useGetRuntimeOutput(
    flowId,
    runId,
    {
      enabled: shouldPoll && !!runId,
      refetchInterval: shouldPoll ? 2000 : false,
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
          executionId,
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
    
    // Only load statuses for the current executionId
    // This ensures we show the correct statuses for the specific execution
    if (componentStatuses.execution_id !== executionId) {
      console.log("[useBackgroundJobComponentStatus] Skipping - component statuses are for different execution:", {
        expectedExecutionId: executionId,
        receivedExecutionId: componentStatuses.execution_id,
      });
      return;
    }
    
    // Check if componentCount is 0 - this means no components executed or statuses weren't saved
    // BUT: Even if component statuses are empty, we should still show the overall workflow failure
    // This ensures users see that the workflow failed, even if individual component statuses weren't saved
    if (componentStatuses.components.length === 0) {
      console.warn("[useBackgroundJobComponentStatus] No component statuses found for execution:", {
        executionId,
        status: jobStatus?.status,
        runId: jobStatus?.run_id,
        startedAt: jobStatus?.started_at,
        completedAt: jobStatus?.completed_at,
        errorMessage: jobStatus?.error_message,
        note: "This could mean: 1) Workflow failed before components could report status, 2) Component status reporting failed, 3) Statuses weren't saved to database",
      });
      
      // If workflow failed but no component statuses, try to retroactively extract them
      // This handles old executions that failed before component status reporting was implemented
      // CRITICAL: Always try extraction if executionId exists, even if error_message is minimal
      if (jobStatus?.status === "FAILED" && executionId) {
        // Use sessionStorage to track if we've already tried extraction for this execution
        // BUT: If extraction failed (404 or other error), allow retry after backend restart
        const extractionKey = `extraction_attempted_${executionId}`;
        const extractionResultKey = `extraction_result_${executionId}`;
        const alreadyAttempted = sessionStorage.getItem(extractionKey);
        const previousResult = sessionStorage.getItem(extractionResultKey);
        
        console.log(
          `[useBackgroundJobComponentStatus] Failed execution detected: executionId=${executionId}, error_message=${jobStatus?.error_message?.substring(0, 50)}, alreadyAttempted=${!!alreadyAttempted}, previousResult=${previousResult}`
        );
        
        // Only skip if we previously got a successful result (extracted_count > 0)
        // If previous attempt failed (404, etc.), allow retry
        const shouldSkip = alreadyAttempted && previousResult === "success";
        
        if (!shouldSkip) {
          sessionStorage.setItem(extractionKey, "true");
          
          console.log(
            `[useBackgroundJobComponentStatus] No component statuses found for failed execution, attempting retroactive extraction: ${executionId}`
          );
          
          // Make API call to retroactively extract component statuses from error message
          fetch(`/api/v1/component-status/${executionId}/retroactive-extract`, {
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
                    queryKey: ["useGetComponentStatuses", executionId],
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
          console.log(`[useBackgroundJobComponentStatus] Extraction already attempted successfully for ${executionId}, showing error`);
          const setBuildInfo = useFlowStore.getState().setBuildInfo;
          setBuildInfo({
            error: [jobStatus.error_message || "Workflow execution failed"],
            success: false,
          });
        }
      } else if (jobStatus?.status === "FAILED") {
        // No executionId available, just show error
        console.log(`[useBackgroundJobComponentStatus] Failed execution but no executionId, showing error`);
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
      executionId,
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
                // Calculate and store duration in flowPool for display
                const duration = calculateDuration(compStatus.started_at, compStatus.completed_at);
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
  }, [shouldLoadHistoricalStatus, componentStatuses, nodes, updateBuildStatus, addDataToFlowPool, executionId, jobStatus?.status, isRunning, jobStatus]);

  useEffect(() => {
    if (!shouldPoll || !nodes) return;

    // PRIMARY: Use component statuses from Celery worker API
    // This provides real-time component execution status directly from the worker
    if (componentStatuses?.components && componentStatuses.components.length > 0) {
      // Create a map of component_id -> status for quick lookup
      const componentStatusMap = new Map<string, string>();
      componentStatuses.components.forEach((comp) => {
        componentStatusMap.set(comp.component_id, comp.status);
      });

      // Debug: Log component statuses for troubleshooting
      if (componentStatuses.components.length > 0) {
        console.log("[useBackgroundJobComponentStatus] Component statuses from API:", {
          count: componentStatuses.components.length,
          statuses: componentStatuses.components.map(c => `${c.component_id}: ${c.status}`),
          nodeIds: nodes.map(n => n.id).slice(0, 5), // First 5 node IDs for comparison
        });
      }

      // Update node statuses based on component status API
      // Ensure we're processing statuses for the current execution
      if (componentStatuses.execution_id !== executionId) {
        console.log("[useBackgroundJobComponentStatus] Skipping - component statuses are for different execution:", {
          expectedExecutionId: executionId,
          receivedExecutionId: componentStatuses.execution_id,
        });
        return;
      }
      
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
        
        // Update node status based on component status
        if (componentStatus) {
          const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
          
          if (componentStatus === "RUNNING") {
            // Component is running - show BUILDING status
            if (currentStatus !== BuildStatus.BUILDING) {
              updateBuildStatus([nodeId], BuildStatus.BUILDING);
            }
          } else if (componentStatus === "COMPLETED") {
            // Component completed - show BUILT status
            if (currentStatus !== BuildStatus.BUILT) {
              console.log(`[useBackgroundJobComponentStatus] Marking node ${nodeId} (${nodeDisplayName || nodeType || nodeDataId}) as BUILT (from API)`);
              updateBuildStatus([nodeId], BuildStatus.BUILT);
              
              // Find the component status to get duration using matchedComponentId
              const compStatus = componentStatuses.components.find(
                (c) => c.component_id === matchedComponentId || 
                       c.component_id === nodeId ||
                       c.component_id === nodeDataId ||
                       c.component_id === nodeType
              );
              
              if (compStatus) {
                // Calculate and store duration in flowPool for display
                const duration = calculateDuration(compStatus.started_at, compStatus.completed_at);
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
      return; // Use API status as primary source
    }

    // FALLBACK: Use runtime output if component status API is not available
    // Debug logging
    if (runtimeOutput) {
      console.log("[useBackgroundJobComponentStatus] Using runtime output (fallback):", {
        outputCount: runtimeOutput.outputs?.length || 0,
        session_id: runtimeOutput.session_id,
        componentIds: runtimeOutput.outputs?.map(o => o.component_id).filter(Boolean) || [],
      });
    }

    if (!runtimeOutput?.outputs) {
      // No runtime output yet - ensure all nodes show BUILDING status
      const allNodeIds = nodes.map((node) => node.id);
      allNodeIds.forEach((nodeId) => {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      });
      return;
    }

    // Track which component IDs have published output
    const componentsWithOutput = new Set<string>();
    runtimeOutput.outputs.forEach((output) => {
      if (output.component_id) {
        componentsWithOutput.add(output.component_id);
      }
    });

    // Update node statuses based on runtime output (fallback)
    nodes.forEach((node) => {
      const nodeId = node.id;
      const nodeDataId = node.data?.id;
      const nodeType = node.data?.type;
      
      const hasOutput = 
        componentsWithOutput.has(nodeId) ||
        (nodeDataId && componentsWithOutput.has(nodeDataId)) ||
        (nodeType && componentsWithOutput.has(nodeType));
      
      if (hasOutput) {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        if (currentStatus !== BuildStatus.BUILT) {
          updateBuildStatus([nodeId], BuildStatus.BUILT);
        }
      } else if (shouldPoll) {
        const currentStatus = useFlowStore.getState().flowBuildStatus[nodeId]?.status;
        if (currentStatus !== BuildStatus.BUILT && currentStatus !== BuildStatus.ERROR) {
          updateBuildStatus([nodeId], BuildStatus.BUILDING);
        }
      }
    });
  }, [componentStatuses, runtimeOutput, shouldPoll, nodes, updateBuildStatus]);

  // Track previous execution_id and run_id to detect new job starts
  const prevExecutionId = useRef<string | null>(null);
  const prevRunId = useRef<string | null>(null);
  
  // When a new job starts (new execution_id or run_id), reset node statuses to BUILDING
  // BUT: Don't clear flowPool - we want to keep historical data for multiple executions
  // Each execution's component statuses are stored separately in the database
  useEffect(() => {
    const isNewJob = (isRunning || isPending) && executionId && executionId !== prevExecutionId.current;
    const isNewRun = (isRunning || isPending) && runId && runId !== prevRunId.current;
    
    if (isNewJob || isNewRun) {
      prevExecutionId.current = executionId;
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
        console.log(`[useBackgroundJobComponentStatus] New job started (execution_id: ${executionId}, run_id: ${runId}), set ${allNodeIds.length} nodes to BUILDING`);
      }
    }
  }, [isRunning, isPending, executionId, runId, nodes, updateBuildStatus]);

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
