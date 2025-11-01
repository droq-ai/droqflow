import { keepPreviousData } from "@tanstack/react-query";
import type { useQueryFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DroqAgentHealth {
  status: "healthy" | "unhealthy" | "unknown";
  pods: Array<{
    name: string;
    phase: string;
    ready: boolean;
    ready_containers: number;
    total_containers: number;
    restarts: number;
    age_seconds: number;
  }>;
}

export interface DroqAgentLog {
  timestamp: string;
  line: string;
  pod: string;
  container: string;
  agent_name?: string;
}

export interface DroqAgentInfo {
  health: DroqAgentHealth;
  logs: Record<string, DroqAgentLog[]>; // container name -> logs
}

export interface DroqWorkflowStatusResponse {
  workflow_name: string;
  user_id: string;
  agents: Record<string, DroqAgentInfo>;
}

interface DroqWorkflowStatusParams {
  workflow_name: string;
  user_id: string;
  limit?: number;
  since?: string;
}

export const useGetDroqWorkflowStatusQuery: useQueryFunctionType<
  DroqWorkflowStatusParams,
  DroqWorkflowStatusResponse
> = ({ workflow_name, user_id, limit = 20, since = "30m" }, options) => {
  const { query } = UseRequestProcessor();

  const getWorkflowStatusFn = async (): Promise<DroqWorkflowStatusResponse> => {
    if (!workflow_name || !user_id) {
      return {
        workflow_name: workflow_name || "",
        user_id: user_id || "",
        agents: {},
      };
    }

    const params = new URLSearchParams({
      user_id,
      limit: limit.toString(),
      since,
    });

    const response = await api.get<DroqWorkflowStatusResponse>(
      `/api/v1/droq/workflows/${workflow_name}/status?${params.toString()}`,
    );

    return response.data;
  };

  const queryResult = query(
    ["useGetDroqWorkflowStatusQuery", workflow_name, user_id, limit, since],
    getWorkflowStatusFn,
    {
      placeholderData: keepPreviousData,
      refetchOnWindowFocus: false,
      // Use refetchInterval from options if provided, otherwise default to false
      // The parent component will pass refetchInterval based on isStreaming state
      ...options,
    },
  );

  return queryResult;
};

