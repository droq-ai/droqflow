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
      
      // For split nodes, try to generate outputs from rules in the workflow
      let outputs = getOutputsForDroqType(nodeType);
      if (nodeType === 'split') {
        // Find a split node with rules in the workflow to generate example outputs
        const splitNodeWithRules = workflow.nodes.find(n => n.type === 'split' && (n as any).rules && Array.isArray((n as any).rules));
        if (splitNodeWithRules && (splitNodeWithRules as any).rules) {
          outputs = getOutputsFromRules((splitNodeWithRules as any).rules);
          console.log(`Generated ${outputs.length} outputs from rules for Split Stream component`);
        }
      }
      
      // Create minimal Droq component with metadata (same way Langflow components store metadata)
      const minimalComponent: any = {
        ...existingComponent,
        name: componentName,
        display_name: componentName,
        description: getDescriptionForDroqType(nodeType),
        type: componentName,
        id: componentName,
        template: createMinimalTemplate(nodeType),
        outputs: outputs,
        input_types: getInputTypesForDroqType(nodeType),
        output_types: getOutputTypesForDroqType(nodeType),
        icon: getIconForDroqType(nodeType),
        beta: nodeType === 'merge' || nodeType === 'split' ? true : false,
        legacy: false,
        documentation: getDocumentationForDroqType(nodeType),
        // Add Droq metadata at component level (Langflow pattern)
        metadata: {
          droq_enabled: true,
          droq_type: nodeType,
          category: 'droq',
          ...(nodeType === 'condition' || nodeType === 'split' || nodeType === 'merge' 
            ? { operator: true } 
            : {}),
        },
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
 * Default rules for split component (3 example rules)
 */
const DEFAULT_SPLIT_RULES = `[
  {
    "condition": "value > 100",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.high-value-processor.in",
    "description": "Route high values (>100) to high-value processor",
    "encryption": false
  },
  {
    "condition": "value >= 50 && value <= 100",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.medium-value-processor.in",
    "description": "Route medium values (50-100) to medium processor",
    "encryption": false
  },
  {
    "condition": "true",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.default-handler.in",
    "description": "Route all other values to default handler",
    "encryption": false
  }
]`;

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
    // Droq metadata - same way Langflow components store metadata
    _droq_type: {
      display_name: 'Droq Type',
      name: '_droq_type',
      type: 'str',
      value: nodeType,
      required: false,
      list: false,
      show: false, // Hidden field, used for metadata
      readonly: true,
      advanced: true,
    },
    _droq_enabled: {
      display_name: 'Droq Enabled',
      name: '_droq_enabled',
      type: 'bool',
      value: true,
      required: false,
      list: false,
      show: false, // Hidden field, used for metadata
      readonly: true,
      advanced: true,
    },
    metadata: {
      display_name: 'Metadata',
      name: 'metadata',
      type: 'dict',
      value: {
        droq_enabled: true,
        droq_type: nodeType,
        category: 'droq',
        ...(nodeType === 'condition' || nodeType === 'split' || nodeType === 'merge' 
          ? { operator: true } 
          : {}),
      },
      required: false,
      list: false,
      show: false, // Hidden field, used for metadata
      readonly: true,
      advanced: true,
    },
  };

  // Add type-specific parameters based on flow.yml
  switch (nodeType) {
    case 'condition':
      return {
        input: {
          display_name: 'Input Stream',
          name: 'input',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: true,
          input_types: ['Data'],
          info: 'Input stream topic (auto-populated from connected node output)',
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
          info: 'CEL expression to evaluate for routing (e.g., "value > 50.0"). If true, forwards input to True output. If false, forwards input to False output.',
        },
      };

    case 'stream-source':
      return {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Toggle between using docker image or dockerfile path
        use_docker_image: {
          display_name: 'Use Docker Image',
          name: 'use_docker_image',
          type: 'bool',
          value: true, // Default to using docker image
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Toggle to use a Docker image directly, or untoggle to use a Dockerfile path',
        },
        // Docker image (shown when use_docker_image is true)
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: '',
          required: false,
          list: false,
          show: true,
          advanced: false, // Show in main UI for easier access
          readonly: false,
          combobox: true, // Enable search/combobox functionality
          options: [
            'droq/source-node-api:latest',
            'droq/source-node-db:latest',
            'droq/source-node-random-gen:latest',
          ], // Standard latest images
          info: 'Select a Docker image for the source node: droq/source-node-api:latest (API calls/curl), droq/source-node-db:latest (database queries), or droq/source-node-random-gen:latest (random data generator)',
        },
        // Dockerfile path (shown when use_docker_image is false)
        dockerfile_path: {
          display_name: 'Dockerfile Path',
          name: 'dockerfile_path',
          type: 'str',
          value: './agents/source/Dockerfile',
          required: false,
          list: false,
          show: false, // Hidden by default, shown when use_docker_image is false
          advanced: false, // Show in main UI when visible, not just in Advanced section
          readonly: false,
          info: 'Path to the Dockerfile for building the source agent (e.g., ./agents/source/Dockerfile)',
        },
        // Parameters - list of environment variable values (supports Langflow variables)
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'str',
          value: [],
          required: false,
          list: true, // List type for multiple values
          show: true,
          readonly: false,
          input_types: [], // Accept values that support variables
          info: `Environment variables and parameters needed to run this source node. Each value supports Langflow global variables - use the variable picker dropdown.

Required parameters by Docker Image:
• droq/source-node-api: URL (API endpoint), method (GET/POST/PATCH/PUT/DELETE) OR curl_command, headers (optional), api_key (optional)
• droq/source-node-db: database_url (connection string), sql_query (SQL query to execute)

Add each parameter value using the + button. Use global variables for sensitive values like API keys and database credentials.`,
        },
      };

    case 'compute':
      // Generate dynamic input fields based on count (default: 1 input)
      const computeInputFields = getComputeInputsFromCount(1);
      
      return {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Number of inputs - user selects how many inputs this compute node should accept
        input_count: {
          display_name: 'Number of Inputs',
          name: 'input_count',
          type: 'str',
          value: '1',
          required: true,
          list: false,
          show: true,
          readonly: false,
          options: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'],
          info: 'Number of input streams for this compute node. Each input will appear as a separate input handle on the node. Connect sources to these input handles.',
        },
        // Dynamic input fields - generated based on input_count (default: 1 input)
        ...computeInputFields,
        // Toggle between using docker image or source code
        use_source_code: {
          display_name: 'Use Source Code',
          name: 'use_source_code',
          type: 'bool',
          value: false,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Toggle to use source code (dockerfile) instead of predefined docker image',
        },
        // Docker image - available images when use_source_code is false
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-compute:v1',
          required: true, // Mandatory when use_source_code is false
          list: false,
          show: true,
          readonly: false,
          combobox: true, // Enable search/combobox functionality
          options: [
            'droq/agent-compute:v1',
            'droq/agent-sum:v1',
            'droq/agent-mul:v1',
            'droq/agent-div:v1',
            'droq/agent-mod:v1',
            'droq/agent-custom:v1',
          ], // Available docker images
          info: 'Select from available docker images for the compute node',
        },
        // Source code configuration (shown when use_source_code is true)
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: { path: './agents/compute', type: 'local', docker: { type: 'file', dockerfile: './agents/compute/Dockerfile' } },
          required: false,
          list: false,
          show: false, // Hidden by default, shown when use_source_code is true
          readonly: false,
          info: 'Source code path with Dockerfile for building the compute agent',
        },
        // Parameters - list of environment variable values (supports Langflow variables)
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'str',
          value: [],
          required: false,
          list: true, // List type for multiple values
          show: true,
          readonly: false,
          input_types: [], // Accept values that support variables
          info: 'Environment variables and parameters needed to run this compute node. Add values. Each value supports Langflow global variables - use the variable picker dropdown.',
        },
      };

    case 'merge':
      return {
        ...baseTemplate,
        // Hide name and description fields (similar to split)
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Number of inputs - user selects how many inputs this merge node should accept
        input_count: {
          display_name: 'Number of Inputs',
          name: 'input_count',
          type: 'str',
          value: '2',
          required: true,
          list: false,
          show: true,
          readonly: false,
          options: ['2', '3', '4', '5', '6', '7', '8', '9', '10'],
          info: 'Number of input streams to merge. Each input will appear as a separate input handle on the node. Connect sources to these input handles.',
        },
        // Dynamic input fields - generated based on input_count (default: 2 inputs)
        input1: {
          display_name: 'Input 1',
          name: 'input1',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'Input stream 1 topic (automatically determined from connection)',
        },
        input2: {
          display_name: 'Input 2',
          name: 'input2',
          type: 'str',
          value: '',
          required: true,
          list: false,
          show: true,
          readonly: false,
          input_types: ['Data'],
          info: 'Input stream 2 topic (automatically determined from connection)',
        },
        // Merge strategy - how to handle multiple inputs
        strategy: {
          display_name: 'Merge Strategy',
          name: 'strategy',
          type: 'str',
          value: 'wait_all',
          required: false,
          list: false,
          show: true,
          readonly: false,
          options: ['wait_all', 'wait_any', 'first_come'],
          info: 'Merge strategy: wait_all (wait for all inputs), wait_any (wait for any input), first_come (use first available)',
        },
        // Optional configuration
        timeout_ms: {
          display_name: 'Timeout (ms)',
          name: 'timeout_ms',
          type: 'int',
          value: 5000,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Timeout for merge operation in milliseconds (only applies to wait_all/wait_any strategies)',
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
          options: ['object', 'array', 'concat'],
          info: 'Method to combine multiple input streams: object (merge as object), array (combine as array), concat (concatenate)',
        },
        // Internal/advanced configuration
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-merge:v1',
          required: false,
          list: false,
          show: false,
          advanced: true,
          readonly: false,
          info: 'Docker image for the merge operator',
        },
      };

    case 'split':
      return {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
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
          info: 'Input stream topic (the stream topic from the connected input)',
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
          type: 'str',
          value: DEFAULT_SPLIT_RULES,
          required: true,
          list: false,
          show: true,
          readonly: false,
          multiline: true,
          placeholder: `[
  {
    "condition": "merged.modulo_value != null || merged.divide_value > 5",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.console-logger.in",
    "description": "Log all modulo results or large divide results",
    "encryption": false
  },
  {
    "condition": "merged.source4_value > 500",
    "target": "streams.droq.droq_stream_workflow.remote.private.sink.database-writer.in",
    "description": "Store high-value signals in remote database",
    "encryption": true
  },
  {
    "condition": "true",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.metrics-collector.in",
    "description": "Send all data to metrics collector",
    "encryption": false
  }
]`,
          info: `JSON array of routing rules. Each rule creates one output handle on this component.

RULE STRUCTURE:
- condition (required): CEL expression string to evaluate against incoming message data
  Examples: "value > 50", "merged.modulo_value != null", "data.source == 'api'", "true" (always matches)
  
- target (required): Output stream topic where matching messages will be routed
  Format: "streams.droq.{workflow}.{environment}.{visibility}.{type}.{name}.in"
  Example: "streams.droq.droq_stream_workflow.local.public.sink.console-logger.in"
  
- description (optional): Human-readable description of what this rule does
  Example: "Log all modulo results or large divide results"
  
- encryption (optional): Boolean to enable encryption for this output stream (default: false)
  Set to true for sensitive data routes

BROADCAST MODE:
- If broadcast_mode is true: Messages matching multiple rules will be sent to ALL matching outputs
- If broadcast_mode is false: Messages are sent only to the FIRST matching rule's output

OUTPUT GENERATION:
Each rule in this array creates one output handle (Output 1, Output 2, etc.). Connect these outputs to different sinks or components based on your routing logic.

VALIDATION:
Rules are automatically validated when you save. Make sure:
- JSON is properly formatted
- Each rule has "condition" (string) and "target" (string) fields
- Target follows stream topic format
- Optional fields "description" (string) and "encryption" (boolean) are correct types`,
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: 'droq/agent-split:v1',
          required: false,
          list: false,
          show: false,
          advanced: true,
          readonly: false,
          info: 'Docker image for the split operator',
        },
      };

    case 'stream-sink':
      return {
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
        type: {
          display_name: 'Type',
          name: 'type',
          type: 'str',
          value: 'console',
          options: ['console', 'database', 'metrics'],
          required: true,
          list: false,
          show: true,
          readonly: false,
          info: 'Sink type (console, database, metrics)',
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
    'stream-source': 'Stream Source',
    'compute': 'Compute', 
    'condition': 'Condition',
    'merge': 'Merge Stream',
    'split': 'Split Stream',
    'stream-sink': 'Stream Sink',
  };
  
  return componentMap[droqType] || 'DroqNode';
}

/**
 * Gets the description for Droq node types
 */
function getDescriptionForDroqType(droqType: DroqNodeType): string {
  const descriptionMap: Record<DroqNodeType, string> = {
    'stream-source': 'Collects data streams from various sources',
    'compute': 'Processes input data streams with computational and agentic operations',
    'condition': 'Routes an input stream message to a corresponding output stream based on the expression',
    'merge': 'Combines multiple input streams into a single output stream (fan-in operation)',
    'split': 'Routes an input stream to multiple output streams based on conditional rules. Each rule evaluates a CEL expression and routes matching messages to its target stream (fan-out operation).',
    'stream-sink': 'Consumes and processes data streams for output or storage',
  };
  
  return descriptionMap[droqType] || `Droq ${droqType} component`;
}

/**
 * Gets documentation URL/string for Droq node types
 */
function getDocumentationForDroqType(droqType: DroqNodeType): string {
  const documentationMap: Record<DroqNodeType, string> = {
    'stream-source': 'https://docs.droq.ai/components/stream-source',
    'compute': 'https://docs.droq.ai/components/compute',
    'condition': 'https://docs.droq.ai/components/condition',
    'merge': 'https://docs.droq.ai/components/merge-stream',
    'split': 'https://docs.droq.ai/components/split-stream',
    'stream-sink': 'https://docs.droq.ai/components/stream-sink',
  };
  
  return documentationMap[droqType] || 'https://docs.droq.ai';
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
 * Validates rules JSON structure for Split Stream component
 * Returns validation error message or null if valid
 * Can be called from component update handlers or validation logic
 */
export function validateRulesJSON(rulesValue: any): string | null {
  if (!rulesValue || rulesValue === '') {
    return 'Rules are required. Please provide at least one rule.';
  }

  let parsedRules: any;
  
  // Try to parse JSON string
  if (typeof rulesValue === 'string') {
    try {
      parsedRules = JSON.parse(rulesValue);
    } catch (e) {
      return `Invalid JSON format: ${e instanceof Error ? e.message : 'Unknown error'}`;
    }
  } else {
    parsedRules = rulesValue;
  }

  // Must be an array
  if (!Array.isArray(parsedRules)) {
    return 'Rules must be a JSON array. Example: [{"condition": "...", "target": "..."}]';
  }

  if (parsedRules.length === 0) {
    return 'Rules array cannot be empty. Please provide at least one rule.';
  }

  // Validate each rule
  for (let i = 0; i < parsedRules.length; i++) {
    const rule = parsedRules[i];
    
    if (typeof rule !== 'object' || rule === null) {
      return `Rule ${i + 1} must be an object, got ${typeof rule}`;
    }

    // Check required fields
    if (!rule.condition || typeof rule.condition !== 'string') {
      return `Rule ${i + 1}: "condition" field is required and must be a string (CEL expression)`;
    }

    if (rule.condition.trim() === '') {
      return `Rule ${i + 1}: "condition" field cannot be empty`;
    }

    if (!rule.target || typeof rule.target !== 'string') {
      return `Rule ${i + 1}: "target" field is required and must be a string (output stream topic)`;
    }

    if (rule.target.trim() === '') {
      return `Rule ${i + 1}: "target" field cannot be empty`;
    }

    // Validate target format (should be a stream topic)
    if (!rule.target.includes('streams.') && !rule.target.includes('.in') && !rule.target.includes('.out')) {
      return `Rule ${i + 1}: "target" should be a stream topic (e.g., "streams.droq...sink.name.in")`;
    }

    // Validate optional fields if present
    if (rule.description !== undefined && typeof rule.description !== 'string') {
      return `Rule ${i + 1}: "description" must be a string if provided`;
    }

    if (rule.encryption !== undefined && typeof rule.encryption !== 'boolean') {
      return `Rule ${i + 1}: "encryption" must be a boolean (true/false) if provided`;
    }
  }

  return null; // Valid
}

/**
 * Generates input template fields for merge nodes from input count
 * Each input count creates one input field in the template
 * Input count can be provided as string or number
 */
export function getInputsFromCount(inputCount: any): Record<string, any> {
  const count = typeof inputCount === 'string' ? parseInt(inputCount, 10) : (inputCount || 2);
  const maxCount = Math.max(2, Math.min(10, count)); // Between 2 and 10
  
  const inputFields: Record<string, any> = {};
  
  for (let i = 1; i <= maxCount; i++) {
    inputFields[`input${i}`] = {
      display_name: `Input ${i}`,
      name: `input${i}`,
      type: 'str',
      value: '',
      required: i <= 2, // First 2 inputs are required, rest optional
      list: false,
      show: i <= count, // Only show inputs up to the selected count
      readonly: false,
      input_types: ['Data'], // Accept Data type from connections
      info: `Input stream ${i} topic (automatically determined from connection)`,
    };
  }
  
  return inputFields;
}

/**
 * Generates input template fields for compute nodes from input count
 * Similar to getInputsFromCount but supports 1 input minimum (for compute)
 */
export function getComputeInputsFromCount(inputCount: any): Record<string, any> {
  const count = typeof inputCount === 'string' ? parseInt(inputCount, 10) : (inputCount || 1);
  const maxCount = Math.max(1, Math.min(10, count)); // Between 1 and 10
  
  const inputFields: Record<string, any> = {};
  
  for (let i = 1; i <= maxCount; i++) {
    inputFields[`input${i}`] = {
      display_name: `Input ${i}`,
      name: `input${i}`,
      type: 'str',
      value: '',
      required: i === 1, // Only first input is required, rest optional
      list: false,
      show: i <= count, // Only show inputs up to the selected count
      readonly: false,
      input_types: ['Data'], // Accept Data type from connections
      info: `Input stream ${i} topic (automatically determined from connection)`,
    };
  }
  
  return inputFields;
}

/**
 * Generates outputs for split nodes from rules array
 * Each rule creates one simple output handle - no dropdowns, just regular outputs
 * Rules can be provided as:
 * - Array of rule objects (from flow.yml)
 * - JSON string (from UI input)
 */
export function getOutputsFromRules(rules: any): OutputFieldType[] {
  // Handle JSON string input (from UI)
  if (typeof rules === 'string') {
    try {
      rules = JSON.parse(rules);
    } catch (e) {
      console.warn('Failed to parse rules JSON:', e);
      return [];
    }
  }
  
  // Handle array input (from flow.yml)
  if (!rules || !Array.isArray(rules) || rules.length === 0) {
    return [];
  }
  
  return rules.map((rule, index) => {
    // Simple output name - output1, output2, output3, etc.
    // Each rule routes to its target, one output per rule
    // group_outputs: true ensures each output appears as a separate handle (not in dropdown)
    return {
      types: ['Data'],
      selected: 'Data',
      name: `output${index + 1}`,
      display_name: `Output ${index + 1}`,
      group_outputs: true, // This makes each output appear as a distinct handle
    };
  });
}

/**
 * Gets outputs for Droq node types
 */
export function getOutputsForDroqType(droqType: DroqNodeType): OutputFieldType[] {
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
        display_name: 'True',
        group_outputs: true,
      },
      {
        types: ['Data'],
        selected: 'Data',
        name: 'false_output',
        display_name: 'False',
        group_outputs: true,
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
      // Default outputs - will be replaced/generated from rules when rules are configured
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output1',
        display_name: 'Output 1',
        group_outputs: true, // Each output appears as a distinct handle
      },
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output2',
        display_name: 'Output 2',
        group_outputs: true, // Each output appears as a distinct handle
      },
      {
        types: ['Data'],
        selected: 'Data',
        name: 'output3',
        display_name: 'Output 3',
        group_outputs: true, // Each output appears as a distinct handle
      },
    ], // Default outputs - generated from rules when rules are configured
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
    'split': 'Scissors', // Scissors icon represents splitting/cutting streams (same as Text Splitters)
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
      // Check if docker image mode is enabled (default true if not specified)
      const useDockerImage = (node.config as any)?.use_docker_image !== false; // Default to true
      // Extract dockerfile path from source_code if it exists
      const dockerfilePath = (node.source_code as any)?.docker?.dockerfile || 
                            (node.source_code as any)?.path ? `${(node.source_code as any).path}/Dockerfile` : 
                            './agents/source/Dockerfile';
      
      const dockerImage = node.config?.docker_image || '';
      
      const template: any = {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Toggle between using docker image or dockerfile path
        use_docker_image: {
          display_name: 'Use Docker Image',
          name: 'use_docker_image',
          type: 'bool',
          value: useDockerImage,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Toggle to use a Docker image directly, or untoggle to use a Dockerfile path',
        },
        // Docker image (shown when use_docker_image is true)
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: node.config?.docker_image || '',
          required: false,
          list: false,
          show: useDockerImage, // Show only when using docker image
          advanced: false, // Show in main UI for easier access
          readonly: false,
          combobox: true, // Enable search/combobox functionality
          options: [
            'droq/source-node-api:latest',
            'droq/source-node-db:latest',
            'droq/source-node-random-gen:latest',
          ], // Standard latest images
          info: 'Select a Docker image for the source node: droq/source-node-api:latest (API calls/curl), droq/source-node-db:latest (database queries), or droq/source-node-random-gen:latest (random data generator)',
        },
        // Dockerfile path (shown when use_docker_image is false)
        dockerfile_path: {
          display_name: 'Dockerfile Path',
          name: 'dockerfile_path',
          type: 'str',
          value: dockerfilePath,
          required: false,
          list: false,
          show: !useDockerImage, // Show only when not using docker image
          advanced: false, // Show in main UI when visible, not just in Advanced section
          readonly: false,
          info: 'Path to the Dockerfile for building the source agent (e.g., ./agents/source/Dockerfile)',
        },
        // Parameters - list of environment variable values (supports Langflow variables)
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'str',
          value: Array.isArray(node.config?.parameters) ? node.config.parameters : 
                 (node.config?.parameters ? Object.values(node.config.parameters) : []),
          required: false,
          list: true, // List type for multiple values
          show: true,
          readonly: false,
          input_types: [], // Accept values that support variables
          info: `Environment variables and parameters needed to run this source node. Each value supports Langflow global variables - use the variable picker dropdown.

Required parameters by Docker Image:
• droq/source-node-api: URL (API endpoint), method (GET/POST/PATCH/PUT/DELETE) OR curl_command, headers (optional), api_key (optional)
• droq/source-node-db: database_url (connection string), sql_query (SQL query to execute)

Add each parameter value using the + button. Use global variables for sensitive values like API keys and database credentials.`,
        },
        // Advanced/Internal configuration (hidden in main UI)
        generator: {
          display_name: 'Generator Type',
          name: 'generator',
          type: 'str',
          value: node.config?.generator || 'random_integer',
          options: ['random_integer', 'random_float', 'counter', 'file_reader'],
          required: false,
          list: false,
          show: false, // Move to advanced
          advanced: true,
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
          show: false, // Move to advanced
          advanced: true,
          readonly: false,
          info: 'Range of values to generate (min, max)',
        },
        interval_ms: {
          display_name: 'Interval (ms)',
          name: 'interval_ms',
          type: 'int',
          value: node.config?.interval_ms || 1000,
          required: false,
          list: false,
          show: false, // Move to advanced
          advanced: true,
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
          show: false, // Move to advanced
          advanced: true,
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
          show: false, // Move to advanced
          advanced: true,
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
          show: false, // Move to advanced
          advanced: true,
          readonly: false,
          info: 'Remote endpoint URL for remote sources',
        },
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: false,
          advanced: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
      };

      // Add dynamic fields based on selected docker_image if already set
      if (dockerImage && (dockerImage.includes('source-node-api') || dockerImage.includes('source-node-db'))) {
        if (dockerImage.includes('source-node-api')) {
          const config = node.config as any;
          // Determine current API mode (URL or cURL)
          const currentMode = config?.api_mode || (config?.curl_command ? 'cURL' : 'URL');
          
          // Add API mode selector
          template.api_mode = {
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
          template.api_url = {
            display_name: 'API URL',
            name: 'api_url',
            type: 'str',
            value: config?.api_url || config?.url || '',
            required: isUrlMode,
            list: false,
            show: isUrlMode,
            readonly: false,
            info: 'The API endpoint URL to call (e.g., https://api.example.com/data)',
          };
          
          template.method = {
            display_name: 'HTTP Method',
            name: 'method',
            type: 'str',
            value: config?.method || 'GET',
            required: false,
            list: false,
            show: isUrlMode,
            readonly: false,
            options: ['GET', 'POST', 'PATCH', 'PUT', 'DELETE'],
            info: 'HTTP method for the API call',
          };
          
          // cURL mode field
          const isCurlMode = currentMode === 'cURL';
          template.curl_command = {
            display_name: 'cURL Command',
            name: 'curl_command',
            type: 'str',
            value: config?.curl_command || '',
            required: isCurlMode,
            list: false,
            show: isCurlMode,
            readonly: false,
            multiline: true,
            info: 'Full curl command to execute (e.g., curl -X GET https://api.example.com/data -H "Authorization: Bearer token")',
          };
          
          // Common fields (shown in both modes)
          template.headers = {
            display_name: 'Headers',
            name: 'headers',
            type: 'str',
            value: config?.headers || '',
            required: false,
            list: false,
            show: true,
            readonly: false,
            multiline: true,
            info: 'Optional HTTP headers as JSON object (e.g., {"Authorization": "Bearer token", "Content-Type": "application/json"})',
          };
          
          template.api_key = {
            display_name: 'API Key',
            name: 'api_key',
            type: 'str',
            value: config?.api_key || '',
            required: false,
            list: false,
            show: true,
            readonly: false,
            load_from_db: false,
            info: 'Optional API key for authentication. Use the globe icon to select a global variable for secure storage.',
          };
        } else if (dockerImage.includes('source-node-db')) {
          const config = node.config as any;
          // Add Database-specific fields
          template.database_url = {
            display_name: 'Database URL',
            name: 'database_url',
            type: 'str',
            value: config?.database_url || '',
            required: true,
            list: false,
            show: true,
            readonly: false,
            load_from_db: false,
            info: 'Database connection string (e.g., postgresql://user:password@host:5432/dbname). Use the globe icon to select a global variable for secure storage.',
          };
          
          template.sql_query = {
            display_name: 'SQL Query',
            name: 'sql_query',
            type: 'str',
            value: config?.sql_query || '',
            required: true,
            list: false,
            show: true,
            readonly: false,
            multiline: true,
            info: 'SQL query to execute on the database (e.g., SELECT * FROM table WHERE condition)',
          };
        }
      }

      return template;

    case 'compute':
      // Check if source code mode is enabled
      const useSourceCode = (node.config as any)?.use_source_code || false;
      
      // Get input count from node config or default to 1
      const computeInputCount = (node.config as any)?.input_count || '1';
      
      // Generate dynamic input fields based on count
      const computeInputFields = getComputeInputsFromCount(computeInputCount);
      
      return {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Number of inputs - user selects how many inputs this compute node should accept
        input_count: {
          display_name: 'Number of Inputs',
          name: 'input_count',
          type: 'str',
          value: computeInputCount,
          required: true,
          list: false,
          show: true,
          readonly: false,
          options: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'],
          info: 'Number of input streams for this compute node. Each input will appear as a separate input handle on the node. Connect sources to these input handles.',
        },
        // Dynamic input fields - generated based on input_count
        ...computeInputFields,
        // Toggle between using docker image or source code
        use_source_code: {
          display_name: 'Use Source Code',
          name: 'use_source_code',
          type: 'bool',
          value: useSourceCode,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Toggle to use source code (dockerfile) instead of predefined docker image',
        },
        // Docker image - available images when use_source_code is false
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: node.config?.docker_image || 'droq/agent-compute:v1',
          required: !useSourceCode, // Required only when not using source code
          list: false,
          show: !useSourceCode, // Show only when source code is not used
          readonly: false,
          combobox: true, // Enable search/combobox functionality
          options: [
            'droq/agent-compute:v1',
            'droq/agent-sum:v1',
            'droq/agent-mul:v1',
            'droq/agent-div:v1',
            'droq/agent-mod:v1',
            'droq/agent-custom:v1',
          ], // Available docker images
          info: 'Select from available docker images for the compute node',
        },
        // Source code configuration (shown when use_source_code is true)
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './agents/compute', type: 'local', docker: { type: 'file', dockerfile: './agents/compute/Dockerfile' } },
          required: useSourceCode, // Required only when using source code
          list: false,
          show: useSourceCode, // Show only when source code is used
          readonly: false,
          info: 'Source code path with Dockerfile for building the compute agent',
        },
        // Parameters - list of environment variable values (supports Langflow variables)
        parameters: {
          display_name: 'Parameters',
          name: 'parameters',
          type: 'str',
          value: Array.isArray(node.config?.parameters) ? node.config.parameters : (node.config?.parameters ? Object.values(node.config.parameters) : []),
          required: false,
          list: true, // List type for multiple values
          show: true,
          readonly: false,
          input_types: [], // Accept values that support variables
          info: 'Environment variables and parameters needed to run this compute node. Add values. Each value supports Langflow global variables - use the variable picker dropdown.',
        },
        // Internal/advanced configuration (hidden in UI)
        dependencies: {
          display_name: 'Dependencies',
          name: 'dependencies',
          type: 'dict',
          value: node.dependencies || { external: [] },
          required: false,
          list: false,
          show: false,
          advanced: true,
          readonly: false,
          info: 'External dependencies for this component',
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
      // Get input count from node config or default to 2
      const inputCount = (node.inputs && Array.isArray(node.inputs)) 
        ? node.inputs.length.toString() 
        : ((node.config as any)?.input_count || '2');
      
      // Generate dynamic input fields based on count
      const mergeInputFields = getInputsFromCount(inputCount);
      
      return {
        ...baseTemplate,
        // Hide name and description fields (similar to split)
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
        },
        // Number of inputs - user selects how many inputs this merge node should accept
        input_count: {
          display_name: 'Number of Inputs',
          name: 'input_count',
          type: 'str',
          value: inputCount,
          required: true,
          list: false,
          show: true,
          readonly: false,
          options: ['2', '3', '4', '5', '6', '7', '8', '9', '10'],
          info: 'Number of input streams to merge. Each input will appear as a separate input handle on the node. Connect sources to these input handles.',
        },
        // Dynamic input fields - generated based on input_count
        ...mergeInputFields,
        // Merge strategy - how to handle multiple inputs
        strategy: {
          display_name: 'Merge Strategy',
          name: 'strategy',
          type: 'str',
          value: node.config?.strategy || 'wait_all',
          required: false,
          list: false,
          show: true,
          readonly: false,
          options: ['wait_all', 'wait_any', 'first_come'],
          info: 'Merge strategy: wait_all (wait for all inputs), wait_any (wait for any input), first_come (use first available)',
        },
        // Optional configuration
        timeout_ms: {
          display_name: 'Timeout (ms)',
          name: 'timeout_ms',
          type: 'int',
          value: node.config?.timeout_ms || 5000,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Timeout for merge operation in milliseconds (only applies to wait_all/wait_any strategies)',
        },
        combine_method: {
          display_name: 'Combine Method',
          name: 'combine_method',
          type: 'str',
          value: node.config?.combine_method || 'object',
          required: false,
          list: false,
          show: true,
          readonly: false,
          options: ['object', 'array', 'concat'],
          info: 'Method to combine multiple input streams: object (merge as object), array (combine as array), concat (concatenate)',
        },
        // Internal/advanced configuration (hidden in UI)
        source_code: {
          display_name: 'Source Code',
          name: 'source_code',
          type: 'dict',
          value: (node as any).source_code || { path: './sdk/operators', type: 'local' },
          required: false,
          list: false,
          show: false,
          advanced: true,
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
          show: false,
          advanced: true,
          readonly: false,
          info: 'External dependencies for this component',
        },
        docker_image: {
          display_name: 'Docker Image',
          name: 'docker_image',
          type: 'str',
          value: node.config?.docker_image || 'droq/agent-merge:v1',
          required: false,
          list: false,
          show: false,
          advanced: true,
          readonly: false,
          info: 'Docker image for the merge operator',
        },
      };

    case 'split':
      return {
        ...baseTemplate,
        // Hide name and description fields
        name: {
          ...baseTemplate.name,
          show: false,
        },
        description: {
          ...baseTemplate.description,
          show: false,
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
          input_types: ['Data'],
          info: 'Input stream topic (the stream topic from the connected input)',
        },
        broadcast_mode: {
          display_name: 'Broadcast Mode',
          name: 'broadcast_mode',
          type: 'bool',
          value: node.config?.broadcast_mode || true,
          required: false,
          list: false,
          show: true,
          readonly: false,
          info: 'Send to all matching targets (true) or first match only (false)',
        },
        rules: {
          display_name: 'Rules',
          name: 'rules',
          type: 'str',
          value: Array.isArray(node.rules) ? JSON.stringify(node.rules, null, 2) : (node.rules || DEFAULT_SPLIT_RULES),
          required: true,
          list: false,
          show: true,
          readonly: false,
          multiline: true,
          placeholder: `[
  {
    "condition": "merged.modulo_value != null || merged.divide_value > 5",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.console-logger.in",
    "description": "Log all modulo results or large divide results",
    "encryption": false
  },
  {
    "condition": "merged.source4_value > 500",
    "target": "streams.droq.droq_stream_workflow.remote.private.sink.database-writer.in",
    "description": "Store high-value signals in remote database",
    "encryption": true
  },
  {
    "condition": "true",
    "target": "streams.droq.droq_stream_workflow.local.public.sink.metrics-collector.in",
    "description": "Send all data to metrics collector",
    "encryption": false
  }
]`,
          info: `JSON array of routing rules. Each rule creates one output handle on this component.

RULE STRUCTURE:
- condition (required): CEL expression string to evaluate against incoming message data
  Examples: "value > 50", "merged.modulo_value != null", "data.source == 'api'", "true" (always matches)
  
- target (required): Output stream topic where matching messages will be routed
  Format: "streams.droq.{workflow}.{environment}.{visibility}.{type}.{name}.in"
  Example: "streams.droq.droq_stream_workflow.local.public.sink.console-logger.in"
  
- description (optional): Human-readable description of what this rule does
  Example: "Log all modulo results or large divide results"
  
- encryption (optional): Boolean to enable encryption for this output stream (default: false)
  Set to true for sensitive data routes

BROADCAST MODE:
- If broadcast_mode is true: Messages matching multiple rules will be sent to ALL matching outputs
- If broadcast_mode is false: Messages are sent only to the FIRST matching rule's output

OUTPUT GENERATION:
Each rule in this array creates one output handle (Output 1, Output 2, etc.). Connect these outputs to different sinks or components based on your routing logic.`,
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
          // Add Droq metadata at component level (Langflow pattern)
          metadata: {
            droq_enabled: true,
            droq_type: node.type,
            category: 'droq',
            ...(node.type === 'condition' || node.type === 'split' || node.type === 'merge' 
              ? { operator: true } 
              : {}),
          },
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
  const enhanced = { ...existing } as any; // Use 'any' for metadata flexibility
  
  // Add Droq metadata at component level (Langflow pattern)
  if (!enhanced.metadata) {
    enhanced.metadata = {};
  }
  enhanced.metadata.droq_enabled = true;
  enhanced.metadata.droq_type = node.type;
  enhanced.metadata.category = 'droq';
  if (node.type === 'condition' || node.type === 'split' || node.type === 'merge') {
    enhanced.metadata.operator = true;
  }
  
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