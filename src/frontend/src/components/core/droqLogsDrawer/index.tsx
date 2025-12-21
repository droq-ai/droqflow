import { useState, useEffect, useMemo, useRef } from "react";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";

// Component for collapsible runtime output item
function CollapsibleRuntimeOutputItem({ 
  output, 
  idx, 
  formatStreamedData,
  setOpenDrawer,
  setShouldAnimate,
  setSelectedOutputForAnalysis,
  setIsAnalysisModalOpen,
}: {
  output: any;
  idx: number;
  formatStreamedData: (data: unknown) => string;
  setOpenDrawer: (drawer: any) => void;
  setShouldAnimate: (animate: boolean) => void;
  setSelectedOutputForAnalysis: (output: any) => void;
  setIsAnalysisModalOpen: (open: boolean) => void;
}) {
  const [isExpanded, setIsExpanded] = useState(false);
  
  // Calculate duration from execution_time or timestamps
  const getDuration = () => {
    // Priority 1: Use execution_time if available (most accurate)
    if (output.execution_time !== null && output.execution_time !== undefined) {
      const durationMs = output.execution_time * 1000;
      if (durationMs < 1000) {
        return `${Math.round(durationMs)}ms`;
      } else {
        const seconds = durationMs / 1000;
        if (seconds < 60) {
          return `${seconds.toFixed(2)}s`;
        } else {
          const minutes = Math.floor(seconds / 60);
          const remainingSeconds = seconds % 60;
          return `${minutes}m ${remainingSeconds.toFixed(0)}s`;
        }
      }
    }
    
    // Priority 2: Calculate from timestamps if available
    if (output.timestamp) {
      // Try to find started_at from component statuses or calculate from timestamp
      // For now, we'll just show timestamp-based if execution_time is not available
      // This is a fallback - ideally execution_time should always be available
    }
    
    return null;
  };
  
  const duration = getDuration();
  const hasContent = !!(output.data || output.text || (output.files && output.files.length > 0));
  
  return (
    <div
      className="bg-secondary/50 rounded-md border-l-2 border-l-primary"
    >
      {/* Header - Always visible, clickable to expand/collapse */}
      <div 
        className="flex items-center justify-between px-3 py-2 cursor-pointer hover:bg-secondary/70 transition-colors"
        onClick={() => hasContent && setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-2 flex-1 min-w-0">
          {hasContent && (
            <ForwardedIconComponent 
              name={isExpanded ? "ChevronDown" : "ChevronRight"} 
              className="h-4 w-4 text-muted-foreground flex-shrink-0" 
            />
          )}
          <div className="flex items-center gap-2 min-w-0">
            {output.component_id && (
              <span className="font-semibold text-primary truncate">
                {output.component_id.length > 30 
                  ? `${output.component_id.slice(0, 30)}...` 
                  : output.component_id}
              </span>
            )}
            {output.sender_name && !output.component_id && (
              <span className="font-semibold text-primary truncate">{output.sender_name}</span>
            )}
            {output.sender && (
              <span className="text-muted-foreground text-xs truncate">({output.sender})</span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3 flex-shrink-0">
          {/* Duration - Always visible on the right, before Analyse button */}
          {duration ? (
            <span className="text-xs font-semibold text-foreground bg-muted/80 px-2.5 py-1 rounded border border-border/50">
              {duration}
            </span>
          ) : (
            // Show placeholder if no duration available
            <span className="text-xs text-muted-foreground/50 italic">
              No duration
            </span>
          )}
          <Button
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-xs"
            onClick={(e) => {
              e.stopPropagation(); // Prevent expanding/collapsing when clicking button
              // Close/minimize the runtime drawer to show the full analysis popup
              setOpenDrawer(null);
              setShouldAnimate(true);
              // Small delay to allow drawer to close before opening modal
              setTimeout(() => {
                setSelectedOutputForAnalysis(output);
                setIsAnalysisModalOpen(true);
              }, 300);
            }}
          >
            <ForwardedIconComponent name="Sparkles" className="h-3 w-3 mr-1" />
            Analyse with AI
          </Button>
        </div>
      </div>

      {/* Collapsible Content */}
      {isExpanded && hasContent && (
        <div className="px-3 pb-3 space-y-2">
          {/* Component Result Data - Priority display for structured data */}
          {output.data && (
            <div className="bg-background/50 rounded p-2">
              <div className="text-xs font-semibold text-muted-foreground mb-1">
                Streamed Data
              </div>
              <pre className="text-xs overflow-x-auto max-h-96 overflow-y-auto font-mono leading-relaxed">
                {formatStreamedData(output.data)}
              </pre>
            </div>
          )}
          
          {/* Text Output - Show if no structured data, or as additional info */}
          {output.text && (!output.data || (typeof output.data === 'object' && JSON.stringify(output.data) !== output.text)) && (
            <div className="text-sm whitespace-pre-wrap break-words bg-background/50 rounded p-2">
              {output.text}
            </div>
          )}
          
          {/* Show message if it has no text/data but has component_id (status messages) */}
          {!output.text && !output.data && !output.files?.length && output.component_id && (
            <div className="text-xs text-muted-foreground italic">
              Component execution message (no output data)
            </div>
          )}

          {/* Files */}
          {output.files && output.files.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {output.files.map((file: string, fileIdx: number) => (
                <div
                  key={fileIdx}
                  className="text-xs bg-background/50 rounded px-2 py-1 flex items-center gap-1"
                >
                  <ForwardedIconComponent name="File" className="h-3 w-3" />
                  <span>{file}</span>
                </div>
              ))}
            </div>
          )}

          {/* Session ID */}
          {output.session_id && (
            <div className="text-xs text-muted-foreground">
              Session: {output.session_id.slice(0, 8)}...
            </div>
          )}
        </div>
      )}
    </div>
  );
}

import DeploymentLogsModal from "@/modals/deploymentLogsModal";
import FlowLogsModal from "@/modals/flowLogsModal";
import { useGetDroqDeploymentByWorkflow } from "@/controllers/API/queries/droq/use-get-droq-deployment";
import { useGetDroqWorkflowStatusQuery } from "@/controllers/API/queries/droq/use-get-droq-workflow-status";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import useAuthStore from "@/stores/authStore";
import { useDeploymentLogs } from "@/contexts/deploymentLogsContext";
import { useGetDroqDeploymentLogs } from "@/controllers/API/queries/droq/use-get-droq-deployment-logs";
import { useGetDroqWorkflowLogs } from "@/controllers/API/queries/droq/use-get-droq-workflow-logs";
import { useGetDroqRuntimeLogs } from "@/controllers/API/queries/droq/use-get-droq-runtime-logs";
import { useGetRuntimeOutput } from "@/controllers/API/queries/monitor/use-get-runtime-output";
import { useGetWorkflowErrors } from "@/controllers/API/queries/monitor/use-get-workflow-errors";
import { useGetFlowJobStatus } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import { useSidebar } from "@/components/ui/sidebar";
import { useWorkflowLifecycleStore } from "@/stores/workflowLifecycleStore";
import RuntimeAnalysisModal from "./components/RuntimeAnalysisModal";
import { useQueryClient } from "@tanstack/react-query";

type DrawerType = "deployment" | "runtime" | "errors" | null;

export default function DroqLogsDrawer() {
  const currentFlowId = useFlowsManagerStore((state) => state.currentFlowId);
  const currentFlow = useFlowsManagerStore((state) => state.currentFlow);
  const userData = useAuthStore((state) => state.userData);
  const { shouldOpen, closeModal } = useDeploymentLogs();
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [modalType, setModalType] = useState<DrawerType>(null);
  const { open: sidebarOpen, state: sidebarState } = useSidebar();
  const { showStopModal, showCleanModal, openDrawer, shouldAnimate, setOpenDrawer, setShouldAnimate } = useWorkflowLifecycleStore();
  const runtimeDrawerRef = useRef<HTMLDivElement>(null);
  const footerRef = useRef<HTMLDivElement>(null);
  const [selectedOutputForAnalysis, setSelectedOutputForAnalysis] = useState<any>(null);
  const [selectedErrorForAnalysis, setSelectedErrorForAnalysis] = useState<any>(null);
  const [isAnalysisModalOpen, setIsAnalysisModalOpen] = useState(false);
  const queryClient = useQueryClient();
  
  // Track previous run_id to detect when a new run starts
  const previousRunIdRef = useRef<string | null>(null);
  
  // Cache the run_id when a new run starts - this ensures we always query for the current run
  // Persist in sessionStorage to survive page refreshes
  const getCachedRunId = (): string | null => {
    if (!currentFlowId) return null;
    try {
      return sessionStorage.getItem(`run_id_${currentFlowId}`);
    } catch {
      return null;
    }
  };
  
  const setCachedRunId = (runId: string | null) => {
    if (!currentFlowId) return;
    try {
      if (runId) {
        sessionStorage.setItem(`run_id_${currentFlowId}`, runId);
      } else {
        sessionStorage.removeItem(`run_id_${currentFlowId}`);
      }
    } catch {
      // Ignore storage errors
    }
  };
  
  const cachedRunIdRef = useRef<string | null>(getCachedRunId());
  
  // Use state to track cached run_id so changes trigger re-renders
  // This ensures we get the new run_id immediately when run button caches it
  const [cachedRunIdState, setCachedRunIdState] = useState<string | null>(getCachedRunId());
  
  // Poll sessionStorage to detect when run button caches a new run_id
  useEffect(() => {
    if (!currentFlowId) return;
    
    const checkSessionStorage = () => {
      const storedRunId = getCachedRunId();
      if (storedRunId !== cachedRunIdState) {
        console.log("[DroqLogsDrawer] Detected new run_id in sessionStorage:", storedRunId, "previous:", cachedRunIdState);
        setCachedRunIdState(storedRunId);
        cachedRunIdRef.current = storedRunId;
      }
    };
    
    // Check immediately
    checkSessionStorage();
    
    // Poll sessionStorage every 100ms to catch new run_id quickly
    const interval = setInterval(checkSessionStorage, 100);
    
    return () => clearInterval(interval);
  }, [currentFlowId, cachedRunIdState]);

  useEffect(() => {
    const timeout = setTimeout(() => {
      if (openDrawer) {
          setShouldAnimate(false);
      }
    }, 300);
    return () => clearTimeout(timeout);
  }, [openDrawer]);
  

  const { data: deploymentData } = useGetDroqDeploymentByWorkflow(currentFlowId);

  // Check workflow status to see if deployment is in progress
  const workflowName = deploymentData?.deployment?.workflow_name || currentFlow?.name || "";
  const userId = userData?.id || "";
  
  const { data: statusData } = useGetDroqWorkflowStatusQuery(
    {
      workflow_name: workflowName,
      user_id: userId,
      workflow_id: currentFlowId,
      limit: 10,
      since: "5m",
    },
    {
      enabled: !!workflowName && !!userId && !!currentFlowId,
      refetchInterval: openDrawer ? 3000 : false,
    }
  );

  // Auto-open drawer when shouldOpen changes to true
  useEffect(() => {
    if (shouldOpen) {
      setOpenDrawer("deployment");
      closeModal();
    }
  }, [shouldOpen, closeModal]);

  // Close logs window when stop or clean modals are opened
  useEffect(() => {
    if ((showStopModal || showCleanModal) && openDrawer !== null) {
      setOpenDrawer(null);
      setShouldAnimate(true);
    }
  }, [showStopModal, showCleanModal, openDrawer]);

  // Handle click outside runtime drawer to minimize it
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      // Only handle clicks when runtime drawer is open
      if (openDrawer !== "runtime") return;

      const target = event.target as Node;
      
      // Check if click is outside both the drawer and the footer
      const isOutsideDrawer = runtimeDrawerRef.current && !runtimeDrawerRef.current.contains(target);
      const isOutsideFooter = footerRef.current && !footerRef.current.contains(target);
      
      // If click is outside both, close the drawer
      if (isOutsideDrawer && isOutsideFooter) {
        event.stopPropagation();
        setOpenDrawer(null);
        setShouldAnimate(true);
      }
    };

    // Add event listener when runtime drawer is open
    // Use capture phase to catch clicks before they bubble
    if (openDrawer === "runtime") {
      document.addEventListener("click", handleClickOutside, true);
      // Also listen to mousedown as a fallback
      document.addEventListener("mousedown", handleClickOutside, true);
    }

    return () => {
      document.removeEventListener("click", handleClickOutside, true);
      document.removeEventListener("mousedown", handleClickOutside, true);
    };
  }, [openDrawer, setOpenDrawer, setShouldAnimate]);

  // ALWAYS show buttons - let users access logs even if deployment doesn't exist yet
  // Always show both buttons for better UX (users can access logs anytime)
  const workflowStatus = statusData?.workflow_status;
  const showDeploymentButton = true; // Always show deployment logs button
  const showRuntimeButton = true; // Always show runtime logs button
  const showErrorsButton = true; // Always show errors button

  // Get current job status - use cached run_id from state to query specific execution
  const { data: jobStatus } = useGetFlowJobStatus(
    currentFlowId,
    cachedRunIdState, // Use state value so changes trigger query updates
    {
      enabled: !!currentFlowId && !!cachedRunIdState, // Only query if we have a run_id
      refetchInterval: 3000, // Poll every 3s when we have a run_id
    }
  );
  
  // Update cached run_id state when jobStatus changes and persist it
  useEffect(() => {
    if (jobStatus?.run_id && jobStatus.run_id !== cachedRunIdState) {
      setCachedRunIdState(jobStatus.run_id);
      cachedRunIdRef.current = jobStatus.run_id;
      setCachedRunId(jobStatus.run_id);
    }
  }, [jobStatus?.run_id, cachedRunIdState]);
  
  // Use cached run_id from state (synced with sessionStorage) - this is the source of truth
  const currentSessionId = cachedRunIdState || jobStatus?.run_id || null;
  
  // Detect when a new run starts and clear old data immediately
  useEffect(() => {
    if (!currentFlowId) return;
    
    const currentRunId = cachedRunIdState || null;
    
    // Check if run_id changed (new run started)
    const runIdChanged = currentRunId !== null && currentRunId !== previousRunIdRef.current;
    
    if (runIdChanged) {
      console.log("[DroqLogsDrawer] New run detected - clearing old runtime output:", {
        previousRunId: previousRunIdRef.current,
        currentRunId,
      });
      
      // Remove all old query data immediately to prevent showing stale data
      queryClient.removeQueries({ 
        queryKey: ["useGetRuntimeOutput", currentFlowId],
        exact: false
      });
      queryClient.removeQueries({ 
        queryKey: ["useGetWorkflowErrors", currentFlowId],
        exact: false
      });
      queryClient.removeQueries({ 
        queryKey: ["useGetComponentStatuses"],
        exact: false
      });
      
      // Update ref immediately
      previousRunIdRef.current = currentRunId;
      
      console.log("[DroqLogsDrawer] Cleared all old queries, new run_id:", currentRunId);
    } else if (currentRunId === null && previousRunIdRef.current !== null) {
      // Run completed or cleared - remove all cached data
      console.log("[DroqLogsDrawer] Run cleared/completed, removing cached queries");
      queryClient.removeQueries({ 
        queryKey: ["useGetRuntimeOutput", currentFlowId],
        exact: false
      });
      queryClient.removeQueries({ 
        queryKey: ["useGetWorkflowErrors", currentFlowId],
        exact: false
      });
      previousRunIdRef.current = null;
    }
  }, [currentFlowId, cachedRunIdState, queryClient]);
  
  // Get runtime output data (component results from NATS stream)
  // Filter by current session_id to show only messages from the current run
  const shouldFetchRuntimeOutput = openDrawer === "runtime" && !!currentFlowId;
  const {
    data: runtimeOutputData,
    isLoading: isLoadingRuntimeOutput,
    isFetching: isFetchingRuntimeOutput,
    error: runtimeOutputError,
    refetch: refetchRuntimeOutput,
  } = useGetRuntimeOutput(
    currentFlowId,
    currentSessionId, // Filter by current run's session_id
    {
      enabled: shouldFetchRuntimeOutput,
      refetchInterval: shouldFetchRuntimeOutput ? 2000 : false, // Poll every 2s when open (faster to catch last component)
    }
  );

  // Track previous job status to detect completion
  const previousJobStatusRef = useRef<string | null>(null);
  
  // Refetch runtime output when workflow completes to catch last component's output
  useEffect(() => {
    if (!currentFlowId || !currentSessionId) return;
    
    const currentStatus = jobStatus?.status || null;
    const previousStatus = previousJobStatusRef.current;
    
    // Detect when workflow transitions to completed/success state
    const isCompleted = currentStatus === "SUCCESS" || currentStatus === "COMPLETED" || currentStatus === "FAILED";
    const wasRunning = previousStatus && previousStatus !== "SUCCESS" && previousStatus !== "COMPLETED" && previousStatus !== "FAILED";
    
    if (wasRunning && isCompleted) {
      console.log("[DroqLogsDrawer] Workflow completed, refetching runtime output to catch last component:", {
        previousStatus,
        currentStatus,
        currentSessionId,
      });
      
      // Immediately refetch to get the last component's output
      refetchRuntimeOutput();
      
      // Also continue polling for a short time after completion to ensure we catch delayed outputs
      // This handles cases where the last component's data is saved slightly after status changes
      const timeout1 = setTimeout(() => refetchRuntimeOutput(), 2000);
      const timeout2 = setTimeout(() => refetchRuntimeOutput(), 5000);
      
      return () => {
        clearTimeout(timeout1);
        clearTimeout(timeout2);
      };
    }
    
    previousJobStatusRef.current = currentStatus;
  }, [currentFlowId, currentSessionId, jobStatus?.status, refetchRuntimeOutput]);

  // Limit runtime output to most recent 100 items to prevent frontend performance issues
  // Sort by timestamp (newest first) and keep only the latest 100
  // Filter by currentSessionId to ensure we only show data from the current run
  const limitedRuntimeOutput = useMemo(() => {
    if (!runtimeOutputData?.outputs) return null;
    
    // Filter by current session_id to ensure we only show data from the current run
    const filteredOutputs = currentSessionId
      ? runtimeOutputData.outputs.filter(
          (output) => output.session_id === currentSessionId
        )
      : runtimeOutputData.outputs;
    
    const MAX_RUNTIME_LOGS = 100;
    // Sort by timestamp DESCENDING (newest first) to show latest components first
    const sortedOutputs = [...filteredOutputs].sort((a, b) => {
      const timeA = a.timestamp ? new Date(a.timestamp).getTime() : 0;
      const timeB = b.timestamp ? new Date(b.timestamp).getTime() : 0;
      // If timestamps are equal or very close (within 1 second), maintain stable order by component_id
      if (Math.abs(timeA - timeB) < 1000) {
        // For same timestamp, sort by component_id to maintain consistent order
        const idA = a.component_id || "";
        const idB = b.component_id || "";
        return idB.localeCompare(idA); // Reverse for descending order
      }
      return timeB - timeA; // Descending order (newest first) - shows latest components first
    });
    
    // Keep only the first 100 items (newest first)
    const limited = sortedOutputs.slice(0, MAX_RUNTIME_LOGS);
    
    return {
      ...runtimeOutputData,
      outputs: limited,
      count: limited.length,
      totalCount: filteredOutputs.length, // Keep track of total for display (after filtering)
    };
  }, [runtimeOutputData, currentSessionId]);
  
  // Get workflow errors for analysis
  // Always filter by current run_id to avoid showing old errors
  const shouldFetchErrorsDetails = (openDrawer as DrawerType) === "errors" && !!currentFlowId;
  
  // Fetch errors filtered by current run (for both count and details)
  // This ensures we only show errors from the current run, not old ones
  const {
    data: errorsDataFiltered,
    isLoading: isLoadingErrorsFiltered,
    isFetching: isFetchingErrorsFiltered,
  } = useGetWorkflowErrors(
    currentFlowId,
    currentSessionId, // Filter by current run's run_id
    {
      enabled: !!currentFlowId, // Always enabled to get current run's errors
      refetchInterval: shouldFetchErrorsDetails ? 5000 : 10000, // Poll every 5s when open, 10s when closed
    }
  );
  
  // Use filtered data (always filtered by current execution)
  const displayErrorsData = errorsDataFiltered;

  // Get runtime logs for runtime drawer (from running pods/agents) - keep for backward compatibility
  const shouldFetchRuntimeLogs = openDrawer === "runtime" && !!workflowName && !!userId && !!currentFlowId;
  const {
    data: runtimeLogsData,
    isLoading: isLoadingRuntimeLogs,
    isFetching: isFetchingRuntimeLogs,
    error: runtimeLogsError,
  } = useGetDroqRuntimeLogs(
    {
      workflow_name: workflowName,
      user_id: userId,
      limit: 50,
      since: "30m",
    },
    {
      enabled: shouldFetchRuntimeLogs && false, // Disable old logs, focus on output data
      refetchInterval: false,
    }
  );
  
  // Debug logging
  useEffect(() => {
    if (openDrawer === "runtime") {
      console.log("[DroqLogsDrawer] Runtime logs debug:", {
        workflowName,
        userId,
        shouldFetchRuntimeLogs,
        runtimeLogsData,
        isLoadingRuntimeLogs,
        isFetchingRuntimeLogs,
        runtimeLogsError,
        logsCount: runtimeLogsData?.logs ? Object.keys(runtimeLogsData.logs).length : 0,
      });
    }
  }, [openDrawer, workflowName, userId, shouldFetchRuntimeLogs, runtimeLogsData, isLoadingRuntimeLogs, isFetchingRuntimeLogs, runtimeLogsError]);

  // Get logs for deployment drawer
  const deploymentId = deploymentData?.deployment?.id || null;
  const shouldFetchDeploymentLogs = openDrawer === "deployment" && !!deploymentId && !!currentFlowId;
  // Always try workflow logs if drawer is open, even if deploymentId exists (workflow logs show all deployments)
  const shouldFetchWorkflowLogs = openDrawer === "deployment" && !!currentFlowId;
  
  const { data: deploymentLogs, isLoading: isLoadingDeploymentLogs, error: deploymentLogsError, isFetching: isFetchingDeploymentLogs } = useGetDroqDeploymentLogs(
    {
      deployment_id: deploymentId,
      // No 'since' parameter - get all logs for this deployment regardless of time
      limit: 500, // Increased limit to get more logs
    },
    {
      enabled: shouldFetchDeploymentLogs,
      refetchInterval: shouldFetchDeploymentLogs ? 3000 : false,
    }
  );

  // Also try workflow logs (for in-progress deployments without deploymentId yet, or as fallback)
  const { data: workflowLogs, isLoading: isLoadingWorkflowLogs, error: workflowLogsError, isFetching: isFetchingWorkflowLogs } = useGetDroqWorkflowLogs(
    {
      workflow_id: currentFlowId,
      limit: 500,
    },
    {
      enabled: shouldFetchWorkflowLogs,
      refetchInterval: shouldFetchWorkflowLogs ? 3000 : false,
    }
  );

  // Combine logs: prefer deployment logs, but also include workflow logs if they exist
  const logs = useMemo(() => {
    // If we have deployment logs with content, use them
    if (deploymentLogs && Array.isArray(deploymentLogs) && deploymentLogs.length > 0) {
      return deploymentLogs;
    }
    // If we have workflow logs with content, use them
    if (workflowLogs && Array.isArray(workflowLogs) && workflowLogs.length > 0) {
      return workflowLogs;
    }
    // If deploymentLogs is an empty array (loaded but empty), return it
    if (deploymentLogs && Array.isArray(deploymentLogs)) {
      return deploymentLogs;
    }
    // If workflowLogs is an empty array (loaded but empty), return it
    if (workflowLogs && Array.isArray(workflowLogs)) {
      return workflowLogs;
    }
    return [];
  }, [deploymentLogs, workflowLogs]);
  
  // Only show loading if we don't have any data yet
  const isLoadingLogs = (isLoadingDeploymentLogs && deploymentLogs === undefined) || (isLoadingWorkflowLogs && workflowLogs === undefined);
  
  // Debug logging
  useEffect(() => {
    if (openDrawer === "deployment") {
      console.log("[DroqLogsDrawer] Debug:", {
        deploymentId,
        currentFlowId,
        shouldFetchDeploymentLogs,
        shouldFetchWorkflowLogs,
        deploymentLogs: deploymentLogs,
        workflowLogs: workflowLogs,
        deploymentLogsCount: deploymentLogs?.length ?? "undefined",
        workflowLogsCount: workflowLogs?.length ?? "undefined",
        deploymentLogsIsUndefined: deploymentLogs === undefined,
        workflowLogsIsUndefined: workflowLogs === undefined,
        logs: logs,
        logsCount: logs.length,
        isLoadingLogs,
        isLoadingDeploymentLogs,
        isLoadingWorkflowLogs,
        isFetchingDeploymentLogs,
        isFetchingWorkflowLogs,
        deploymentLogsError,
        workflowLogsError,
      });
    }
  }, [openDrawer, deploymentId, currentFlowId, deploymentLogs, workflowLogs, logs, isLoadingLogs, isLoadingDeploymentLogs, isLoadingWorkflowLogs, isFetchingDeploymentLogs, isFetchingWorkflowLogs, deploymentLogsError, workflowLogsError]);

  const handleExpand = (type: DrawerType) => {
    setModalType(type);
    setIsModalOpen(true);
  };

  const handleCloseModal = () => {
    setIsModalOpen(false);
    setModalType(null);
  };

  // Helper to render streamed data in a readable, professional way
  const formatStreamedData = (data: unknown): string => {
    if (data == null) return "";

    // If it's already an object/array, pretty-print it
    if (typeof data === "object") {
      try {
        return JSON.stringify(data, null, 2);
      } catch {
        return String(data);
      }
    }

    // For strings, try to detect and pretty-print JSON
    if (typeof data === "string") {
      const trimmed = data.trim();

      // Heuristic: likely JSON if it starts/ends with {} or []
      const looksLikeJson =
        (trimmed.startsWith("{") && trimmed.endsWith("}")) ||
        (trimmed.startsWith("[") && trimmed.endsWith("]"));

      if (looksLikeJson) {
        try {
          const parsed = JSON.parse(trimmed);
          return JSON.stringify(parsed, null, 2);
        } catch {
          // Fall through to raw string if parsing fails
        }
      }

      return data;
    }

    // Fallback for other primitive types
    return String(data);
  };

  // Always show the component - never hide it

  return (
    <>
      {/* Deployment Drawer */}
      {openDrawer === "deployment" && (
        <div
          className={`fixed bottom-8 right-0 z-[100] bg-background border-t border-l border-r border-border ${
            shouldAnimate ? "animate-in slide-in-from-bottom duration-300" : ""
          } ${
            sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem]" : "left-0"
          }`}
          style={{
            transition: "left 0.2s ease-linear",
          }}
        >
          <div className="flex flex-col h-[50vh] max-h-[600px]">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-muted/50">
              <div className="flex items-center gap-2">
                {/* <ForwardedIconComponent name="Terminal" className="h-4 w-4" />
                <h3 className="font-semibold text-sm">Deployment Logs</h3> */}
                {/* <DrawerTabs
                  openDrawer={openDrawer}
                  setOpenDrawer={setOpenDrawer}
                /> */}
                {/* {(workflowStatus?.state === "BUILDING" || workflowStatus?.state === "DEPLOYING") && (
                  <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
                )} */}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleExpand("deployment")}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Expand deployment logs"
                >
                  <ForwardedIconComponent name="Maximize2" className="h-4 w-4" />
                </button>
                <button
                  onClick={() => { 
                    setOpenDrawer(null)
                    setShouldAnimate(true);
                  }}
                  className="flex items-center justify-center w-6 h-6 rounded-md hover:bg-accent transition-colors"
                  aria-label="Close deployment logs"
                >
                  <ForwardedIconComponent name="X" className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Logs Content - Scrollable */}
            <div className="flex-1 overflow-y-auto px-4 py-3 space-y-2">
              {isLoadingLogs && (!deploymentLogs && !workflowLogs) ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Loader2" className="h-8 w-8 mb-2 animate-spin opacity-50" />
                  <p className="text-sm">Loading deployment logs...</p>
                </div>
              ) : logs.length > 0 ? (
                logs.map((log: any) => (
                  <div
                    key={log.id}
                    className={`bg-secondary/50 rounded-md p-2 font-mono text-xs border-l-2 ${
                      log.log_level === "ERROR"
                        ? "border-l-destructive"
                        : log.log_level === "WARNING"
                        ? "border-l-yellow-500"
                        : "border-l-blue-500"
                    }`}
                  >
                    <div className="flex items-center gap-2 mb-1">
                      <span className={`text-xs font-semibold ${
                        log.log_level === "ERROR"
                          ? "text-destructive"
                          : log.log_level === "WARNING"
                          ? "text-yellow-600 dark:text-yellow-500"
                          : "text-blue-600 dark:text-blue-500"
                      }`}>
                        [{log.log_level}]
                      </span>
                      <span className="text-xs text-muted-foreground">{log.stage}</span>
                      <span className="text-xs text-muted-foreground ml-auto">
                        {new Date(log.timestamp).toLocaleTimeString()}
                      </span>
                    </div>
                    <div className="text-xs">{log.message}</div>
                    {log.details && Object.keys(log.details).length > 0 && (
                      <div className="mt-1 text-xs opacity-75 font-mono bg-black/10 p-1 rounded">
                        <pre className="whitespace-pre-wrap">
                          {JSON.stringify(log.details, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                ))
              ) : (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="FileText" className="h-8 w-8 mb-2 opacity-50" />
                  <p className="text-sm">No deployment logs found</p>
                  <p className="text-xs mt-2 opacity-75">
                    {!deploymentId && !currentFlowId ? "Waiting for deployment..." : 
                     !deploymentId ? "Deployment in progress, logs will appear soon..." :
                     !shouldFetchDeploymentLogs ? "Deployment ID not available yet..." :
                     "Checking for logs..."}
                  </p>
                  {(deploymentLogsError || workflowLogsError) && (
                    <div className="text-xs mt-2 text-destructive space-y-1">
                      <p>Error loading logs:</p>
                      <p>{deploymentLogsError?.message || workflowLogsError?.message}</p>
                      {deploymentLogsError && <p>Deployment logs error: {JSON.stringify(deploymentLogsError)}</p>}
                      {workflowLogsError && <p>Workflow logs error: {JSON.stringify(workflowLogsError)}</p>}
                    </div>
                  )}
                  <div className="text-xs mt-4 p-2 bg-muted rounded">
                    <p>Debug info:</p>
                    <p>Deployment ID: {deploymentId || "None"}</p>
                    <p>Flow ID: {currentFlowId || "None"}</p>
                    <p>Should fetch deployment: {String(shouldFetchDeploymentLogs)}</p>
                    <p>Should fetch workflow: {String(shouldFetchWorkflowLogs)}</p>
                    <p>Deployment logs: {deploymentLogs === undefined ? "undefined" : `${deploymentLogs?.length || 0} items`}</p>
                    <p>Workflow logs: {workflowLogs === undefined ? "undefined" : `${workflowLogs?.length || 0} items`}</p>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Runtime Drawer */}
      {openDrawer === "runtime" && (
        <div
          ref={runtimeDrawerRef}
          className={`fixed bottom-8 right-0 z-[100] bg-background border-t border-l border-r border-border ${
            shouldAnimate ? "animate-in slide-in-from-bottom duration-300" : ""
          } ${
            sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem]" : "left-0"
          }`}
          style={{
            transition: "left 0.2s ease-linear",
          }}
        >
          <div className="flex flex-col h-[50vh] max-h-[600px]">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-2 border-b border-border bg-muted/50">
              <div className="flex items-center gap-3 flex-1 min-w-0">
                {/* Run Status and Stats */}
                {jobStatus && currentSessionId && (
                  <div className="flex items-center gap-3 text-xs">
                    {/* Status Badge */}
                    {jobStatus.status && (
                      <div className={`flex items-center gap-1.5 px-2 py-1 rounded-md font-medium ${
                        jobStatus.status === "COMPLETED" 
                          ? "bg-green-500/20 text-green-600 dark:text-green-400"
                          : jobStatus.status === "FAILED"
                          ? "bg-red-500/20 text-red-600 dark:text-red-400"
                          : jobStatus.status === "RUNNING"
                          ? "bg-blue-500/20 text-blue-600 dark:text-blue-400"
                          : jobStatus.status === "PENDING"
                          ? "bg-yellow-500/20 text-yellow-600 dark:text-yellow-400"
                          : "bg-gray-500/20 text-gray-600 dark:text-gray-400"
                      }`}>
                        {jobStatus.status === "RUNNING" && (
                          <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin" />
                        )}
                        {jobStatus.status === "COMPLETED" && (
                          <ForwardedIconComponent name="CheckCircle2" className="h-3 w-3" />
                        )}
                        {jobStatus.status === "FAILED" && (
                          <ForwardedIconComponent name="XCircle" className="h-3 w-3" />
                        )}
                        {jobStatus.status === "CANCELLED" && (
                          <ForwardedIconComponent name="StopCircle" className="h-3 w-3" />
                        )}
                        <span className="capitalize">{jobStatus.status.toLowerCase()}</span>
                      </div>
                    )}
                    
                    {/* Total Execution Time */}
                    {(() => {
                      let totalTime: string | null = null;
                      if (jobStatus.started_at && jobStatus.completed_at) {
                        const start = new Date(jobStatus.started_at).getTime();
                        const end = new Date(jobStatus.completed_at).getTime();
                        const durationMs = end - start;
                        if (durationMs < 1000) {
                          totalTime = `${Math.round(durationMs)}ms`;
                        } else {
                          const seconds = durationMs / 1000;
                          if (seconds < 60) {
                            totalTime = `${seconds.toFixed(2)}s`;
                          } else {
                            const minutes = Math.floor(seconds / 60);
                            const remainingSeconds = seconds % 60;
                            totalTime = `${minutes}m ${remainingSeconds.toFixed(0)}s`;
                          }
                        }
                      } else if (jobStatus.started_at && jobStatus.status === "RUNNING") {
                        // Calculate elapsed time for running jobs
                        const start = new Date(jobStatus.started_at).getTime();
                        const now = Date.now();
                        const durationMs = now - start;
                        if (durationMs < 1000) {
                          totalTime = `${Math.round(durationMs)}ms`;
                        } else {
                          const seconds = durationMs / 1000;
                          if (seconds < 60) {
                            totalTime = `${seconds.toFixed(1)}s`;
                          } else {
                            const minutes = Math.floor(seconds / 60);
                            const remainingSeconds = seconds % 60;
                            totalTime = `${minutes}m ${remainingSeconds.toFixed(0)}s`;
                          }
                        }
                      }
                      
                      return totalTime ? (
                        <div className="flex items-center gap-1.5 text-muted-foreground">
                          <ForwardedIconComponent name="Clock" className="h-3 w-3" />
                          <span className="font-medium">{totalTime}</span>
                        </div>
                      ) : null;
                    })()}
                    
                    {/* Component Count */}
                    {limitedRuntimeOutput && limitedRuntimeOutput.count > 0 && (
                      <div className="flex items-center gap-1.5 text-muted-foreground">
                        <ForwardedIconComponent name="Layers" className="h-3 w-3" />
                        <span>{limitedRuntimeOutput.count} components</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleExpand("runtime")}
                  className="flex items-center justify-center w-6 h-5 rounded-md hover:bg-accent transition-colors"
                  aria-label="Expand runtime logs"
                >
                  <ForwardedIconComponent name="Maximize2" className="h-4 w-4" />
                </button>
                <button
                  onClick={() => {
                    setOpenDrawer(null);
                    setShouldAnimate(true);
                  }}
                  className="flex items-center justify-center w-6 h-5 rounded-md hover:bg-accent transition-colors"
                  aria-label="Close runtime logs"
                >
                  <ForwardedIconComponent name="X" className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Runtime Output Content - Scrollable */}
            <div className="flex-1 overflow-y-auto px-4 py-3 space-y-2">
              {isLoadingRuntimeOutput && !limitedRuntimeOutput ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Loader2" className="h-8 w-8 mb-2 animate-spin opacity-50" />
                  <p className="text-sm">Loading runtime output...</p>
                </div>
              ) : limitedRuntimeOutput && limitedRuntimeOutput.outputs && limitedRuntimeOutput.outputs.length > 0 ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
                      <ForwardedIconComponent name="Database" className="h-4 w-4" />
                      <span>
                        Runtime Output ({limitedRuntimeOutput.count}
                        {limitedRuntimeOutput.totalCount && limitedRuntimeOutput.totalCount > limitedRuntimeOutput.count 
                          ? `/${limitedRuntimeOutput.totalCount}` 
                          : ''} items)
                        {limitedRuntimeOutput.totalCount && limitedRuntimeOutput.totalCount > limitedRuntimeOutput.count && (
                          <span className="text-muted-foreground ml-1">(showing execution order)</span>
                        )}
                      </span>
                      {isFetchingRuntimeOutput && (
                        <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
                      )}
                    </div>
                  </div>
                  
                  {limitedRuntimeOutput.outputs.map((output, idx) => (
                    <CollapsibleRuntimeOutputItem
                      key={output.id || idx}
                      output={output}
                      idx={idx}
                      formatStreamedData={formatStreamedData}
                      setOpenDrawer={setOpenDrawer}
                      setShouldAnimate={setShouldAnimate}
                      setSelectedOutputForAnalysis={setSelectedOutputForAnalysis}
                      setIsAnalysisModalOpen={setIsAnalysisModalOpen}
                    />
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Database" className="h-8 w-8 mb-2 opacity-50" />
                  <p className="text-sm">No runtime output available</p>
                  <p className="text-xs mt-2 opacity-75">
                    {!currentFlowId 
                      ? "Select a workflow to view output" 
                      : !currentSessionId
                      ? "Start a workflow run to see streamed output"
                      : "Runtime output will appear when components execute"}
                  </p>
                  {!currentSessionId && jobStatus && (
                    <p className="text-xs mt-1 opacity-60">
                      Current status: {jobStatus.status || "No active run"}
                    </p>
                  )}
                  {runtimeOutputError && (
                    <div className="text-xs mt-2 text-destructive">
                      Error: {runtimeOutputError instanceof Error ? runtimeOutputError.message : String(runtimeOutputError)}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Footer - VS Code Style */}
      <div
        ref={footerRef}
        className={`fixed bottom-0 z-[30] bg-background border-t border-border dark:bg-background dark:border-border ${
          sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem] right-0" : "left-0 right-0"
        }`}
        style={{
          transition: "left 0.3s ease-in-out, width 0.3s ease-in-out",
        }}
      >
        <div className="flex items-center justify-between h-8">
          {/* Left side - Deployment and Runtime buttons */}
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className={`h-6 px-2 text-xs font-normal hover:bg-muted rounded-none ${
                openDrawer === "deployment" ? "bg-muted text-primary" : "text-muted-foreground"
              }`}
              onClick={() => setOpenDrawer(openDrawer === "deployment" ? null : "deployment")}
            >
              <ForwardedIconComponent
                name="Settings"
                className={`h-3 w-3 ${openDrawer === "deployment" ? "text-primary" : "text-muted-foreground"}`}
              />
              Deployment
            </Button>
            <div className="w-px h-4 bg-border dark:border-zinc-700 mx-1" />
            <Button
              variant="ghost"
              size="sm"
              className={`h-6 px-2 text-xs font-normal hover:bg-muted rounded-none ${
                openDrawer === "runtime" ? "bg-muted text-primary" : "text-muted-foreground"
              }`}
              onClick={() => setOpenDrawer(openDrawer === "runtime" ? null : "runtime")}
            >
              <ForwardedIconComponent
                name="Binary"
                className={`h-3 w-3 ${openDrawer === "runtime" ? "text-primary" : "text-muted-foreground"}`}
              />
              Runtime
            </Button>
            {isFetchingRuntimeOutput && (
              <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
            )}
            <div className="w-px h-4 bg-border dark:border-zinc-700 mx-1" />
            <Button
              variant="ghost"
              size="sm"
              className={`h-6 px-2 text-xs font-normal hover:bg-muted rounded-none ${
                (openDrawer as DrawerType) === "errors" ? "bg-muted text-primary" : "text-muted-foreground"
              }`}
              onClick={() => setOpenDrawer((openDrawer as DrawerType) === "errors" ? null : ("errors" as any))}
            >
              <ForwardedIconComponent
                name="AlertCircle"
                className={`h-3 w-3 ${(openDrawer as DrawerType) === "errors" ? "text-primary" : "text-muted-foreground"}`}
              />
              Errors
              {(() => {
                // Show count from filtered data (only current execution's errors)
                const errorCount = displayErrorsData?.count || 0;
                return errorCount > 0 ? (
                <span className="ml-1 px-1.5 py-0.5 rounded-full bg-destructive/20 text-destructive text-[10px] font-semibold">
                    {errorCount}
                </span>
                ) : null;
              })()}
            </Button>
          </div>

          {/* Right side - Status indicators */}
          <div className="flex items-center gap-2 text-muted-foreground text-xs">
            {(workflowStatus?.state === "BUILDING" || workflowStatus?.state === "DEPLOYING") && (
              <div className="flex items-center gap-1">
                <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
                <span className="text-xs text-primary">{workflowStatus?.state}</span>
              </div>
            )}
            {/* <span className="text-xs">DroqFlow Logs</span> */}
          </div>
        </div>
      </div>

      {/* Expanded Modals */}
      {isModalOpen && modalType === "deployment" && (
        <DeploymentLogsModal
          autoOpen={true}
          onOpenChange={handleCloseModal}
        >
          <div />
        </DeploymentLogsModal>
      )}

      {isModalOpen && modalType === "runtime" && (
        <FlowLogsModal>
          <button style={{ display: "none" }} />
        </FlowLogsModal>
      )}

      {/* Errors Drawer */}
      {(openDrawer as DrawerType) === "errors" && (
        <div
          className={`fixed bottom-8 right-0 z-[100] bg-background border-t border-l border-r border-border ${
            shouldAnimate ? "animate-in slide-in-from-bottom duration-300" : ""
          } ${
            sidebarOpen && sidebarState === "expanded" ? "left-[17.5rem]" : "left-0"
          }`}
          style={{
            transition: "left 0.2s ease-linear",
          }}
        >
          <div className="flex flex-col h-[50vh] max-h-[600px]">
            {/* Header */}
            <div className="flex items-center justify-between px-3 py-1 border-b border-border bg-muted/50">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold">Workflow Errors</span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => handleExpand("errors")}
                  className="flex items-center justify-center w-6 h-5 rounded-md hover:bg-accent transition-colors"
                  aria-label="Expand errors"
                >
                  <ForwardedIconComponent name="Maximize2" className="h-4 w-4" />
                </button>
                <button
                  onClick={() => {
                    setOpenDrawer(null);
                    setShouldAnimate(true);
                  }}
                  className="flex items-center justify-center w-6 h-5 rounded-md hover:bg-accent transition-colors"
                  aria-label="Close errors"
                >
                  <ForwardedIconComponent name="X" className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Errors Content - Scrollable */}
            <div className="flex-1 overflow-y-auto px-4 py-3 space-y-2">
              {isLoadingErrorsFiltered && !displayErrorsData ? (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="Loader2" className="h-8 w-8 mb-2 animate-spin opacity-50" />
                  <p className="text-sm">Loading errors...</p>
                </div>
              ) : displayErrorsData && displayErrorsData.errors && displayErrorsData.errors.length > 0 ? (
                <div className="space-y-3">
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
                      <ForwardedIconComponent name="AlertCircle" className="h-4 w-4 text-destructive" />
                      <span>Errors ({displayErrorsData.count} items)</span>
                      {isFetchingErrorsFiltered && (
                        <ForwardedIconComponent name="Loader2" className="h-3 w-3 animate-spin text-primary" />
                      )}
                    </div>
                  </div>
                  
                  {displayErrorsData.errors.map((error, idx) => (
                    <div
                      key={error.id || idx}
                      className="bg-destructive/10 rounded-md p-3 border-l-2 border-l-destructive space-y-2"
                    >
                      {/* Header */}
                      <div className="flex items-center justify-between text-xs">
                        <div className="flex items-center gap-2">
                          {error.component_name && (
                            <span className="font-semibold text-destructive">
                              Component: {error.component_name}
                              {error.component_type && ` (${error.component_type})`}
                            </span>
                          )}
                          {error.component_id && !error.component_name && (
                            <span className="font-semibold text-destructive">
                              Component: {error.component_id.length > 20 
                                ? `${error.component_id.slice(0, 20)}...` 
                                : error.component_id}
                            </span>
                          )}
                        </div>
                        <span className="text-muted-foreground">
                          {error.created_at ? new Date(error.created_at).toLocaleString() : "Unknown time"}
                        </span>
                      </div>

                      {/* Error Message */}
                      <div className="text-sm text-foreground">
                        <div className="font-semibold mb-1">Error:</div>
                        <div className="bg-background rounded p-2 font-mono text-xs whitespace-pre-wrap break-words">
                          {error.error_message}
                        </div>
                      </div>

                      {/* Metadata */}
                      <div className="text-xs text-muted-foreground space-y-1">
                        {error.error_type && (
                          <div><span className="font-semibold">Type:</span> {error.error_type}</div>
                        )}
                        {error.run_id && (
                          <div><span className="font-semibold">Run ID:</span> {error.run_id}</div>
                        )}
                        {error.stream_topic && (
                          <div><span className="font-semibold">Stream Topic:</span> {error.stream_topic}</div>
                        )}
                        {error.retry_count > 0 && (
                          <div><span className="font-semibold">Retry Count:</span> {error.retry_count}</div>
                        )}
                      </div>

                      {/* Error Details (if available) */}
                      {error.error_details && Object.keys(error.error_details).length > 0 && (
                        <details className="text-xs">
                          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                            View Details
                          </summary>
                          <div className="mt-2 bg-background rounded p-2 font-mono text-xs whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
                            {JSON.stringify(error.error_details, null, 2)}
                          </div>
                        </details>
                      )}

                      {/* Analyse with AI Button */}
                      <div className="flex justify-end mt-2">
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-7 text-xs gap-1.5 text-primary hover:text-primary hover:bg-primary/10"
                          onClick={() => {
                            // Close the errors drawer first
                            setOpenDrawer(null);
                            setShouldAnimate(true);
                            // Pass error with session_id (run_id) to open the analysis modal
                            setSelectedOutputForAnalysis({ session_id: error.run_id });
                            setSelectedErrorForAnalysis(error);
                            setIsAnalysisModalOpen(true);
                          }}
                        >
                          <ForwardedIconComponent name="Sparkles" className="h-3.5 w-3.5" />
                          Analyse with AI
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center h-full text-muted-foreground">
                  <ForwardedIconComponent name="CheckCircle2" className="h-8 w-8 mb-2 opacity-50" />
                  <p className="text-sm">No errors found</p>
                  <p className="text-xs mt-1">Errors will appear here when workflow execution fails</p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Runtime Analysis Modal */}
      {isAnalysisModalOpen && selectedOutputForAnalysis && (
        <RuntimeAnalysisModal
          open={isAnalysisModalOpen}
          setOpen={(open) => {
            setIsAnalysisModalOpen(open);
            if (!open) {
              setSelectedErrorForAnalysis(null);
            }
          }}
          runtimeOutput={selectedOutputForAnalysis}
          workflowName={currentFlow?.name || ""}
          workflowId={currentFlowId || ""}
          autoSelectError={selectedErrorForAnalysis}
        />
      )}
    </>
  );
}

