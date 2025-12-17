import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface ComponentStatus {
  component_id: string;
  component_name: string | null;
  component_type: string | null;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
}

export interface ComponentStatusesResponse {
  execution_id: string;
  run_id: string;
  components: ComponentStatus[];
}

/**
 * Hook to fetch component execution statuses for a workflow execution.
 * This provides real-time component-level status from the Celery worker.
 */
export function useGetComponentStatuses(
  executionId: string | null,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false | ((data: ComponentStatusesResponse | undefined) => number | false);
  }
) {
  const { query } = UseRequestProcessor();

  // Transform the refetchInterval function to work with React Query's Query object
  let refetchInterval: number | false | ((query: any) => number | false | undefined) | undefined;
  if (options?.refetchInterval) {
    const intervalOption = options.refetchInterval;
    if (typeof intervalOption === "function") {
      refetchInterval = (query: any) => {
        const data = query.state?.data as ComponentStatusesResponse | undefined;
        return intervalOption(data);
      };
    } else {
      refetchInterval = intervalOption;
    }
  }

  const isEnabled = (options?.enabled !== false) && !!executionId;
  
  return query(
    ["useGetComponentStatuses", executionId],
    async (): Promise<ComponentStatusesResponse> => {
      if (!executionId) {
        return {
          execution_id: "",
          run_id: "",
          components: [],
        };
      }

      console.log(`[useGetComponentStatuses] Fetching component statuses for execution: ${executionId}`);
      const response = await api.get<ComponentStatusesResponse>(
        `/api/v1/component-status/${executionId}/components`
      );
      
      console.log(`[useGetComponentStatuses] Received component statuses:`, {
        executionId,
        componentCount: response.data.components.length,
        statuses: response.data.components.map(c => `${c.component_id}: ${c.status}`).slice(0, 5),
      });

      return response.data;
    },
    {
      enabled: isEnabled,
      refetchInterval: refetchInterval as any,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
      staleTime: 0, // Always fetch fresh data
      gcTime: 0, // Don't cache at all
    }
  );
}
