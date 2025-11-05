import type { useQueryFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";

export interface DockerImageMetadata {
  name: string;
  tag: string;
  digest: string | null;
  size: number | null;
  last_pulled: string | null;
  agent_type: "source" | "compute" | "sink" | "operator" | null;
  agent_name: string | null;
  dockerfile_path: string | null;
  full_name: string;
}

interface DroqImagesParams {
  agent_type?: "source" | "compute" | "sink" | "operator";
  include_existence_check?: boolean;
}

export const useGetDroqImagesQuery: useQueryFunctionType<
  DroqImagesParams | undefined,
  DockerImageMetadata[]
> = (params, options) => {
  const { query } = UseRequestProcessor();

  const getImagesFn = async (): Promise<DockerImageMetadata[]> => {
    const queryParams = new URLSearchParams();
    
    if (params?.agent_type) {
      queryParams.append("agent_type", params.agent_type);
    }
    
    if (params?.include_existence_check !== undefined) {
      queryParams.append("include_existence_check", params.include_existence_check.toString());
    }

    const url = `/api/v1/droq/images${queryParams.toString() ? `?${queryParams.toString()}` : ""}`;
    const response = await api.get<DockerImageMetadata[]>(url);

    return response.data;
  };

  const queryResult = query(
    ["useGetDroqImagesQuery", params?.agent_type, params?.include_existence_check],
    getImagesFn,
    {
      refetchOnWindowFocus: false,
      ...options,
    },
  );

  return queryResult;
};

