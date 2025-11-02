// Droq-specific type definitions based on flow.yml structure

export interface DroqWorkflow {
  name: string;
  version: string;
  description: string;
  dependencies?: DroqDependencies;
  streams: DroqStreams;
  nodes: DroqNode[];
  permissions?: DroqPermission[];
  security?: DroqSecurity;
  deployment?: DroqDeployment;
}

export interface DroqDependencies {
  infrastructure?: DroqInfrastructure[];
  messaging?: DroqMessaging[];
  security?: DroqSecurity[];
  monitoring?: DroqMonitoring[];
}

export interface DroqInfrastructure {
  type: string;
  version: string;
  clusters?: Array<{
    name: string;
    endpoint: string;
    jetstream: boolean;
  }>;
  components?: string[];
  endpoint?: string;
  resources?: string[];
}

export interface DroqMessaging {
  type: string;
  streams?: string[];
  retention?: string;
  replication?: number;
  algorithm?: string;
  key_management?: string;
  key_rotation?: string;
}

export interface DroqSecurity {
  type: string;
  endpoints?: string[];
  provider?: string;
  algorithm?: string;
  permissions?: string;
  encryption?: {
    enabled: boolean;
    algorithm: string;
    key_rotation_days: number;
  };
  acls?: DroqACL[];
}

export interface DroqMonitoring {
  type: string;
  endpoint: string;
  metrics?: string[];
  dashboards?: string[];
  tracing?: string;
}

export interface DroqStreams {
  namespace: string;
  sources: string[];
  internal: string[];
  sinks: string[];
}

export interface DroqNode {
  name: string;
  type: DroqNodeType;
  did: string;
  inputs?: string[];
  outputs?: string[];
  output?: string;
  input?: string;
  operation?: string;
  expression?: string;
  true_target?: string;
  false_target?: string;
  strategy?: string;
  rules?: DroqRule[];
  source_code: DroqSourceCode;
  config: DroqNodeConfig;
  dependencies?: DroqNodeDependencies;
}

export type DroqNodeType = 
  | 'stream-source' 
  | 'compute' 
  | 'condition' 
  | 'merge' 
  | 'split' 
  | 'stream-sink';

export interface DroqRule {
  condition: string;
  target: string;
  description: string;
  encryption?: boolean;
}

export interface DroqSourceCode {
  path: string;
  type: string;
  docker: {
    type: string;
    dockerfile: string;
  };
}

export interface DroqNodeConfig {
  description: string;
  generator?: string;
  range?: number[];
  interval_ms?: number;
  encryption?: boolean;
  locality?: string;
  remote_endpoint?: string;
  docker_image?: string;
  parameters?: Record<string, any>;
  expression_language?: string;
  merge_strategy?: string;
  strategy?: string; // For merge nodes
  timeout_ms?: number;
  combine_method?: string;
  broadcast_mode?: boolean;
  output_format?: string;
  log_level?: string;
  operation?: string; // For compute nodes
  expression?: string; // For condition nodes
  rules?: any[]; // For split nodes
}

export interface DroqNodeDependencies {
  external?: DroqExternalDependency[];
  internal?: DroqInternalDependency[];
}

export interface DroqExternalDependency {
  type: string;
  cluster?: string;
  stream?: string;
  streams?: string[];
  endpoint?: string;
  algorithm?: string;
  key_management?: string;
  library?: string;
  version?: string;
  connection?: string;
}

export interface DroqInternalDependency {
  type: string;
  library: string;
  version: string;
}

export interface DroqPermission {
  principal: string;
  streams: {
    read: string[];
    write: string[];
  };
  agents: {
    can_read_from: string[];
  };
}

export interface DroqACL {
  principal: string;
  permissions: Array<{
    action: string;
    stream: string;
  }>;
}

export interface DroqDeployment {
  platform: string;
  namespace: string;
  nats?: {
    cluster_name: string;
    jetstream_enabled: boolean;
    retention_policy: string;
    max_age: string;
    max_msgs: number;
    storage: string;
  };
  agents?: {
    replicas: number;
    resources: {
      requests: {
        memory: string;
        cpu: string;
      };
      limits: {
        memory: string;
        cpu: string;
      };
    };
  };
  monitoring?: {
    enabled: boolean;
    prometheus_endpoint: string;
    grafana_dashboard: string;
  };
  security?: {
    encryption_enabled: boolean;
    acl_enabled: boolean;
    key_rotation_days: number;
  };
}

// Frontend-specific types for React Flow integration
export interface DroqNodeData {
  id: string;
  name: string;
  type: DroqNodeType;
  did: string;
  operation?: string;
  expression?: string;
  inputs?: string[];
  outputs?: string[];
  output?: string;
  input?: string;
  config: DroqNodeConfig;
  position: { x: number; y: number };
  selected?: boolean;
  data: {
    name: string;
    type: DroqNodeType;
    did: string;
    operation?: string;
    expression?: string;
    inputs?: string[];
    outputs?: string[];
    output?: string;
    input?: string;
    config: DroqNodeConfig;
  };
}

export interface DroqEdgeData {
  id: string;
  source: string;
  target: string;
  sourceHandle?: string;
  targetHandle?: string;
  stream?: string;
}

// Template system types
export interface DroqTemplate {
  type: DroqNodeType;
  display_name: string;
  description: string;
  icon?: string;
  category: string;
  color: string;
  template: DroqTemplateField[];
  outputs?: DroqOutputField[];
}

export interface DroqTemplateField {
  name: string;
  type: string;
  display_name: string;
  description?: string;
  value?: any;
  options?: string[];
  required?: boolean;
  advanced?: boolean;
  multiline?: boolean;
  password?: boolean;
}

export interface DroqOutputField {
  name: string;
  types: string[];
  display_name: string;
  description?: string;
  selected?: string;
}
