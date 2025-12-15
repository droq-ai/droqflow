import { createPortal } from "react-dom";
import ForwardedIconComponent from "@/components/common/genericIconComponent";

interface BlockingOverlayProps {
  isVisible: boolean;
  message?: string;
  subMessage?: string;
}

export default function BlockingOverlay({
  isVisible,
  message = "Stopping workflow...",
  subMessage = "Please wait while we clean up the deployment",
}: BlockingOverlayProps) {
  // Debug logging - ALWAYS log to see what's happening
  console.log("[BlockingOverlay] Render check", { 
    isVisible, 
    message, 
    subMessage,
    documentBody: typeof document !== "undefined" && document.body ? "exists" : "missing"
  });
  
  if (!isVisible) {
    console.log("[BlockingOverlay] NOT rendering - isVisible is false");
    return null;
  }

  // Ensure document.body exists before creating portal
  if (typeof document === "undefined" || !document.body) {
    console.warn("[BlockingOverlay] document.body not available");
    return null;
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[9999] flex items-center justify-center bg-background/80 backdrop-blur-sm"
      style={{
        pointerEvents: "all",
        cursor: "wait",
      }}
    >
      <div className="flex flex-col items-center justify-center gap-4 rounded-lg bg-background border border-border p-8 shadow-xl">
        <ForwardedIconComponent
          name="Loader2"
          className="h-12 w-12 animate-spin text-primary"
        />
        <div className="flex flex-col items-center gap-2 text-center">
          <h3 className="text-lg font-semibold text-foreground">{message}</h3>
          {subMessage && (
            <p className="text-sm text-muted-foreground max-w-md">
              {subMessage}
            </p>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}

