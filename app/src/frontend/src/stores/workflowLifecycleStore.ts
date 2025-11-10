import { create } from "zustand";

export interface WorkflowLifecycleStoreType {
  // Modal states
  showStopModal: boolean;
  showCleanModal: boolean;

  // Logs drawer states
  openDrawer: "deployment" | "runtime" | null;
  shouldAnimate: boolean;

  // Actions
  setShowStopModal: (show: boolean) => void;
  setShowCleanModal: (show: boolean) => void;
  setOpenDrawer: (drawer: "deployment" | "runtime" | null) => void;
  setShouldAnimate: (animate: boolean) => void;

  // Reset all modals
  resetModals: () => void;

  // Deploy function trigger
  triggerDeployLogsDrawer: () => void;
}

export const useWorkflowLifecycleStore = create<WorkflowLifecycleStoreType>((set, get) => ({
  // Initial state
  showStopModal: false,
  showCleanModal: false,
  openDrawer: null,
  shouldAnimate: true,

  // Actions
  setShowStopModal: (show) => set({ showStopModal: show }),
  setShowCleanModal: (show) => set({ showCleanModal: show }),
  setOpenDrawer: (drawer) => set({ openDrawer: drawer }),
  setShouldAnimate: (animate) => set({ shouldAnimate: animate }),

  // Reset all modals
  resetModals: () => set({
    showStopModal: false,
    showCleanModal: false,
    openDrawer: null,
    shouldAnimate: true,
  }),

  // Deploy function trigger
  triggerDeployLogsDrawer: () => {
    // Immediately update openDrawer to "deployment"
    set({
      openDrawer: "deployment",
      shouldAnimate: true
    });

    // After 300ms, set shouldAnimate to false
    setTimeout(() => {
      set({ shouldAnimate: false });
    }, 300);
  },
}));