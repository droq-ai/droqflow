import { create } from "zustand";
import { DroqWorkflow, DroqTemplate, DroqNodeData, DroqEdgeData } from "../types/droq";
import { generateDroqTemplates, generateDroqTypes, convertDroqNodesToReactFlow, convertDroqStreamsToReactFlow } from "../utils/droqTemplates";

export interface DroqTypesStoreType {
  // Workflow data
  currentWorkflow: DroqWorkflow | null;
  setCurrentWorkflow: (workflow: DroqWorkflow) => void;
  
  // Templates and types
  templates: Record<string, DroqTemplate>;
  types: Record<string, string>;
  setTemplates: (templates: Record<string, DroqTemplate>) => void;
  setTypes: (types: Record<string, string>) => void;
  
  // React Flow data
  nodes: DroqNodeData[];
  edges: DroqEdgeData[];
  setNodes: (nodes: DroqNodeData[]) => void;
  setEdges: (edges: DroqEdgeData[]) => void;
  
  // Node management
  addNode: (node: DroqNodeData) => void;
  updateNode: (id: string, updates: Partial<DroqNodeData>) => void;
  deleteNode: (id: string) => void;
  
  // Edge management
  addEdge: (edge: DroqEdgeData) => void;
  updateEdge: (id: string, updates: Partial<DroqEdgeData>) => void;
  deleteEdge: (id: string) => void;
  
  // Workflow operations
  loadWorkflow: (workflow: DroqWorkflow) => void;
  clearWorkflow: () => void;
  
  // Component fields for form handling
  componentFields: Set<string>;
  setComponentFields: (fields: Set<string>) => void;
  addComponentField: (field: string) => void;
}

export const useDroqTypesStore = create<DroqTypesStoreType>((set, get) => ({
  // Initial state
  currentWorkflow: null,
  templates: {},
  types: {},
  nodes: [],
  edges: [],
  componentFields: new Set(),
  
  // Workflow management
  setCurrentWorkflow: (workflow) => {
    set({ currentWorkflow: workflow });
  },
  
  // Template and type management
  setTemplates: (templates) => {
    set({ templates });
  },
  
  setTypes: (types) => {
    set({ types });
  },
  
  // Node management
  setNodes: (nodes) => {
    set({ nodes });
  },
  
  addNode: (node) => {
    set((state) => ({
      nodes: [...state.nodes, node],
    }));
  },
  
  updateNode: (id, updates) => {
    set((state) => ({
      nodes: state.nodes.map((node) =>
        node.id === id ? { ...node, ...updates } : node
      ),
    }));
  },
  
  deleteNode: (id) => {
    set((state) => ({
      nodes: state.nodes.filter((node) => node.id !== id),
      edges: state.edges.filter(
        (edge) => edge.source !== id && edge.target !== id
      ),
    }));
  },
  
  // Edge management
  setEdges: (edges) => {
    set({ edges });
  },
  
  addEdge: (edge) => {
    set((state) => ({
      edges: [...state.edges, edge],
    }));
  },
  
  updateEdge: (id, updates) => {
    set((state) => ({
      edges: state.edges.map((edge) =>
        edge.id === id ? { ...edge, ...updates } : edge
      ),
    }));
  },
  
  deleteEdge: (id) => {
    set((state) => ({
      edges: state.edges.filter((edge) => edge.id !== id),
    }));
  },
  
  // Workflow operations
  loadWorkflow: (workflow) => {
    const templates = generateDroqTemplates(workflow);
    const types = generateDroqTypes(workflow);
    const nodes = convertDroqNodesToReactFlow(workflow);
    const edges = convertDroqStreamsToReactFlow(workflow);
    
    set({
      currentWorkflow: workflow,
      templates,
      types,
      nodes,
      edges,
    });
  },
  
  clearWorkflow: () => {
    set({
      currentWorkflow: null,
      templates: {},
      types: {},
      nodes: [],
      edges: [],
    });
  },
  
  // Component fields management
  setComponentFields: (fields) => {
    set({ componentFields: fields });
  },
  
  addComponentField: (field) => {
    set((state) => ({
      componentFields: new Set([...Array.from(state.componentFields), field]),
    }));
  },
}));
