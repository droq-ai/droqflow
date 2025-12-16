import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface FlowJobStatusResponse {
  job_id: string | null;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED" | null;
  run_id: string | null;
  progress: number;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
}

/**
 * Hook to fetch the most recent workflow job status for a flow.
 */
export function useGetFlowJobStatus(
  flowId: string | null,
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
    ["useGetFlowJobStatus", flowId],
    async (): Promise<FlowJobStatusResponse> => {
      if (!flowId) {
        return {
          job_id: null,
          status: null,
          run_id: null,
          progress: 0.0,
          started_at: null,
          completed_at: null,
          error_message: null,
        };
      }

      const response = await api.get<FlowJobStatusResponse>(
        `/api/v1/flows/${flowId}/job-status`
      );

      return response.data;
    },
    {
      enabled: (options?.enabled !== false) && !!flowId,
      refetchInterval: refetchInterval as any,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
      // Don't use stale data - always fetch fresh when enabled
      staleTime: 0,
    }
  );
}
