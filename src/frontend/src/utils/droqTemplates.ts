import { DroqWorkflow, DroqTemplate, DroqNodeType, DroqTemplateField, DroqOutputField } from '../types/droq';

// Default templates for each Droq node type
const DEFAULT_DROQ_TEMPLATES: Record<DroqNodeType, DroqTemplate> = {
  'stream-source': {
    type: 'stream-source',
    display_name: 'Stream Source',
    description: 'Data source that generates or receives data streams',
    icon: '📡',
    category: 'Inputs',
    color: 'bg-green-100 border-green-300 text-green-800',
    template: [
      {
        name: 'generator',
        type: 'str',
        display_name: 'Generator Type',
        description: 'Type of data generator',
        value: 'random_integer',
        options: ['random_integer', 'random_float', 'counter', 'file_reader'],
        required: true,
      },
      {
        name: 'range',
        type: 'list',
        display_name: 'Range',
        description: 'Value range for random generators',
        value: [1, 100],
        required: false,
      },
      {
        name: 'interval_ms',
        type: 'int',
        display_name: 'Interval (ms)',
        description: 'Interval between data generation in milliseconds',
        value: 1000,
        required: true,
      },
      {
        name: 'encryption',
        type: 'bool',
        display_name: 'Encryption',
        description: 'Enable message encryption',
        value: false,
        required: false,
      },
    ],
    outputs: [
      {
        name: 'output',
        types: ['DataFrame', 'Message'],
        display_name: 'Output Stream',
        description: 'Generated data stream',
      },
    ],
  },
  'compute': {
    type: 'compute',
    display_name: 'Compute Agent',
    description: 'Processing agent that transforms data',
    icon: '⚙️',
    category: 'Compute',
    color: 'bg-blue-100 border-blue-300 text-blue-800',
    template: [
      {
        name: 'operation',
        type: 'str',
        display_name: 'Operation',
        description: 'Mathematical or processing operation',
        value: 'sum',
        options: ['sum', 'multiply', 'divide', 'modulo', 'average', 'max', 'min'],
        required: true,
      },
      {
        name: 'parameters',
        type: 'dict',
        display_name: 'Parameters',
        description: 'Operation-specific parameters',
        value: {},
        required: false,
        advanced: true,
      },
      {
        name: 'encryption',
        type: 'bool',
        display_name: 'Encryption',
        description: 'Enable message encryption',
        value: false,
        required: false,
      },
    ],
    outputs: [
      {
        name: 'output',
        types: ['DataFrame', 'Message'],
        display_name: 'Output Stream',
        description: 'Processed data stream',
      },
    ],
  },
  'condition': {
    type: 'condition',
    display_name: 'Condition Router',
    description: 'Conditional branching based on expressions',
    icon: '🔀',
    category: 'Control Flow',
    color: 'bg-yellow-100 border-yellow-300 text-yellow-800',
    template: [
      {
        name: 'expression',
        type: 'str',
        display_name: 'Expression',
        description: 'CEL expression for conditional routing',
        value: 'value > 50',
        required: true,
        multiline: true,
      },
      {
        name: 'true_target',
        type: 'str',
        display_name: 'True Target',
        description: 'Target node for true condition',
        value: '',
        required: true,
      },
      {
        name: 'false_target',
        type: 'str',
        display_name: 'False Target',
        description: 'Target node for false condition',
        value: '',
        required: true,
      },
    ],
    outputs: [
      {
        name: 'true',
        types: ['Message'],
        display_name: 'True Output',
        description: 'Output when condition is true',
      },
      {
        name: 'false',
        types: ['Message'],
        display_name: 'False Output',
        description: 'Output when condition is false',
      },
    ],
  },
  'merge': {
    type: 'merge',
    display_name: 'Merge Operator',
    description: 'Combines multiple input streams',
    icon: '🔗',
    category: 'Control Flow',
    color: 'bg-purple-100 border-purple-300 text-purple-800',
    template: [
      {
        name: 'strategy',
        type: 'str',
        display_name: 'Merge Strategy',
        description: 'Strategy for merging streams',
        value: 'wait_all',
        options: ['wait_all', 'wait_any', 'first_come'],
        required: true,
      },
      {
        name: 'timeout_ms',
        type: 'int',
        display_name: 'Timeout (ms)',
        description: 'Timeout for merge operation',
        value: 5000,
        required: false,
      },
      {
        name: 'combine_method',
        type: 'str',
        display_name: 'Combine Method',
        description: 'Method for combining data',
        value: 'object',
        options: ['object', 'array', 'concat'],
        required: true,
      },
    ],
    outputs: [
      {
        name: 'output',
        types: ['DataFrame', 'Message'],
        display_name: 'Merged Output',
        description: 'Combined data stream',
      },
    ],
  },
  'split': {
    type: 'split',
    display_name: 'Split Operator',
    description: 'Routes data to multiple outputs',
    icon: '🔀',
    category: 'Control Flow',
    color: 'bg-orange-100 border-orange-300 text-orange-800',
    template: [
      {
        name: 'broadcast_mode',
        type: 'bool',
        display_name: 'Broadcast Mode',
        description: 'Send to all matching targets',
        value: true,
        required: false,
      },
      {
        name: 'rules',
        type: 'list',
        display_name: 'Routing Rules',
        description: 'Rules for routing data',
        value: [],
        required: true,
        advanced: true,
      },
    ],
    outputs: [
      {
        name: 'outputs',
        types: ['Message'],
        display_name: 'Split Outputs',
        description: 'Multiple output streams',
      },
    ],
  },
  'stream-sink': {
    type: 'stream-sink',
    display_name: 'Stream Sink',
    description: 'Output destination for processed data',
    icon: '📤',
    category: 'Outputs',
    color: 'bg-red-100 border-red-300 text-red-800',
    template: [
      {
        name: 'operation',
        type: 'str',
        display_name: 'Sink Operation',
        description: 'Type of sink operation',
        value: 'console',
        options: ['console', 'database', 'file', 'api', 'metrics'],
        required: true,
      },
      {
        name: 'output_format',
        type: 'str',
        display_name: 'Output Format',
        description: 'Format for output data',
        value: 'json',
        options: ['json', 'csv', 'xml', 'yaml'],
        required: false,
      },
      {
        name: 'log_level',
        type: 'str',
        display_name: 'Log Level',
        description: 'Logging level for console output',
        value: 'info',
        options: ['debug', 'info', 'warning', 'error'],
        required: false,
      },
    ],
    outputs: [],
  },
};

/**
 * Generates Droq templates from a workflow YAML
 */
export function generateDroqTemplates(workflow: DroqWorkflow): Record<string, DroqTemplate> {
  const templates: Record<string, DroqTemplate> = {};
  
  // Add default templates for each node type found in the workflow
  const nodeTypes = new Set(workflow.nodes.map(node => node.type));
  
  nodeTypes.forEach(nodeType => {
    if (DEFAULT_DROQ_TEMPLATES[nodeType]) {
      templates[nodeType] = DEFAULT_DROQ_TEMPLATES[nodeType];
    }
  });
  
  return templates;
}

/**
 * Generates Droq types mapping for the frontend
 */
export function generateDroqTypes(workflow: DroqWorkflow): Record<string, string> {
  const types: Record<string, string> = {};
  
  workflow.nodes.forEach(node => {
    types[node.name] = node.type;
  });
  
  return types;
}

/**
 * Converts Droq workflow nodes to React Flow nodes
 */
export function convertDroqNodesToReactFlow(workflow: DroqWorkflow): any[] {
  return workflow.nodes.map((node, index) => ({
    id: node.name,
    type: `droq${node.type.charAt(0).toUpperCase() + node.type.slice(1).replace('-', '')}`,
    position: { 
      x: 100 + (index % 3) * 300, 
      y: 100 + Math.floor(index / 3) * 200 
    },
    data: {
      ...node,
      selected: false,
    },
  }));
}

/**
 * Converts Droq workflow streams to React Flow edges
 */
export function convertDroqStreamsToReactFlow(workflow: DroqWorkflow): any[] {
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
 * Parses a Droq workflow YAML string
 */
export function parseDroqWorkflow(yamlContent: string): DroqWorkflow {
  // This is a simplified parser - in production you'd use a proper YAML parser
  // For now, we'll return a mock workflow based on the templates
  return {
    name: 'droq_stream_workflow',
    version: '2.0.0',
    description: 'Droq stream-first workflow',
    streams: {
      namespace: 'streams.droq.droq_stream_workflow',
      sources: [],
      internal: [],
      sinks: [],
    },
    nodes: [],
  };
}
