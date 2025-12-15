import type { useMutationFunctionType } from "@/types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface RunWorkflowRequest {
  flow_id: string;
  payload?: Record<string, unknown>;
}

export interface RunWorkflowResponse {
  run_id: string;
  flow_id: string;
  session_id?: string | null;
  outputs?: unknown;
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
    const response = await api.post<RunWorkflowResponse>(
      `/api/v1/run/${request.flow_id}`,
      body,
    );
    return response.data;
  };

  return mutate(["useRunWorkflowMutation"], runWorkflowFn, {
    ...options,
  });
};
