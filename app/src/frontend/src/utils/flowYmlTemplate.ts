import { DroqWorkflow } from '@/types/droq';

/**
 * Converts the flow.yml template into a DroqWorkflow object
 * This creates a comprehensive example workflow with all Droq node types
 */
export function createFlowYmlTemplate(): DroqWorkflow {
  return {
    workflow: {
      name: 'droq_stream_workflow',
      version: '2.0.0',
      description: 'Droq stream-first workflow demonstrating multi-agent systems, conditional branching, and stream processing'
    },
    nodes: [
      // Source nodes
      {
        name: 'source1',
        type: 'stream-source',
        did: 'did:droq:source:random-gen-1-v1',
        output: 'streams.droq.droq_stream_workflow.local.public.source.random-gen-1.out',
        source_code: {
          path: './agents/source',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/source/Dockerfile'
          }
        },
        config: {
          description: 'Random integer generator (1-50)',
          generator: 'random_integer',
          range: [1, 50],
          interval_ms: 1000
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.local' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },
      {
        name: 'source2',
        type: 'stream-source',
        did: 'did:droq:source:random-gen-2-v1',
        output: 'streams.droq.droq_stream_workflow.local.public.source.random-gen-2.out',
        source_code: {
          path: './agents/source',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/source/Dockerfile'
          }
        },
        config: {
          description: 'Random integer generator (10-100)',
          generator: 'random_integer',
          range: [10, 100],
          interval_ms: 1500
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.local' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },
      {
        name: 'source3',
        type: 'stream-source',
        did: 'did:droq:source:random-gen-3-v1',
        output: 'streams.droq.droq_stream_workflow.local.private.source.random-gen-3.out',
        source_code: {
          path: './agents/source',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/source/Dockerfile'
          }
        },
        config: {
          description: 'Random float generator (0.5-5.0)',
          generator: 'random_float',
          range: [0.5, 5.0],
          interval_ms: 2000,
          encryption: true
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.local' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' },
            { type: 'encryption', algorithm: 'libsodium', key_management: 'did-based' }
          ]
        }
      },
      {
        name: 'source4',
        type: 'stream-source',
        did: 'did:droq:source:random-gen-4-v1',
        output: 'streams.droq.droq_stream_workflow.remote.public.source.random-gen-4.out',
        source_code: {
          path: './agents/source',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/source/Dockerfile'
          }
        },
        config: {
          description: 'Remote random integer generator (100-1000)',
          generator: 'random_integer',
          range: [100, 1000],
          interval_ms: 3000,
          locality: 'remote',
          remote_endpoint: 'nats://remote-cluster.droq.io:4222'
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'remote', stream: 'streams.droq.remote', endpoint: 'nats://remote-cluster.droq.io:4222' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },

      // Compute agents (built-in agents)
      {
        name: 'sum',
        type: 'compute',
        did: 'did:droq:agent:sum-v1',
        inputs: [
          'streams.droq.droq_stream_workflow.local.public.source.random-gen-1.out',
          'streams.droq.droq_stream_workflow.local.public.source.random-gen-2.out'
        ],
        operation: 'sum',
        output: 'streams.droq.droq_stream_workflow.local.public.agent.sum.out',
        source_code: {
          path: './agents/sum',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/sum/Dockerfile'
          }
        },
        config: {
          description: 'Built-in sum agent - adds values from input streams',
          docker_image: 'droq/agent-sum:v1'
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', streams: [
              'streams.droq.droq_stream_workflow.local.public.source.random-gen-1.out',
              'streams.droq.droq_stream_workflow.local.public.source.random-gen-2.out'
            ]},
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },
      {
        name: 'multiply',
        type: 'compute',
        did: 'did:droq:agent:multiply-v1',
        inputs: [
          'streams.droq.droq_stream_workflow.local.public.agent.sum.out',
          'streams.droq.droq_stream_workflow.local.private.source.random-gen-3.out'
        ],
        operation: 'multiply',
        output: 'streams.droq.droq_stream_workflow.local.private.agent.multiply.out',
        source_code: {
          path: './agents/mul',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/mul/Dockerfile'
          }
        },
        config: {
          description: 'Built-in multiply agent - multiplies values from input streams',
          docker_image: 'droq/agent-multiply:v1',
          encryption: true
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', streams: [
              'streams.droq.droq_stream_workflow.local.public.agent.sum.out',
              'streams.droq.droq_stream_workflow.local.private.source.random-gen-3.out'
            ]},
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' },
            { type: 'encryption', algorithm: 'libsodium', key_management: 'did-based' }
          ],
          internal: [
            { type: 'math', library: 'numpy', version: '1.24.x' },
            { type: 'encryption', library: 'pynacl', version: '1.5.0' }
          ]
        }
      },

      // Conditional branching
      {
        name: 'branch_product_gt_50',
        type: 'condition',
        did: 'did:droq:operator:condition-v1',
        input: 'streams.droq.droq_stream_workflow.local.private.agent.multiply.out',
        expression: 'value > 50.0',
        true_target: 'modulo',
        false_target: 'divide',
        source_code: {
          path: './sdk/operators',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './sdk/operators/Dockerfile'
          }
        },
        config: {
          description: 'Routes to modulo if product > 50, else to divide',
          expression_language: 'CEL',
          docker_image: 'droq/operator-condition:v1'
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.droq_stream_workflow.local.private.agent.multiply.out' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },

      // True branch: Modulo
      {
        name: 'modulo',
        type: 'compute',
        did: 'did:droq:agent:modulo-v1',
        inputs: ['streams.droq.droq_stream_workflow.local.private.agent.multiply.out'],
        operation: 'modulo',
        output: 'streams.droq.droq_stream_workflow.local.public.agent.modulo.out',
        source_code: {
          path: './agents/mod',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/mod/Dockerfile'
          }
        },
        config: {
          description: 'Built-in modulo agent - applies modulo operation',
          docker_image: 'droq/agent-modulo:v1',
          parameters: { divisor: 10 }
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.droq_stream_workflow.local.private.agent.multiply.out' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },

      // False branch: Divide
      {
        name: 'divide',
        type: 'compute',
        did: 'did:droq:agent:divide-v1',
        inputs: ['streams.droq.droq_stream_workflow.local.private.agent.multiply.out'],
        operation: 'divide',
        output: 'streams.droq.droq_stream_workflow.local.private.agent.divide.out',
        source_code: {
          path: './agents/div',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/div/Dockerfile'
          }
        },
        config: {
          description: 'Built-in divide agent - divides values by specified divisor',
          docker_image: 'droq/agent-divide:v1',
          parameters: { divisor: 2 }
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.droq_stream_workflow.local.private.agent.multiply.out' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },

      // Merge (Fan-in)
      {
        name: 'merge_agent_outputs',
        type: 'merge',
        did: 'did:droq:operator:merge-v1',
        inputs: [
          'streams.droq.droq_stream_workflow.local.public.agent.modulo.out',
          'streams.droq.droq_stream_workflow.local.private.agent.divide.out',
          'streams.droq.droq_stream_workflow.remote.public.source.random-gen-4.out'
        ],
        output: 'streams.droq.droq_stream_workflow.local.public.agent.merge.out',
        strategy: 'wait_all',
        source_code: {
          path: './sdk/operators',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './sdk/operators/Dockerfile'
          }
        },
        config: {
          description: 'Combines outputs from modulo, divide, and remote source4',
          docker_image: 'droq/agent-merge:v1',
          merge_strategy: 'wait_all',
          timeout_ms: 5000,
          combine_method: 'object'
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', streams: [
              'streams.droq.droq_stream_workflow.local.public.agent.modulo.out',
              'streams.droq.droq_stream_workflow.local.private.agent.divide.out',
              'streams.droq.droq_stream_workflow.remote.public.source.random-gen-4.out'
            ]},
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        }
      },

      // Split (Fan-out)
      {
        name: 'split_to_sinks',
        type: 'split',
        did: 'did:droq:operator:split-v1',
        input: 'streams.droq.droq_stream_workflow.local.public.agent.merge.out',
        source_code: {
          path: './sdk/operators',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './sdk/operators/Dockerfile'
          }
        },
        config: {
          description: 'Routes merged data to multiple sinks based on conditions',
          docker_image: 'droq/agent-split:v1',
          broadcast_mode: true
        },
        dependencies: {
          external: [
            { type: 'nats', cluster: 'local', stream: 'streams.droq.droq_stream_workflow.local.public.agent.merge.out' },
            { type: 'did-resolver', endpoint: 'https://did.registry.droq.ai' }
          ]
        },
        rules: [
          {
            condition: 'merged.modulo_value != null || merged.divide_value > 5',
            target: 'streams.droq.droq_stream_workflow.local.public.sink.console-logger.in',
            description: 'Log all modulo results or large divide results'
          },
          {
            condition: 'merged.source4_value > 500',
            target: 'streams.droq.droq_stream_workflow.remote.private.sink.database-writer.in',
            description: 'Store high-value signals in remote database'
          },
          {
            condition: 'true',
            target: 'streams.droq.droq_stream_workflow.local.public.sink.metrics-collector.in',
            description: 'Send all data to metrics collector'
          }
        ]
      },

      // Sink nodes
      {
        name: 'sink_console',
        type: 'stream-sink',
        did: 'did:droq:sink:console-logger-v1',
        inputs: ['streams.droq.droq_stream_workflow.local.public.sink.console-logger.in'],
        source_code: {
          path: './agents/sink',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/sink/Dockerfile'
          }
        },
        config: {
          description: 'Logs messages to console',
          docker_image: 'droq/sink-console:v1',
          output_format: 'json',
          log_level: 'info'
        }
      },
      {
        name: 'sink_database',
        type: 'stream-sink',
        did: 'did:droq:sink:database-writer-v1',
        inputs: ['streams.droq.droq_stream_workflow.remote.private.sink.database-writer.in'],
        source_code: {
          path: './agents/sink',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/sink/Dockerfile'
          }
        },
        config: {
          description: 'Writes to remote PostgreSQL database',
          docker_image: 'droq/sink-database:v1',
          encryption: true,
          locality: 'remote',
          remote_endpoint: 'nats://remote-cluster.droq.io:4222'
        },
        dependencies: {
          external: [
            { type: 'postgresql', connection: 'postgresql://user:pass@remote-db:5432/signals' }
          ]
        }
      },
      {
        name: 'sink_metrics',
        type: 'stream-sink',
        did: 'did:droq:sink:metrics-collector-v1',
        inputs: ['streams.droq.droq_stream_workflow.local.public.sink.metrics-collector.in'],
        source_code: {
          path: './agents/sink',
          type: 'local',
          docker: {
            type: 'file',
            dockerfile: './agents/sink/Dockerfile'
          }
        },
        config: {
          description: 'Collects metrics for monitoring',
          docker_image: 'droq/sink-metrics:v1',
          output_format: 'prometheus'
        }
      }
    ],
    edges: [
      // Source to Sum
      { source: 'source1', target: 'sum', sourceHandle: 'output', targetHandle: 'input1' },
      { source: 'source2', target: 'sum', sourceHandle: 'output', targetHandle: 'input2' },
      
      // Sum to Multiply
      { source: 'sum', target: 'multiply', sourceHandle: 'output', targetHandle: 'input1' },
      { source: 'source3', target: 'multiply', sourceHandle: 'output', targetHandle: 'input2' },
      
      // Multiply to Condition
      { source: 'multiply', target: 'branch_product_gt_50', sourceHandle: 'output', targetHandle: 'input' },
      
      // Condition branches
      { source: 'branch_product_gt_50', target: 'modulo', sourceHandle: 'true_output', targetHandle: 'input' },
      { source: 'branch_product_gt_50', target: 'divide', sourceHandle: 'false_output', targetHandle: 'input' },
      
      // Merge inputs
      { source: 'modulo', target: 'merge_agent_outputs', sourceHandle: 'output', targetHandle: 'input1' },
      { source: 'divide', target: 'merge_agent_outputs', sourceHandle: 'output', targetHandle: 'input2' },
      { source: 'source4', target: 'merge_agent_outputs', sourceHandle: 'output', targetHandle: 'input3' },
      
      // Merge to Split
      { source: 'merge_agent_outputs', target: 'split_to_sinks', sourceHandle: 'output', targetHandle: 'input' },
      
      // Split to Sinks
      { source: 'split_to_sinks', target: 'sink_console', sourceHandle: 'output1', targetHandle: 'input' },
      { source: 'split_to_sinks', target: 'sink_database', sourceHandle: 'output2', targetHandle: 'input' },
      { source: 'split_to_sinks', target: 'sink_metrics', sourceHandle: 'output3', targetHandle: 'input' }
    ]
  };
}
