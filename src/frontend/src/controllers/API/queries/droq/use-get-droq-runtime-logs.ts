import { keepPreviousData } from "@tanstack/react-query";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DroqRuntimeLogEntry {
  timestamp: string;
  line: string;
  pod: string;
  container: string;
}

export interface DroqRuntimeLogsResponse {
  workflow_name: string;
  user_id: string;
  namespace: string;
  logs: Record<string, Record<string, DroqRuntimeLogEntry[]>>; // agent_name -> container_name -> logs[]
}

interface GetDroqRuntimeLogsParams {
  workflow_name: string;
  user_id: string;
  limit?: number;
  since?: string;
  agent_name?: string;
  container?: string;
}

/**
 * Hook to fetch runtime logs from running pods/agents in a deployed workflow.
 * This is distinct from deployment logs - these are logs from the actual running workflow.
 */
export function useGetDroqRuntimeLogs(
  params: GetDroqRuntimeLogsParams,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetDroqRuntimeLogs", params.workflow_name, params.user_id, params.limit, params.since, params.agent_name, params.container],
    async (): Promise<DroqRuntimeLogsResponse> => {
      if (!params.workflow_name || !params.user_id) {
        return {
          workflow_name: params.workflow_name || "",
          user_id: params.user_id || "",
          namespace: "",
          logs: {},
        };
      }

      const queryParams = new URLSearchParams({
        user_id: params.user_id,
        limit: (params.limit || 50).toString(),
        since: params.since || "30m",
      });
      
      if (params.agent_name) queryParams.append("agent_name", params.agent_name);
      if (params.container) queryParams.append("container", params.container);

      const response = await api.get<DroqRuntimeLogsResponse>(
        `/api/v1/droq/workflows/${params.workflow_name}/runtime-logs?${queryParams.toString()}`
      );

      return response.data;
    },
    {
      placeholderData: keepPreviousData,
      enabled: options?.enabled !== false && !!params.workflow_name && !!params.user_id,
      refetchInterval: options?.refetchInterval,
      refetchOnWindowFocus: false,
      refetchOnMount: true,
    }
  );
}
