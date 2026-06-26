import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";
import type { FlowJobStatusResponse } from "./use-get-flow-job-status";

/**
 * Hook to fetch the latest workflow job status for a flow.
 * This is used on the project/flow list page to show the status of each workflow.
 * Returns the most recent execution status for the flow.
 */
export function useGetLatestFlowJobStatus(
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
    ["useGetLatestFlowJobStatus", flowId],
    async (): Promise<FlowJobStatusResponse> => {
      if (!flowId) {
        return {
          run_id: null,
          status: null,
          progress: 0.0,
          started_at: null,
          completed_at: null,
          error_message: null,
        };
      }

      const response = await api.get<FlowJobStatusResponse>(
        `/api/v1/flows/${flowId}/job-status/latest`
      );

      return response.data;
    },
    {
      enabled: (options?.enabled !== false) && !!flowId,
      refetchInterval: refetchInterval as any,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
      staleTime: 0,
    }
  );
}
