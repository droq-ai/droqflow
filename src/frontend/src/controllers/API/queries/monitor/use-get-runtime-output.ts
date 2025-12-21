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
  execution_time: number | null; // Execution time in seconds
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
 * Uses run_id as the single identifier for the execution.
 */
export function useGetRuntimeOutput(
  flowId: string | null,
  runId: string | null = null,
  options?: {
    enabled?: boolean;
    refetchInterval?: number | false;
  }
) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetRuntimeOutput", flowId, runId],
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
        session_id: runId || "", // Backend still expects session_id parameter, but value is run_id
        limit: "100", // Increased limit to show all component results (backend supports up to 100)
      });

      const response = await api.get<RuntimeOutputResponse>(
        `/api/v1/monitor/runtime-output?${params.toString()}`
      );
      console.log("[useGetRuntimeOutput] run_id:", runId, "flow id:", flowId);
      console.log("[useGetRuntimeOutput] Response:", response.data.outputs.length);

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

