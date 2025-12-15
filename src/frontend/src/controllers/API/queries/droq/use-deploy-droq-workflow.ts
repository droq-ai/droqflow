import type { useMutationFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DeployDroqWorkflowRequest {
  flow_id: string;
  workflow_version?: string;
}

export interface DeployDroqWorkflowResponse {
  deployment_id: string;
  status: string;
  workflow_status: {
    workflow_name: string;
    user_id: string;
    state: string;
    progress: number;
    current_stage: string;
    errors: Array<{
      stage: string;
      error_type: string;
      message: string;
      details: Record<string, unknown>;
      timestamp: string;
    }>;
    warnings: string[];
    namespace?: string;
    deployment_info?: Record<string, unknown>;
  };
  message: string;
}

export const useDeployDroqWorkflowMutation: useMutationFunctionType<
  undefined,
  DeployDroqWorkflowRequest,
  DeployDroqWorkflowResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const deployWorkflowFn = async (
    request: DeployDroqWorkflowRequest,
  ): Promise<DeployDroqWorkflowResponse> => {
    // Don't send flow_id in body - it's already in the path
    const response = await api.post<DeployDroqWorkflowResponse>(
      `/api/v1/droq/deploy/${request.flow_id}`,
      {
        workflow_version: request.workflow_version || "1.0.0",
        environment: "local",
        // yaml_content is optional - backend will auto-convert if missing
        // flow_id is in path parameter, not in body
      },
    );

    return response.data;
  };

  return mutate(
    ["useDeployDroqWorkflowMutation"],
    deployWorkflowFn,
    {
      ...options,
    },
  );
};

