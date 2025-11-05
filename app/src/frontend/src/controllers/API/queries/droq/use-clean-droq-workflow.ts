import type { useMutationFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface CleanDroqWorkflowRequest {
  workflow_name: string;
  user_id: string;
}

export interface CleanDroqWorkflowResponse {
  message: string;
  status: string;
  namespace: string;
  deployment_id: string;
  cleanup: {
    stop?: { namespace: string; scaled_deployments: string[]; pods_terminated: boolean; status: string };
    namespace?: { namespace: string; status: string };
    artifacts?: { status: string; database?: string; filesystem?: string; error?: string };
    logs?: { status: string; count?: number; error?: string };
    database?: { status: string; deployment_record?: string; error?: string };
    kubernetes?: { status: string; error?: string };
  };
}

export const useCleanDroqWorkflowMutation: useMutationFunctionType<
  undefined,
  CleanDroqWorkflowRequest,
  CleanDroqWorkflowResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const cleanWorkflowFn = async (
    request: CleanDroqWorkflowRequest,
  ): Promise<CleanDroqWorkflowResponse> => {
    const params = new URLSearchParams({
      user_id: request.user_id,
    });

    const response = await api.post<CleanDroqWorkflowResponse>(
      `/api/v1/droq/workflows/${request.workflow_name}/clean?${params.toString()}`,
    );

    return response.data;
  };

  return mutate(
    ["useCleanDroqWorkflowMutation"],
    cleanWorkflowFn,
    {
      ...options,
    },
  );
};

