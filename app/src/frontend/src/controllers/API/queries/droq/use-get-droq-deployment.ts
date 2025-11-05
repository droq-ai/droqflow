import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DroqDeploymentInfo {
  id: string;
  workflow_id: string;
  workflow_name: string;
  namespace: string;
  status: string;
  deployment_metadata?: Record<string, unknown>;
  metadata?: Record<string, unknown>; // Alias for backward compatibility
  created_at: string;
  updated_at: string;
}

export interface GetDroqDeploymentResponse {
  deployment?: DroqDeploymentInfo;
  exists: boolean;
}

/**
 * Hook to check if a workflow is already deployed
 */
export function useGetDroqDeploymentByWorkflow(workflowId: string | null) {
  const { query } = UseRequestProcessor();

  return query(
    ["useGetDroqDeploymentByWorkflow", workflowId],
    async (): Promise<GetDroqDeploymentResponse> => {
      if (!workflowId) {
        return { exists: false };
      }

      try {
        // List deployments and filter by workflow_id
        const response = await api.get<{
          deployments: DroqDeploymentInfo[];
          total: number;
        }>("/api/v1/droq/deployments");

        const deployment = response.data.deployments.find(
          (d) => d.workflow_id === workflowId,
        );

        if (deployment) {
          return { deployment, exists: true };
        }

        return { exists: false };
      } catch (error: any) {
        // If 404 or other error, workflow is not deployed
        if (error?.response?.status === 404) {
          return { exists: false };
        }
        // For other errors, return exists: false but log the error
        console.warn("Error checking deployment status:", error);
        return { exists: false };
      }
    },
    {
      enabled: !!workflowId,
      refetchInterval: false,
      refetchOnMount: true, // Always refetch on mount/refresh
      refetchOnWindowFocus: true, // Refetch when window regains focus
      staleTime: 0, // Always consider data stale to ensure fresh fetch
    },
  );
}

