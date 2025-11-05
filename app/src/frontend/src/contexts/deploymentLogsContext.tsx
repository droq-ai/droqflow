import { createContext, useContext, useState, ReactNode } from "react";

interface DeploymentLogsContextType {
  shouldOpen: boolean;
  openModal: () => void;
  closeModal: () => void;
}

const DeploymentLogsContext = createContext<DeploymentLogsContextType | undefined>(undefined);

export function DeploymentLogsProvider({ children }: { children: ReactNode }) {
  const [shouldOpen, setShouldOpen] = useState(false);

  const openModal = () => setShouldOpen(true);
  const closeModal = () => setShouldOpen(false);

  return (
    <DeploymentLogsContext.Provider value={{ shouldOpen, openModal, closeModal }}>
      {children}
    </DeploymentLogsContext.Provider>
  );
}

export function useDeploymentLogs() {
  const context = useContext(DeploymentLogsContext);
  if (context === undefined) {
    // Return a no-op context if provider is not available
    // This allows components to work even if provider is missing
    return {
      shouldOpen: false,
      openModal: () => {
        console.debug("[DeploymentLogs] Provider not available, cannot open modal");
      },
      closeModal: () => {},
    };
  }
  return context;
}

