import { create } from "zustand";

export interface WorkflowLifecycleStoreType {
  // Modal states
  showStopModal: boolean;
  showCleanModal: boolean;

  // Actions
  setShowStopModal: (show: boolean) => void;
  setShowCleanModal: (show: boolean) => void;

  // Reset all modals
  resetModals: () => void;
}

export const useWorkflowLifecycleStore = create<WorkflowLifecycleStoreType>((set) => ({
  // Initial state
  showStopModal: false,
  showCleanModal: false,

  // Actions
  setShowStopModal: (show) => set({ showStopModal: show }),
  setShowCleanModal: (show) => set({ showCleanModal: show }),

  // Reset all modals
  resetModals: () => set({
    showStopModal: false,
    showCleanModal: false,
  }),
}));