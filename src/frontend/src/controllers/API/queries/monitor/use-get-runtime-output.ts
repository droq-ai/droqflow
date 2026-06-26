import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface RuntimeOutputItem {
  id: string;
  session_id: string;
  text: string | null;
  files: string[] | null;
  data: any | null;
  sender: string | null;
  sender_name: string | null;
  timestamp: string | null;
  category: string | null;
  component_id: string | null;
}

export interface RuntimeOutputResponse {
  flow_id: string;
  session_id: string | null;
  outputs: RuntimeOutputItem[];
  count: number;
}

/**
 * Hook to fetch runtime output data from workflow executions.
 * This shows the actual output data (published on NATS stream) from components.
 */
export function useGetRuntimeOutput(
  flowId: string | null,
  sessionId: string | null = null,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetRuntimeOutput", flowId, sessionId],
    async (): Promise<RuntimeOutputResponse> => {
      if (!flowId) {
        return {
          flow_id: "",
          session_id: null,
          outputs: [],
          count: 0,
        };
      }

      const params = new URLSearchParams({
        flow_id: flowId,
        limit: sessionId ? "15" : "10", // Higher limit when fetching all runs (for analysis modal)
      });

      if (sessionId) {
        params.append("session_id", sessionId);
      }
      
      // Note: execution_id can be added later if needed for more precise filtering

      const response = await api.get<RuntimeOutputResponse>(
        `/api/v1/monitor/runtime-output?${params.toString()}`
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

