import type { useMutationFunctionType } from "@/types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface CancelJobRequest {
  job_id: string;
}

export interface CancelJobResponse {
  job_id: string;
  status: string;
  message: string;
}

export const useCancelJobMutation: useMutationFunctionType<
  undefined,
  CancelJobRequest,
  CancelJobResponse
> = (options) => {
  const { mutate } = UseRequestProcessor();

  const cancelJobFn = async (
    request: CancelJobRequest,
  ): Promise<CancelJobResponse> => {
    const response = await api.post<CancelJobResponse>(
      `/api/v1/jobs/${request.job_id}/cancel`,
    );
    return response.data;
  };

  return mutate(["useCancelJobMutation"], cancelJobFn, {
    ...options,
  });
};
