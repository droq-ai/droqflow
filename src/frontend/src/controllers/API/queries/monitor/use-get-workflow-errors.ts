import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface WorkflowError {
  id: string;
  flow_id: string;
  run_id: string;
  execution_id: string | null;
  component_id: string | null;
  component_name: string | null;
  component_type: string | null;
  stream_topic: string | null;
  error_message: string;
  error_type: string | null;
  error_details: Record<string, unknown> | null;
  retry_count: number;
  created_at: string;
}

export interface WorkflowErrorsResponse {
  flow_id: string;
  run_id: string | null;
  execution_id: string | null;
  errors: WorkflowError[];
  count: number;
}

/**
 * Hook to fetch workflow execution errors for analysis.
 */
export function useGetWorkflowErrors(
  flowId: string | null,
  runId: string | null = null,
  executionId: string | null = null,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetWorkflowErrors", flowId, runId, executionId],
    async (): Promise<WorkflowErrorsResponse> => {
      if (!flowId) {
        return {
          flow_id: "",
          run_id: null,
          execution_id: null,
          errors: [],
          count: 0,
        };
      }

      const params = new URLSearchParams({
        flow_id: flowId,
        limit: "100",
      });

      if (runId) {
        params.append("run_id", runId);
      }
      
      if (executionId) {
        params.append("execution_id", executionId);
      }

      const response = await api.get<WorkflowErrorsResponse>(
        `/api/v1/monitor/errors?${params.toString()}`
      );

      return response.data;
    },
    {
      enabled: (options?.enabled !== false) && !!flowId,
      refetchInterval: options?.refetchInterval,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
    }
  );
}
