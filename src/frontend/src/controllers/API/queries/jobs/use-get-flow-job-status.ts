import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface FlowJobStatusResponse {
  run_id: string | null;  // Primary identifier (same as Celery job ID)
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED" | null;
  progress: number;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
}

/**
 * Hook to fetch workflow job status for a flow.
 * runId is REQUIRED - queries that specific execution by run_id.
 * This ensures we always query for the current run, not old executions.
 * The run_id should be cached when a new run starts.
 */
export function useGetFlowJobStatus(
  flowId: string | null,
  runId: string | null,  // REQUIRED - must be provided (cached when run starts)
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false | ((data: FlowJobStatusResponse | undefined) => number | false);
  }
) {
  const { query } = UseRequestProcessor();

  // Transform the refetchInterval function to work with React Query's Query object
  let refetchInterval: number | false | ((query: any) => number | false | undefined) | undefined;
  if (options?.refetchInterval) {
    const intervalOption = options.refetchInterval;
    if (typeof intervalOption === "function") {
      refetchInterval = (query: any) => {
        const data = query.state?.data as FlowJobStatusResponse | undefined;
        return intervalOption(data);
      };
    } else {
      refetchInterval = intervalOption;
    }
  }

  return query(
    ["useGetFlowJobStatus", flowId, runId],
    async (): Promise<FlowJobStatusResponse> => {
      if (!flowId || !runId) {
        // If runId is not provided, return null - don't query
        // This prevents querying old executions
        return {
          run_id: null,
          status: null,
          progress: 0.0,
          started_at: null,
          completed_at: null,
          error_message: null,
        };
      }

      // Always query by specific run_id - this is the single identifier for the execution
      // run_id is REQUIRED - no time-based filtering, only by specific run_id
      const response = await api.get<FlowJobStatusResponse>(
        `/api/v1/flows/${flowId}/job-status?run_id=${runId}`
      );

      return response.data;
    },
    {
      enabled: (options?.enabled !== false) && !!flowId && !!runId, // Require both flowId and runId
      refetchInterval: refetchInterval as any,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
      // Don't use stale data - always fetch fresh when enabled
      staleTime: 0,
    }
  );
}
