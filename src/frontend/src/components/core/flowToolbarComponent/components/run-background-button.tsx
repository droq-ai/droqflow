import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import ForwardedIconComponent from "@/components/common/genericIconComponent";
import { Button } from "@/components/ui/button";
import { useRunWorkflowMutation } from "@/controllers/API/queries/flows/use-run-workflow";
import { useCancelJobMutation } from "@/controllers/API/queries/jobs/use-cancel-job";
import { useGetFlowJobStatus } from "@/controllers/API/queries/jobs/use-get-flow-job-status";
import { useBackgroundJobComponentStatus } from "@/hooks/workflows/use-background-job-component-status";
import useAlertStore from "@/stores/alertStore";
import useFlowStore from "@/stores/flowStore";
import { useWorkflowLifecycleStore } from "@/stores/workflowLifecycleStore";
import { getRetryEnabled, getScheduleConfig } from "./retry-toggle-button";

const statusLabel: Record<string, string> = {
  RUNNING: "Running",
  COMPLETED: "Completed",
  FAILED: "Failed",
  PENDING: "Pending",
  CANCELLED: "Cancelled",
};

export default function RunBackgroundButton() {
  const currentFlow = useFlowStore((state) => state.currentFlow);
  const flowId = currentFlow?.id;
  const setErrorData = useAlertStore((state) => state.setErrorData);
  const setSuccessData = useAlertStore((state) => state.setSuccessData);
  const setOpenDrawer = useWorkflowLifecycleStore((state) => state.setOpenDrawer);
  const queryClient = useQueryClient();

  // Cache the run_id when a new run starts - this is the single identifier for the execution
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

  // Track component execution status for background jobs
  useBackgroundJobComponentStatus(flowId ?? null);

  // Use cached run_id - REQUIRED for querying (no time-based filtering)
  const {
    data: jobStatus,
    refetch: refetchStatus,
    isLoading: isLoadingStatus,
  } = useGetFlowJobStatus(flowId ?? null, cachedRunIdRef.current, {
    enabled: !!flowId && !!cachedRunIdRef.current, // Only query if we have a run_id
    refetchInterval: (data) => {
      // Poll every 2 seconds if running or pending, otherwise don't poll
      const shouldPoll = data?.status === "RUNNING" || data?.status === "PENDING";
      return shouldPoll ? 2000 : false;
    },
  });

  // Update cached run_id when jobStatus changes and persist it
  useEffect(() => {
    if (jobStatus?.run_id && jobStatus.run_id !== cachedRunIdRef.current) {
      cachedRunIdRef.current = jobStatus.run_id;
      setCachedRunId(jobStatus.run_id);
    }
  }, [jobStatus?.run_id]);

  const runMutation = useRunWorkflowMutation({
    onSuccess: (data) => {
      // Cache the run_id immediately when a new run starts
      // This ensures we always query for this specific execution, not old ones
      // run_id is REQUIRED - no time-based filtering, only by specific run_id
      if (data.run_id) {
        const previousRunId = cachedRunIdRef.current;
        cachedRunIdRef.current = data.run_id;
        setCachedRunId(data.run_id); // Persist to sessionStorage immediately
        console.log("[RunBackgroundButton] Cached new run_id:", data.run_id, "previous:", previousRunId);
        
        // CRITICAL: Clear all old runtime output queries immediately when new run starts
        // This ensures the drawer shows empty state and then loads new data, not old data
        queryClient.removeQueries({ 
          queryKey: ["useGetRuntimeOutput", flowId],
          exact: false // Remove all queries for this flow (old runIds)
        });
        queryClient.removeQueries({ 
          queryKey: ["useGetWorkflowErrors", flowId],
          exact: false
        });
        queryClient.removeQueries({ 
          queryKey: ["useGetComponentStatuses"],
          exact: false
        });
        console.log("[RunBackgroundButton] Cleared all old runtime output queries for new run_id:", data.run_id);
      }
      
      // Immediately invalidate and refetch status to get the new execution
      // Use a small delay to ensure the backend has created the execution record
      setTimeout(() => {
        // Invalidate the query cache to force a fresh fetch with the new run_id
        refetchStatus();
      }, 500);
    },
    onError: (error: any) => {
      setErrorData({
        title: "Failed to start run",
        list: [error?.message || "Unknown error"],
      });
    },
  });

  const cancelMutation = useCancelJobMutation({
    onSuccess: () => {
      setSuccessData({
        title: "Run stopped",
      });
      refetchStatus();
    },
    onError: (error: any) => {
      setErrorData({
        title: "Failed to stop run",
        list: [error?.message || "Unknown error"],
      });
    },
  });

  const isRunning = jobStatus?.status === "RUNNING";

  const handleRun = () => {
    if (!flowId) return;
    
    // Clear any previous buildInfo/error modal when starting a new run
    const setBuildInfo = useFlowStore.getState().setBuildInfo;
    setBuildInfo(null);
    
    const retryEnabled = getRetryEnabled(flowId);
    
    // Open runtime drawer automatically when run is clicked
    setOpenDrawer("runtime");
    
    runMutation.mutate({
      flow_id: flowId,
      run_in_background: true,
      retry_enabled: retryEnabled,
    });
  };

  const handleStop = () => {
    if (!jobStatus?.run_id) return;
    cancelMutation.mutate({ job_id: jobStatus.run_id }); // run_id is the job_id
  };

  return (
    <div className="flex items-center gap-2">
      {isRunning ? (
        <Button
          variant="ghost"
          size="md"
          onClick={handleStop}
          disabled={cancelMutation.isPending}
          data-testid="run-bg-stop-button"
          className="font-normal"
        >
          <ForwardedIconComponent
            name={cancelMutation.isPending ? "Loader2" : "Square"}
            className={`h-4 w-4 ${cancelMutation.isPending ? "animate-spin" : ""}`}
          />
          <span className="hidden md:block ml-1">Stop</span>
        </Button>
      ) : (
        <Button
          variant="ghost"
          size="md"
          onClick={handleRun}
          disabled={runMutation.isPending || !flowId}
          data-testid="run-bg-start-button"
          className="font-normal"
        >
          <ForwardedIconComponent
            name={runMutation.isPending ? "Loader2" : "Play"}
            className={`h-4 w-4 ${runMutation.isPending ? "animate-spin" : ""}`}
          />
          <span className="hidden md:block ml-1">
            {runMutation.isPending ? "Starting..." : "Run"}
          </span>
        </Button>
      )}

      {jobStatus?.status && jobStatus.status !== "COMPLETED" && jobStatus.status !== "FAILED" && jobStatus.status !== "CANCELLED" && (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <ForwardedIconComponent
            name={jobStatus.status === "RUNNING" ? "Loader2" : "Circle"}
            className={`h-3 w-3 ${jobStatus.status === "RUNNING" ? "animate-spin" : ""}`}
          />
          <span>{statusLabel[jobStatus.status] ?? jobStatus.status}</span>
        </div>
      )}
    </div>
  );
}
