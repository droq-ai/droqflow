import type { useMutationFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface StartDroqWorkflowRequest {
  workflow_name: string;
  user_id: string;
}

export interface StartDroqWorkflowResponse {
  message: string;
  status: string;
  namespace?: string;
  scaled_deployments?: string[];
  failed?: Array<{ deployment: string; error: string }>;
  verified?: boolean;
  verification_time?: number;
}

export const useStartDroqWorkflowMutation: useMutationFunctionType<
  undefined,
  StartDroqWorkflowRequest,
  StartDroqWorkflowResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const startWorkflowFn = async (
    request: StartDroqWorkflowRequest,
  ): Promise<StartDroqWorkflowResponse> => {
    const params = new URLSearchParams({
      user_id: request.user_id,
    });

    const response = await api.post<StartDroqWorkflowResponse>(
      `/api/v1/droq/workflows/${request.workflow_name}/start?${params.toString()}`,
    );

    return response.data;
  };

  return mutate(
    ["useStartDroqWorkflowMutation"],
    startWorkflowFn,
    {
      ...options,
    },
  );
};

