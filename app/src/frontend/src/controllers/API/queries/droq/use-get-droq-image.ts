import type { useQueryFunctionType } from "../../../../types/api";
import { api } from "../../api";
import { UseRequestProcessor } from "../../services/request-processor";
import type { DockerImageMetadata } from "./use-get-droq-images";

interface DroqImageParams {
  image_name: string;
  tag?: string;
}

export interface DockerImageDetails extends DockerImageMetadata {
  exists_locally: boolean;
}

export const useGetDroqImageQuery: useQueryFunctionType<
  DroqImageParams,
  DockerImageDetails
> = ({ image_name, tag = "latest" }, options) => {
  const { query } = UseRequestProcessor();

  const getImageFn = async (): Promise<DockerImageDetails> => {
    const queryParams = new URLSearchParams();
    if (tag) {
      queryParams.append("tag", tag);
    }

    const url = `/api/v1/droq/images/${image_name}${queryParams.toString() ? `?${queryParams.toString()}` : ""}`;
    const response = await api.get<DockerImageDetails>(url);

    return response.data;
  };

  const queryResult = query(
    ["useGetDroqImageQuery", image_name, tag],
    getImageFn,
    {
      enabled: !!image_name,
      refetchOnWindowFocus: false,
      ...options,
    },
  );

  return queryResult;
};

