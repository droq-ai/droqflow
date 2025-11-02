import { useUpdateNodeInternals } from "@xyflow/react";
import { cloneDeep, debounce } from "lodash";
import { useCallback, useMemo, useRef } from "react";
import { DEBOUNCE_FIELD_LIST } from "@/constants/constants";
import { usePostTemplateValue } from "@/controllers/API/queries/nodes/use-post-template-value";
import { track } from "@/customization/utils/analytics";
import useAlertStore from "@/stores/alertStore";
import useFlowStore from "@/stores/flowStore";
import useFlowsManagerStore from "@/stores/flowsManagerStore";
import type { APIClassType, InputFieldType } from "@/types/api";
import type { AllNodeType } from "@/types/flow";
import { mutateTemplate } from "../helpers/mutate-template";
import { getOutputsFromRules, getOutputsForDroqType, getInputsFromCount, getComputeInputsFromCount } from "@/utils/droqToLangflowAdapter";

const DEBOUNCE_TIME_1_SECOND = 1000;

export type handleOnNewValueType = (
  changes: Partial<InputFieldType>,
  options?: {
    skipSnapshot?: boolean;
    setNodeClass?: (node: APIClassType) => void;
  },
) => void;

const useHandleOnNewValue = ({
  node,
  nodeId,
  name,
  setNode: setNodeExternal,
}: {
  node: APIClassType;
  nodeId: string;
  name: string;
  setNode?: (
    id: string,
    update: AllNodeType | ((oldState: AllNodeType) => AllNodeType),
  ) => void;
}) => {
  const takeSnapshot = useFlowsManagerStore((state) => state.takeSnapshot);
  const setNode = setNodeExternal ?? useFlowStore((state) => state.setNode);
  const updateNodeInternals = useUpdateNodeInternals();
  const setErrorData = useAlertStore((state) => state.setErrorData);

  // Memoize the postTemplateValue hook to prevent unnecessary re-renders
  const postTemplateValue = usePostTemplateValue(
    useMemo(
      () => ({
        parameterId: name,
        nodeId,
        node,
        tool_mode: node.tool_mode ?? false,
      }),
      [name, nodeId, node, node.tool_mode],
    ),
  );

  // Memoize the node update function
  const updateNodeState = useCallback(
    (newNode: APIClassType) => {
      setNode(
        nodeId,
        (oldNode) => {
          const newData = cloneDeep(oldNode.data);
          newData.node = newNode;
          return {
            ...oldNode,
            data: newData,
          };
        },
        true,
        () => {
          updateNodeInternals(nodeId);
        },
      );
    },
    [nodeId, setNode, updateNodeInternals],
  );

  const debouncedMutateRef = useRef<any>(null);

  const handleOnNewValue: handleOnNewValueType = useCallback(
    async (changes, options?) => {
      const newNode = cloneDeep(node);
      const template = newNode.template;

      // Debounced tracking
      track("Component Edited", { nodeId });

      if (nodeId.toLowerCase().includes("astra") && name === "database_name") {
        track("Database Selected", { nodeId, databaseName: changes.value });
      }

      if (!template) {
        setErrorData({ title: "Template not found in the component" });
        return;
      }

      const parameter = template[name];

      if (!parameter) {
        setErrorData({ title: "Parameter not found in the template" });
        return;
      }

      const shouldDebounce = DEBOUNCE_FIELD_LIST.includes(
        parameter?._input_type,
      );

      if (!options?.skipSnapshot) takeSnapshot();

      Object.entries(changes).forEach(([key, value]) => {
        if (value !== undefined) parameter[key] = value;
      });

      // For Split Stream: Regenerate outputs dynamically when rules change
      // Check by field name 'rules' (specific to Split Stream component)
      const isSplitStream = name === 'rules' || 
                            node.display_name === 'Split Stream' || 
                            node.type?.toLowerCase().includes('split') ||
                            node.base_classes?.some((cls: string) => cls.toLowerCase().includes('split'));
      
      if (isSplitStream && name === 'rules') {
        try {
          const newRulesValue = changes.value !== undefined ? changes.value : parameter.value;
          console.log('🔄 Rules changed, regenerating outputs. New rules value:', newRulesValue);
          
          const newOutputs = getOutputsFromRules(newRulesValue);
          console.log('📊 Generated outputs:', newOutputs);
          
          // Always regenerate outputs based on current rules
          if (newOutputs && newOutputs.length > 0) {
            // Set new outputs directly - this will create N outputs for N rules
            newNode.outputs = newOutputs;
            console.log(`✅ Regenerated ${newOutputs.length} outputs from ${newOutputs.length} rules for Split Stream node`);
          } else {
            // If rules are empty or invalid, use default outputs
            const defaultOutputs = getOutputsForDroqType('split');
            newNode.outputs = defaultOutputs;
            console.log(`⚠️ No valid rules found, using ${defaultOutputs.length} default outputs`);
          }
          
          // Update node internals immediately to refresh handle positions
          // The outputs will be saved when updateNodeState(newNode) is called at the end
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to regenerate outputs from rules:', e);
        }
      }

      // For Stream Source: Toggle between docker_image and dockerfile_path based on use_docker_image
      const isStreamSource = name === 'use_docker_image' ||
                             node.display_name === 'Stream Source' || 
                             node.type?.toLowerCase().includes('stream-source');
      
      if (isStreamSource && name === 'use_docker_image') {
        try {
          const useDockerImage = changes.value !== undefined ? changes.value : parameter.value;
          console.log('🔄 Use docker image changed, updating docker_image and dockerfile_path visibility. Use docker image:', useDockerImage);
          
          // Update docker_image visibility
          if (newNode.template.docker_image) {
            newNode.template.docker_image.show = useDockerImage;
          }
          
          // Update dockerfile_path visibility
          if (newNode.template.dockerfile_path) {
            newNode.template.dockerfile_path.show = !useDockerImage;
          }
          
          console.log(`✅ Updated field visibility: docker_image=${useDockerImage}, dockerfile_path=${!useDockerImage}`);
          
          // Update node internals to refresh UI
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to update docker image toggle:', e);
        }
      }

      // For Stream Source: Toggle API mode fields (URL vs cURL)
      const isStreamSourceApiMode = (name === 'api_mode' &&
                                     (node.display_name === 'Stream Source' || 
                                      node.type?.toLowerCase().includes('stream-source')));
      
      if (isStreamSourceApiMode) {
        try {
          const selectedMode = changes.value !== undefined ? changes.value : (parameter.value || 'URL');
          console.log('🔄 API mode changed for source node:', selectedMode);
          
          const isUrlMode = selectedMode === 'URL';
          const isCurlMode = selectedMode === 'cURL';
          
          // Update api_url visibility and requirement
          if (newNode.template.api_url) {
            newNode.template.api_url.show = isUrlMode;
            newNode.template.api_url.required = isUrlMode;
          }
          
          // Update method visibility
          if (newNode.template.method) {
            newNode.template.method.show = isUrlMode;
          }
          
          // Update curl_command visibility and requirement
          if (newNode.template.curl_command) {
            newNode.template.curl_command.show = isCurlMode;
            newNode.template.curl_command.required = isCurlMode;
          }
          
          console.log(`✅ Updated API mode fields: URL mode=${isUrlMode}, cURL mode=${isCurlMode}`);
          
          // Update node internals to refresh UI
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to update API mode:', e);
        }
      }

      // For Stream Source: Add dynamic fields based on selected docker_image
      const isStreamSourceDockerImage = (name === 'docker_image' &&
                                         (node.display_name === 'Stream Source' || 
                                          node.type?.toLowerCase().includes('stream-source')));
      
      if (isStreamSourceDockerImage) {
        try {
          const selectedImage = changes.value !== undefined ? changes.value : (parameter.value || '');
          console.log('🔄 Docker image selected for source node:', selectedImage);
          
          // Remove old dynamic fields from previous image selection
          const fieldsToRemove = ['api_mode', 'api_url', 'method', 'curl_command', 'headers', 'api_key', 'database_url', 'sql_query'];
          fieldsToRemove.forEach(field => {
            if (newNode.template[field]) {
              delete newNode.template[field];
            }
          });
          
          // Add fields based on selected image
          if (selectedImage === 'droq/source-node-api' || selectedImage.includes('source-node-api')) {
            // Add API mode selector - check existing node config first
            const nodeConfig = (node.config as any) || {};
            const currentMode = nodeConfig.api_mode || (nodeConfig.curl_command ? 'cURL' : 'URL');
            newNode.template.api_mode = {
              display_name: 'API Mode',
              name: 'api_mode',
              type: 'str',
              value: currentMode,
              required: true,
              list: false,
              show: true,
              readonly: false,
              options: ['URL', 'cURL'],
              info: 'Select how to make the API call: URL (enter URL and HTTP method) or cURL (enter full curl command)',
            };
            
            // URL mode fields
            const isUrlMode = currentMode === 'URL';
            newNode.template.api_url = {
              display_name: 'API URL',
              name: 'api_url',
              type: 'str',
              value: nodeConfig.api_url || nodeConfig.url || '',
              required: isUrlMode,
              list: false,
              show: isUrlMode,
              readonly: false,
              info: 'The API endpoint URL to call (e.g., https://api.example.com/data)',
            };
            
            newNode.template.method = {
              display_name: 'HTTP Method',
              name: 'method',
              type: 'str',
              value: nodeConfig.method || 'GET',
              required: false,
              list: false,
              show: isUrlMode,
              readonly: false,
              options: ['GET', 'POST', 'PATCH', 'PUT', 'DELETE'],
              info: 'HTTP method for the API call',
            };
            
            // cURL mode field
            const isCurlMode = currentMode === 'cURL';
            newNode.template.curl_command = {
              display_name: 'cURL Command',
              name: 'curl_command',
              type: 'str',
              value: nodeConfig.curl_command || '',
              required: isCurlMode,
              list: false,
              show: isCurlMode,
              readonly: false,
              multiline: true,
              info: 'Full curl command to execute (e.g., curl -X GET https://api.example.com/data -H "Authorization: Bearer token")',
            };
            
            // Common fields (shown in both modes)
            newNode.template.headers = {
              display_name: 'Headers',
              name: 'headers',
              type: 'str',
              value: nodeConfig.headers || '',
              required: false,
              list: false,
              show: true,
              readonly: false,
              multiline: true,
              info: 'Optional HTTP headers as JSON object (e.g., {"Authorization": "Bearer token", "Content-Type": "application/json"})',
            };
            
            newNode.template.api_key = {
              display_name: 'API Key',
              name: 'api_key',
              type: 'str',
              value: nodeConfig.api_key || '',
              required: false,
              list: false,
              show: true,
              readonly: false,
              load_from_db: false, // This will enable variable picker in InputGlobalComponent
              info: 'Optional API key for authentication. Use the globe icon to select a global variable for secure storage.',
            };
            
            console.log('✅ Added API-specific fields for source-node-api');
          } else if (selectedImage === 'droq/source-node-db' || selectedImage.includes('source-node-db')) {
            // Add Database-specific fields
            newNode.template.database_url = {
              display_name: 'Database URL',
              name: 'database_url',
              type: 'str',
              value: '',
              required: true,
              list: false,
              show: true,
              readonly: false,
              load_from_db: false, // This will enable variable picker in InputGlobalComponent
              info: 'Database connection string (e.g., postgresql://user:password@host:5432/dbname). Use the globe icon to select a global variable for secure storage.',
            };
            
            newNode.template.sql_query = {
              display_name: 'SQL Query',
              name: 'sql_query',
              type: 'str',
              value: '',
              required: true,
              list: false,
              show: true,
              readonly: false,
              multiline: true,
              info: 'SQL query to execute on the database (e.g., SELECT * FROM table WHERE condition)',
            };
            
            console.log('✅ Added database-specific fields for source-node-db');
          }
          
          // Update node internals to refresh UI with new fields
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to add dynamic fields for docker image:', e);
        }
      }

      // For Compute: Toggle between docker_image and source_code based on use_source_code
      const isCompute = name === 'use_source_code' ||
                        node.display_name === 'Compute' || 
                        node.type?.toLowerCase().includes('compute');
      
      if (isCompute && name === 'use_source_code') {
        try {
          const useSourceCode = changes.value !== undefined ? changes.value : parameter.value;
          console.log('🔄 Use source code changed, updating docker_image and source_code visibility. Use source code:', useSourceCode);
          
          // Update docker_image visibility and required state
          if (newNode.template.docker_image) {
            newNode.template.docker_image.show = !useSourceCode;
            newNode.template.docker_image.required = !useSourceCode;
          }
          
          // Update source_code visibility and required state
          if (newNode.template.source_code) {
            newNode.template.source_code.show = useSourceCode;
            newNode.template.source_code.required = useSourceCode;
          }
          
          console.log(`✅ Updated field visibility: docker_image=${!useSourceCode}, source_code=${useSourceCode}`);
          
          // Update node internals to refresh UI
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to update source code toggle:', e);
        }
      }

      // For Merge Stream: Regenerate input fields dynamically when input_count changes
      const isMergeStream = name === 'input_count' || 
                            node.display_name === 'Merge Stream' || 
                            node.type?.toLowerCase().includes('merge') ||
                            node.base_classes?.some((cls: string) => cls.toLowerCase().includes('merge'));
      
      if (isMergeStream && name === 'input_count') {
        try {
          const newInputCount = changes.value !== undefined ? changes.value : parameter.value;
          console.log('🔄 Input count changed, regenerating input fields. New count:', newInputCount);
          
          const newInputFields = getInputsFromCount(newInputCount);
          console.log('📊 Generated input fields:', Object.keys(newInputFields));
          
          // Update template with new input fields
          // First, remove old input fields (input1, input2, etc.)
          Object.keys(newNode.template).forEach((key) => {
            if (key.startsWith('input') && key !== 'input_count') {
              delete newNode.template[key];
            }
          });
          
          // Add new input fields based on count
          Object.entries(newInputFields).forEach(([key, field]) => {
            newNode.template[key] = field;
          });
          
          console.log(`✅ Regenerated ${Object.keys(newInputFields).length} input fields for Merge Stream node`);
          
          // Update node internals immediately to refresh input handle positions
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to regenerate input fields from count:', e);
        }
      }

      // For Compute: Handle input_count changes
      const isComputeInputCount = name === 'input_count' &&
                                  (node.display_name === 'Compute' || 
                                   node.type?.toLowerCase().includes('compute'));
      
      if (isComputeInputCount) {
        try {
          const newInputCount = changes.value !== undefined ? changes.value : parameter.value;
          console.log('🔄 Input count changed for compute, regenerating input fields. New count:', newInputCount);
          
          const newInputFields = getComputeInputsFromCount(newInputCount);
          console.log('📊 Generated compute input fields:', Object.keys(newInputFields));
          
          // Update template with new input fields
          // First, remove old input fields (input, input1, input2, etc.)
          Object.keys(newNode.template).forEach((key) => {
            if ((key.startsWith('input') || key === 'input') && key !== 'input_count') {
              delete newNode.template[key];
            }
          });
          
          // Add new input fields based on count
          Object.entries(newInputFields).forEach(([key, field]) => {
            newNode.template[key] = field;
          });
          
          console.log(`✅ Regenerated ${Object.keys(newInputFields).length} input fields for Compute node`);
          
          // Update node internals immediately to refresh input handle positions
          setTimeout(() => {
            updateNodeInternals(nodeId);
          }, 100);
        } catch (e) {
          console.error('❌ Failed to regenerate compute input fields from count:', e);
        }
      }

      const shouldUpdate = parameter.real_time_refresh;

      const setNodeClass = (newNodeClass: APIClassType) => {
        options?.setNodeClass?.(newNodeClass);
        updateNodeState(newNodeClass);
      };

      if (shouldUpdate && changes.value !== undefined) {
        if (!debouncedMutateRef.current) {
          debouncedMutateRef.current = debounce(
            async (
              value,
              node,
              setNodeClassFn,
              postTemplateFn,
              setErrorDataFn,
            ) => {
              await mutateTemplate(
                value,
                nodeId,
                node,
                setNodeClassFn,
                postTemplateFn,
                setErrorDataFn,
              );
            },
            shouldDebounce ? DEBOUNCE_TIME_1_SECOND : 0,
          );
        }
        debouncedMutateRef.current(
          changes.value,
          newNode,
          setNodeClass,
          postTemplateValue,
          setErrorData,
        );
      }

      updateNodeState(newNode);
    },
    [
      node,
      nodeId,
      name,
      takeSnapshot,
      postTemplateValue,
      setErrorData,
      updateNodeState,
    ],
  );

  return { handleOnNewValue };
};

export default useHandleOnNewValue;
