import { keepPreviousData } from "@tanstack/react-query";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DroqWorkflowLog {
  id: string;
  deployment_id: string;
  log_level: "INFO" | "WARNING" | "ERROR" | "DEBUG";
  stage: string;
  message: string;
  details?: Record<string, any>;
  timestamp: string;
}

interface GetDroqWorkflowLogsParams {
  workflow_id: string | null;
  since?: string;
  limit?: number;
  level?: "INFO" | "WARNING" | "ERROR" | "DEBUG";
  stage?: string;
}

/**
 * Hook to fetch deployment logs for a workflow across all deployments
 */
export function useGetDroqWorkflowLogs(
  params: GetDroqWorkflowLogsParams,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetDroqWorkflowLogs", params.workflow_id, params.since, params.limit, params.level, params.stage],
    async (): Promise<DroqWorkflowLog[]> => {
      if (!params.workflow_id) {
        return [];
      }

      const queryParams = new URLSearchParams();
      if (params.since) queryParams.append("since", params.since);
      if (params.limit) queryParams.append("limit", params.limit.toString());
      if (params.level) queryParams.append("level", params.level);
      if (params.stage) queryParams.append("stage", params.stage);

      const response = await api.get<DroqWorkflowLog[]>(
        `/api/v1/droq/workflows/${params.workflow_id}/logs?${queryParams.toString()}`
      );

      return response.data;
    },
    {
      placeholderData: keepPreviousData,
      enabled: options?.enabled !== false && !!params.workflow_id,
      refetchInterval: options?.refetchInterval,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
    }
  );
}

