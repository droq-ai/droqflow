import type { useMutationFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface StopDroqWorkflowRequest {
  workflow_name: string;
  user_id: string;
  cleanup?: boolean; // If true, completely clean up deployment (default: true)
}

export interface StopDroqWorkflowResponse {
  message: string;
  status: string;
  namespace?: string;
  cleanup?: {
    namespace?: { namespace: string; status: string };
    artifacts?: { status: string };
    logs?: { status: string; count?: number };
    database?: { status: string };
  };
  // Legacy fields (for cleanup=false)
  scaled_down?: string[];
  failed?: string[];
  verified?: boolean;
  verification_time?: number;
}

export const useStopDroqWorkflowMutation: useMutationFunctionType<
  undefined,
  StopDroqWorkflowRequest,
  StopDroqWorkflowResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const stopWorkflowFn = async (
    request: StopDroqWorkflowRequest,
  ): Promise<StopDroqWorkflowResponse> => {
    const params = new URLSearchParams({
      user_id: request.user_id,
    });
    
    // Add cleanup parameter (defaults to true if not specified)
    if (request.cleanup !== undefined) {
      params.append("cleanup", request.cleanup.toString());
    } else {
      params.append("cleanup", "true"); // Default to cleanup=true
    }

    const response = await api.post<StopDroqWorkflowResponse>(
      `/api/v1/droq/workflows/${request.workflow_name}/stop?${params.toString()}`,
    );

    return response.data;
  };

  return mutate(
    ["useStopDroqWorkflowMutation"],
    stopWorkflowFn,
    {
      ...options,
    },
  );
};

