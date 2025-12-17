import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface WorkflowAnalysisRequest {
  workflow_metadata: {
    name: string;
    componentCount: number;
    components: Array<{
      id: string;
      name: string;
      type: string;
      description?: string;
      inputs: Array<{ from: string }>;
      outputs: Array<{ to: string }>;
    }>;
    edges: Array<{
      from: string;
      to: string;
    }>;
  };
  selected_outputs: Array<{
    component_id: string;
    timestamp: string;
    data: any;
    text: string | null;
    formatted_data: string;
  }>;
  errors: Array<{
    component_id: string;
    error_type: string;
    error_message: string;
    error_details: any;
    timestamp: string;
  }>;
  user_query: string;
}

export interface WorkflowAnalysisResponse {
  analysis: string;
}

/**
 * Hook to analyze workflow execution results using OpenAI.
 */
export function useAnalyzeWorkflow() {
  const { mutate } = UseRequestProcessor();

  const analyzeWorkflowFn = async (
    request: WorkflowAnalysisRequest
  ): Promise<WorkflowAnalysisResponse> => {
    const response = await api.post<WorkflowAnalysisResponse>(
      "/api/v1/monitor/analyze",
      request
    );

    return response.data;
  };

  return mutate(["useAnalyzeWorkflow"], analyzeWorkflowFn);
}
