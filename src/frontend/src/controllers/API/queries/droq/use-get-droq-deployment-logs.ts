import { keepPreviousData } from "@tanstack/react-query";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DroqDeploymentLog {
  id: string;
  log_level: "INFO" | "WARNING" | "ERROR" | "DEBUG";
  stage: string;
  message: string;
  details?: Record<string, any>;
  timestamp: string;
}

interface GetDroqDeploymentLogsParams {
  deployment_id: string | null;
  since?: string;
  limit?: number;
  level?: "INFO" | "WARNING" | "ERROR" | "DEBUG";
  stage?: string;
}

/**
 * Hook to fetch deployment logs for a specific deployment
 */
export function useGetDroqDeploymentLogs(
  params: GetDroqDeploymentLogsParams,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetDroqDeploymentLogs", params.deployment_id, params.since, params.limit, params.level, params.stage],
    async (): Promise<DroqDeploymentLog[]> => {
      if (!params.deployment_id) {
        return [];
      }

      const queryParams = new URLSearchParams();
      if (params.since) queryParams.append("since", params.since);
      if (params.limit) queryParams.append("limit", params.limit.toString());
      if (params.level) queryParams.append("level", params.level);
      if (params.stage) queryParams.append("stage", params.stage);

      const response = await api.get<DroqDeploymentLog[]>(
        `/api/v1/droq/deployments/${params.deployment_id}/logs?${queryParams.toString()}`
      );

      return response.data;
    },
    {
      placeholderData: keepPreviousData,
      enabled: options?.enabled !== false && !!params.deployment_id,
      refetchInterval: options?.refetchInterval,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
    }
  );
}

