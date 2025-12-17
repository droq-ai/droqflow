import type { useMutationFunctionType } from "@/types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface RunWorkflowRequest {
  flow_id: string;
  payload?: Record<string, unknown>;
  run_in_background?: boolean;
  retry_enabled?: boolean;
}

export interface RunWorkflowResponse {
  run_id: string;
  flow_id: string;
  session_id?: string | null;
  outputs?: unknown;
  job_id?: string; // For background jobs
  status?: string; // For background jobs
  status_url?: string; // For background jobs
  cancel_url?: string; // For background jobs
  message?: string; // For background jobs
}

export const useRunWorkflowMutation: useMutationFunctionType<
  undefined,
  RunWorkflowRequest,
  RunWorkflowResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const runWorkflowFn = async (
    request: RunWorkflowRequest,
  ): Promise<RunWorkflowResponse> => {
    const body = request.payload ?? {};

    // run_in_background and retry_enabled are query params on the endpoint
    const params = new URLSearchParams();
    if (request.run_in_background) {
      params.append("run_in_background", "true");
    }
    if (request.retry_enabled) {
      params.append("retry_enabled", "true");
    }

    const response = await api.post<RunWorkflowResponse>(
      `/api/v1/run/${request.flow_id}${params.toString() ? `?${params.toString()}` : ""}`,
      body,
    );
    return response.data;
  };

  return mutate(["useRunWorkflowMutation"], runWorkflowFn, {
    ...options,
  });
};
