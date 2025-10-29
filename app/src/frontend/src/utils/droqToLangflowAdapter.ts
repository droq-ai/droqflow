import { DroqWorkflow, DroqNode, DroqNodeType } from '../types/droq';
import type { APIDataType, APIClassType, APITemplateType, OutputFieldType } from '../types/api';

/**
 * Converts Droq workflow data to Langflow API format
 * Enhances existing Langflow components with Droq-specific properties
 */
export function convertDroqToLangflowAPI(workflow: DroqWorkflow, existingTypes?: APIDataType): APIDataType {
  const apiData: APIDataType = {};
  
  // Debug: Log available categories
  if (existingTypes) {
    console.log('Available categories:', Object.keys(existingTypes));
  }
  
  try {
    // Create minimal components for each unique node type
    const uniqueTypes = new Set(workflow.nodes.map(node => node.type));
    
    uniqueTypes.forEach(nodeType => {
      const category = getCategoryForDroqType(nodeType);
      const existingCategory = existingTypes?.[category];
      
      console.log(`Processing ${nodeType} -> category: ${category}, exists: ${!!existingCategory}`);
      
      if (!existingCategory) {
        console.warn(`Category ${category} not found in existing types. Available:`, Object.keys(existingTypes || {}));
        return;
      }
      
      const componentName = getComponentNameForDroqType(nodeType);
      
      // Create a minimal component based on existing ones
      const existingComponent = Object.values(existingCategory)[0];
      if (!existingComponent) {
        console.warn(`No existing components found in ${category} category`);
        return;
      }
      
      // Create minimal Droq component
      const minimalComponent = {
        ...existingComponent,
        name: componentName,
        display_name: componentName,
        description: `Droq ${nodeType} component`,
        type: componentName,
        id: componentName,
        template: createMinimalTemplate(nodeType),
        outputs: getOutputsForDroqType(nodeType),
        input_types: getInputTypesForDroqType(nodeType),
        output_types: getOutputTypesForDroqType(nodeType),
      };
      
      // Initialize the category with existing components if not already done
      if (!apiData[category]) {
        apiData[category] = { ...existingCategory };
      }
      
      // Add the minimal Droq component
      apiData[category][componentName] = minimalComponent;
      console.log(`Added minimal ${componentName} to category ${category}`);
    });
    
    return apiData;
  } catch (error) {
    console.error('Error converting Droq workflow to Langflow API:', error);
    return apiData;
  }
}

/**
 * Creates a comprehensive template for Droq node types based on flow.yml
 */
function createMinimalTemplate(nodeType: DroqNodeType): APITemplateType {
  const baseTemplate: APITemplateType = {
    name: {
      display_name: 'Name',
      name: 'name',
      type: 'str',
      value: '',
      required: true,
      list: false,
      show: true,
      readonly: false,
    },
    description: {
      display_name: 'Description',
      name: 'description',
      type: 'str',
      value: `Droq ${nodeType} component`,
      required: false,
      list: false,
      show: true,
      readonly: false,
    },
  };

  // Add type-specific parameters based on flow.yml
  switch (nodeType) {
    case 'condition':
      return {
        ...baseTemplate,
        input: {
          display_name: 'Input Stream',
          name: 'input',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'Input stream topic/name for this condition node',
        },
        expression: {
          display_name: 'Expression',
          name: 'expression',
          type: 'str',
          value: 'value > 50.0',
          required: true,
          list: false,
          show: true,
          readonly: false,
          multiline: true,
          info: 'CEL expression to evaluate for conditional branching',
        },
        true_target: {
          display_name: 'True Target',
          name: 'true_target',
          type: 'str',
          value: 'true_branch_node',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Target node name when condition is true (e.g., agent_modulo)',
        },
        false_target: {
          display_name: 'False Target',
          name: 'false_target',
          type: 'str',
          value: 'false_branch_node',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Target node name when condition is false (e.g., agent_divide)',
        },
        expression_language: {
          display_name: 'Expression Language',
          name: 'expression_language',
          type: 'str',
          value: 'CEL',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Expression language used for evaluation (CEL, JavaScript, etc.)',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/operator-condition:v1',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the condition operator',
        },
      };

    case 'stream-source':
      return {
        ...baseTemplate,
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for this source',
        },
        generator: {
          display_name: 'Generator',
          name: 'generator',
          type: 'str',
          value: 'random_integer',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Type of data generator (random_integer, random_float, etc.)',
        },
        range: {
          display_name: 'Range',
          name: 'range',
          type: 'list',
          value: [1, 50],
          required: true,
          list: true,
          show: true,
          readonly: false,
          info: 'Range for generated values [min, max]',
        },
        interval_ms: {
          display_name: 'Interval (ms)',
          name: 'interval_ms',
          type: 'int',
          value: 1000,
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Interval between generated values in milliseconds',
        },
        encryption: {
          display_name: 'Encryption',
          name: 'encryption',
          type: 'bool',
          value: false,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Enable encryption for this source',
        },
        locality: {
          display_name: 'Locality',
          name: 'locality',
          type: 'str',
          value: 'local',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Locality of the source (local, remote)',
        },
        remote_endpoint: {
          display_name: 'Remote Endpoint',
          name: 'remote_endpoint',
          type: 'str',
          value: '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Remote endpoint URL for remote sources',
        },
      };

    case 'compute':
      return {
        ...baseTemplate,
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'List of input stream topics/names',
        },
        operation: {
          display_name: 'Operation',
          name: 'operation',
          type: 'str',
          value: 'sum',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Operation to perform (sum, multiply, divide, modulo, etc.)',
        },
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for this compute agent',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-compute:v1',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the compute agent',
        },
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'dict',
          value: {},
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Additional parameters for the operation',
        },
      };

    case 'merge':
      return {
        ...baseTemplate,
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'List of input stream topics/names to merge',
        },
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for merged data',
        },
        strategy: {
          display_name: 'Merge Strategy',
          name: 'strategy',
          type: 'str',
          value: 'wait_all',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Merge strategy (wait_all, wait_any, etc.)',
        },
        merge_strategy: {
          display_name: 'Merge Strategy',
          name: 'merge_strategy',
          type: 'str',
          value: 'wait_all',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Merge strategy configuration',
        },
        timeout_ms: {
          display_name: 'Timeout (ms)',
          name: 'timeout_ms',
          type: 'int',
          value: 5000,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Timeout for merge operation in milliseconds',
        },
        combine_method: {
          display_name: 'Combine Method',
          name: 'combine_method',
          type: 'str',
          value: 'object',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Method to combine inputs (object, array, etc.)',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-merge:v1',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the merge operator',
        },
      };

    case 'split':
      return {
        ...baseTemplate,
        input: {
          display_name: 'Input Stream',
          name: 'input',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'Input stream topic/name for this split node',
        },
        broadcast_mode: {
          display_name: 'Broadcast Mode',
          name: 'broadcast_mode',
          type: 'bool',
          value: true,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Send to all matching targets (true) or first match only (false)',
        },
        rules: {
          display_name: 'Rules',
          name: 'rules',
          type: 'list',
          value: [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          info: 'List of routing rules with conditions and targets',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-split:v1',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the split operator',
        },
      };

    case 'stream-sink':
      return {
        ...baseTemplate,
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'List of input stream topics/names to consume',
        },
        output_format: {
          display_name: 'Output Format',
          name: 'output_format',
          type: 'str',
          value: 'json',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Output format (json, csv, prometheus, etc.)',
        },
        log_level: {
          display_name: 'Log Level',
          name: 'log_level',
          type: 'str',
          value: 'info',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Log level for sink operations',
        },
        encryption: {
          display_name: 'Encryption',
          name: 'encryption',
          type: 'bool',
          value: false,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Enable encryption for this sink',
        },
        locality: {
          display_name: 'Locality',
          name: 'locality',
          type: 'str',
          value: 'local',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Locality of the sink (local, remote)',
        },
        remote_endpoint: {
          display_name: 'Remote Endpoint',
          name: 'remote_endpoint',
          type: 'str',
          value: '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Remote endpoint URL for remote sinks',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/sink-console:v1',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the sink',
        },
      };

    default:
      return baseTemplate;
  }
}

/**
 * Gets the component name to use in existing Langflow categories
 */
function getComponentNameForDroqType(droqType: DroqNodeType): string {
  const componentMap: Record<DroqNodeType, string> = {
    'stream-source': 'StreamSource',
    'compute': 'ComputeAgent', 
    'condition': 'Condition',
    'merge': 'Merge',
    'split': 'Split',
    'stream-sink': 'StreamSink',
  };
  
  return componentMap[droqType] || 'DroqNode';
}

/**
 * Gets the category for Droq node types
 */
function getCategoryForDroqType(droqType: DroqNodeType): string {
  const categoryMap: Record<DroqNodeType, string> = {
    'stream-source': 'data',
    'compute': 'agents',
    'condition': 'logic',
    'merge': 'processing',
    'split': 'processing',
    'stream-sink': 'data',
  };
  
  return categoryMap[droqType] || 'agents';
}

/**
 * Gets input types for Droq node types
 */
function getInputTypesForDroqType(droqType: DroqNodeType): string[] {
  return ['Data'];
}

/**
 * Gets output types for Droq node types
 */
function getOutputTypesForDroqType(droqType: DroqNodeType): string[] {
  return ['Data'];
}

/**
 * Gets outputs for Droq node types
 */
function getOutputsForDroqType(droqType: DroqNodeType): OutputFieldType[] {
  const outputMap: Record<DroqNodeType, OutputFieldType[]> = {
    'stream-source': [
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output',
        display_name: 'Output',
      },
    ],
    'compute': [
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output',
        display_name: 'Output',
      },
    ],
    'condition': [
      {
        types: ['Data'],
        selected: 'Data',
        name: 'true_output',
        display_name: 'True Output',
      },
      {
        types: ['Data'],
        selected: 'Data',
        name: 'false_output',
        display_name: 'False Output',
      },
    ],
    'merge': [
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output',
        display_name: 'Output',
      },
    ],
    'split': [
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output1',
        display_name: 'Output 1',
      },
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output2',
        display_name: 'Output 2',
      },
    ],
    'stream-sink': [],
  };
  
  return outputMap[droqType] || [];
}

/**
 * Creates a component based on existing similar components in the category
 */
function createComponentFromExisting(node: DroqNode, existingCategory: Record<string, APIClassType>, componentName: string): APIClassType {
  // Find a similar existing component to use as a base
  const existingComponent = Object.values(existingCategory)[0];
  
  if (!existingComponent) {
    throw new Error(`No existing components found in category to base ${componentName} on`);
  }
  
  // Create a new component based on the existing one
  return {
    ...existingComponent,
    name: componentName,
    display_name: componentName,
    description: `Droq ${node.type} component`,
    type: componentName,
    id: componentName,
    template: createDroqTemplate(node),
    outputs: getOutputsForDroqType(node.type),
    input_types: getInputTypesForDroqType(node.type),
    output_types: getOutputTypesForDroqType(node.type),
  };
}

/**
 * Enhances an existing component with Droq-specific properties
 */
function enhanceComponentWithDroqProperties(component: APIClassType, node: DroqNode): APIClassType {
  try {
    const droqTemplate = createDroqTemplate(node);
    
    return {
      ...component,
      template: {
        ...component.template,
        ...droqTemplate,
      },
      outputs: getOutputsForDroqType(node.type),
      input_types: getInputTypesForDroqType(node.type),
      output_types: getOutputTypesForDroqType(node.type),
    };
  } catch (error) {
    console.error(`Error enhancing component for ${node.type}:`, error);
    return component; // Return original component if enhancement fails
  }
}

/**
 * Gets appropriate icon for Droq node type using Langflow's icon system
 */
function getIconForDroqType(droqType: DroqNodeType): string {
  const iconMap: Record<DroqNodeType, string> = {
    'stream-source': 'Database', // Use existing Langflow icons
    'compute': 'Cpu', 
    'condition': 'GitBranch',
    'merge': 'GitMerge',
    'split': 'GitBranch',
    'stream-sink': 'Database',
  };
  
  return iconMap[droqType] || 'ToyBrick';
}



/**
 * Creates a comprehensive template for Droq nodes with all properties
 */
function createDroqTemplate(node: DroqNode): APITemplateType {
  const baseTemplate: APITemplateType = {
    name: {
      display_name: 'Name',
      name: 'name',
      type: 'str',
      value: node.name,
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Name of the Droq node',
    },
    description: {
      display_name: 'Description',
      name: 'description',
      type: 'str',
      value: node.config?.description || '',
      required: false,
      list: false,
      show: true,
      readonly: false,
      info: 'Description of what this node does',
    },
    did: {
      display_name: 'DID',
      name: 'did',
      type: 'str',
      value: node.did,
      required: true,
      list: false,
      show: true,
      readonly: true,
      info: 'Unique Droq identifier for this component',
    },
    droq_type: {
      display_name: 'Droq Type',
      name: 'droq_type',
      type: 'str',
      value: node.type,
      required: true,
      list: false,
      show: true,
      readonly: true,
      info: 'The type of Droq node (stream-source, compute, condition, etc.)',
    },
  };

  // Add type-specific properties
  switch (node.type) {
    case 'stream-source':
      return {
        ...baseTemplate,
        generator: {
          display_name: 'Generator Type',
          name: 'generator',
          type: 'str',
          value: node.config?.generator || 'random_integer',
          options: ['random_integer', 'random_float', 'counter', 'file_reader'],
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Type of data generator for the stream source',
        },
        range: {
          display_name: 'Range',
          name: 'range',
          type: 'list',
          value: node.config?.range || [1, 100],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Range of values to generate (min, max)',
        },
        interval_ms: {
          display_name: 'Interval (ms)',
          name: 'interval_ms',
          type: 'int',
          value: node.config?.interval_ms || 1000,
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Interval between data generation in milliseconds',
        },
        encryption: {
          display_name: 'Encryption',
          name: 'encryption',
          type: 'bool',
          value: node.config?.encryption || false,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Whether to encrypt the data stream',
        },
        locality: {
          display_name: 'Locality',
          name: 'locality',
          type: 'str',
          value: node.config?.locality || 'local',
          options: ['local', 'remote'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Whether the source runs locally or remotely',
        },
        remote_endpoint: {
          display_name: 'Remote Endpoint',
          name: 'remote_endpoint',
          type: 'str',
          value: node.config?.remote_endpoint || '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Remote endpoint URL for remote sources',
        },
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: node.output || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for this source',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: node.source_code || { path: './agents/source', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the agent',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
      };

    case 'compute':
      return {
        ...baseTemplate,
        operation: {
          display_name: 'Operation',
          name: 'operation',
          type: 'str',
          value: node.operation || 'sum',
          options: ['sum', 'multiply', 'divide', 'modulo', 'average', 'max', 'min'],
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Mathematical operation to perform on input data',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: node.config?.docker_image || '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Docker image for the compute agent',
        },
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'dict',
          value: node.config?.parameters || {},
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Additional parameters for the compute operation (e.g., divisor for modulo)',
        },
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: node.inputs || [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          info: 'Array of input stream topics/names for this compute node',
        },
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: node.output || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for this compute node',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './agents/compute', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the agent',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
        // Input handle for compute - inherits from input streams
        input: {
          display_name: 'Input',
          name: 'input',
          type: 'str',
          input_types: ['Data'], // Use exact same types as Langflow components
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Input data to process (configured via Input Streams above)',
        },
      };

    case 'condition':
      return {
        ...baseTemplate,
        expression: {
          display_name: 'Expression',
          name: 'expression',
          type: 'str',
          value: node.expression || 'value > 50',
          required: true,
          list: false,
          show: true,
          readonly: false,
          multiline: true,
          info: 'CEL expression to evaluate for conditional branching',
        },
        true_target: {
          display_name: 'True Target',
          name: 'true_target',
          type: 'str',
          value: node.true_target || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Target node name when condition is true',
        },
        false_target: {
          display_name: 'False Target',
          name: 'false_target',
          type: 'str',
          value: node.false_target || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Target node name when condition is false',
        },
        input_stream: {
          display_name: 'Input Stream',
          name: 'input_stream',
          type: 'str',
          value: node.input || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Input stream topic/name for this condition node',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './sdk/operators', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the operator',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
        expression_language: {
          display_name: 'Expression Language',
          name: 'expression_language',
          type: 'str',
          value: node.config?.expression_language || 'CEL',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Language used for the expression (CEL, JavaScript, etc.)',
        },
      };

    case 'merge':
      return {
        ...baseTemplate,
        strategy: {
          display_name: 'Merge Strategy',
          name: 'strategy',
          type: 'str',
          value: node.config?.strategy || 'wait_all',
          options: ['wait_all', 'wait_any', 'first_come'],
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Strategy for merging multiple input streams',
        },
        timeout_ms: {
          display_name: 'Timeout (ms)',
          name: 'timeout_ms',
          type: 'int',
          value: node.config?.timeout_ms || 5000,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Timeout for merge operation in milliseconds',
        },
        combine_method: {
          display_name: 'Combine Method',
          name: 'combine_method',
          type: 'str',
          value: node.config?.combine_method || 'object',
          options: ['object', 'array', 'concat'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Method for combining merged data',
        },
        merge_strategy: {
          display_name: 'Merge Strategy (Config)',
          name: 'merge_strategy',
          type: 'str',
          value: node.config?.merge_strategy || 'wait_all',
          options: ['wait_all', 'wait_any', 'first_come'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Merge strategy from config (separate from strategy field)',
        },
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: node.inputs || [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          info: 'Array of input stream topics/names to merge',
        },
        output: {
          display_name: 'Output Stream',
          name: 'output',
          type: 'str',
          value: node.output || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Output stream topic/name for this merge node',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './sdk/operators', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the operator',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
        // Dynamic input handles for merge - based on input streams
        input1: {
          display_name: 'Input 1',
          name: 'input1',
          type: 'str',
          input_types: ['Data'], // Use exact same types as Langflow components
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'First input stream to merge (configured via Input Streams above)',
        },
        input2: {
          display_name: 'Input 2',
          name: 'input2',
          type: 'str',
          input_types: ['Data'], // Use exact same types as Langflow components
          value: '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Second input stream to merge (configured via Input Streams above)',
        },
        input3: {
          display_name: 'Input 3',
          name: 'input3',
          type: 'str',
          input_types: ['Data'], // Use exact same types as Langflow components
          value: '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Third input stream to merge (configured via Input Streams above)',
        },
      };

    case 'split':
      return {
        ...baseTemplate,
        broadcast_mode: {
          display_name: 'Broadcast Mode',
          name: 'broadcast_mode',
          type: 'bool',
          value: node.config?.broadcast_mode || true,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Whether to broadcast data to all matching targets',
        },
        rules: {
          display_name: 'Rules',
          name: 'rules',
          type: 'dict',
          value: node.rules || [],
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Rules for splitting data to different targets',
        },
        input: {
          display_name: 'Input Stream',
          name: 'input',
          type: 'str',
          value: node.input || '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Input stream topic/name for this split node',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './sdk/operators', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the operator',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
      };

    case 'stream-sink':
      return {
        ...baseTemplate,
        output_format: {
          display_name: 'Output Format',
          name: 'output_format',
          type: 'str',
          value: node.config?.output_format || 'json',
          options: ['json', 'csv', 'raw'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Format for outputting data from the sink',
        },
        log_level: {
          display_name: 'Log Level',
          name: 'log_level',
          type: 'str',
          value: node.config?.log_level || 'info',
          options: ['debug', 'info', 'warning', 'error'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Log level for the sink component',
        },
        encryption: {
          display_name: 'Encryption',
          name: 'encryption',
          type: 'bool',
          value: node.config?.encryption || false,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Whether to encrypt the output data',
        },
        locality: {
          display_name: 'Locality',
          name: 'locality',
          type: 'str',
          value: node.config?.locality || 'local',
          options: ['local', 'remote'],
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Whether the sink runs locally or remotely',
        },
        remote_endpoint: {
          display_name: 'Remote Endpoint',
          name: 'remote_endpoint',
          type: 'str',
          value: node.config?.remote_endpoint || '',
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Remote endpoint URL for remote sinks',
        },
        inputs: {
          display_name: 'Input Streams',
          name: 'inputs',
          type: 'list',
          value: node.inputs || [],
          required: true,
          list: true,
          show: true,
          readonly: false,
          info: 'Array of input stream topics/names for this sink',
        },
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './agents/sink', type: 'local' },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Source code configuration for the agent',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
        // Input handle for stream sink - inherits from input streams
        input: {
          display_name: 'Input',
          name: 'input',
          type: 'Data', // Use exact same type as Langflow components
          input_types: ['Data'], // Use exact same types as Langflow components
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Input data to consume (configured via Input Streams above)',
        },
      };

    default:
      return baseTemplate;
  }
}

/**
 * Creates a simple template for Droq nodes (legacy function)
 */
function createSimpleTemplate(node: DroqNode): APITemplateType {
  return createDroqTemplate(node);
}

/**
 * Converts Droq workflow nodes to Langflow node format for React Flow
 */
export function convertDroqNodesToLangflowNodes(workflow: DroqWorkflow): any[] {
  return workflow.nodes.map((node, index) => ({
    id: node.name,
    type: 'genericNode',
    position: { 
      x: 100 + (index % 3) * 300, 
      y: 100 + Math.floor(index / 3) * 200 
    },
    data: {
      id: node.name,
      type: getComponentNameForDroqType(node.type),
      node: {
        base_classes: ['Data'], // Use exact same base_classes as Langflow components
        description: node.config.description || `Droq ${node.type} node`,
        display_name: node.name,
        documentation: '',
        error: undefined,
        icon: getIconForDroqType(node.type),
        input_types: getInputTypesForDroqType(node.type),
        output_types: getOutputTypesForDroqType(node.type),
        template: createSimpleTemplate(node),
        beta: false,
        frozen: false,
        official: true,
        type: getComponentNameForDroqType(node.type),
        category: getCategoryForDroqType(node.type),
        name: node.name,
        id: node.name,
        did: node.did,
        // Add Droq-specific data
        droqData: {
          originalType: node.type,
          did: node.did,
          inputs: node.inputs,
          outputs: node.outputs,
          output: node.output,
          input: node.input,
          config: node.config,
        },
      },
    },
  }));
}

/**
 * Converts Droq workflow streams to Langflow edges
 */
export function convertDroqStreamsToLangflowEdges(workflow: DroqWorkflow): any[] {
  const edges: any[] = [];
  
  workflow.nodes.forEach(node => {
    if (node.inputs) {
      node.inputs.forEach((input, index) => {
        // Find the source node that produces this input stream
        const sourceNode = workflow.nodes.find(n => 
          n.output === input || n.outputs?.includes(input)
        );
        
        if (sourceNode) {
          edges.push({
            id: `${sourceNode.name}-${node.name}-${index}`,
            source: sourceNode.name,
            target: node.name,
            sourceHandle: 'output',
            targetHandle: `input-${index}`,
            data: {
              stream: input,
            },
          });
        }
      });
    }
  });
  
  return edges;
}

/**
 * Finds a similar component in existing Langflow components
 */
function findSimilarComponent(node: DroqNode, existingCategory?: Record<string, APIClassType>): APIClassType | null {
  if (!existingCategory) {
    return null;
  }
  
  // Look for components with similar functionality based on Droq node type
  // Using more common Langflow component names that are likely to exist
  const similarComponents: Record<DroqNodeType, string[]> = {
    'stream-source': ['TextInput', 'ChatInput', 'File', 'Directory', 'URL', 'APIRequest', 'Input'],
    'compute': ['Calculator', 'PythonInterpreter', 'DataOperations', 'DataFrameOperations', 'Math'],
    'condition': ['If-Else', 'ConditionalRouter', 'Condition'],
    'merge': ['DataOperations', 'DataFrameOperations', 'Merge'],
    'split': ['SplitText', 'DataOperations', 'Split'],
    'stream-sink': ['TextOutput', 'ChatOutput', 'SaveFile', 'Output'],
  };
  
  const candidates = similarComponents[node.type] || [];
  
  for (const candidateName of candidates) {
    if (existingCategory[candidateName]) {
      return existingCategory[candidateName];
    }
  }
  
  return null;
}

/**
 * Enhances an existing Langflow component with Droq-specific information
 */
function enhanceExistingComponent(existing: APIClassType, node: DroqNode): APIClassType {
  // Create a copy of the existing component
  const enhanced = { ...existing };
  
  // Add Droq-specific information to the template
  const droqTemplate = createSimpleTemplate(node);
  
  // Merge templates, keeping existing fields but adding Droq-specific ones
  enhanced.template = {
    ...existing.template,
    ...droqTemplate,
    // Keep the original name and description but add Droq info
    name: existing.template.name || droqTemplate.name,
    description: existing.template.description || droqTemplate.description,
    // Add Droq-specific fields
    droq_did: {
      display_name: 'Droq DID',
      type: 'str',
      value: node.did,
      required: true,
      list: false,
      show: true,
      readonly: true,
 // Show in main panel
      info: 'Unique Droq identifier for this component',
    },
    droq_type: {
      display_name: 'Droq Type',
      type: 'str',
      value: node.type,
      required: true,
      list: false,
      show: true,
      readonly: true,
 // Show in main panel
      info: 'The type of Droq node (stream-source, compute, condition, etc.)',
    },
  };
  
  // Add Droq-specific fields based on node type
  if (node.type === 'stream-source') {
    enhanced.template.generator = {
      display_name: 'Generator Type',
      type: 'str',
      value: node.config.generator || 'random_integer',
      options: ['random_integer', 'random_float', 'counter', 'file_reader'],
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Type of data generator for the stream source',
    };
    enhanced.template.range = {
      display_name: 'Range',
      type: 'list',
      value: node.config.range || [1, 100],
      required: false,
      list: false,
      show: true,
      readonly: false,
      info: 'Range of values to generate (min, max)',
    };
    enhanced.template.interval_ms = {
      display_name: 'Interval (ms)',
      type: 'int',
      value: node.config.interval_ms || 1000,
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Interval between data generation in milliseconds',
    };
  } else if (node.type === 'compute') {
    enhanced.template.operation = {
      display_name: 'Operation',
      type: 'str',
      value: node.operation || 'sum',
      options: ['sum', 'multiply', 'divide', 'modulo', 'average', 'max', 'min'],
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Mathematical operation to perform on input data',
    };
  } else if (node.type === 'condition') {
    enhanced.template.expression = {
      display_name: 'Expression',
      type: 'str',
      value: node.expression || 'value > 50',
      required: true,
      list: false,
      show: true,
      readonly: false,
      multiline: true,
      info: 'CEL expression to evaluate for conditional branching',
    };
    enhanced.template.true_target = {
      display_name: 'True Target',
      type: 'str',
      value: (node as any).true_target || '',
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Target node name when condition is true',
    };
    enhanced.template.false_target = {
      display_name: 'False Target',
      type: 'str',
      value: (node as any).false_target || '',
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Target node name when condition is false',
    };
  } else if (node.type === 'merge') {
    enhanced.template.strategy = {
      display_name: 'Merge Strategy',
      type: 'str',
      value: node.config.strategy || 'wait_all',
      options: ['wait_all', 'wait_any', 'first_come'],
      required: true,
      list: false,
      show: true,
      readonly: false,
      info: 'Strategy for merging multiple input streams',
    };
  } else if (node.type === 'split') {
    enhanced.template.broadcast_mode = {
      display_name: 'Broadcast Mode',
      type: 'bool',
      value: node.config.broadcast_mode || true,
      required: false,
      list: false,
      show: true,
      readonly: false,
      info: 'Whether to broadcast data to all matching targets',
    };
    enhanced.template.rules = {
      display_name: 'Rules',
      type: 'dict',
      value: (node as any).rules || {},
      required: true,
      list: false,
      show: true,
      readonly: false,
      advanced: true,
      info: 'Rules for splitting data to different targets',
    };
  } else if (node.type === 'stream-sink') {
    enhanced.template.output_format = {
      display_name: 'Output Format',
      type: 'str',
      value: node.config.output_format || 'json',
      options: ['json', 'csv', 'raw'],
      required: false,
      list: false,
      show: true,
      readonly: false,
      info: 'Format for outputting data from the sink',
    };
  }
  
  // Update description to indicate Droq enhancement
  enhanced.description = `${existing.description} (Enhanced with Droq ${node.type} capabilities)`;
  
  // Add Droq DID to the component
  enhanced.did = node.did;
  
  return enhanced;
}