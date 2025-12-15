import { create } from "zustand";
import { DroqNodeData, DroqEdgeData } from "../types/droq";

export interface DroqFlowStoreType {
  // Flow state
  currentFlowId: string;
  setCurrentFlowId: (id: string) => void;
  
  // Selection state
  selectedNodes: string[];
  selectedEdges: string[];
  setSelectedNodes: (nodes: string[]) => void;
  setSelectedEdges: (edges: string[]) => void;
  addSelectedNode: (nodeId: string) => void;
  removeSelectedNode: (nodeId: string) => void;
  clearSelection: () => void;
  
  // Node operations
  nodes: DroqNodeData[];
  edges: DroqEdgeData[];
  setNodes: (nodes: DroqNodeData[]) => void;
  setEdges: (edges: DroqEdgeData[]) => void;
  
  // Node manipulation
  addNode: (node: DroqNodeData) => void;
  updateNode: (id: string, updates: Partial<DroqNodeData>) => void;
  deleteNode: (id: string) => void;
  duplicateNode: (id: string) => void;
  
  // Edge manipulation
  addEdge: (edge: DroqEdgeData) => void;
  updateEdge: (id: string, updates: Partial<DroqEdgeData>) => void;
  deleteEdge: (id: string) => void;
  
  // Connection handling
  handleDragging: any;
  setHandleDragging: (dragging: any) => void;
  filterType: any;
  setFilterType: (filter: any) => void;
  onConnect: (connection: any) => void;
  
  // UI state
  rightClickedNodeId: string | null;
  setRightClickedNodeId: (id: string | null) => void;
  
  // Validation
  isValidConnection: (connection: any) => boolean;
  
  // Flow operations
  saveFlow: () => Promise<void>;
  loadFlow: (flowId: string) => Promise<void>;
  exportFlow: () => string;
  importFlow: (flowData: string) => void;
  
  // Undo/Redo
  history: Array<{ nodes: DroqNodeData[]; edges: DroqEdgeData[] }>;
  historyIndex: number;
  canUndo: boolean;
  canRedo: boolean;
  undo: () => void;
  redo: () => void;
  pushToHistory: () => void;
}

export const useDroqFlowStore = create<DroqFlowStoreType>((set, get) => ({
  // Initial state
  currentFlowId: "",
  selectedNodes: [],
  selectedEdges: [],
  nodes: [],
  edges: [],
  handleDragging: null,
  filterType: null,
  rightClickedNodeId: null,
  history: [],
  historyIndex: -1,
  
  // Flow ID management
  setCurrentFlowId: (id) => {
    set({ currentFlowId: id });
  },
  
  // Selection management
  setSelectedNodes: (nodes) => {
    set({ selectedNodes: nodes });
  },
  
  setSelectedEdges: (edges) => {
    set({ selectedEdges: edges });
  },
  
  addSelectedNode: (nodeId) => {
    set((state) => ({
      selectedNodes: [...state.selectedNodes, nodeId],
    }));
  },
  
  removeSelectedNode: (nodeId) => {
    set((state) => ({
      selectedNodes: state.selectedNodes.filter((id) => id !== nodeId),
    }));
  },
  
  clearSelection: () => {
    set({ selectedNodes: [], selectedEdges: [] });
  },
  
  // Node management
  setNodes: (nodes) => {
    set({ nodes });
  },
  
  addNode: (node) => {
    set((state) => ({
      nodes: [...state.nodes, node],
    }));
    get().pushToHistory();
  },
  
  updateNode: (id, updates) => {
    set((state) => ({
      nodes: state.nodes.map((node) =>
        node.id === id ? { ...node, ...updates } : node
      ),
    }));
    get().pushToHistory();
  },
  
  deleteNode: (id) => {
    set((state) => ({
      nodes: state.nodes.filter((node) => node.id !== id),
      edges: state.edges.filter(
        (edge) => edge.source !== id && edge.target !== id
      ),
      selectedNodes: state.selectedNodes.filter((nodeId) => nodeId !== id),
    }));
    get().pushToHistory();
  },
  
  duplicateNode: (id) => {
    const node = get().nodes.find((n) => n.id === id);
    if (node) {
      const newNode = {
        ...node,
        id: `${node.id}_copy_${Date.now()}`,
        name: `${node.name}_copy`,
        position: {
          x: node.position.x + 50,
          y: node.position.y + 50,
        },
      };
      get().addNode(newNode);
    }
  },
  
  // Edge management
  setEdges: (edges) => {
    set({ edges });
  },
  
  addEdge: (edge) => {
    set((state) => ({
      edges: [...state.edges, edge],
    }));
    get().pushToHistory();
  },
  
  updateEdge: (id, updates) => {
    set((state) => ({
      edges: state.edges.map((edge) =>
        edge.id === id ? { ...edge, ...updates } : edge
      ),
    }));
    get().pushToHistory();
  },
  
  deleteEdge: (id) => {
    set((state) => ({
      edges: state.edges.filter((edge) => edge.id !== id),
      selectedEdges: state.selectedEdges.filter((edgeId) => edgeId !== id),
    }));
    get().pushToHistory();
  },
  
  // Connection handling
  setHandleDragging: (dragging) => {
    set({ handleDragging: dragging });
  },
  
  setFilterType: (filter) => {
    set({ filterType: filter });
  },
  
  onConnect: (connection) => {
    const newEdge: DroqEdgeData = {
      id: `${connection.source}-${connection.target}-${Date.now()}`,
      source: connection.source,
      target: connection.target,
      sourceHandle: connection.sourceHandle,
      targetHandle: connection.targetHandle,
    };
    get().addEdge(newEdge);
  },
  
  // UI state
  setRightClickedNodeId: (id) => {
    set({ rightClickedNodeId: id });
  },
  
  // Validation
  isValidConnection: (connection) => {
    // Basic validation - can be enhanced with stream type checking
    const sourceNode = get().nodes.find((n) => n.id === connection.source);
    const targetNode = get().nodes.find((n) => n.id === connection.target);
    
    if (!sourceNode || !targetNode) return false;
    if (sourceNode.id === targetNode.id) return false;
    
    return true;
  },
  
  // Flow operations
  saveFlow: async () => {
    const { nodes, edges, currentFlowId } = get();
    const flowData = {
      id: currentFlowId,
      nodes,
      edges,
      timestamp: Date.now(),
    };
    
    // In a real implementation, this would save to a backend
    localStorage.setItem(`droq_flow_${currentFlowId}`, JSON.stringify(flowData));
  },
  
  loadFlow: async (flowId) => {
    const flowData = localStorage.getItem(`droq_flow_${flowId}`);
    if (flowData) {
      const parsed = JSON.parse(flowData);
      set({
        currentFlowId: flowId,
        nodes: parsed.nodes || [],
        edges: parsed.edges || [],
      });
    }
  },
  
  exportFlow: () => {
    const { nodes, edges } = get();
    return JSON.stringify({ nodes, edges }, null, 2);
  },
  
  importFlow: (flowData) => {
    try {
      const parsed = JSON.parse(flowData);
      set({
        nodes: parsed.nodes || [],
        edges: parsed.edges || [],
      });
      get().pushToHistory();
    } catch (error) {
      console.error("Failed to import flow:", error);
    }
  },
  
  // Undo/Redo
  undo: () => {
    const { history, historyIndex } = get();
    if (historyIndex > 0) {
      const previousState = history[historyIndex - 1];
      set({
        nodes: previousState.nodes,
        edges: previousState.edges,
        historyIndex: historyIndex - 1,
      });
    }
  },
  
  redo: () => {
    const { history, historyIndex } = get();
    if (historyIndex < history.length - 1) {
      const nextState = history[historyIndex + 1];
      set({
        nodes: nextState.nodes,
        edges: nextState.edges,
        historyIndex: historyIndex + 1,
      });
    }
  },
  
  pushToHistory: () => {
    const { nodes, edges, history, historyIndex } = get();
    const newHistory = history.slice(0, historyIndex + 1);
    newHistory.push({ nodes: [...nodes], edges: [...edges] });
    
    set({
      history: newHistory,
      historyIndex: newHistory.length - 1,
    });
  },
  
  get canUndo() {
    return get().historyIndex > 0;
  },
  
  get canRedo() {
    const { history, historyIndex } = get();
    return historyIndex < history.length - 1;
  },
}));
